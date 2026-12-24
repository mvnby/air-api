"""On-demand preview rendering for unissued managed documents."""

from __future__ import annotations

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from models.tenancy import TenantScope
from modules.documents.domain import DocumentStatus
from modules.documents.infrastructure.artifact_storage import DocumentArtifactStorage
from modules.documents.infrastructure.renderers import NativeDocxRenderer, PdfConverter
from modules.documents.infrastructure.template_source_storage import (
    TemplateSourceStorage,
)

from .tn2_stock import is_stock_v2, stock_files
from .waybill_cargo import draft_snapshot_copy
from .artifact_helpers import build_render_inputs, stored_artifact
from .customer_readiness import source_customer_readiness
from .draft_parameters import draft_revision
from .editable_draft import (
    DEFERRED_OFFICIAL_FIELDS,
    finalize_editable_draft,
    preview_values,
)
from .errors import ManagedDocumentConflictError
from .lifecycle_service import ManagedDocumentService
from .template_selection import load_document_template_version


class ManagedDocumentDraftPreviewService:
    @classmethod
    async def render_pdf(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
        template_storage: TemplateSourceStorage,
        artifact_storage: DocumentArtifactStorage,
        pdf_converter: PdfConverter,
    ) -> tuple[bytes, str]:
        return await cls._render(
            session, tenant_scope=tenant_scope, document_id=document_id,
            template_storage=template_storage, artifact_storage=artifact_storage,
            pdf_converter=pdf_converter,
        )

    @classmethod
    async def render_docx(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
        template_storage: TemplateSourceStorage,
        artifact_storage: DocumentArtifactStorage,
        expected_revision: str | None = None,
    ) -> tuple[bytes, str]:
        return await cls._render(
            session, tenant_scope=tenant_scope, document_id=document_id,
            template_storage=template_storage, artifact_storage=artifact_storage,
            expected_revision=expected_revision,
        )

    @classmethod
    async def _render(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
        template_storage: TemplateSourceStorage,
        artifact_storage: DocumentArtifactStorage,
        expected_revision: str | None = None,
        pdf_converter: PdfConverter | None = None,
    ) -> tuple[bytes, str]:
        document = await ManagedDocumentService.get_document(
            session,
            tenant_scope=tenant_scope,
            document_id=document_id,
        )
        if document.status != DocumentStatus.DRAFT.value:
            raise ManagedDocumentConflictError(
                "Предпросмотр черновика доступен только до выпуска"
            )
        if not document.render_snapshot or not document.template_version_id:
            raise ManagedDocumentConflictError(
                "Черновик не относится к нативному документному контуру"
            )
        template, version = await load_document_template_version(
            session,
            tenant_scope=tenant_scope,
            document=document,
        )
        schema = version.placeholder_schema or {}
        deferred = (
            frozenset(str(item) for item in schema.get("fields", []))
            & DEFERRED_OFFICIAL_FIELDS
        )
        displayed_values = preview_values(deferred)
        artifacts = await ManagedDocumentService.list_artifacts(
            session,
            tenant_scope=tenant_scope,
            document_id=document_id,
        )
        if expected_revision is not None and draft_revision(document, artifacts) != expected_revision:
            raise ManagedDocumentConflictError("Черновик изменён. Проверьте текущую редакцию документа")
        source_artifact = next(
            (item for item in artifacts if item.kind == "source_docx"),
            None,
        )
        await source_customer_readiness(
            document.render_snapshot,
            template=template,
            version=version,
            template_storage=template_storage,
            document_type=document.doc_type,
            check_party_roles=source_artifact is None,
        )
        stem = f"draft-{document.internal_reference or document.id}"
        if is_stock_v2(document.doc_type, schema):
            if source_artifact is not None:
                raise ManagedDocumentConflictError("Для бланка ТН-2 используйте параметры черновика")
            docx, pdf = await asyncio.to_thread(
                stock_files, document.render_snapshot, pdf_only=pdf_converter is not None
            )
            if pdf_converter is not None:
                return pdf, stem + ".pdf"
            return docx, stem + ".docx"
        if source_artifact is not None:
            editable = await artifact_storage.read(stored_artifact(source_artifact))
            rendered_docx = finalize_editable_draft(
                source=editable,
                document_type=document.doc_type,
                placeholder_schema=schema,
                official_values=displayed_values,
            )
        else:
            source = await template_storage.read_persisted(
                tenant_id=tenant_scope.tenant_id,
                template_id=int(template.id),
                version=version.version,
                storage_key=version.source_storage_key,
                filename=str(version.source_filename or "template.docx"),
                checksum_sha256=version.checksum_sha256,
            )
            snapshot = draft_snapshot_copy(document.render_snapshot)
            snapshot.setdefault("values", {}).update(displayed_values)
            render_template, render_context = build_render_inputs(
                template=template,
                version=version,
                source=source,
                snapshot=snapshot,
            )
            rendered = await asyncio.to_thread(NativeDocxRenderer().render, render_template, render_context)
            rendered_docx = rendered.content
        filename = stem + ".docx"
        if pdf_converter is not None:
            pdf = await asyncio.to_thread(pdf_converter.convert_docx, rendered_docx, filename=filename)
            return pdf, stem + ".pdf"
        return rendered_docx, filename
