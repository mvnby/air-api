"""Simulate the complete personal Drive → transcript → trash lifecycle."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from core.config import settings
from models import IntegrationOutboxEvent
from models.call_recording import CallProposal, CallRecording, CallWrongCount
from schemas_call_recordings import CallFolderPayload, CallRecordingMetadataPayload
from services.bot_voice_audio_normalizer import BotNormalizedVoiceAudio
from services.call_drive_connection_service import CallDriveConnectionService as Connections
from services.call_drive_provider import CALL_TRASH_SCOPES, CallDriveError
from services.call_recording_job_service import CallRecordingJobService
from services.call_recording_pipeline import CallRecordingPipeline
from services.call_recording_service import CallRecordingService
from services.call_recording_structure import ExtractedCall
from services.call_wrong_numbers import cleanup_wrong_calls, wrong_call_days
from tests.integration import test_call_recording_pipeline as pipeline
from tests.integration.test_call_recording_pipeline import CONTENT, FILE_ID, FOLDER_ID, queue

context = pipeline.context

pytestmark = pytest.mark.asyncio


async def prepare(context, *, enable=True):
    factory, actor, drive = context
    occurred = (datetime.now(timezone.utc) - timedelta(hours=12)).replace(microsecond=0)
    stamp = occurred.astimezone(ZoneInfo("Europe/Minsk")).strftime("%y%m%d_%H%M%S")
    source = await drive.metadata(FILE_ID)
    source.update(name=f"Вызов_{stamp}.m4a", ownedByMe=True, shared=False, trashed=False, capabilities={"canTrash": True})
    drive.patches = 0

    async def metadata(file_id):
        assert file_id == FILE_ID
        return dict(source)

    async def read(file_id):
        return await metadata(file_id), '"version"'

    async def trash(file_id, *, etag):
        assert etag == '"version"' and file_id == FILE_ID
        drive.patches += 1
        source.update(trashed=True, explicitlyTrashed=True, version="2")

    drive.metadata, drive.metadata_with_etag, drive.trash_file = metadata, read, trash
    async with factory() as session:
        if enable:
            await Connections.authorize(session, actor, {"token": "test", "scopes": list(CALL_TRASH_SCOPES)}, provider=drive)
        await Connections.configure(session, actor, CallFolderPayload(
            folder_id=FOLDER_ID, auto_poll_enabled=True, wrong_calls_enabled=enable
        ), provider=drive)
    recording_id = await queue(context)

    async def normalize(**kwargs):
        return BotNormalizedVoiceAudio(CONTENT, "call.wav", "audio/wav", 12)

    async def speech(**kwargs):
        return "Алло, это Пятый элемент? Нет, вы ошиблись, набирайте полностью с кодом."

    async def extract(**kwargs):
        if enable:
            pytest.fail("No paid extraction for scheduled cleanup")
        return ExtractedCall(summary="Ошибка", actions=[])

    async def run(**kwargs):
        await CallRecordingPipeline.run(**kwargs, provider=drive, normalizer=normalize, transcriber=speech, extractor=extract)

    await CallRecordingJobService.process_batch(worker_id="test", session_factory=factory, runner=run)
    due = occurred + timedelta(hours=72)
    async with factory() as session:
        row = await session.get(CallRecording, recording_id)
        assert row.wrong_call_kind == "direct" and row.state == "manual_review"
        assert row.wrong_call_due_at == (due if enable else None)
        return row, due, source


async def test_exact_cutoff_receipt_and_stale_poll(context):
    factory, actor, drive = context
    row, due, source = await prepare(context)
    async with factory() as session:
        before = (await Connections.status(session, actor)).wrong_call_days
        assert before[0].direct == 1 and before[0].similar == 0
        assert await wrong_call_days(session, row.connection_id + 1) == []
    assert await cleanup_wrong_calls(session_factory=factory, provider=drive, now=due-timedelta(seconds=1)) == 0
    assert not drive.patches
    assert await cleanup_wrong_calls(session_factory=factory, provider=drive, now=due) == 1
    assert await cleanup_wrong_calls(session_factory=factory, provider=drive, now=due) == 0
    assert drive.patches == 1
    source.update(trashed=False, version="1")
    async with factory() as session:
        await CallRecordingService.poll(session, actor, provider=drive)
        assert await session.scalar(select(CallRecording)) is None
        assert await session.get(IntegrationOutboxEvent, row.job_event_id) is None
        assert (await Connections.status(session, actor)).wrong_call_days == before


@pytest.mark.parametrize("reason", ["readonly", "keep", "disabled", "revoked", "changed", "moved", "parent_trash", "shared", "proposal", "missing_confirmation"])
async def test_preserve_when_not_safe(context, monkeypatch, reason):
    factory, actor, drive = context
    row, due, source = await prepare(context, enable=reason != "readonly")
    async with factory() as session:
        if reason == "readonly":
            with pytest.raises(CallDriveError):
                await Connections.configure(session, actor, CallFolderPayload(
                    folder_id=FOLDER_ID, auto_poll_enabled=True, wrong_calls_enabled=True
                ), provider=drive)
        if reason == "keep":
            await CallRecordingService.metadata(session, actor, row.id, CallRecordingMetadataPayload(
                expected_version=row.version, keep_recording=True))
            assert await wrong_call_days(session, row.connection_id) == []
        if reason == "disabled":
            for value in [False, True]:
                await Connections.configure(session, actor, CallFolderPayload(
                    folder_id=FOLDER_ID, auto_poll_enabled=True, wrong_calls_enabled=value), provider=drive)
        if reason == "revoked":
            monkeypatch.setattr(settings, "CALL_RECORDINGS_PILOT_STAFF_IDS", [])
        if reason == "changed":
            source["version"] = "2"
        if reason == "parent_trash":
            source.update(trashed=True, explicitlyTrashed=False)
        if reason == "moved":
            source["parents"] = ["other-folder"]
        if reason == "shared":
            source["shared"] = True
        if reason == "proposal":
            session.add(CallProposal(recording_id=row.id, kind="task", action_key="task", evidence="test", payload={}))
            await session.commit()
        if reason == "missing_confirmation":
            async def no_change(*args, **kwargs):
                pass
            drive.trash_file = no_change
    assert await cleanup_wrong_calls(session_factory=factory, provider=drive, now=due) == 0
    async with factory() as session:
        saved = await session.get(CallRecording, row.id)
        assert saved.transcript == row.transcript and not drive.patches
        assert await session.scalar(select(CallWrongCount)) is None
        if reason == "disabled":
            assert saved.wrong_call_due_at is None


async def test_timeout_after_patch_recovers_without_second_write(context):
    factory, actor, drive = context
    row, due, source = await prepare(context)
    patch = drive.trash_file

    async def timeout(*args, **kwargs):
        await patch(*args, **kwargs)
        raise TimeoutError

    drive.trash_file = timeout
    assert await cleanup_wrong_calls(session_factory=factory, provider=drive, now=due) == 0
    async with factory() as session:
        assert (await session.get(CallRecording, row.id)).last_error_code == "call_trash_failed"
    assert await cleanup_wrong_calls(session_factory=factory, provider=drive, now=due+timedelta(minutes=16)) == 1
    assert drive.patches == 1
