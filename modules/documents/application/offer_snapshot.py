"""Freeze offer terms and their template projections in a managed document snapshot."""

from copy import deepcopy
from hashlib import sha256
import json

from modules.documents.domain.offer_terms import OFFER_BLOCKS
from .errors import ManagedDocumentConflictError


def offer_customer_version(customer) -> str:
    """Fingerprint the customer details used in a commercial offer."""
    fields = (
        "id", "type", "is_archived", "name", "full_legal_name", "phone", "email",
        "inn", "city", "legal_address", "actual_address", "bank_name", "iban",
        "bic", "signing_mode", "signer_position", "signer_name", "acting_basis",
    )
    serialized = json.dumps([getattr(customer, name, None) for name in fields], default=str)
    return sha256(serialized.encode()).hexdigest()


def supports_offer_blocks(version) -> bool:
    schema = (version.placeholder_schema or {}) if version is not None else {}
    return (
        {"offer.line_title", "offer.equipment", *(f"offer.{name}" for name in OFFER_BLOCKS)}
        <= set(schema.get("fields", ()))
        and {"offer.has_equipment", *(f"offer.has_{name}" for name in OFFER_BLOCKS)}
        <= set(schema.get("conditions", ()))
    )


def require_offer_blocks(version):
    if not supports_offer_blocks(version):
        raise ManagedDocumentConflictError(
            "Выберите активный шаблон КП с редактируемыми блоками условий"
        )


def _sentence(label, text):
    return f"{label}: {text.rstrip('.')}." if text else None


def _composition(snapshot):
    return {line.get("line.kind") for line in snapshot["table_rows"].get("lines", [])}


def initial_offer_terms(snapshot, *, legacy=False, scenario_defaults=True):
    values = snapshot["values"]
    kinds = _composition(snapshot)
    payment = _sentence(OFFER_BLOCKS["payment"], values.get("payment.summary"))
    source = "saved_snapshot" if legacy else "saved_commercial_terms"
    payment_source = source if payment else None
    if not payment and not legacy and scenario_defaults:
        payment = (
            "Условия оплаты: 100% предоплата до начала выполнения работ."
            if kinds == {"service"}
            else "Условия оплаты: 100% предоплата до поставки оборудования."
        )
        payment_source = "scenario"
    texts = {
        "payment": payment,
        "performance": _sentence(OFFER_BLOCKS["performance"],
            f"до {values['contract.performance_deadline']}" if "service" in kinds and values.get("contract.performance_deadline") else None),
        "delivery": _sentence("Срок поставки",
            f"до {values['contract.delivery_deadline']}" if "product" in kinds and values.get("contract.delivery_deadline") else None),
        "special": values.get("contract.additional_conditions") or None,
        "introduction": (_sentence("Предмет предложения", values.get("contract.subject"))
            if not legacy else (f"Предмет предложения: {values['contract.subject']}" if values.get("contract.subject") else None)),
    }
    return {name: {
        "mode": "default",
        "text": body,
        "default_text": body,
        "source": (payment_source if name == "payment" else source) if body else None,
        "default_source": (payment_source if name == "payment" else source) if body else None,
    } for name, body in texts.items()}


