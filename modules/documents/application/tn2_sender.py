"""Resolve TN-2 defaults when saving a draft, never when printing an issued copy."""

from modules.documents.domain.party import INDIVIDUAL_ENTREPRENEUR
from modules.documents.domain.tn2_sender import personal_name
from modules.documents.domain.transport_terms import TN2Sender

from .tn2_stock import is_stock_v2
from .tn2_values import validate_tn2_vat


def snapshot_personal_name(snapshot: dict) -> str | None:
    if "tn2_personal_name" in snapshot.get("meta", {}):
        return snapshot["meta"]["tn2_personal_name"]
    # On a legacy draft the legal name may only be a copy of the display label.
    values = snapshot["values"]
    if not snapshot.get("conditions", {}).get("seller.is_individual_entrepreneur"):
        return None
    legal, display = values.get("seller.legal_name"), values.get("seller.display_name")
    return personal_name(
        INDIVIDUAL_ENTREPRENEUR, legal if legal != display else None, display,
        values.get("seller.signer_name"), values.get("seller.signing_mode"),
    )


def configure_tn2(snapshot: dict, version) -> None:
    schema = getattr(version, "placeholder_schema", None) or {}
    enabled = is_stock_v2("tn2", schema)
    meta = snapshot["meta"]
    meta["tn2_print_enabled"] = enabled
    parameters = meta.setdefault("draft_parameters", {})
    transport = parameters.get("transport_terms") or {}
    parameters["transport_terms"] = transport
    if not transport.get("tn2_sender") and snapshot_personal_name(snapshot) is not None:
        transport["tn2_sender"] = TN2Sender(
            legal_entity_id=meta["legal_entity_id"],
            personally=True,
        ).model_dump()
    apply_tn2_sender(snapshot, transport)


def apply_tn2_sender(snapshot: dict, transport: dict) -> None:
    meta, values = snapshot["meta"], snapshot["values"]
    sender = transport.get("tn2_sender") or {}
    name = snapshot_personal_name(snapshot)
    if sender:
        if sender["legal_entity_id"] != meta["legal_entity_id"]:
            raise ValueError("Отправитель ТН-2 изменился. Проверьте строки отпуска и сдачи товара")
        if name is None:
            raise ValueError("Личный отпуск доступен только для отправителя-ИП")
    for role in ("authorized", "handed"):
        for field, default in (("position", "—"), ("name", name)):
            key = f"{role}_{field}"
            manual = sender.get(key)
            fallback = default if sender.get("personally") else ""
            values[f"waybill.{key}"] = manual if manual is not None else fallback
    values["waybill.vat_rate"] = transport.get("tn2_vat_rate") or ""
    if meta.get("tn2_print_enabled"):
        values["waybill.tn2_stock_v2"] = ""
        validate_tn2_vat(snapshot)
