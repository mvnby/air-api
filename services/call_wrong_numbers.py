"""Private wrong-number counts and a bounded, opt-in Drive trash worker."""

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, or_, select, union_all

from core.command_actor import CommandActor
from core.config import settings
from core.database import async_session_maker
from models import IntegrationOutboxEvent, StaffUser
from models.call_recording import CallAdoption, CallDriveConnection, CallProposal, CallRecording, CallWrongCount
from models.tenancy import TenantScope
from schemas_call_recordings import WrongCallDay
from services.call_drive_connection_service import CallDriveConnectionService, require_live_call_actor
from services.call_recording_structure import samsung_call_time
from services.call_wrong_classifier import classify_wrong_call

MINSK = ZoneInfo("Europe/Minsk")
RETENTION = timedelta(hours=72)
logger = logging.getLogger(__name__)


def receipt_key(connection_id, file_id):
    return hashlib.sha256(f"wrong-call:{connection_id}:{file_id}".encode()).hexdigest()


async def wrong_call_days(session, connection_id):
    # A single snapshot sees either the active recording or its anonymous receipt.
    history = select(CallWrongCount.day, CallWrongCount.direct, CallWrongCount.similar).where(
        CallWrongCount.connection_id == connection_id
    )
    pending = select(
        func.date(func.timezone("Europe/Minsk", CallRecording.call_occurred_at)),
        case((CallRecording.wrong_call_kind == "direct", 1), else_=0),
        case((CallRecording.wrong_call_kind == "similar", 1), else_=0),
    ).where(CallRecording.connection_id == connection_id, CallRecording.wrong_call_kind.is_not(None))
    counts = union_all(history, pending).subquery()
    rows = await session.execute(select(
        counts.c.day, func.sum(counts.c.direct), func.sum(counts.c.similar)
    ).group_by(counts.c.day).order_by(counts.c.day))
    return [WrongCallDay(day=day, direct=direct, similar=similar) for day, direct, similar in rows]


async def mark_wrong_call(session, row, connection):
    if (not connection.auto_poll_enabled or row.time_source != "samsung_filename"
            or not row.call_occurred_at or row.call_occurred_at != samsung_call_time(row.filename)
            or row.call_occurred_at > datetime.now(timezone.utc) or row.phone):
        return
    kind = classify_wrong_call(row.transcript, row.audio_duration_seconds)
    if not kind or await _has_dependencies(session, row):
        return
    row.wrong_call_kind = kind
    if (connection.wrong_calls_enabled and connection.wrong_calls_since
            and row.created_at >= connection.wrong_calls_since):
        row.wrong_call_due_at = row.call_occurred_at + RETENTION


async def _has_dependencies(session, row):
    return any((await session.execute(select(
        select(CallRecording.id).where(
            CallRecording.id != row.id,
            or_(CallRecording.file_id == row.file_id, CallRecording.source_checksum == row.source_checksum),
        ).exists(),
        select(CallProposal.id).where(CallProposal.recording_id == row.id).exists(),
        select(CallAdoption.id).where(CallAdoption.file_id == row.file_id).exists(),
    ))).one())


def _matches(metadata, row, folder):
    return (
        metadata.get("id") == row.file_id and metadata.get("parents") == [folder]
        and metadata.get("ownedByMe") is True and metadata.get("shared") is False
        and not metadata.get("driveId") and metadata.get("name") == row.filename
        and metadata.get("mimeType") == row.mime_type and metadata.get("md5Checksum") == row.source_checksum
        and metadata.get("size") == str(row.source_size)
    )


async def _trash(drive, row, folder):
    from services.call_recording_service import source_version, validate_source

    metadata, etag = await drive.metadata_with_etag(row.file_id)
    if not _matches(metadata, row, folder):
        raise ValueError("source mismatch")
    # A previous PATCH can have succeeded despite a lost response or DB rollback.
    if metadata.get("trashed") is True and metadata.get("explicitlyTrashed") is True:
        return
    validate_source(metadata, folder)
    if (metadata.get("trashed") is not False or source_version(metadata) != row.source_version
            or metadata.get("capabilities", {}).get("canTrash") is not True):
        raise ValueError("file changed or not trashable")
    await drive.trash_file(row.file_id, etag=etag)
    after, _ = await drive.metadata_with_etag(row.file_id)
    if not _matches(after, row, folder) or after.get("trashed") is not True or after.get("explicitlyTrashed") is not True:
        raise ValueError("trash not confirmed")


