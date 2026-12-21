"""One private Drive connection, one reviewed credit period, no provider fallback."""

import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from core.config import settings
from services.call_drive_provider import CallDriveError

MODEL = "gpt-transcribe"
_ENDPOINT = "https://api.openai.com/v1/audio/transcriptions"
_TIMEOUT = 60


def is_configured(connection_id: int | None) -> bool:
    if not (connection_id and connection_id > 0
            and connection_id == settings.CALL_RECORDINGS_OPENAI_CONNECTION_ID
            and settings.CALL_RECORDINGS_OPENAI_API_KEY.strip()):
        return False
    try:
        until = datetime.fromisoformat(settings.CALL_RECORDINGS_OPENAI_VALID_UNTIL)
    except ValueError:
        return False
    return until.tzinfo is not None and datetime.now(timezone.utc) + timedelta(seconds=_TIMEOUT) < until


def require_access(connection_id: int | None, model: str | None = MODEL) -> None:
    if model != MODEL or not is_configured(connection_id):
        raise CallDriveError("call_openai_not_configured", "Проверьте доступ и срок действия настроек OpenAI", status_code=409)


def uncertain() -> CallDriveError:
    return CallDriveError("call_openai_submission_uncertain", "Результат отправки в OpenAI неизвестен", status_code=409)


async def transcribe(*, connection_id: int, content: bytes, model: str) -> str:
    require_access(connection_id, model)
    try:
        async with asyncio.timeout(_TIMEOUT):
            async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False) as client:
                response = await client.post(
                    _ENDPOINT,
                    headers={"Authorization": f"Bearer {settings.CALL_RECORDINGS_OPENAI_API_KEY.strip()}"},
                    data={"model": MODEL},
                    files={"file": ("recording.wav", content, "audio/wav")},
                )
    except (TimeoutError, httpx.RequestError):
        raise uncertain() from None

    # Only explicit rejections may release the persisted pre-submission fence.
    if response.status_code in {401, 403, 404}:
        raise CallDriveError("call_openai_access_denied", "OpenAI отклонил доступ")
    if response.status_code == 429:
        raise CallDriveError("call_openai_quota_exceeded", "Достигнут лимит OpenAI")
    if response.status_code in {400, 413, 415, 422}:
        raise CallDriveError("call_openai_invalid_audio", "OpenAI отклонил аудиозапись")
    if response.status_code != 200:
        raise uncertain()
    try:
        text = response.json()["text"]
    except (KeyError, TypeError, ValueError):
        raise uncertain() from None
    if not isinstance(text, str) or not text.strip() or len(text) > 12_000:
        raise uncertain()
    return " ".join(text.split())
