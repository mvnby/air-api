from __future__ import annotations

from urllib.parse import quote
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from modules.documents.domain.consumer_terms import B2C_NATIVE_DOCUMENT_TYPES, CUSTOMER_EQUIPMENT_WORK_ACTS
from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.command_actor import CommandActor
from core.database import get_session
from core.manager_api_errors import manager_http_error
from core.security import AuthenticatedUser, require_manager_access
from modules.documents.application.contract_act_numbers import ContractActNumberConfirmationRequired
from modules.documents.application.customer_readiness import CHECKED_CUSTOMER_FIELDS
from modules.documents.application.errors import (
    ManagedDocumentConflictError,
    ManagedDocumentError,
    ManagedDocumentGenerationError,
    ManagedDocumentNotFoundError,
)
from modules.documents.application.lifecycle_service import (
    ManagedDocumentService,
)
from modules.documents.application.lifecycle_commands import execute_document_lifecycle_command
from modules.documents.application.replacement_guard import ReplacementConflict, describe_replacement_conflict
from modules.documents.application.facsimile_context import FacsimilePdfError, MAX_PDF_BYTES
from modules.documents.application.facsimile_preview import render_pdf_page_png
from modules.documents.application.draft_preview import (
    ManagedDocumentDraftPreviewService,
)
from modules.documents.application.issuance_artifacts import DOCX_CONTENT_TYPE
from modules.documents.application.editable_draft import EditableDraftError
from modules.documents.application.artifact_helpers import (
    requires_guarded_draft_download,
    prepare_artifact_download,
)
from modules.documents.application.editable_draft_issue import (
    verify_document_external_edit_before_issue,
)
from modules.documents.infrastructure.artifact_storage import (
    PrivateDocumentArtifactStorage,
)
from modules.documents.infrastructure.template_source_storage import (
    PrivateTemplateSourceStorage,
)
from routers.manager_operation_ids import (
    CREATE_MANAGER_MANAGED_DOCUMENT_DRAFT,
    DELETE_MANAGER_MANAGED_DOCUMENT_DRAFT,
    DOWNLOAD_MANAGER_DOCUMENT_ARTIFACT,
    GET_MANAGER_DOCUMENT_ARTIFACT_ACCESS,
    ISSUE_MANAGER_MANAGED_DOCUMENT,
    LIST_MANAGER_DOCUMENT_ARTIFACTS,
    LIST_MANAGER_MANAGED_ORDER_DOCUMENTS,
    PREVIEW_MANAGER_MANAGED_DOCUMENT_DRAFT,
    VOID_MANAGER_MANAGED_DOCUMENT,
)
from routers.manager_permission_policy import ManagerPermissionRoute
from services.public_write_idempotency_service import PublicWriteIdempotencyUnavailable

from .draft_selection import selection_from_payload
from .managed_document_lifecycle import lifecycle_http_error

from .schemas import (
    ManagedDocumentArtifactAccessResponse,
    ManagedDocumentArtifactItem,
    ManagedDocumentArtifactListResponse,
    ManagedDocumentDraftPayload,
    DocumentCustomerReadiness,
    ManagedDocumentItem,
    ManagedDocumentListResponse,
    ManagedDocumentVoidPayload,
)


router = APIRouter(
    prefix="/api/manager/document-system",
    tags=["manager-document-system"],
    dependencies=[Depends(require_manager_access)],
    route_class=ManagerPermissionRoute,
)


