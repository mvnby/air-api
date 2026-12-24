"""Synthetic source only. No issuer's or customer's documents are needed."""

from copy import deepcopy
from decimal import Decimal
from io import BytesIO
import shutil
import subprocess
from types import SimpleNamespace

from docx import Document
from pypdf import PdfReader
import pytest

from modules.documents.application.artifact_helpers import build_render_inputs
from modules.documents.application.business_context import build_business_document_context
from modules.documents.application.customer_readiness import require_issue_readiness, snapshot_customer_readiness
from modules.documents.application.draft_parameters import json_terms
from modules.documents.application.editable_draft import render_editable_draft
from modules.documents.application.errors import ManagedDocumentConflictError
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from modules.documents.domain.business_terms import BusinessDocumentTerms, PaymentScheduleItem
from modules.documents.infrastructure.renderers import NativeDocxRenderer
from scripts.prepare_contract_payment_template import revise_contract_form

OWN = "собственные средства заказчика"
PREPAY = "полная предоплата до начала работ"


def _source(*paragraphs):
    document = Document()
    document.styles["Normal"].font.name = "Liberation Serif"
    document.add_paragraph("Плательщик — {{ customer.full_name }}")
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def _review_source():
    legacy = _source(f"Источник финансирования — {OWN}.", f"Оплата — {PREPAY}.")
    doc = Document(BytesIO(legacy))
    paragraph = doc.paragraphs[1]
    paragraph.runs[0].text = "Источник финансирования — собственные"
    paragraph.add_run(" средства заказчика.").bold = True
    content = BytesIO()
    doc.save(content)
    return revise_contract_form(content.getvalue(), funding=OWN, payment=PREPAY)


def _inputs(snapshot, source):
    schema = discover_native_placeholder_contract(source).as_persisted_schema()
    return dict(
        template=SimpleNamespace(id=1, doc_type="contract"),
        version=SimpleNamespace(version=2, source_filename="review.docx", placeholder_schema=schema),
        snapshot=snapshot,
        source=source,
    )


def _render(snapshot, source):
    original = deepcopy(snapshot)
    rendered = NativeDocxRenderer().render(*build_render_inputs(**_inputs(snapshot, source)))
    assert snapshot == original
    return rendered.content


def _text(content):
    return " ".join(p.text for p in Document(BytesIO(content)).paragraphs)


@pytest.mark.parametrize("old_clause", [
    f"Источник — {OWN}.",
    "{{ contract.funding_source }} Аванс получен в сумме {{ payment.prepayment_amount }}.",
    "{{ contract.funding_source }} {{ payment.summary }}",
    "{{ contract.funding_source }} Полная предоплата до начала работ.",
    "{{#if payment.is_full_prepayment}}{{ contract.funding_source }}{{/if payment.is_full_prepayment}}",
])
def test_preflight_guards_issue_and_editor_before_creating_a_contradictory_copy(old_clause):
    snapshot = {
        "values": {"contract.funding_source": "средства республиканского бюджета"},
        "conditions": {"payment.is_full_prepayment": False},
    }
    source = _source(old_clause, "{{ payment.summary }}")
    readiness = snapshot_customer_readiness(snapshot, source=source, document_type="contract")
    assert not readiness["can_issue"]
    with pytest.raises(ManagedDocumentConflictError, match="редакция договора"):
        require_issue_readiness(readiness)
    with pytest.raises(ManagedDocumentConflictError, match="редакция договора"):
        render_editable_draft(**_inputs(snapshot, source))


def test_legacy_snapshot_and_template_still_render_without_opt_in():
    snapshot = {"values": {"payment.summary": "100% до начала работ"}, "conditions": {}}
    legacy = _source(OWN, "{{ payment.summary }}")
    assert OWN in _text(_render(snapshot, legacy))
    revised = _text(_render(snapshot, _review_source()))
    assert "Источник" not in revised
    assert "100% до начала работ" in revised
    with pytest.raises(ValueError, match="одно точное совпадение"):
        revise_contract_form(_source(OWN, OWN), funding=OWN)


