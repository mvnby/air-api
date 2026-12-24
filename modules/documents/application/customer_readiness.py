"""Selected-template customer requirements, based only on frozen factual values."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

from sqlalchemy import select

from models import DocumentArtifact
from modules.documents.domain.consumer_terms import B2C_NATIVE_DOCUMENT_TYPES
from modules.documents.domain.customer_facts import customer_fact_present
from modules.documents.domain.party import INDIVIDUAL, INDIVIDUAL_ENTREPRENEUR, SELF
from modules.documents.domain.placeholder_catalog import SCALAR_PLACEHOLDERS
from modules.documents.domain.roles import PARTY_ROLE_DOCUMENT_TYPES
from modules.documents.infrastructure.renderers import NativeDocxRenderer
from .contract_payment_template import payment_template_conflict
from .repair_contract_warranty import CHECK_TEMPLATE, has_repair_warranty, repair_warranty_projection
from .context_builder import DocumentContextBuilder
from .waybill_paper import check_waybill_tax_profile
from .errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from .draft_source_context import validate_draft_source_context
from .replacement_guard import check_replacement_conflict
from .template_selection import (
    resolve_template_use_case,
    select_active_native_template,
    load_document_template_version,
)


READINESS_DOCUMENT_TYPES = frozenset({"contract_amendment", "contract", "invoice", "offer", "act", "repair_defect_act", "retail_receipt", "warranty_certificate"}) | B2C_NATIVE_DOCUMENT_TYPES
CHECKED_CUSTOMER_FIELDS = frozenset(
    {
        "customer.display_name",
        "customer.full_name",
        "customer.unp",
        "customer.legal_address",
        "customer.bank_name",
        "customer.iban",
        "customer.bic",
        "customer.signer_position",
        "customer.signer_name",
        "customer.acting_basis",
        "customer.phone",
        "customer.email",
        "customer.city",
    }
)
# Consumer acts identify both the customer and the site of accepted work.
# Contacts stay advisory; only fields printed by the active source are checked.
B2C_IDENTITY_FIELDS = frozenset({
    "customer.full_name", "customer.display_name",
    "customer.legal_address", "order.object_address",
})
LABELS = {item.name: item.label for item in SCALAR_PLACEHOLDERS}


def _checks_customer_fields(snapshot, document_type):
    if document_type == "offer":
        meta = snapshot.get("meta") if isinstance(snapshot, Mapping) else None
        return isinstance(meta, Mapping) and bool(meta.get("offer_terms"))
    return document_type in READINESS_DOCUMENT_TYPES


def snapshot_customer_readiness(
    snapshot: dict, *, source: bytes, document_type: str, for_render: bool = False
) -> dict:
    if not _checks_customer_fields(snapshot, document_type):
        return {"checked": False, "missing_fields": [], "can_issue": True}
    if not isinstance(snapshot, Mapping) or not isinstance(
        snapshot.get("values"), Mapping
    ):
        raise ValueError(
            "Сохранённый снимок документа повреждён: отсутствует каталог фактических значений"
        )
    values = snapshot["values"]
    checked_fields = CHECKED_CUSTOMER_FIELDS
    if document_type in B2C_NATIVE_DOCUMENT_TYPES:
        checked_fields |= B2C_IDENTITY_FIELDS
    for field in checked_fields:
        if values.get(field) is not None and not isinstance(values[field], str):
            raise ValueError(
                "Сохранённый снимок документа повреждён: поле должно быть строкой: "
                + LABELS[field]
            )
    if not isinstance(snapshot.get("conditions", {}), Mapping):
        raise ValueError(
            "Сохранённый снимок документа повреждён: каталог условий должен быть объектом"
        )
    entity = values.get("customer.entity_type")
    mode = values.get("customer.signing_mode")
    conditions = snapshot.get("conditions") or {}
    if document_type == "contract":
        conditions = {"contract.has_funding_source": False, **conditions}
    counts, paragraphs = NativeDocxRenderer().inspect_active_content(source, conditions)
    effective = set(counts)
    applicable = set(checked_fields)
    if entity == INDIVIDUAL:
        applicable -= {
            "customer.unp",
            "customer.bank_name",
            "customer.iban",
            "customer.bic",
        }
    if entity in {INDIVIDUAL, INDIVIDUAL_ENTREPRENEUR}:
        applicable.discard("customer.signer_position")
    if mode == SELF:
        applicable -= {
            "customer.signer_position",
            "customer.signer_name",
            "customer.acting_basis",
        }
    missing = [
        {
            "field": field,
            "label": (
                "Адрес клиента"
                if entity == INDIVIDUAL and field == "customer.legal_address"
                else "ФИО клиента"
                if entity == INDIVIDUAL
                and field in {"customer.full_name", "customer.display_name"}
                else LABELS[field]
            ),
            "critical": document_type in B2C_NATIVE_DOCUMENT_TYPES and field in B2C_IDENTITY_FIELDS,
        }
        for field in sorted(effective & applicable)
        if not customer_fact_present(values.get(field))
    ]
    if document_type == "contract_amendment":
        for field in ("basis.number", "basis.date", "seller.signer_name"):
            if field == "seller.signer_name" and snapshot.get("conditions", {}).get("seller.signs_self"):
                continue
            if not customer_fact_present(values.get(field)):
                missing.append({"field": field, "label": LABELS[field], "critical": field.startswith("basis.")})
    if document_type == "contract":
        if conflict := payment_template_conflict(snapshot, counts, paragraphs):
            if for_render:
                raise ManagedDocumentConflictError(conflict)
            return {"checked": True, "missing_fields": missing, "can_issue": False, "issue_blocked_reason": conflict}
    if has_repair_warranty(snapshot) and repair_warranty_projection(source) is None:
        return {"checked": True, "missing_fields": missing, "can_issue": False, "issue_blocked_reason": CHECK_TEMPLATE}
    return {
        "checked": True,
        "missing_fields": missing,
        "can_issue": not any(item["critical"] for item in missing),
    }


def require_issue_readiness(readiness: dict) -> dict:
    """Enforce critical frozen facts before issuance can mutate identity or files."""
    if not readiness["can_issue"]:
        if conflict := readiness.get("replacement_conflict"):
            raise ManagedDocumentConflictError(conflict["message"])
        if reason := readiness.get("issue_blocked_reason"):
            raise ManagedDocumentConflictError(reason)
        labels = list(dict.fromkeys(
            item["label"] for item in readiness["missing_fields"] if item["critical"]
        ))
        raise ManagedDocumentConflictError(
            "Перед выпуском заполните данные и обновите черновик: " + ", ".join(labels)
        )
    return readiness


async def source_customer_readiness(
    snapshot, *, template, version, template_storage, document_type, check_party_roles=False
):
    if document_type in {"tn2", "ttn1"}:
        check_waybill_tax_profile(snapshot, version.placeholder_schema, document_type)
    role = (snapshot.get("meta") or {}).get("document_role_type")
    verify_roles = check_party_roles and role and document_type in PARTY_ROLE_DOCUMENT_TYPES and template_storage
    if not verify_roles and not _checks_customer_fields(snapshot, document_type):
        return {"checked": False, "missing_fields": [], "can_issue": True}
    if template_storage is None:
        raise ManagedDocumentConflictError(
            "Для проверки реквизитов требуется исходный DOCX шаблона"
        )
    source = await template_storage.read_persisted(
        tenant_id=template.tenant_id,
        template_id=template.id,
        version=version.version,
        storage_key=version.source_storage_key,
        filename=str(version.source_filename or "template.docx"),
        checksum_sha256=version.checksum_sha256,
    )
    if verify_roles:
        try:
            await asyncio.to_thread(NativeDocxRenderer().check_party_roles, source,
                                    snapshot.get("conditions") or {}, role)
        except ValueError as exc:
            raise ManagedDocumentConflictError(str(exc)) from exc
    return await asyncio.to_thread(
        snapshot_customer_readiness,
        snapshot,
        source=source,
        document_type=document_type,
    )


async def check_selection_readiness(
    session, *, tenant_scope, selection, template_id, template_storage, replaces_document_id=None
):
    from .lifecycle_service import ManagedDocumentService

    order = await ManagedDocumentService._get_mutable_scoped_order(
        session,
        tenant_scope=tenant_scope,
        order_id=selection.order_id,
        require_mutable=True,
    )
    if order is None:
        raise ManagedDocumentNotFoundError("Заказ не найден")
    replacement_snapshot = None
    contract_source = None
    if selection.document_type == "contract" and replaces_document_id is not None:
        contract_source = await ManagedDocumentService.get_document(
            session, tenant_scope=tenant_scope, document_id=replaces_document_id,
        )
        if contract_source.order_id != selection.order_id or contract_source.doc_type != "contract":
            raise ManagedDocumentNotFoundError("Заменяемый договор не найден в заказе")
    if selection.document_type == "contract_amendment" and replaces_document_id is not None:
        from .contract_amendments import build_snapshot
        target = await ManagedDocumentService.get_document(
            session, tenant_scope=tenant_scope, document_id=replaces_document_id
        )
        if target.order_id != selection.order_id or target.doc_type != "contract_amendment":
            raise ManagedDocumentNotFoundError("Заменяемое допсоглашение не найдено в заказе")
        if target.status not in {"issued", "sent", "signed"}:
            raise ManagedDocumentConflictError("Заменить можно только действующее выпущенное соглашение")
        replacement_snapshot = await build_snapshot(session, scope=tenant_scope, selection=selection, replacing=target)
    scenario, role = resolve_template_use_case(selection)
    try:
        template, version = await select_active_native_template(
            session,
            tenant_scope=tenant_scope,
            legal_entity_id=selection.legal_entity_id,
            document_type=selection.document_type,
            template_id=template_id,
            contract_scenario=scenario,
            business_role=role,
        )
    except ManagedDocumentNotFoundError:
        if selection.document_type not in {"contract_amendment", "repair_defect_act", "retail_receipt", "warranty_certificate"} or template_id is not None:
            raise
        from .initial_templates import check_initial_template_available
        if selection.document_type == "contract_amendment":
            from modules.documents.infrastructure.renderers.contract_amendment_template import template_bytes
        elif selection.document_type == "repair_defect_act":
            from modules.documents.infrastructure.renderers.repair_defect_template import template_bytes
        else:
            from functools import partial
            from modules.documents.infrastructure.renderers.sale_templates import template_bytes as sale_template_bytes
            template_bytes = partial(sale_template_bytes, selection.document_type)

        await check_initial_template_available(
            session, scope=tenant_scope, legal_entity_id=selection.legal_entity_id,
            document_type=selection.document_type,
        )
        snapshot = replacement_snapshot or await DocumentContextBuilder.build(session, tenant_scope=tenant_scope, selection=selection)
        # First-use preflight reads the built-in form without installing or persisting a version.
        readiness = await asyncio.to_thread(
            lambda: snapshot_customer_readiness(snapshot, source=template_bytes(), document_type=selection.document_type)
        )
        return {**readiness, "template_id": None, "template_version_id": None}
    if selection.document_type == "offer" and replaces_document_id is not None:
        from .offer_snapshot import replacement_offer_snapshot, supports_offer_blocks
        if supports_offer_blocks(version):
            target = await ManagedDocumentService.get_document(session, tenant_scope=tenant_scope,
                document_id=replaces_document_id)
            if target.order_id != selection.order_id or target.doc_type != "offer":
                raise ManagedDocumentNotFoundError("Заменяемое КП не найдено в заказе")
            replacement_snapshot = await replacement_offer_snapshot(session, tenant_scope, target, selection, version)
    snapshot = replacement_snapshot or await DocumentContextBuilder.build(
        session, replacement_source=contract_source,
        tenant_scope=tenant_scope,
        selection=selection,
        template=template,
        template_version=version,
        template_storage=template_storage,
    )
    readiness = await source_customer_readiness(
        snapshot,
        template=template,
        version=version,
        template_storage=template_storage,
        document_type=selection.document_type,
        check_party_roles=True,
    )
    return {**readiness, "template_id": template.id, "template_version_id": version.id,
            "offer_terms": snapshot["meta"].get("offer_terms"),
            "proposal_version": snapshot["meta"].get("offer_proposal_version")}


async def check_saved_document_readiness(
    session, *, tenant_scope, document, template_storage, check_offer_source=True, check_party_roles=True
):
    if document.status == "discarded":
        return {"checked": False, "missing_fields": [], "can_issue": False, "issue_blocked_reason": "Черновик закрыт"}
    conflict = await check_replacement_conflict(session, tenant_scope=tenant_scope, draft=document)
    if conflict is not None:
        return {"checked": False, "missing_fields": [], "can_issue": False, "replacement_conflict": conflict}
    if check_offer_source and document.status == "draft" and document.doc_type in {"offer", "contract"}:
        try:
            await validate_draft_source_context(session, document)
        except ManagedDocumentConflictError as exc:
            return {"checked": False, "missing_fields": [], "can_issue": False, "issue_blocked_reason": str(exc)}
    if document.status != "draft":
        return {"checked": False, "missing_fields": [], "can_issue": True}
    snapshot = document.render_snapshot or {}
    verify_roles = check_party_roles and document.doc_type in PARTY_ROLE_DOCUMENT_TYPES and bool(
        (snapshot.get("meta") or {}).get("document_role_type")
    )
    if verify_roles:
        stored_source = await session.scalar(select(DocumentArtifact.id).where(
            DocumentArtifact.order_document_id == document.id,
            DocumentArtifact.tenant_id == tenant_scope.tenant_id,
            DocumentArtifact.kind == "source_docx",
        ).limit(1))
        verify_roles = stored_source is None
    if not verify_roles and not _checks_customer_fields(snapshot, document.doc_type):
        return {"checked": False, "missing_fields": [], "can_issue": True}
    template, version = await load_document_template_version(
        session, tenant_scope=tenant_scope, document=document
    )
    return await source_customer_readiness(
        document.render_snapshot or {},
        template=template,
        version=version,
        template_storage=template_storage,
        document_type=document.doc_type,
        check_party_roles=verify_roles,
    )
