from datetime import datetime, timedelta, timezone

import httpx
import pytest

from core.config import settings
from models import IntegrationOutboxEvent
from models.call_recording import CallRecording
from schemas_call_recordings import CallFolderPayload, CallRetryPayload
from services import call_openai_transcription as speech
from services.bot_voice_audio_normalizer import BotNormalizedVoiceAudio
from services.call_drive_connection_service import CallDriveConnectionService
from services.call_drive_provider import CallDriveError
from services.call_recording_job_service import CallRecordingJobService
from services.call_recording_pipeline import CallRecordingPipeline
from services.call_recording_service import CallRecordingService
from services.call_recording_structure import ExtractedCall
from tests.integration.test_call_recording_pipeline import (
    CONTENT, FILE_ID, FOLDER_ID, TRANSCRIPT, context, make_google_event_available, queue,
)


async def select_openai(context, monkeypatch):
    factory, actor, provider = context
    async with factory() as session:
        connection = await CallDriveConnectionService.get(session, actor)
        monkeypatch.setattr(settings, "CALL_RECORDINGS_OPENAI_API_KEY", "unit-secret")
        monkeypatch.setattr(settings, "CALL_RECORDINGS_OPENAI_CONNECTION_ID", connection.id)
        monkeypatch.setattr(settings, "CALL_RECORDINGS_OPENAI_VALID_UNTIL",
                            (datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
        payload = CallFolderPayload(folder_id=FOLDER_ID, transcription_provider="openai", auto_poll_enabled=True)
        status = await CallDriveConnectionService.configure(session, actor, payload, provider=provider)
        assert status.transcription_provider == "openai" and status.transcription_model == "gpt-transcribe"
        assert status.openai_configured and status.transcription_configured and status.auto_poll_enabled
        assert "unit-secret" not in status.model_dump_json()
        assert "unit-secret" not in repr(settings) and "unit-secret" not in settings.model_dump_json()
        assert not speech.is_configured(connection.id + 1)


@pytest.mark.asyncio
async def test_openai_requires_explicit_owner_key_and_unexpired_review(context, monkeypatch):
    await select_openai(context, monkeypatch)
    factory, actor, provider = context
    connection_id = settings.CALL_RECORDINGS_OPENAI_CONNECTION_ID
    for value in ("", "bad", "2099-01-01", "2000-01-01T00:00:00Z",
                  (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()):
        with monkeypatch.context() as patch:
            patch.setattr(settings, "CALL_RECORDINGS_OPENAI_VALID_UNTIL", value)
            assert not speech.is_configured(connection_id)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "not-for-calls")
    monkeypatch.setattr(settings, "CALL_RECORDINGS_OPENAI_API_KEY", "")
    assert await CallRecordingJobService.poll_auto_connections(session_factory=factory) == 0
    async with factory() as session:
        assert not (await CallDriveConnectionService.status(session, actor)).transcription_configured
        with pytest.raises(CallDriveError, match="OpenAI"):
            await CallRecordingService.poll(session, actor, provider=provider)
        status = await CallDriveConnectionService.configure(
            session, actor, CallFolderPayload(folder_id=FOLDER_ID, auto_poll_enabled=False), provider=provider)
        assert not status.auto_poll_enabled and not status.openai_configured


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "timeout", "lost_lease", "quota", "forbidden", "malformed"])
async def test_openai_persisted_submission_and_no_fallback(context, monkeypatch, outcome):
    await select_openai(context, monkeypatch)
    factory, actor, provider = context
    if outcome == "success":
        async with factory() as session:
            await CallRecordingService.poll(session, actor, file_id=FILE_ID, provider=provider)
        provider.version = "2"  # Revision changed before the second observation.
    recording_id = await queue(context)
    posts = []
    original = httpx.AsyncClient

    async def handler(request):
        posts.append(request)
        async with factory() as session:
            row = await session.get(CallRecording, recording_id)
            assert row.transcription_submitted_at is not None
            if outcome == "lost_lease":
                event = await session.get(IntegrationOutboxEvent, row.job_event_id)
                event.lease_token = "new-lease"
                event.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                await session.commit()
        if outcome == "timeout":
            raise httpx.ReadTimeout("private")
        if outcome in {"quota", "forbidden"}:
            return httpx.Response(429 if outcome == "quota" else 403, json={"error": "private"})
        return httpx.Response(200, json={"text": None if outcome == "malformed" else TRANSCRIPT})

    monkeypatch.setattr(speech.httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(handler), **kw))

    async def normalize(**kwargs):
        return BotNormalizedVoiceAudio(CONTENT, "call.wav", "audio/wav", 75)

    async def extract(**kwargs):
        return ExtractedCall(summary="Готово", actions=[
            {"kind": "task", "text": "Дослать фото свидетельства", "evidence": "Дослать фото свидетельства"},
        ])

    async def run(**kwargs):
        await CallRecordingPipeline.run(**kwargs, provider=provider, normalizer=normalize, extractor=extract)

    for _ in range(2):
        await CallRecordingJobService.process_batch(worker_id="speech", limit=1, session_factory=factory, runner=run)
        await make_google_event_available(factory, recording_id)
    assert len(posts) == 1
    request = posts[0]
    assert str(request.url) == "https://api.openai.com/v1/audio/transcriptions"
    assert request.headers["authorization"] == "Bearer unit-secret"
    assert b"gpt-transcribe" in request.content and b'recording.wav' in request.content
    assert FILE_ID.encode() not in request.content
    async with factory() as session:
        row = await session.get(CallRecording, recording_id)
        assert row.transcription_provider == "openai" and row.transcription_model == speech.MODEL
        if outcome == "success":
            assert row.transcript == TRANSCRIPT and row.downloaded_audio is None
            assert row.state == "ready_for_review"
            return
        assert row.state == "manual_review" and row.transcript is None
        if outcome in {"quota", "forbidden"}:
            assert row.transcription_submitted_at is None
            assert row.last_error_code == ("call_openai_quota_exceeded" if outcome == "quota" else "call_openai_access_denied")
            return
        assert row.last_error_code == "call_openai_submission_uncertain"
        with pytest.raises(CallDriveError, match="OpenAI"):
            await CallRecordingService.retry(session, actor, row.id, CallRetryPayload(expected_version=row.version))
        provider.version = "2"
        with pytest.raises(CallDriveError) as error:
            await CallRecordingService.poll(session, actor, file_id=FILE_ID, provider=provider)
        assert error.value.code == "call_openai_source_busy"
