"""Pure rendering and persisted-artifact helpers for managed documents."""

from __future__ import annotations

import re
import asyncio
from typing import Any, Mapping

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from models import DocumentArtifact, DocumentTemplate, DocumentTemplateVersion
from modules.documents.domain.customer_signing import customer_signing_text
from .customer_readiness import READINESS_DOCUMENT_TYPES, snapshot_customer_readiness
from modules.documents.infrastructure.renderers.legacy_customer_marker import remove_legacy_customer_marker
from .repair_contract_warranty import has_repair_warranty, repair_warranty_projection
from .waybill_paper import EXEMPT_TOTAL, check_waybill_tax_profile, project_paper_waybill_values
from modules.documents.infrastructure.artifact_storage import StoredDocumentArtifact
from modules.documents.infrastructure.renderers import (
    DocumentTemplateVersion as RenderTemplateVersion,
    RenderContext,
)
from .native_template_discovery import resolve_native_placeholder_contract


def build_render_inputs(
    *,
    template: DocumentTemplate,
    version: DocumentTemplateVersion,
    source: bytes,
    snapshot: dict[str, Any],
) -> tuple[RenderTemplateVersion, RenderContext]:
    contract = resolve_native_placeholder_contract(
        source, version.placeholder_schema or {}
    )
    field_catalog = contract.field_catalog
    condition_catalog = contract.condition_catalog
    table_blocks = contract.table_blocks
    readiness = snapshot_customer_readiness(
        snapshot,
        source=source,
        for_render=True,
        document_type=str(
            getattr(template, "doc_type", "")
            or (snapshot.get("values") or {}).get("document.type")
        ),
    )
    render_template = RenderTemplateVersion(
        template_key=f"template-{template.id}",
        version=version.version,
        source=source,
        field_catalog=field_catalog,
        condition_catalog=condition_catalog,
        table_blocks=table_blocks,
        filename=str(version.source_filename or "template.docx"),
    )
    snapshot_values = dict(snapshot.get("values", {}))
    if has_repair_warranty(snapshot):
        projection = repair_warranty_projection(source)
        if projection:
            field, standard = projection
            snapshot_values[field] = " ".join(part for part in (standard, snapshot_values.get(field, "")) if part)
    for item in readiness["missing_fields"]:
        # Older snapshots sometimes contain a dotted/dashed line or a printed
        # hint instead of a fact. Normalize the presentation copy only.
        snapshot_values[item["field"]] = ""
    if getattr(template, "doc_type", None) in {"tn2", "ttn1"}:
        project_paper_waybill_values(snapshot_values, field_catalog)
    if EXEMPT_TOTAL in field_catalog:
        check_waybill_tax_profile(snapshot, version.placeholder_schema, template.doc_type)
        snapshot_values[EXEMPT_TOTAL] = snapshot_values.get("totals.amount", "")
    # Use frozen party metadata before projecting to the template allowlist.
    # Handwriting hints belong only to rendering, never to the factual snapshot.
    if snapshot_values.get("customer.entity_type"):
        signing = customer_signing_text(
            entity_type=snapshot_values["customer.entity_type"],
            signing_mode=snapshot_values.get("customer.signing_mode"),
            signer_position=snapshot_values.get("customer.signer_position"),
            signer_name=snapshot_values.get("customer.signer_name"),
            acting_basis=snapshot_values.get("customer.acting_basis"),
        )
        for field, value in signing.items():
            key = f"customer.{field}"
            if key in field_catalog:
                snapshot_values[key] = value
    # Missing customer facts and the consumer worksite get handwriting space in the output copy.
    for item in readiness["missing_fields"]:
        field = item.get("field")
        if (
            field in field_catalog
            and (field.startswith("customer.") or field == "order.object_address")
            and not str(snapshot_values.get(field) or "").strip()
        ):
            snapshot_values[field] = (
                "________________________________ ("
                + str(item.get("label") or "поле клиента")
                + ")"
            )
    snapshot_conditions = snapshot.get("conditions")
    if "contract.has_funding_source" in condition_catalog and isinstance(snapshot_conditions, Mapping):
        snapshot_conditions = {"contract.has_funding_source": False, **snapshot_conditions}
    snapshot_tables = snapshot.get("table_rows", {})
    context = RenderContext(
        document_role_type=(snapshot.get("meta") or {}).get("document_role_type"),
        values={field: snapshot_values.get(field, "") for field in field_catalog},
        conditions=_condition_values(condition_catalog, snapshot_conditions),
        table_rows={
            block.name: tuple(
                {field: row.get(field, "") for field in block.row_fields}
                for row in snapshot_tables.get(block.name, [])
            )
            for block in table_blocks
        },
    )
    return render_template, context


