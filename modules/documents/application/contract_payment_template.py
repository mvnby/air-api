"""Check the active clauses of a contract before rendering selected payment terms."""

import re
from collections.abc import Mapping

from .payment_schedule import has_contract_payment_selection

CHECK_FUNDING = (
    "Эта редакция договора не позволяет указать источник финансирования. "
    "Замените фиксированную строку источника средств одним полем {{ contract.funding_source }} "
    "в проверочной редакции и выберите её после согласования."
)
CHECK_PAYMENT = (
    "Выбранная редакция договора не поддерживает эти условия оплаты. "
    "Оставьте один блок {{ payment.summary }} или полную таблицу payment_schedule. "
    "Уберите фиксированные условия оплаты и подтверждения получения аванса."
)
# Inspect literal template text only. Never rewrite a negotiated note or an edited DOCX.
_FIXED_FUNDING = re.compile(
    r"\b(?:собственн\w+\s+средств\w*|средств\w*\s+(?:республиканского|местного)\s+бюджета)\b",
    re.I,
)
_FIXED_PAYMENT = re.compile(
    r"\b(?:полн(?:ая|ой|ую)|стопроцентн(?:ая|ой|ую)|100\s*%-?\w*)\s+предоплат\w*"
    r"|\bпредоплат\w*\s+(?:в\s+размере\s+)?100\s*%"
    r"|\b(?:аванс|предоплата)\s+(?:уже\s+)?(?:получен|внес[её]н|уплачен)\w*"
    r"|\b(?:получил|получен|внес[её]н|уплачен)\w*\s+(?:аванс|предоплат\w*)\b",
    re.I,
)


def payment_template_conflict(
    snapshot: dict, counts: Mapping[str, int], paragraphs: tuple[str, ...]
) -> str | None:
    terms = ((snapshot.get("meta") or {}).get("draft_parameters") or {}).get("business_terms") or {}
    funding = snapshot["values"].get("contract.funding_source")
    schedule = terms.get("payment_schedule") or []
    mode = terms.get("payment_mode") or "percent"
    if not funding and not has_contract_payment_selection(terms):
        return None  # Historical percent schedules retain their original rendering contract.
    text = " ".join(paragraphs)
    if funding and (counts.get("contract.funding_source") != 1 or _FIXED_FUNDING.search(text)):
        return CHECK_FUNDING
    if (
        _FIXED_PAYMENT.search(text)
        or counts.get("payment.summary", 0) + counts.get("payment_schedule", 0) != 1
        or "payment.prepayment_amount" in counts
        or "payment.balance_amount" in counts
    ):
        return CHECK_PAYMENT
    if counts.get("payment_schedule"):
        required = {"payment.due_event", "payment.share_percent" if mode == "percent" else "payment.amount"}
        if mode == "category":
            required.add("payment.category")
        if any(row.get("note") for row in schedule):
            required.add("payment.note")
        if any(counts.get(field) != 1 for field in required) or (mode != "percent" and "payment.share_percent" in counts):
            return CHECK_PAYMENT
    return None
