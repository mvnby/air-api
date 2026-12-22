"""Personal Drive reads and opt-in conditional trash for verified call recordings."""

import re
from typing import Any

from services.analytics_google_providers import GoogleOAuthProvider
from services.document_drive_provider import DocumentDriveProviderFactory, GoogleDocumentDriveAdapter
from services.document_drive_contracts import DocumentDriveConnectionError

CALL_DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
CALL_DRIVE_METADATA_SCOPE = "https://www.googleapis.com/auth/drive.metadata"
CALL_TRASH_SCOPES = (CALL_DRIVE_SCOPE, CALL_DRIVE_METADATA_SCOPE)
CALL_V2_FILES_URL = "https://www.googleapis.com/drive/v2/files"
MAX_CALL_BYTES = 10 * 1024 * 1024
FILE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{10,160}$")
CALL_FILE_FIELDS = "id,name,mimeType,size,md5Checksum,version,headRevisionId,modifiedTime,parents,trashed"


def _scopes(credentials: dict) -> set[str]:
    raw = credentials.get("scopes")
    if isinstance(raw, str):
        return set(raw.split())
    if isinstance(raw, (list, tuple, set)) and all(isinstance(item, str) for item in raw):
        return set(raw)
    return set()


def has_trash_scope(credentials: dict) -> bool:
    return _scopes(credentials) == set(CALL_TRASH_SCOPES)


class CallDriveError(DocumentDriveConnectionError):
    pass


class GoogleCallDriveAdapter(GoogleDocumentDriveAdapter):
    async def metadata(self, file_id: str) -> dict:
        if not FILE_ID_PATTERN.fullmatch(file_id):
            raise CallDriveError("invalid_file_id", "Некорректный идентификатор файла")
        response = await self._request("GET", f"{self.BASE_URL}/files/{file_id}", params={"fields": CALL_FILE_FIELDS, "supportsAllDrives": "true"})
        if response.status_code != 200:
            raise self._provider_error(response)
        result = response.json()
        if not isinstance(result, dict):
            raise self._invalid_response()
        return result

    async def metadata_with_etag(self, file_id: str) -> tuple[dict, str]:
        # v3 does not reliably supply an ETag. Use the same v2 resource for
        # conditional writes and reads, translating its fields for source checks.
        if not FILE_ID_PATTERN.fullmatch(file_id):
            raise CallDriveError("invalid_file_id", "Некорректный идентификатор файла")
        response = await self._request("GET", f"{CALL_V2_FILES_URL}/{file_id}", params={
            "fields": "id,etag,explicitlyTrashed,labels(trashed),userPermission(role),capabilities(canTrash),"
                      "parents(id),fileSize,md5Checksum,title,version,headRevisionId,"
                      "modifiedDate,mimeType,shared,driveId",
            "updateViewedDate": "false",
        })
        if response.status_code != 200:
            raise self._provider_error(response)
        try:
            item = response.json()
            etag = item["etag"]
            if item["id"] != file_id or not isinstance(etag, str) or response.headers.get("etag", etag) != etag:
                raise ValueError
            result = {
                "id": item["id"],
                "name": item["title"],
                "mimeType": item["mimeType"],
                "size": item["fileSize"],
                "md5Checksum": item["md5Checksum"],
                "version": item["version"],
                "headRevisionId": item["headRevisionId"],
                "modifiedTime": item["modifiedDate"],
                "parents": [parent["id"] for parent in item["parents"]],
                "trashed": item["labels"]["trashed"],
                "explicitlyTrashed": item["explicitlyTrashed"],
                "ownedByMe": item["userPermission"]["role"] == "owner",
                "shared": item["shared"],
                "driveId": item.get("driveId"),
                "capabilities": {"canTrash": item["capabilities"].get("canTrash") is True},
            }
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise self._invalid_response() from exc
        return result, etag

    async def trash_file(self, file_id: str, *, etag: str) -> None:
        if not FILE_ID_PATTERN.fullmatch(file_id):
            raise CallDriveError("invalid_file_id", "Некорректный идентификатор файла")
        if not isinstance(etag, str) or not re.fullmatch(r'"[!#-~]+"', etag):
            raise CallDriveError("call_drive_etag_invalid", "Не удалось проверить версию файла", status_code=409)
        response = await self._request(
            "PATCH", f"{CALL_V2_FILES_URL}/{file_id}",
            headers={"If-Match": etag},
            params={"fields": "id,labels(trashed)", "modifiedDateBehavior": "noChange"},
            json={"labels": {"trashed": True}},
        )
        if response.status_code == 412:
            raise CallDriveError("call_source_changed", "Версия записи изменилась", status_code=409)
        if response.status_code != 200:
            raise self._provider_error(response)
        try:
            result = response.json()
            if result["id"] != file_id or result["labels"]["trashed"] is not True:
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise self._invalid_response() from exc

    async def folder(self, folder_id: str) -> dict:
        result = await self.metadata(folder_id)
        if result.get("trashed") or result.get("mimeType") != "application/vnd.google-apps.folder":
            raise CallDriveError("call_folder_unavailable", "Выберите доступную папку Google Диска")
        return result

    async def list_recordings(self, folder_id: str, *, page_token: str | None = None, page_size: int = 5) -> tuple[list[dict], str | None]:
        if not FILE_ID_PATTERN.fullmatch(folder_id):
            raise CallDriveError("invalid_folder_id", "Некорректная папка")
        if not 1 <= page_size <= 100:
            raise ValueError("Drive page size must be between 1 and 100")
        response = await self._request("GET", f"{self.BASE_URL}/files", params={
            "q": f"'{folder_id}' in parents and trashed = false and mimeType != 'application/vnd.google-apps.folder'",
            "spaces": "drive", "pageSize": str(page_size), "orderBy": "modifiedTime desc",
            "fields": f"files({CALL_FILE_FIELDS}),nextPageToken",
            "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
            **({"pageToken": page_token} if page_token else {}),
        })
        if response.status_code != 200:
            raise self._provider_error(response)
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get("files", []), list):
            raise self._invalid_response()
        return list(data.get("files") or [])[:page_size], data.get("nextPageToken")

    async def download_audio(self, file_id: str) -> bytes:
        if not FILE_ID_PATTERN.fullmatch(file_id):
            raise CallDriveError("invalid_file_id", "Некорректный файл")
        async with self._client_factory() as client:
            async with client.stream("GET", f"{self.BASE_URL}/files/{file_id}", headers=self._headers, params={"alt": "media", "supportsAllDrives": "true"}) as response:
                if response.status_code != 200:
                    raise self._provider_error(response)
                chunks, size = [], 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_CALL_BYTES:
                        raise CallDriveError("call_audio_too_large", "Запись больше 10 МБ")
                    chunks.append(chunk)
                return b"".join(chunks)


