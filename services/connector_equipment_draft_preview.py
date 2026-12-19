"""Exact-revision preview of a saved commercial contract or completion act."""
import base64
import hashlib

from core.config import settings
from services.connector_file_service import MAX_BYTES
from mcp.types import BlobResourceContents, CallToolResult, EmbeddedResource, TextContent
from pydantic import Field

from modules.documents.application.draft_preview import ManagedDocumentDraftPreviewService
from modules.documents.application.errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from modules.documents.application.issuance_artifacts import DOCX_CONTENT_TYPE
from modules.documents.application.lifecycle_service import ManagedDocumentService
from modules.documents.infrastructure.artifact_storage import PrivateDocumentArtifactStorage
from modules.documents.infrastructure.template_source_storage import PrivateTemplateSourceStorage
from schemas_connector_service_order_lines import ServiceOrderProposalInput
from services.private_attachment_storage_service import get_private_attachment_storage
from services.connector_order_documents import document_manager_url


class EquipmentDraftPreviewInput(ServiceOrderProposalInput):
    document_id: int = Field(gt=0)
    document_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


async def preview_equipment_draft(session, actor, inputs):
    return await _preview(session, actor, inputs, {"contract", "act"})


async def preview_order_tn2_draft(session, actor, inputs):
    return await _preview(session, actor, inputs, {"tn2"})


async def _preview(session, actor, inputs, allowed_types):
    scope = actor.tenant_scope
    doc = await ManagedDocumentService.get_document(session, tenant_scope=scope, document_id=inputs.document_id)
    if (doc.order_id != inputs.order_id or doc.proposal_id != inputs.proposal_id
            or doc.tenant_id != scope.tenant_id or doc.doc_type not in allowed_types):
        raise ManagedDocumentNotFoundError("Документ выбранного типа и варианта не найден")
    manager_url = document_manager_url(doc.order_id, proposal_id=doc.proposal_id, document_id=doc.id)
    artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=doc.id)
    if doc.google_file_id or doc.google_edit_url or any(a.kind == "source_docx" for a in artifacts):
        raise ManagedDocumentConflictError(f"У документа есть редактируемая копия. Проверьте синхронизацию и предпросмотр в карточке документа: {manager_url}")
    private = get_private_attachment_storage()
    content, filename = await ManagedDocumentDraftPreviewService.render_docx(
        session, tenant_scope=scope, document_id=doc.id, expected_revision=inputs.document_revision,
        template_storage=PrivateTemplateSourceStorage(private), artifact_storage=PrivateDocumentArtifactStorage(private),
    )
    if len(content) > min(MAX_BYTES, settings.SERVICE_ATTACHMENT_MAX_SIZE_BYTES):
        raise ManagedDocumentConflictError(f"Файл превышает ограничение MCP. Откройте предпросмотр: {manager_url}")
    from schemas_connector_service_order_offer import ServiceOfferFileResult

    result = ServiceOfferFileResult(document_id=doc.id, document_revision=inputs.document_revision,
        filename=filename, mime_type=DOCX_CONTENT_TYPE, size=len(content), sha256=hashlib.sha256(content).hexdigest(),
        is_preview=True, manager_url=manager_url)
    return CallToolResult(structuredContent=result.model_dump(mode="json"), content=[
        TextContent(type="text", text=result.model_dump_json()),
        EmbeddedResource(type="resource", resource=BlobResourceContents(
            uri=f"kitlane://documents/{doc.id}/{inputs.document_revision}/docx",
            mimeType=DOCX_CONTENT_TYPE, blob=base64.b64encode(content).decode("ascii"))),
    ])
