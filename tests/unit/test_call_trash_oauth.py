"""Private Drive authorisation and reversible wrong-number cleanup boundaries."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from models.tenancy import TenantScope
from services import call_drive_connection_service as connections
from services import call_drive_oauth
from services.call_drive_connection_service import CallDriveConnectionService as Service
from services.call_drive_provider import (
    CALL_DRIVE_SCOPE, CALL_TRASH_SCOPES, CallDriveError, CallDriveProviderFactory,
    GoogleCallDriveAdapter, GoogleOAuthProvider, has_trash_scope,
)
from services.document_drive_contracts import DocumentDriveConnectionError

FILE_ID = "test-call-recording-123"
FOLDER = "test-folder-123"
ETAG = '"revision-1"'


@pytest.mark.parametrize("trash", [False, True])
def test_requested_grant_round_trip(monkeypatch, trash):
    request = SimpleNamespace(session={})
    auth = SimpleNamespace(staff_user_id=1, role="owner", auth_version=3, username="test",
                           must_change_password=False, demo_read_only=False, tenant_scope=lambda: TenantScope(1, 1))
    state = call_drive_oauth.start(request, auth, "redirect", trash=trash)
    factory = CallDriveProviderFactory()
    build = Mock(return_value="auth-url")
    scopes = CALL_TRASH_SCOPES if trash else (CALL_DRIVE_SCOPE,)
    creds = {"scopes": list(scopes), "client_id": "test", "client_secret": "test"}
    exchange = Mock(return_value=SimpleNamespace(to_payload=creds.copy))
    monkeypatch.setattr(GoogleOAuthProvider, "build_authorization_url", build)
    monkeypatch.setattr(GoogleOAuthProvider, "exchange_authorization_code", exchange)

    assert factory.authorization_url(redirect_uri="redirect", state=state, trash=trash) == "auth-url"
    assert build.call_args.kwargs["scopes"] == scopes
    assert build.call_args.kwargs["include_granted_scopes"] is False
    assert call_drive_oauth.consume(request, "other") is None
    pending = call_drive_oauth.consume(request, state)
    assert pending["trash"] is trash
    assert call_drive_oauth.consume(request, state) is None
    result = factory.exchange_code(redirect_uri="redirect", code="code", trash=pending["trash"])
    assert exchange.call_args.kwargs["scopes"] == scopes
    assert exchange.call_args.kwargs["allow_scope_superset"] is False
    assert result == {"scopes": list(scopes)}
    assert has_trash_scope(result) is trash
    with pytest.raises(CallDriveError):
        factory.exchange_code(redirect_uri="redirect", code="code", trash=not trash)


@pytest.mark.parametrize("scopes", [
    [], ["https://www.googleapis.com/auth/drive"], [CALL_TRASH_SCOPES[1]],
    [*CALL_TRASH_SCOPES, "https://www.googleapis.com/auth/drive.file"],
])
def test_reject_broader_or_partial_grant(scopes):
    with pytest.raises(CallDriveError):
        CallDriveProviderFactory._require_drive_file_scope({"scopes": scopes})
    assert not has_trash_scope({"scopes": scopes})


@pytest.mark.asyncio
async def test_refresh_cannot_upgrade_readonly(monkeypatch):
    async def refresh(credentials, **kwargs):
        credentials["scopes"] = list(CALL_TRASH_SCOPES)
        return "test"
    monkeypatch.setattr("services.document_drive_provider.access_token", refresh)
    with pytest.raises(CallDriveError):
        await CallDriveProviderFactory().access_token({"scopes": [CALL_DRIVE_SCOPE]})


def adapter(handler):
    return GoogleCallDriveAdapter("test-token", client_factory=lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler)
    ))


@pytest.mark.asyncio
async def test_trash_uses_same_resource_and_if_match():
    seen = []
    def handler(request):
        seen.append(request.method)
        assert request.url.path == f"/drive/v2/files/{FILE_ID}"
        assert request.headers["authorization"] == "Bearer test-token"
        if request.method == "GET":
            return httpx.Response(200, headers={"etag": ETAG}, json={
                "id": FILE_ID, "title": "voice.m4a", "fileSize": "23", "version": "2",
                "modifiedDate": "2026-01-01T10:00:00Z", "headRevisionId": "head",
                "md5Checksum": "md5", "mimeType": "audio/mp4", "parents": [{"id": FOLDER}],
                "labels": {"trashed": False}, "explicitlyTrashed": False, "userPermission": {"role": "owner"},
                "capabilities": {"canTrash": True}, "shared": False, "etag": ETAG,
            })
        assert request.method == "PATCH"
        assert request.headers["if-match"] == ETAG
        assert json.loads(request.content) == {"labels": {"trashed": True}}
        return httpx.Response(200, json={"id": FILE_ID, "labels": {"trashed": True}})

    drive = adapter(handler)
    data, etag = await drive.metadata_with_etag(FILE_ID)
    assert data == {
        "id": FILE_ID, "name": "voice.m4a", "size": "23", "version": "2",
        "modifiedTime": "2026-01-01T10:00:00Z", "headRevisionId": "head",
        "md5Checksum": "md5", "mimeType": "audio/mp4", "parents": [FOLDER],
        "trashed": False, "explicitlyTrashed": False, "ownedByMe": True, "capabilities": {"canTrash": True},
        "shared": False, "driveId": None,
    }
    await drive.trash_file(FILE_ID, etag=etag)
    assert seen == ["GET", "PATCH"]


@pytest.mark.asyncio
@pytest.mark.parametrize("etag", ["", "*", 'W/"weak"', '"a","b"', '"bad\r\n"'])
async def test_no_unconditional_write(etag):
    drive = adapter(lambda _: pytest.fail("unexpected request"))
    with pytest.raises(CallDriveError):
        await drive.trash_file(FILE_ID, etag=etag)


@pytest.mark.asyncio
@pytest.mark.parametrize("status,body", [
    (412, {}), (403, {}), (200, {"id": "other", "labels": {"trashed": True}}),
    (200, {"id": FILE_ID, "labels": {"trashed": False}}),
])
async def test_reject_unconfirmed_trash(status, body):
    drive = adapter(lambda _: httpx.Response(status, json=body))
    with pytest.raises(DocumentDriveConnectionError):
        await drive.trash_file(FILE_ID, etag=ETAG)


@pytest.mark.asyncio
async def test_cleanup_requires_consent_and_resets_on_folder_change_or_disconnect(monkeypatch):
    row = SimpleNamespace(id=1, folder_id=FOLDER, transcription_provider="groq",
                          auto_poll_enabled=True, encrypted_credentials="fake",
                          wrong_calls_enabled=False, wrong_calls_since=None)
    session = SimpleNamespace(commit=AsyncMock(), add=Mock(), execute=AsyncMock())
    drive = SimpleNamespace(folder=AsyncMock(side_effect=lambda folder: {"id": folder}))
    monkeypatch.setattr(connections, "require_live_call_actor", AsyncMock())
    monkeypatch.setattr(Service, "get", AsyncMock(return_value=row))
    monkeypatch.setattr(Service, "status", AsyncMock())
    monkeypatch.setattr(Service, "adapter", AsyncMock(return_value=drive))
    monkeypatch.setattr(Service, "trash_authorized", Mock(return_value=False))
    payload = SimpleNamespace(folder_id=FOLDER, transcription_provider=None,
                              auto_poll_enabled=True, wrong_calls_enabled=True)
    async def configure():
        await Service.configure(session, None, payload)

    with pytest.raises(CallDriveError):
        await configure()
    assert not row.wrong_calls_enabled
    Service.trash_authorized.return_value = True
    payload.auto_poll_enabled = False
    with pytest.raises(CallDriveError):
        await configure()
    payload.auto_poll_enabled = True
    await configure()
    start = row.wrong_calls_since
    assert row.wrong_calls_enabled and start is not None
    await configure()
    assert row.wrong_calls_since == start
    payload.folder_id = "another-folder"
    with pytest.raises(CallDriveError):
        await configure()
    payload.wrong_calls_enabled = None
    await configure()
    assert not row.wrong_calls_enabled and row.wrong_calls_since is None
    payload.wrong_calls_enabled = True
    await configure()
    payload.wrong_calls_enabled = False
    Service.adapter.reset_mock()
    await configure()
    Service.adapter.assert_not_awaited()
    assert not row.wrong_calls_enabled and row.wrong_calls_since is None
    payload.wrong_calls_enabled = True
    await configure()
    session.execute.reset_mock()
    await Service.disconnect(session, None)
    session.execute.assert_awaited_once()
    assert not row.wrong_calls_enabled and row.wrong_calls_since is None