class CallDriveProviderFactory(DocumentDriveProviderFactory):
    def authorization_url(self, *, redirect_uri: str, state: str, trash: bool = False) -> str:
        try:
            return GoogleOAuthProvider.build_authorization_url(client_secret_path=self._client_secret_path, redirect_uri=redirect_uri, state=state, scopes=CALL_TRASH_SCOPES if trash else (CALL_DRIVE_SCOPE,), include_granted_scopes=False)
        except Exception as exc:
            raise self._oauth_error(exc) from exc

    def exchange_code(self, *, redirect_uri: str, code: str, trash: bool = False) -> dict[str, Any]:
        try:
            credentials = GoogleOAuthProvider.exchange_authorization_code(client_secret_path=self._client_secret_path, redirect_uri=redirect_uri, code=code, scopes=CALL_TRASH_SCOPES if trash else (CALL_DRIVE_SCOPE,), allow_scope_superset=False).to_payload()
        except Exception as exc:
            raise self._oauth_error(exc) from exc
        if _scopes(credentials) != (set(CALL_TRASH_SCOPES) if trash else {CALL_DRIVE_SCOPE}):
            raise CallDriveError("google_oauth_scope_mismatch", "Google не подтвердил запрошенные права", status_code=409)
        credentials.pop("client_id", None)
        credentials.pop("client_secret", None)
        return credentials

    @staticmethod
    def _require_drive_file_scope(credentials: dict) -> None:
        if _scopes(credentials) not in ({CALL_DRIVE_SCOPE}, set(CALL_TRASH_SCOPES)):
            raise CallDriveError("google_oauth_scope_mismatch", "Нужны отдельные права для записей звонков", status_code=409)

    async def access_token(self, credentials: dict[str, Any]) -> str:
        before = _scopes(credentials)
        token = await super().access_token(credentials)
        if before != _scopes(credentials):
            raise CallDriveError("google_oauth_scope_mismatch", "Права изменились. Подключите Google заново.", status_code=409)
        return token

    def adapter(self, access_token_value: str, **kwargs) -> GoogleCallDriveAdapter:
        return GoogleCallDriveAdapter(access_token_value, client_factory=self._client_factory)


def get_call_drive_provider() -> CallDriveProviderFactory:
    return CallDriveProviderFactory()
