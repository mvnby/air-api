from sqlmodel import select

from models import DocumentLegalEntity, OrderDocument
from modules.documents.domain.offer_term_profiles import offer_term_catalog
from .errors import ManagedDocumentNotFoundError, ManagedDocumentConflictError


async def issuer_offer_term_catalog(session, scope, legal_entity_id):
    issuer = await session.scalar(select(DocumentLegalEntity).where(
        DocumentLegalEntity.tenant_id == scope.tenant_id,
        DocumentLegalEntity.id == legal_entity_id,
        DocumentLegalEntity.status == "active",
    ))
    if issuer is None:
        raise ManagedDocumentNotFoundError("Действующий эмитент не найден")
    return offer_term_catalog(issuer.requisites)


def selected_profile(catalog, key):
    profile = next((entry for entry in catalog.profiles if entry.key == key), None)
    if profile is None:
        raise ManagedDocumentConflictError("Набор условий изменился или недоступен. Обновите список и выберите набор заново")
    return profile


async def cancelled_offer_blocks(session, scope, selection, version, snapshot):
    """Copy explicit wording only, after checking the exact source and commercial context."""
    source_id = selection.offer_terms.inherit_document_id
    meta = snapshot["meta"]
    source = await session.scalar(select(OrderDocument).where(
        OrderDocument.id == source_id, OrderDocument.tenant_id == scope.tenant_id,
        OrderDocument.order_id == selection.order_id, OrderDocument.doc_type == "offer",
        OrderDocument.status == "void", OrderDocument.legal_entity_id == selection.legal_entity_id,
        OrderDocument.proposal_id == meta["proposal_id"], OrderDocument.template_version_id == version.id,
        OrderDocument.base_document_id == meta["base_document_id"],
        OrderDocument.base_customer_contract_id == meta["base_customer_contract_id"],
        OrderDocument.scope_customer_branch_id == selection.scope_customer_branch_id,
    ))
    incompatible = "Выберите аннулированное КП того же заказа, варианта, объекта, сторон и версии шаблона или начните без наследования"
    if source is None:
        raise ManagedDocumentConflictError(incompatible)
    old = source.render_snapshot or {}
    previous = old.get("meta", {})
    scoped = source.scope_meta or {}
    same_scope = (
        not any(scoped.get(k) for k in ("service_line_ids", "product_line_ids", "site_ids"))
        and not selection.scope_service_line_ids and not selection.scope_product_line_ids
        and not selection.scope_service_line_quantities and not selection.scope_product_line_quantities
        and meta["customer_id"] is not None
        and all(previous.get(key) == meta[key] for key in ("customer_id", "document_role_type", "business_role"))
        and all(old.get("values", {}).get(key) == snapshot["values"].get(key)
                for key in ("order.object_title", "order.object_address"))
    )
    if not same_scope or not previous.get("offer_terms"):
        raise ManagedDocumentConflictError(incompatible)
    return {key: block for key, block in previous["offer_terms"].items()
            if block.get("mode") in {"custom", "hidden"}}