def _snapshot(kind, days):
    if kind in {"fixed", "category"}:
        amounts = ({"amount": Decimal("466")}, {"amount": Decimal("200")}) if kind == "fixed" else (
            {"category": "equipment"}, {"category": "work"},
        )
        terms = BusinessDocumentTerms(
            contract_scenario="supply_installation", payment_mode=kind,
            payment_schedule=(
                PaymentScheduleItem(None, "before_supply", **amounts[0]),
                PaymentScheduleItem(None, "after_act", days, "working", note="По акту приёмки", **amounts[1]),
            ),
        )
    else:
        terms = BusinessDocumentTerms(
            contract_scenario="repair", funding_source=kind,
            funding_text="целевые поступления" if kind == "manual" else None,
            payment_schedule=(PaymentScheduleItem(
                Decimal("100"), "before_work" if kind == "own" else "after_act", days, "working",
            ),),
        )
    context = build_business_document_context(
        document_type="contract", terms=terms, act_terms=None,
        order_additional_conditions=None, total_amount=Decimal("666"),
        lines=[
            dict(id="product:1", category="equipment", amount="466.00", title="Оборудование"),
            dict(id="service:2", category="work", amount="200.00", title="Монтаж"),
        ],
    )
    return {
        "values": {**context.values, "customer.full_name": "ООО Пример"},
        "conditions": context.conditions,
        "table_rows": context.table_rows,
        "meta": {"draft_parameters": {"business_terms": json_terms(terms)}},
    }


def _pdf_text(tmp_path, content):
    path = tmp_path / "example.docx"
    path.write_bytes(content)
    subprocess.run(
        ["soffice", "-env:UserInstallation=" + (tmp_path / "profile").as_uri(),
         "--headless", "--convert-to", "pdf", "--outdir", str(tmp_path), str(path)],
        check=True, timeout=60, capture_output=True,
    )
    pdf = PdfReader(path.with_suffix(".pdf"))
    return " ".join(page.extract_text() for page in pdf.pages)


@pytest.mark.parametrize("output", [
    "docx", pytest.param("pdf", marks=pytest.mark.skipif(not shutil.which("soffice"), reason="LibreOffice required")),
])
@pytest.mark.parametrize("kind,days", [
    ("republican_budget", 5), ("own", None), ("manual", None),
    ("fixed", 5), ("category", None), ("category", 5),
])
def test_contract_printed_terms_and_unchanged_payer(output, kind, days, tmp_path):
    snapshot = _snapshot(kind, days)
    content = _render(snapshot, _review_source())
    text = " ".join((_text(content) if output == "docx" else _pdf_text(tmp_path, content)).split())
    assert text.count("ООО Пример") == 1
    assert text.count(snapshot["values"]["payment.summary"]) == 1
    assert "аванс получен" not in text.lower()
    if kind == "own":
        assert OWN in text and "до начала работ" in text
        return
    assert OWN not in text and "до начала работ" not in text
    assert "после подписания акта" in text
    assert ("5 рабочих дней" in text) == bool(days)
    if kind in {"category", "fixed"}:
        assert "%" not in text and "до поставки" in text
        assert "466.00" in text and "200.00" in text
        assert text.count("По акту приёмки") == 1
        if kind == "category":
            assert "оборудование" in text.lower() and "работы" in text.lower()
    else:
        expected = "республиканского бюджета" if kind == "republican_budget" else "целевые поступления"
        assert text.count(expected) == 1


def test_table_prints_each_category_once_and_cannot_drop_the_note_or_repeat_summary():
    snapshot = _snapshot("category", 5)
    document = Document()
    table = document.add_table(rows=1, cols=4)
    for cell, field in zip(table.rows[0].cells, ("category", "amount", "due_event", "note"), strict=True):
        cell.text = "{{ payment." + field + " }}"
    table.cell(0, 0).paragraphs[0].add_run("{{ payment_schedule }}")

    def render():
        output = BytesIO()
        document.save(output)
        return Document(BytesIO(_render(snapshot, output.getvalue())))

    rows = [[cell.text for cell in row.cells] for row in render().tables[0].rows]
    assert rows == [
        ["Оборудование", "466.00", "до поставки", ""],
        ["Работы", "200.00", "в течение 5 рабочих дней после подписания акта", "По акту приёмки"],
    ]
    table.cell(0, 3).text = ""
    with pytest.raises(ManagedDocumentConflictError, match="payment.summary"):
        render()
    table.cell(0, 3).text = "{{ payment.note }}"
    document.add_paragraph("{{ payment.summary }}")
    with pytest.raises(ManagedDocumentConflictError, match="payment.summary"):
        render()
