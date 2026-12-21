"""Factual customer details used by document readiness and invoice conditions."""

import re

from .party import INDIVIDUAL_ENTREPRENEUR, ORGANIZATION


def customer_fact_present(value: object) -> bool:
    text = str(value or "").strip()
    return bool(text) and not (
        re.fullmatch(r"[\s_.‐‑‒–—―−-]+(?:\s*\([^()]*\))?", text)
        or re.fullmatch(r"\{\{[^{}]*\}\}", text)
    )


def invoice_buyer_conditions(
    *, business_role: str | None, entity_type: str, legal_address: str | None,
    bank_name: str, iban: str, bic: str,
) -> dict[str, bool]:
    optional = business_role == "payment_request" and entity_type in {
        ORGANIZATION, INDIVIDUAL_ENTREPRENEUR,
    }
    return {
        "invoice.itemize_buyer": optional,
        "invoice.use_standard_buyer": not optional,
        "invoice.has_buyer_legal_address": optional and customer_fact_present(legal_address),
        "invoice.has_buyer_bank_name": optional and customer_fact_present(bank_name),
        "invoice.has_buyer_iban": optional and customer_fact_present(iban),
        "invoice.has_buyer_bic": optional and customer_fact_present(bic),
    }