@router.get(
    "/documents/{document_id}/preview",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}, "multipart/form-data": {}, DOCX_CONTENT_TYPE: {}}}},
    operation_id=PREVIEW_MANAGER_MANAGED_DOCUMENT_DRAFT,
)
async def preview_managed_document_draft(
    document_id: int,
    include_first_page: bool = False,
    format: Literal["pdf", "docx"] = "pdf",
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> Response:
    """
    Render a private/no-store PDF preview for a scoped managed draft using its saved
    context/template or edited source. Does not issue the document or reserve a number.
    Pass format=docx to download the rendered draft directly.
    include_first_page requests multipart/form-data containing the PDF (pdf) and an
    image/png rendering (first_page) from the same bytes. If the optional page renderer
    is unavailable, the response is still the complete application/pdf.
    Missing/inaccessible document returns 404, incompatible draft state 409 and
    rendering/source failure 503. See the [document lifecycle
    contract](https://github.com/mvnby/air-api/blob/main/docs/document-module-architecture.md).

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    private = _legacy_private_storage()
    try:
        options = {"tenant_scope": auth.tenant_scope(), "document_id": document_id,
            "template_storage": PrivateTemplateSourceStorage(private), "artifact_storage": PrivateDocumentArtifactStorage(private)}
        if format == "docx":
            content, filename = await ManagedDocumentDraftPreviewService.render_docx(session, **options)
        else:
            content, filename = await ManagedDocumentDraftPreviewService.render_pdf(session, **options,
                pdf_converter=_legacy_pdf_converter())
    except ManagedDocumentNotFoundError as exc:
        raise _document_error(
            404,
            PREVIEW_MANAGER_MANAGED_DOCUMENT_DRAFT,
            "managed_document_not_found",
            exc,
        )
    except ManagedDocumentConflictError as exc:
        raise _document_error(
            409,
            PREVIEW_MANAGER_MANAGED_DOCUMENT_DRAFT,
            "managed_document_preview_conflict",
            exc,
        )
    except (OSError, TypeError, ValueError) as exc:
        raise _document_error(
            503,
            PREVIEW_MANAGER_MANAGED_DOCUMENT_DRAFT,
            "managed_document_preview_failed",
            exc,
        )
    if format == "pdf" and include_first_page and len(content) < MAX_PDF_BYTES:
        try:
            page = await render_pdf_page_png(content, 1, max_side_px=1400)
        except (FacsimilePdfError, OSError):
            # A missing rasterizer or an unsupported page must not hide the valid PDF.
            pass
        else:
            bundle = _draft_preview_bundle(content, page)
            if bundle is not None:
                return bundle
    return Response(
        content=content,
        media_type=DOCX_CONTENT_TYPE if format == "docx" else "application/pdf",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"{'attachment' if format == 'docx' else 'inline'}; filename*=UTF-8''{quote(filename)}",
        },
    )


def _draft_preview_bundle(pdf: bytes, page: bytes) -> StreamingResponse | None:
    boundary = uuid4().hex

    def part_header(name: str, filename: str, mime_type: str) -> bytes:
        return (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
            f'Content-Type: {mime_type}\r\n\r\n'
        ).encode("ascii")

    parts = (
        part_header("pdf", "draft.pdf", "application/pdf"), pdf, b"\r\n",
        part_header("first_page", "page.png", "image/png"), page,
        f"\r\n--{boundary}--\r\n".encode("ascii"),
    )
    if sum(map(len, parts)) > MAX_PDF_BYTES:
        return None
    return StreamingResponse(
        iter(parts), media_type=f"multipart/form-data; boundary={boundary}",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get(
    "/orders/{order_id}/documents",
    response_model=ManagedDocumentListResponse,
    operation_id=LIST_MANAGER_MANAGED_ORDER_DOCUMENTS,
)
async def list_managed_order_documents(
    order_id: int,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> ManagedDocumentListResponse:
    """
    List documents for an order accessible in the current tenant/storefront, with
    lifecycle/provider metadata and accessible native artifacts. Missing order returns 404.
    Reading legacy metadata does not migrate or regenerate legacy files. See the [document
    lifecycle
    contract](https://github.com/mvnby/air-api/blob/main/docs/document-module-architecture.md).

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    try:
        rows = await ManagedDocumentService.list_for_order(
            session,
            tenant_scope=auth.tenant_scope(),
            order_id=order_id,
        )
    except ManagedDocumentNotFoundError as exc:
        raise _document_error(
            404, LIST_MANAGER_MANAGED_ORDER_DOCUMENTS, "order_not_found", exc
        )
    scoped = {row.id: row for row in rows if row.tenant_id == auth.tenant_scope().tenant_id}
    draft_by_source = {
        row.replaces_document_id: row.id for row in scoped.values()
        if row.status == "draft" and row.replaces_document_id in scoped
    }
    return ManagedDocumentListResponse(items=[
        await _document_item(
            session, auth, row, replacement_draft_id=draft_by_source.get(row.id),
            replacement_conflict=describe_replacement_conflict(row, scoped.get(row.replaces_document_id)),
        )
        for row in rows
    ])


@router.post(
    "/orders/{order_id}/documents/drafts",
    response_model=ManagedDocumentItem,
    operation_id=CREATE_MANAGER_MANAGED_DOCUMENT_DRAFT,
)
async def create_managed_document_draft(
    order_id: int,
    payload: ManagedDocumentDraftPayload,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> ManagedDocumentItem:
    """
    Create a native draft and immutable context snapshot for the current tenant/storefront
    order, selected proposal, issuer and document basis. Closed orders or incompatible
    template/replacement context return 409; missing dependencies 404, invalid selection 400
    and unavailable template storage 503. No official number is reserved yet. Repeating POST
    creates another draft; no caller idempotency receipt is provided. See the [document
    lifecycle
    contract](https://github.com/mvnby/air-api/blob/main/docs/document-module-architecture.md).

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    try:
        row = await ManagedDocumentService.create_draft(
            session,
            tenant_scope=auth.tenant_scope(),
            selection=selection_from_payload(order_id, payload),
            template_id=payload.template_id,
            replaces_document_id=payload.replaces_document_id,
            expected_document_revision=payload.expected_document_revision,
            expected_proposal_version=payload.expected_proposal_version,
            template_storage=PrivateTemplateSourceStorage(_legacy_private_storage()),
        )
    except ManagedDocumentNotFoundError as exc:
        raise _document_error(
            404,
            CREATE_MANAGER_MANAGED_DOCUMENT_DRAFT,
            "managed_document_dependency_not_found",
            exc,
        )
    except ManagedDocumentConflictError as exc:
        raise _document_error(
            409, CREATE_MANAGER_MANAGED_DOCUMENT_DRAFT, "managed_document_conflict", exc
        )
    except OSError as exc:
        raise _document_error(
            503,
            CREATE_MANAGER_MANAGED_DOCUMENT_DRAFT,
            "managed_document_template_unavailable",
            ValueError("Не удалось прочитать шаблон документа"),
        ) from exc
    except (ManagedDocumentError, TypeError, ValueError) as exc:
        raise _document_error(
            400, CREATE_MANAGER_MANAGED_DOCUMENT_DRAFT, "managed_document_invalid", exc
        )
    return await _document_item(session, auth, row)


@router.delete(
    "/documents/{document_id}/draft",
    status_code=204,
    operation_id=DELETE_MANAGER_MANAGED_DOCUMENT_DRAFT,
)
async def delete_managed_document_draft(
    document_id: int,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> Response:
    """
    Delete a scoped unissued native draft, its working DOCX registry and editor sessions,
    returning 204. Reserved numbers, issued artifacts or closed orders prevent deletion
    (409); missing document
    returns 404. Use lifecycle commands for issued records, not this endpoint. A repeat
    after deletion returns 404. Existing remote Google copies remain in Drive.

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    try:
        await ManagedDocumentService.delete_draft(
            session,
            tenant_scope=auth.tenant_scope(),
            document_id=document_id,
        )
    except ManagedDocumentNotFoundError as exc:
        raise _document_error(
            404,
            DELETE_MANAGER_MANAGED_DOCUMENT_DRAFT,
            "managed_document_not_found",
            exc,
        )
    except ManagedDocumentConflictError as exc:
        raise _document_error(
            409,
            DELETE_MANAGER_MANAGED_DOCUMENT_DRAFT,
            "managed_document_immutable",
            exc,
        )
    return Response(status_code=204)


@router.post(
    "/documents/{document_id}/issue",
    response_model=ManagedDocumentItem,
    operation_id=ISSUE_MANAGER_MANAGED_DOCUMENT,
)
async def issue_managed_document(
    document_id: int,
    participant_statement_confirmed: bool = False,
    confirmed_previous_act_number: int | None = Query(default=None, ge=0, le=999_999_999),
    expected_previous_act_id: int | None = Query(default=None, gt=0),
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> ManagedDocumentItem:
    """
    Issue a current-tenant managed draft by reserving its official number and rendering
    immutable DOCX/PDF artifacts. Consumer acts require the customer identity and worksite
    address used by the selected source. Missing critical frozen facts return 409 before
    external editing, official numbering or artifact writes; incomplete drafts remain
    available for preview. Optional customer contacts remain advisory.
    Participant statements require explicit factual
    confirmation of the current text using participant_statement_confirmed=true;
    the issuing actor, timestamp and exact artifact checksums are frozen in the snapshot.
    Contract amendments register the agreed additional scope only on successful issuance;
    this does not certify signature, payment or performed work. Their frozen contract and
    effective amendment revision are checked before reservation and after rendering;
    a stale total returns 409 without rewriting the saved text.
    The first act continuing an unverified open-contract series returns 409
    contract_act_number_confirmation_required with previous_act. Inspect that
    original and repeat with confirmed_previous_act_number and expected_previous_act_id.
    Drafts reserve neither number. Retries reuse the same CRM and printed numbers.
    Saved external edits must be synchronized and their remote
    revision verified first. Missing document returns 404, state/edit conflicts 409 and
    generation failure 503. A failed render retains its reservation; retry the same document
    rather than creating a new draft. Already issued/sent/signed records reuse their
    issuance result. See the [document lifecycle
    contract](https://github.com/mvnby/air-api/blob/main/docs/document-module-architecture.md).

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    private = _legacy_private_storage()
    try:
        # Check the actual saved snapshot/template before any external edit-provider call.
        await ManagedDocumentService.validate_issue_customer_readiness(
            session,
            tenant_scope=auth.tenant_scope(),
            document_id=document_id,
            template_storage=PrivateTemplateSourceStorage(private),
            participant_statement_confirmed=participant_statement_confirmed,
        )
        from .router import get_google_document_edit_provider

        provider = None
        try:
            provider = await get_google_document_edit_provider(
                session=session,
                tenant_scope=auth.tenant_scope(),
            )
        except Exception:
            # The verifier permits no-provider issuance only when this draft has
            # never been sent to an external editor.
            provider = None
        verified_remote_revision = await verify_document_external_edit_before_issue(
            session,
            tenant_scope=auth.tenant_scope(),
            document_id=document_id,
            provider=provider,
        )
        result = await ManagedDocumentService.issue(
            session,
            tenant_scope=auth.tenant_scope(),
            document_id=document_id,
            template_storage=PrivateTemplateSourceStorage(private),
            artifact_storage=PrivateDocumentArtifactStorage(private),
            pdf_converter=_legacy_pdf_converter(),
            verified_remote_revision=verified_remote_revision,
            participant_statement_confirmed=participant_statement_confirmed,
            participant_statement_confirmed_by=auth.username,
            confirmed_previous_act_number=confirmed_previous_act_number,
            confirmed_previous_act_by=auth.username,
            expected_previous_act_id=expected_previous_act_id,
        )
    except ContractActNumberConfirmationRequired as exc:
        error = _document_error(
            409, ISSUE_MANAGER_MANAGED_DOCUMENT, "contract_act_number_confirmation_required", exc
        )
        error.detail["previous_act"] = exc.previous_act
        error.detail["minimum_previous_number"] = exc.minimum
        raise error from exc
    except ManagedDocumentNotFoundError as exc:
        raise _document_error(
            404, ISSUE_MANAGER_MANAGED_DOCUMENT, "managed_document_not_found", exc
        )
    except (ManagedDocumentConflictError, EditableDraftError) as exc:
        raise _document_error(
            409, ISSUE_MANAGER_MANAGED_DOCUMENT, "managed_document_conflict", exc
        )
    except OSError as exc:
        raise _document_error(
            503,
            ISSUE_MANAGER_MANAGED_DOCUMENT,
            "managed_document_template_unavailable",
            exc,
        )
    except (TypeError, ValueError) as exc:
        raise _document_error(
            409,
            ISSUE_MANAGER_MANAGED_DOCUMENT,
            "managed_document_snapshot_invalid",
            exc,
        )
    except ManagedDocumentGenerationError as exc:
        raise _document_error(
            503,
            ISSUE_MANAGER_MANAGED_DOCUMENT,
            "managed_document_generation_failed",
            exc,
        )
    return _document_item_from_parts(result.document, list(result.artifacts))


@router.post(
    "/documents/{document_id}/void",
    response_model=ManagedDocumentItem,
    operation_id=VOID_MANAGER_MANAGED_DOCUMENT,
)
async def void_managed_document(
    document_id: int,
    payload: ManagedDocumentVoidPayload,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> ManagedDocumentItem:
    """
    Void a scoped managed document with an explicit reason and mark its numbering
    reservation void. Artifacts and the official number are retained. Pass the current
    revision and a key for an audited, retryable command. A pending replacement returns
    409 with its draft ID before any changes. Missing document returns 404 and incompatible
    lifecycle state or changed revision returns 409. See the [document lifecycle
    contract](https://github.com/mvnby/air-api/blob/main/docs/document-module-architecture.md).

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    try:
        if auth.staff_user_id and payload.expected_document_revision is not None:
            await execute_document_lifecycle_command(
                session, actor=CommandActor.from_auth(auth), document_id=document_id,
                action="void", reason=payload.reason, expected_revision=payload.expected_document_revision,
                idempotency_key=payload.idempotency_key,
            )
            row = await ManagedDocumentService.get_document(
                session, tenant_scope=auth.tenant_scope(), document_id=document_id,
            )
        else:
            row = await ManagedDocumentService.void(
                session, tenant_scope=auth.tenant_scope(), document_id=document_id,
                reason=payload.reason, expected_revision=payload.expected_document_revision,
            )
    except (ValueError, PermissionError, PublicWriteIdempotencyUnavailable) as exc:
        raise lifecycle_http_error(VOID_MANAGER_MANAGED_DOCUMENT, exc) from exc
    return await _document_item(session, auth, row)


@router.get(
    "/documents/{document_id}/artifacts",
    response_model=ManagedDocumentArtifactListResponse,
    operation_id=LIST_MANAGER_DOCUMENT_ARTIFACTS,
)
async def list_document_artifacts(
    document_id: int,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> ManagedDocumentArtifactListResponse:
    """
    List private artifact metadata for a document accessible in the current
    tenant/storefront. Missing document returns 404. This does not return artifact bytes or
    provide a public media URL.

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    try:
        rows = await ManagedDocumentService.list_artifacts(
            session,
            tenant_scope=auth.tenant_scope(),
            document_id=document_id,
        )
    except ManagedDocumentNotFoundError as exc:
        raise _document_error(
            404, LIST_MANAGER_DOCUMENT_ARTIFACTS, "managed_document_not_found", exc
        )
    return ManagedDocumentArtifactListResponse(
        items=[ManagedDocumentArtifactItem.model_validate(row) for row in rows]
    )


@router.get(
    "/artifacts/{artifact_id}/access",
    response_model=ManagedDocumentArtifactAccessResponse,
    operation_id=GET_MANAGER_DOCUMENT_ARTIFACT_ACCESS,
)
async def get_document_artifact_access(
    artifact_id: str,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> ManagedDocumentArtifactAccessResponse:
    """
    Resolve private access to a scoped artifact. Returns a provider signed URL for a bounded
    TTL of 30–3600 seconds, or the authenticated API download path when signing is
    unavailable. Missing artifact/file returns 404 and integrity failure 409. The fallback
    path still requires Manager authentication; expires_in is not an anonymous access grant.

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    try:
        artifact = await ManagedDocumentService.get_artifact(
            session,
            tenant_scope=auth.tenant_scope(),
            artifact_id=artifact_id,
        )
        ttl = max(30, min(int(settings.SERVICE_ATTACHMENT_ACCESS_TTL_SECONDS), 3600))
        storage = PrivateDocumentArtifactStorage(
            _legacy_private_storage(artifact.provider)
        )
        if await requires_guarded_draft_download(
            session, tenant_scope=auth.tenant_scope(), artifact=artifact
        ):
            url = None
        else:
            url = await storage.presign(
                ManagedDocumentService.stored_artifact(artifact),
                expires_seconds=ttl,
            )
    except (ManagedDocumentNotFoundError, FileNotFoundError) as exc:
        raise _document_error(
            404,
            GET_MANAGER_DOCUMENT_ARTIFACT_ACCESS,
            "document_artifact_not_found",
            exc,
        )
    except OSError as exc:
        raise _document_error(
            503,
            GET_MANAGER_DOCUMENT_ARTIFACT_ACCESS,
            "document_artifact_unavailable",
            exc,
        )
    except (TypeError, ValueError):
        raise manager_http_error(
            status_code=409,
            endpoint=GET_MANAGER_DOCUMENT_ARTIFACT_ACCESS,
            error_code="document_artifact_integrity_failed",
            message="Файл документа поврежден или недоступен",
        )
    if not url:
        url = f"/api/manager/document-system/artifacts/{artifact.id}/download"
    return ManagedDocumentArtifactAccessResponse(url=url, expires_in=ttl)


@router.get(
    "/artifacts/{artifact_id}/download",
    operation_id=DOWNLOAD_MANAGER_DOCUMENT_ARTIFACT,
)
async def download_document_artifact(
    artifact_id: str,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
) -> Response:
    """
    Download bytes of a scoped private artifact after storage integrity validation. Missing
    artifact/file returns 404 and corrupt/incompatible storage metadata 409. Response is an
    attachment with its artifact content type and private/no-store headers. Read-only access
    remains separate from issuance.

    Access requires an authenticated Manager session/JWT and live membership; see [Manager
    access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
    """
    try:
        artifact = await ManagedDocumentService.get_artifact(
            session,
            tenant_scope=auth.tenant_scope(),
            artifact_id=artifact_id,
        )
        storage = PrivateDocumentArtifactStorage(
            _legacy_private_storage(artifact.provider)
        )
        content = await storage.read(ManagedDocumentService.stored_artifact(artifact))
        content = await prepare_artifact_download(
            session,
            tenant_scope=auth.tenant_scope(),
            artifact=artifact,
            content=content,
            template_storage=PrivateTemplateSourceStorage(_legacy_private_storage()),
        )
    except (ManagedDocumentNotFoundError, FileNotFoundError) as exc:
        raise _document_error(
            404, DOWNLOAD_MANAGER_DOCUMENT_ARTIFACT, "document_artifact_not_found", exc
        )
    except OSError as exc:
        raise _document_error(
            503,
            DOWNLOAD_MANAGER_DOCUMENT_ARTIFACT,
            "document_artifact_unavailable",
            exc,
        )
    except (TypeError, ValueError):
        raise manager_http_error(
            status_code=409,
            endpoint=DOWNLOAD_MANAGER_DOCUMENT_ARTIFACT,
            error_code="document_artifact_integrity_failed",
            message="Файл документа поврежден или недоступен",
        )
    return Response(
        content=content,
        media_type=artifact.content_type,
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(artifact.filename)}",
        },
    )


def _legacy_private_storage(provider: str | None = None):
    """Resolve through the compatibility module so legacy test patches work."""
    from .router import get_private_attachment_storage

    return get_private_attachment_storage(provider)


def _legacy_pdf_converter():
    from .router import _pdf_converter

    return _pdf_converter()


async def _document_item(
    session: AsyncSession,
    auth: AuthenticatedUser,
    document,
    *,
    replacement_draft_id: int | None = None,
    replacement_conflict: ReplacementConflict | None = None,
) -> ManagedDocumentItem:
    artifacts = []
    if document.tenant_id == auth.tenant_id:
        artifacts = await ManagedDocumentService.list_artifacts(
            session,
            tenant_scope=auth.tenant_scope(),
            document_id=document.id,
        )
    return _document_item_from_parts(
        document, artifacts, replacement_draft_id=replacement_draft_id,
        replacement_conflict=replacement_conflict,
    )


def _contract_terms_for_revision(document):
    """Unrecognised historical forms must not break the entire order history."""
    from schemas_business_document_terms import BusinessDocumentTermsPayload
    from modules.documents.application.draft_parameters import read_draft_parameters

    if document.doc_type != "contract" or not document.render_snapshot:
        return None
    try:
        terms = BusinessDocumentTermsPayload.model_validate(read_draft_parameters(document)["business_terms"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return terms if terms.contract_scenario and terms.payment_schedule else None


def _document_item_from_parts(
    document, artifacts, *, replacement_draft_id=None, replacement_conflict=None,
) -> ManagedDocumentItem:
    from modules.documents.application.draft_parameters import draft_revision, read_draft_parameters
    from modules.documents.domain import B2C_NATIVE_DOCUMENT_TYPES
    official_full_number = None
    if document.official_number:
        official_full_number = str(
            ((document.render_snapshot or {}).get("values") or {}).get(
                "document.official_full_number", ""
            )
            or f"{document.official_series or ''}{document.official_number}"
        )
    provider = (
        "native"
        if document.template_version_id or artifacts
        else (
            "google"
            if document.google_file_id or document.google_edit_url
            else "external"
        )
    )
    statement_values = ((document.render_snapshot or {}).get("values") or {})
    scoped_products = None
    if document.doc_type in CUSTOMER_EQUIPMENT_WORK_ACTS:
        saved_ids = (document.scope_meta or {}).get("product_line_ids") or []
        rows = ((document.render_snapshot or {}).get("table_rows") or {}).get("lines") or []
        # Older work acts included all goods without recording which line IDs they used.
        if saved_ids or not any(row.get("line.kind") == "product" for row in rows):
            scoped_products = saved_ids
    readiness = _cached_customer_readiness(document)
    if replacement_conflict is not None or document.status == "discarded":
        readiness = DocumentCustomerReadiness(
            checked=readiness.checked if readiness else False,
            missing_fields=readiness.missing_fields if readiness else [],
            can_issue=False, replacement_conflict=replacement_conflict,
        )
    meta = (document.render_snapshot or {}).get("meta") or {}
    transport = (meta.get("draft_parameters") or {}).get("transport_terms") or {}
    return ManagedDocumentItem(
        tn2_sender=transport.get("tn2_sender"),
        tn2_vat_rate=transport.get("tn2_vat_rate"),
        tn2_print_enabled=document.doc_type == "tn2" and meta.get("tn2_print_enabled") is True,
        snapshot_total_amount=statement_values.get("totals.amount"),
        offer_terms=(document.render_snapshot or {}).get("meta", {}).get("offer_terms"),
        offer_details=(document.render_snapshot or {}).get("meta", {}).get("offer_details"),
        offer_customer_id=(document.render_snapshot or {}).get("meta", {}).get("customer_id") if document.doc_type == "offer" else None,
        business_terms=_contract_terms_for_revision(document),
        consumer_terms=(read_draft_parameters(document)["consumer_terms"]
            if document.doc_type in B2C_NATIVE_DOCUMENT_TYPES else None),
        amendment_terms=((document.render_snapshot or {}).get("meta", {}).get("draft_parameters", {}).get("amendment_terms")),
        amendment_original_amount=statement_values.get("amendment.original_amount"),
        amendment_new_total=statement_values.get("amendment.new_total"),
        amendment_change_amount=statement_values.get("totals.amount") if document.doc_type == "contract_amendment" else None,
        basis_number=statement_values.get("basis.number"), basis_date=statement_values.get("basis.date"),
        scope_product_line_ids=scoped_products,
        scope_site_ids=(document.scope_meta or {}).get("site_ids") or [],
        scope_equipment_ids=(document.scope_meta or {}).get("equipment_ids") or [],
        revision=draft_revision(document, artifacts) if document.internal_reference and document.render_snapshot else None,
        waybill_composition=((document.render_snapshot or {}).get("meta") or {}).get("waybill_composition"),
        repair_defect=(
            (document.render_snapshot or {}).get("meta", {}).get("draft_parameters", {}).get("repair_defect")
            if document.doc_type == "repair_defect_act" else None
        ),
        receipt_note=statement_values.get("receipt.note") if document.doc_type == "retail_receipt" else None,
        warranty_equipment_id=((document.render_snapshot or {}).get("meta") or {}).get("warranty_equipment_id"),
        participant_statement=(
            {name: statement_values.get(f"participant.{name}", "") for name in
             ("procedure_reference", "lot", "buyer_name", "declaration_text")}
            if document.doc_type == "participant_statement" else None
        ),
        maintenance_source_order_id=(
            (document.render_snapshot or {})
            .get("meta", {})
            .get("maintenance", {})
            .get("source_order_id")
        ),
        id=document.id,
        order_id=document.order_id,
        legal_entity_id=document.legal_entity_id,
        proposal_id=document.proposal_id,
        doc_type=document.doc_type,
        business_role=document.business_role,
        document_role_type=((document.render_snapshot or {}).get("meta") or {}).get(
            "document_role_type"
        ),
        status=document.status or "issued",
        provider=provider,
        internal_reference=document.internal_reference,
        official_series=document.official_series,
        official_period_key=document.official_period_key,
        official_number=document.official_number,
        official_full_number=official_full_number,
        contract_act_number=document.contract_act_number,
        official_date=document.official_date,
        issue_city=str(
            ((document.render_snapshot or {}).get("values") or {}).get(
                "document.issue_city", ""
            )
            or ""
        )
        or None,
        display_number=official_full_number or document.number,
        date=document.date,
        document_template_id=document.document_template_id,
        template_version_id=document.template_version_id,
        base_document_id=document.base_document_id,
        base_customer_contract_id=document.base_customer_contract_id,
        replaces_document_id=document.replaces_document_id,
        replacement_draft_id=replacement_draft_id,
        replacement_conflict=replacement_conflict,
        issued_at=document.issued_at,
        sent_at=document.sent_at,
        signed_at=document.signed_at,
        voided_at=document.voided_at,
        void_reason=document.void_reason,
        google_edit_url=document.google_edit_url,
        created_at=document.created_at,
        customer_readiness=readiness,
        artifacts=[
            ManagedDocumentArtifactItem.model_validate(item) for item in artifacts
        ],
    )


def _document_error(status_code: int, endpoint: str, code: str, exc: Exception):
    return manager_http_error(
        status_code=status_code,
        endpoint=endpoint,
        error_code=code,
        message=str(exc),
    )


def _cached_customer_readiness(document):
    meta = (document.render_snapshot or {}).get("meta") or {}
    if not isinstance(meta, dict):
        return None
    try:
        readiness = DocumentCustomerReadiness.model_validate(meta.get("customer_readiness"))
        # A historical snapshot may cache the retired issue veto. Return today's
        # advisory policy without modifying frozen facts or stored artifacts.
        if (getattr(document, "doc_type", None) not in B2C_NATIVE_DOCUMENT_TYPES
                and not readiness.issue_blocked_reason and not readiness.replacement_conflict
                and readiness.checked and readiness.missing_fields
                and all(item.field in CHECKED_CUSTOMER_FIELDS for item in readiness.missing_fields)):
            readiness.can_issue = True
            for field in readiness.missing_fields:
                field.critical = False
        return readiness
    except ValidationError:
        return None