def _condition_values(
    condition_catalog: frozenset[str],
    snapshot_conditions: Any,
) -> dict[str, bool]:
    if not condition_catalog:
        return {}
    if not isinstance(snapshot_conditions, Mapping):
        raise ValueError("Снимок документа не содержит каталог условных флагов")

    missing = condition_catalog - set(snapshot_conditions)
    if missing:
        raise ValueError(
            "В снимке документа отсутствуют условные флаги: "
            + ", ".join(sorted(missing))
        )

    values: dict[str, bool] = {}
    for condition in condition_catalog:
        value = snapshot_conditions[condition]
        if not isinstance(value, bool):
            raise TypeError(
                f"Условный флаг {condition!r} в снимке документа должен быть boolean"
            )
        values[condition] = value
    return values


def artifact_basename(document_type: str, official_full_number: str) -> str:
    safe_number = re.sub(r"[^0-9A-Za-zА-Яа-яЁё._-]+", "-", official_full_number).strip(
        "-."
    )
    return f"{document_type}-{safe_number or 'document'}"[:220]


def artifact_row(stored: StoredDocumentArtifact) -> DocumentArtifact:
    return DocumentArtifact(
        tenant_id=stored.tenant_id,
        order_document_id=stored.document_id,
        kind=stored.kind,
        provider=stored.provider,
        storage_key=stored.storage_key,
        content_type=stored.content_type,
        filename=stored.filename,
        checksum_sha256=stored.checksum_sha256,
        size_bytes=stored.size_bytes,
        is_authoritative=True,
    )


def stored_artifact(artifact: DocumentArtifact) -> StoredDocumentArtifact:
    return StoredDocumentArtifact(
        tenant_id=artifact.tenant_id,
        document_id=artifact.order_document_id,
        kind=artifact.kind,
        provider=artifact.provider,
        storage_key=artifact.storage_key,
        content_type=artifact.content_type,
        filename=artifact.filename,
        checksum_sha256=artifact.checksum_sha256,
        size_bytes=artifact.size_bytes,
    )


async def list_artifacts(
    session: AsyncSession,
    tenant_id: int,
    document_id: int,
) -> list[DocumentArtifact]:
    return list(
        (
            await session.execute(
                select(DocumentArtifact)
                .where(
                    DocumentArtifact.tenant_id == tenant_id,
                    DocumentArtifact.order_document_id == document_id,
                    DocumentArtifact.is_authoritative.is_(True),
                )
                .order_by(DocumentArtifact.kind)
            )
        )
        .scalars()
        .all()
    )


async def requires_guarded_draft_download(session, *, tenant_scope, artifact) -> bool:
    """Editable draft DOCX must pass through the presentation guard, not a storage URL."""
    if artifact.kind not in {"source_docx", "rendered_docx"}:
        return False
    from .lifecycle_service import ManagedDocumentService

    document = await ManagedDocumentService.get_document(
        session, tenant_scope=tenant_scope, document_id=artifact.order_document_id
    )
    return document.status == "draft" and document.doc_type in READINESS_DOCUMENT_TYPES


async def prepare_artifact_download(
    session, *, tenant_scope, artifact, content, template_storage
) -> bytes:
    """Clean old working-copy markers without rewriting stored artifacts."""
    if not await requires_guarded_draft_download(
        session, tenant_scope=tenant_scope, artifact=artifact
    ):
        return content
    from .lifecycle_service import ManagedDocumentService
    from .customer_readiness import check_saved_document_readiness

    document = await ManagedDocumentService.get_document(
        session, tenant_scope=tenant_scope, document_id=artifact.order_document_id
    )
    await check_saved_document_readiness(
        session,
        tenant_scope=tenant_scope,
        document=document,
        template_storage=template_storage,
        check_party_roles=False,
    )
    return await asyncio.to_thread(remove_legacy_customer_marker, content)
