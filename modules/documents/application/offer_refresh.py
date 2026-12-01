"""Preview and explicitly refresh the CRM facts behind a saved offer draft."""

import hashlib
import json

from .context_builder import DocumentContextBuilder, DocumentContextSelection
from .customer_readiness import source_customer_readiness
from .draft_mutations import ManagedDocumentDraftMutationService, domain_terms
from .draft_parameters import draft_revision, read_draft_parameters
from .errors import ManagedDocumentConflictError
from .lifecycle_service import ManagedDocumentService
from .offer_files import get_native_offer
from .offer_snapshot import initial_offer_terms, require_offer_blocks, save_offer_terms, supports_offer_blocks
from .template_selection import load_document_template_version
from modules.documents.domain.offer_terms import OfferDetails
from services.order_sales_context_version import sales_order_context_version
from services.tenant_entity_access_service import TenantEntityAccessService


def snapshot_fingerprint(snapshot):
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def offer_lines(snapshot):
    fields = ("kind", "title", "quantity", "unit", "unit_price", "amount")
    return [{name: row.get(f"line.{name}", "") for name in fields}
            for row in snapshot.get("table_rows", {}).get("lines", [])]


def offer_refresh_diff(before, after):
    def shown(snapshot):
        terms = snapshot["meta"].get("offer_terms") or {}
        return {
            **{key: value for key, value in snapshot["values"].items()
               if key.startswith(("customer.", "seller.", "order.", "proposal.", "totals."))},
            "customer_id": str(snapshot["meta"].get("customer_id") or ""),
            "lines": offer_lines(snapshot),
            "offer_details": snapshot["meta"].get("offer_details"),
            **{f"offer.{name}": block["text"] for name, block in terms.items()},
            **{f"offer.default.{name}": block["default_text"] for name, block in terms.items()
               if block["mode"] != "default"},
        }
    previous, current = shown(before), shown(after)
    return [{"field": key, "before": previous.get(key), "after": current.get(key)}
            for key in sorted(previous.keys() | current.keys()) if previous.get(key) != current.get(key)]


async def offer_refresh_candidate(session, scope, document, details, storage, *, refresh_default_terms=False):
    saved = read_draft_parameters(document)
    if document.doc_type != "offer" or document.proposal_id is None:
        raise ManagedDocumentConflictError("Для обновления выберите КП с сохранённым предложением")
    order = await ManagedDocumentService._get_mutable_scoped_order(session, tenant_scope=scope,
        order_id=document.order_id, require_mutable=True)
    customer = await TenantEntityAccessService.get_customer(
        session, order.customer_id, tenant_scope=scope,
    ) if order is not None and order.customer_id is not None else None
    if customer is None or customer.is_archived:
        raise ManagedDocumentConflictError("Выберите действующего клиента в карточке заказа")
    if details is None and saved.get("offer_details") is not None:
        details = OfferDetails.model_validate({key: saved["offer_details"][key] for key in OfferDetails.model_fields})
    scoped = document.scope_meta or {}
    template, version = await load_document_template_version(session, tenant_scope=scope, document=document)
    if details is not None or refresh_default_terms:
        require_offer_blocks(version)
    selection = DocumentContextSelection(
        order_id=document.order_id, proposal_id=document.proposal_id, document_type="offer",
        legal_entity_id=document.legal_entity_id, issue_date=document.date.date(), issue_city=saved["issue_city"],
        document_role_type=document.render_snapshot["meta"].get("document_role_type"),
        base_document_id=document.base_document_id, base_customer_contract_id=document.base_customer_contract_id,
        scope_customer_branch_id=(document.scope_customer_branch_id
            if document.render_snapshot["meta"].get("customer_id") == order.customer_id else None),
        scope_title=document.scope_title, scope_address=document.scope_address,
        scope_service_line_ids=tuple(scoped.get("service_line_ids") or ()),
        scope_service_line_quantities={int(k): v for k, v in (scoped.get("service_line_quantities") or {}).items()},
        scope_product_line_ids=tuple(scoped["product_line_ids"]) if scoped.get("product_line_ids") else None,
        business_terms=None if refresh_default_terms else domain_terms("business_terms", saved["business_terms"]),
        offer_details=details,
    )
    candidate = await DocumentContextBuilder.build(session, tenant_scope=scope, selection=selection,
        template=template, template_version=version, template_storage=storage)
    if not any(int(row["line.quantity"]) > 0 for row in candidate["table_rows"]["lines"]):
        raise ManagedDocumentConflictError("Добавьте оборудование или работы в выбранное предложение")
    if supports_offer_blocks(version):
        inherited = saved["offer_terms"] or initial_offer_terms(document.render_snapshot, legacy=True)
        if refresh_default_terms:
            defaults = candidate["meta"]["offer_terms"]
            inherited = {name: defaults[name] if block["mode"] == "default" else {
                **block, "default_text": defaults[name]["default_text"], "default_source": defaults[name]["default_source"],
            } for name, block in inherited.items()}
        save_offer_terms(candidate, inherited=inherited)
    previous_meta = document.render_snapshot["meta"]
    if previous_meta.get("connector_sales_offer") is True:
        current_version = candidate["meta"]["offer_proposal_version"]
        candidate["meta"].update(
            connector_sales_offer=True, connector_proposal_version=current_version,
            sales_order_context_version=await sales_order_context_version(session, order.id, document.proposal_id),
        )
    readiness = await source_customer_readiness(candidate, template=template, version=version,
        template_storage=storage, document_type="offer")
    candidate["meta"]["customer_readiness"] = readiness
    return candidate


async def refresh_offer_draft(session, scope, storage, *, document_id, expected_revision,
                             proposal_version, refresh_version, details=None, refresh_default_terms=False,
                             reset_editable_copy=False, commit=False):
    await get_native_offer(session, scope, document_id)
    document, artifacts = await ManagedDocumentDraftMutationService._load(session, tenant_scope=scope,
        document_id=document_id, lock=True)
    if draft_revision(document, artifacts) != expected_revision:
        raise ManagedDocumentConflictError("Черновик изменился. Снова проверьте обновляемые данные")
    candidate = await offer_refresh_candidate(session, scope, document, details, storage,
        refresh_default_terms=refresh_default_terms)
    if (candidate["meta"]["offer_proposal_version"] != proposal_version
            or snapshot_fingerprint(candidate) != refresh_version):
        raise ManagedDocumentConflictError("Данные заказа изменились. Снова проверьте обновляемые данные")
    if candidate == document.render_snapshot:
        return document
    if artifacts and not reset_editable_copy:
        raise ManagedDocumentConflictError("Подтвердите замену рабочей копии с ручными правками")
    await ManagedDocumentDraftMutationService._discard_editable_copies(session, artifacts)
    if candidate["meta"].get("customer_id") != document.render_snapshot["meta"].get("customer_id"):
        document.scope_customer_branch_id = None
    document.google_file_id = document.google_edit_url = None
    document.render_snapshot = candidate
    document.snapshot_version = candidate["schema_version"]
    session.add(document)
    if commit:
        await ManagedDocumentService._commit(session, "Не удалось обновить данные КП")
        await session.refresh(document)
    else:
        await session.flush()
    return document