async def _remove(session, connection, row, actor, drive, now):
    from services.call_recording_service import CALL_EVENT_TYPE

    if (not row.wrong_call_kind or row.state != "manual_review" or row.stage != "structure"
            or row.time_source != "samsung_filename" or not row.call_occurred_at
            or row.call_occurred_at != samsung_call_time(row.filename)
            or row.wrong_call_due_at != row.call_occurred_at + RETENTION or row.wrong_call_due_at > now
            or row.created_at < connection.wrong_calls_since or row.phone or row.structure is not None
            or row.soniox_file_id or row.downloaded_audio is not None or not row.job_event_id
            or classify_wrong_call(row.transcript, row.audio_duration_seconds) != row.wrong_call_kind
            or await _has_dependencies(session, row)):
        return False
    event = await session.get(IntegrationOutboxEvent, row.job_event_id, with_for_update=True)
    if (not event or event.status != "published" or event.lease_token or event.event_type != CALL_EVENT_TYPE
            or event.aggregate_type != "call_recording" or event.aggregate_id != str(row.id)
            or event.payload.get("connection_id") != connection.id or event.payload.get("recording_id") != row.id):
        return False
    key = receipt_key(connection.id, row.file_id)
    if await session.get(CallWrongCount, (connection.id, key)):
        return False
    await require_live_call_actor(session, actor, write=True)
    # Serialize stop/keep/poll with this one conditional operation. Bound the lock
    # time even if Drive stalls. Commit the receipt and both deletes together.
    await asyncio.wait_for(_trash(drive, row, connection.folder_id), timeout=12)
    session.add(CallWrongCount(
        connection_id=connection.id, source_key=key, imported_at=row.created_at, day=row.call_occurred_at.astimezone(MINSK).date(),
        direct=int(row.wrong_call_kind == "direct"), similar=int(row.wrong_call_kind == "similar"),
    ))
    await session.delete(event)
    await session.delete(row)
    return True


async def _process(factory, connection_id, recording_id, now, provider):
    async with factory() as session:
        c = await session.get(CallDriveConnection, connection_id)
        if not c or not c.wrong_calls_enabled or not c.auto_poll_enabled or not CallDriveConnectionService.trash_authorized(c):
            return False
        user = await session.get(StaffUser, c.staff_user_id)
        actor = CommandActor(c.staff_user_id, user.username or str(user.id), TenantScope(c.tenant_id, c.storefront_id), "drive_call")
        await require_live_call_actor(session, actor, write=True)
        binding = (c.folder_id, c.account_label, c.wrong_calls_since)
        drive = await CallDriveConnectionService.adapter(session, actor, provider=provider)
        c = await CallDriveConnectionService.get(session, actor, for_update=True)
        if (not c or c.id != connection_id or not c.auto_poll_enabled or not c.wrong_calls_enabled
                or not c.wrong_calls_since or not c.folder_id or not CallDriveConnectionService.trash_authorized(c)
                or binding != (c.folder_id, c.account_label, c.wrong_calls_since)):
            return False
        row = await session.scalar(select(CallRecording).where(
            CallRecording.id == recording_id, CallRecording.connection_id == c.id,
            CallRecording.wrong_call_due_at <= now,
            or_(CallRecording.wrong_call_retry_at.is_(None), CallRecording.wrong_call_retry_at <= now),
        ).with_for_update(skip_locked=True))
        if not row:
            return False
        removed = await _remove(session, c, row, actor, drive, now)
        if not removed:
            row.wrong_call_retry_at = now + timedelta(hours=1)
            row.last_error_code = "call_trash_failed"
        await session.commit()
        return removed


async def cleanup_wrong_calls(*, session_factory=None, now=None, provider=None):
    if not settings.CALL_RECORDINGS_ENABLED or not settings.CALL_RECORDINGS_PILOT_STAFF_IDS:
        return 0
    now = now or datetime.now(timezone.utc)
    factory = session_factory or async_session_maker
    async with factory() as session:
        candidates = (await session.execute(select(CallRecording.connection_id, CallRecording.id)
            .join(CallDriveConnection).where(
                CallDriveConnection.staff_user_id.in_(settings.CALL_RECORDINGS_PILOT_STAFF_IDS),
                CallDriveConnection.wrong_calls_enabled.is_(True), CallDriveConnection.auto_poll_enabled.is_(True),
                CallDriveConnection.encrypted_credentials.is_not(None),
                CallRecording.created_at >= CallDriveConnection.wrong_calls_since,
                CallRecording.wrong_call_due_at <= now,
                or_(CallRecording.wrong_call_retry_at.is_(None), CallRecording.wrong_call_retry_at <= now),
            ).order_by(CallRecording.wrong_call_due_at, CallRecording.id).limit(3))).all()
    removed = 0
    for connection_id, recording_id in candidates:
        try:
            removed += int(await _process(factory, connection_id, recording_id, now, provider))
        except Exception:
            logger.warning("CALL_RECORDING trash_unconfirmed")
            async with factory() as session:
                row = await session.get(CallRecording, recording_id, with_for_update=True)
                if row and row.connection_id == connection_id and row.wrong_call_due_at:
                    row.wrong_call_retry_at = now + timedelta(minutes=15)
                    row.last_error_code = "call_trash_failed"
                    await session.commit()
    return removed
