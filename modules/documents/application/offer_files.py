"""Read one exact native offer revision for download or a mail draft."""

import asyncio

from modules.documents.infrastructure.artifact_storage import PrivateDocumentArtifactStorage
from modules.documents.infrastructure.configured_pdf import configured_pdf_converter
from modules.documents.infrastructure.template_source_storage import PrivateTemplateSourceStorage
from services.private_attachment_storage_service import get_private_attachment_storage

from .draft_parameters import draft_revision
from .draft_preview import ManagedDocumentDraftPreviewService
from .errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from .issuance_artifacts import DOCX_CONTENT_TYPE, PDF_CONTENT_TYPE
from .lifecycle_service import ManagedDocumentService


async def get_native_offer(session, scope, document_id):
    document = await ManagedDocumentService.get_document(
        session, tenant_scope=scope, document_id=document_id,
    )
    if (document.doc_type != "offer" or not document.render_snapshot
            or not document.template_version_id or not document.legal_entity_id
            or not document.document_template_id):
        raise ManagedDocumentNotFoundError("Нативное КП не найдено")
    return document


async def read_offer_file(session, scope, document_id, revision, file_format):
    document = await get_native_offer(session, scope, document_id)
    artifacts = await ManagedDocumentService.list_artifacts(
        session, tenant_scope=scope, document_id=document.id,
    )
    if draft_revision(document, artifacts) != revision:
        raise ManagedDocumentConflictError("Редакция КП изменилась. Откройте текущую редакцию")
    is_preview = document.status == "draft"
    if not is_preview:
        kind = "rendered_docx" if file_format == "docx" else "pdf"
        artifact = next((item for item in artifacts if item.kind == kind), None)
        if artifact is None:
            raise ManagedDocumentNotFoundError("Файл выпуска отсутствует")
        storage = PrivateDocumentArtifactStorage(get_private_attachment_storage(artifact.provider))
        content = await storage.read(ManagedDocumentService.stored_artifact(artifact))
        return document, content, artifact.filename, artifact.content_type, is_preview
    private = get_private_attachment_storage()
    content, filename = await ManagedDocumentDraftPreviewService.render_docx(
        session, tenant_scope=scope, document_id=document_id, expected_revision=revision,
        template_storage=PrivateTemplateSourceStorage(private), artifact_storage=PrivateDocumentArtifactStorage(private),
    )
    if file_format == "docx":
        return document, content, filename, DOCX_CONTENT_TYPE, is_preview
    pdf = await asyncio.to_thread(configured_pdf_converter().convert_docx, content, filename=filename)
    return document, pdf, filename.removesuffix(".docx") + ".pdf", PDF_CONTENT_TYPE, is_preview