def save_offer_terms(snapshot, *, patch=None, inherited=None, legacy=False, scenario_defaults=True, profile=None, reused_blocks=None):
    meta = snapshot["meta"]
    terms = deepcopy(inherited or meta.get("offer_terms"))
    if terms is None:
        terms = initial_offer_terms(snapshot, legacy=legacy, scenario_defaults=scenario_defaults)
    if patch and patch.inherit_document_id:
        if reused_blocks is None:
            raise ManagedDocumentConflictError("Источник условий можно выбрать только при создании самостоятельного КП")
        for name, block in reused_blocks.items():
            terms[name].update(mode=block["mode"], text=block["text"], source=block["source"],
                profile_key=block.get("profile_key"), profile_label=block.get("profile_label"),
                inherited_document_id=patch.inherit_document_id)
    if patch is not None and "profile_key" in patch.model_fields_set:
        # Start a new selection from the draft's frozen defaults. Preserve edits and
        # inherited wording even when its original source was another offer's profile.
        for block in terms.values():
            if block["mode"] == "custom" and block["source"] == "profile" and block.get("inherited_document_id") is None:
                block.update(mode="default", text=block["default_text"], source=block["default_source"])
                block.pop("profile_key", None)
                block.pop("profile_label", None)
    if profile is not None:
        for name, text in profile.blocks.items():
            block = terms[name]
            if (block["mode"] == "default" and block["source"] in {None, "scenario"}
                    and block.get("inherited_document_id") is None):
                block.update(mode="custom", text=text, source="profile",
                    profile_key=profile.key, profile_label=profile.label)
    if patch is not None:
        if patch.profile_key and profile is None:
            raise ValueError("Не удалось проверить выбранный набор условий")
        for name, edit in patch.model_dump(exclude_unset=True, exclude={"profile_key", "inherit_document_id"}).items():
            block = terms[name]
            block.pop("inherited_document_id", None)
            block.pop("profile_key", None)
            block.pop("profile_label", None)
            mode = edit["mode"]
            block.update(mode=mode, text=edit.get("text"), source="operator")
            if mode == "default":
                block.update(text=block["default_text"], source=block["default_source"])
    meta["offer_terms"] = terms
    values = snapshot["values"]
    conditions = snapshot["conditions"]
    for name, block in terms.items():
        values[f"offer.{name}"] = block["text"] or ""
        conditions[f"offer.has_{name}"] = bool(block["text"])
    # Compatibility projection. The block is the sole editable payment text.
    payment = terms["payment"]
    values["payment.summary"] = (payment["text"] or "").removeprefix("Условия оплаты: ").removesuffix(".")
    previous_payment = meta.get("offer_default_payment_projection")
    if previous_payment is None:
        previous_payment = {
            "conditions": {key: value for key, value in conditions.items() if key.startswith("payment.")},
            "rows": snapshot["table_rows"].get("payment_schedule", []),
            "amounts": {key: values.get(key, "") for key in ("payment.prepayment_amount", "payment.balance_amount")},
        }
        meta["offer_default_payment_projection"] = previous_payment
    if payment["mode"] != "default":
        conditions.update({name: False for name in conditions if name.startswith("payment.")})
        snapshot["table_rows"]["payment_schedule"] = []
        values["payment.prepayment_amount"] = values["payment.balance_amount"] = ""
    else:
        conditions.update(previous_payment["conditions"])
        snapshot["table_rows"]["payment_schedule"] = previous_payment["rows"]
        values.update(previous_payment["amounts"])
    kinds = _composition(snapshot)
    values["offer.line_title"] = (
        "Наименование работ и услуг" if kinds == {"service"}
        else "Наименование товаров, работ и услуг" if kinds == {"product", "service"}
        else "Наименование товара"
    )
    equipment = meta.get("offer_details") or {}
    units = [" ".join(filter(None, [unit.get("brand"), unit.get("model"),
        f"сер. № {unit['serial']}" if unit.get("serial") else None])) for unit in equipment.get("equipment", [])]
    description = "\n".join(filter(None, [equipment.get("equipment_description"), *units]))
    values["offer.equipment"] = f"Оборудование: {description}" if description else ""
    conditions["offer.has_equipment"] = bool(description)


async def freeze_offer_details(session, *, tenant_scope, order, details):
    from modules.documents.domain import ConsumerDocumentTerms
    from .consumer_equipment import resolve_linked_equipment

    facts = details.model_dump()
    facts["equipment"] = []
    for equipment_id in details.equipment_ids:
        unit = await resolve_linked_equipment(session, tenant_scope=tenant_scope,
            order=order, terms=ConsumerDocumentTerms(equipment_id=equipment_id))
        facts["equipment"].append({"id": equipment_id, "brand": unit.equipment_brand,
            "model": unit.equipment_model, "serial": unit.equipment_serial})
    return facts


async def replacement_offer_snapshot(session, scope, source, selection, version):
    if not source.render_snapshot or source.legal_entity_id != selection.legal_entity_id:
        raise ManagedDocumentConflictError("Исправление КП требует сохранённого снимка и того же продавца")
    if selection.proposal_id is not None and selection.proposal_id != source.proposal_id:
        raise ManagedDocumentConflictError("Исправление КП наследует предложение исходной редакции")
    snapshot = deepcopy(source.render_snapshot)
    for block in (snapshot["meta"].get("offer_terms") or {}).values():
        if block["source"] == "profile" and block.get("inherited_document_id") is None:
            block["inherited_document_id"] = source.id
    values = snapshot["values"]
    for key in ("internal_reference", "official_series", "official_number", "official_full_number"):
        values[f"document.{key}"] = ""
    values["document.issued_on"] = selection.issue_date.strftime("%d.%m.%Y")
    if selection.issue_city is not None:
        values["document.issue_city"] = selection.issue_city
    snapshot["meta"]["issue_city"] = values.get("document.issue_city", "")
    snapshot["meta"].pop("customer_readiness", None)
    if selection.offer_terms is not None or snapshot["meta"].get("offer_terms") is not None:
        require_offer_blocks(version)
    if supports_offer_blocks(version):
        profile = None
        if selection.offer_terms and selection.offer_terms.profile_key:
            from .offer_term_profiles import issuer_offer_term_catalog, selected_profile
            catalog = await issuer_offer_term_catalog(session, scope, source.legal_entity_id)
            profile = selected_profile(catalog, selection.offer_terms.profile_key)
        save_offer_terms(snapshot, patch=selection.offer_terms, legacy=True, profile=profile)
    return snapshot
