from decimal import Decimal
from types import SimpleNamespace

import pytest

from modules.documents.application.business_context import build_business_document_context
from modules.documents.application.commercial_rows import line_rows
from modules.documents.application.contract_payments import payment_profiles
from modules.documents.application.draft_mutations import domain_terms
from modules.documents.application.payment_schedule import allocate, payment_lines
from schemas_business_document_terms import BusinessDocumentTermsPayload


def _terms(**changes):
    return domain_terms(
        "business_terms",
        {
            "contract_scenario": "supply_installation",
            **payment_profiles()["supply_installation"],
            **changes,
        },
    )


def _rows():
    return [
        dict(id="product:1", title="Блок", category="equipment", amount="465.99"),
        dict(id="product:2", title="Деталь", category=None, amount="0.01"),
        dict(id="product:3", title="Крепёж", category="materials", amount="10.02"),
        dict(id="service:1", title="Работа", category="work", amount="200.00"),
    ]


def _schedule():
    return [
        dict(category="equipment", due_event="before_supply", line_ids=["product:2"]),
        dict(category="work", due_event="after_act"),
        dict(category="materials", due_event="after_supply", due_days=3),
    ]


def test_split_categories_reconcile_unknown_and_materials_without_inventing_a_deadline():
    terms = _terms(payment_schedule=_schedule())
    context = build_business_document_context(
        document_type="contract",
        terms=terms,
        lines=_rows(),
        total_amount=Decimal("676.02"),
        act_terms=None,
        order_additional_conditions=None,
    )
    assert context.values["payment.summary"] == (
        "Оборудование — 466.00 BYN до поставки; Работы — 200.00 BYN после подписания акта; "
        "Материалы — 10.02 BYN в течение 3 календарных дней после поставки"
    )
    assert context.values["payment.balance_amount"] == "210.02"
    assert context.values["payment.prepayment_amount"] == "466.00"


@pytest.mark.parametrize(
    "problem", ["duplicate", "missing", "unknown", "foreign", "overlap", "wrong_type", "empty"]
)
def test_reject_incomplete_or_duplicate_allocations(problem):
    stages = _schedule()
    if problem == "duplicate":
        stages.append(stages[0])
    elif problem == "missing":
        stages.pop()
    elif problem == "unknown":
        stages[0]["line_ids"] = []
    elif problem == "foreign":
        stages[0]["line_ids"] = ["product:20"]
    elif problem == "overlap":
        stages[1]["line_ids"] = ["product:2"]
    elif problem == "wrong_type":
        stages[0]["line_ids"].append("service:1")
    rows = _rows() if problem != "empty" else _rows()[:2] + _rows()[3:]
    with pytest.raises(ValueError):
        build_business_document_context(
            document_type="contract",
            terms=_terms(payment_schedule=stages),
            total_amount=sum(Decimal(row["amount"]) for row in rows),
            lines=rows,
            act_terms=None,
            order_additional_conditions=None,
        )


@pytest.mark.parametrize(
    "item",
    [
        {"amount": 0},
        {"amount": -1},
        {"amount": "1.001"},
        {"amount": 10, "share_percent": 100},
        {"amount": 10, "category": "work"},
        {"amount": 10, "line_ids": ["product:1"]},
    ],
)
def test_money_payload_is_exclusive_and_positive(item):
    with pytest.raises(ValueError):
        BusinessDocumentTermsPayload(
            payment_mode="fixed", payment_schedule=[dict(item, due_event="after_act")]
        )


def test_net_service_price_is_applied_once_per_unit():
    service = SimpleNamespace(
        id=1, title="Работы", service=None, description=None, price=Decimal("99.95"), cost=140, unit="шт."
    )
    services = [(service, 3)]
    rows = payment_lines([], services, line_rows([], services))
    assert rows[0]["amount"] == "299.85"
    terms = _terms(payment_schedule=[dict(category="work", due_event="after_work")])
    assert allocate(terms, Decimal("299.85"), rows).amounts == (Decimal("299.85"),)


def test_reclassification_invalidates_the_category_preview_only():
    from modules.documents.application.payment_schedule import payment_version

    before, after = _rows(), _rows()
    after[0]["category"] = "materials"
    assert payment_version("v", "category", before) != payment_version("v", "category", after)
    assert payment_version("v", "category", before) == payment_version("v", "category", reversed(before))
    assert payment_version("v", "fixed", before) == payment_version("v", "percent", after) == "v"


def test_order_history_recovers_legacy_contract_or_skips_unrecognised_fields():
    from datetime import datetime
    from modules.documents.api.managed_documents_artifacts import _contract_terms_for_revision

    row = {"payment.share_percent": "100", "payment.due_event": "после приемки", "payment.note": "По договору"}
    legacy = SimpleNamespace(doc_type="contract", date=datetime(2026, 12, 1), render_snapshot={
        "values": {"contract.scenario": "repair"}, "table_rows": {"payment_schedule": [row]},
    })
    terms = _contract_terms_for_revision(legacy)
    assert terms.payment_schedule[0].due_event == "after_acceptance"
    assert terms.payment_schedule[0].note == "По договору"
    row["payment.due_event"] = "индивидуальное условие"
    assert _contract_terms_for_revision(legacy) is None
