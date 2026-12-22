import hashlib
from io import BytesIO

from docx import Document

from modules.documents.application import repair_contract_warranty as warranty


def guarded_section(paragraphs):
    doc = Document()
    for text in ["{{#if warranty.work.present}}", *paragraphs, "{{/if warranty.work.present}}"]:
        doc.add_paragraph(text)
    output = BytesIO()
    doc.save(output)
    return output.getvalue()


def test_reviewed_literal_section_requires_exact_match(monkeypatch):
    original = ["Гарантия {{ warranty.work.months }} мес. Условия согласованы. {{ warranty.work.terms }}"]
    digest = hashlib.sha256("\n".join(original).encode()).hexdigest()
    monkeypatch.setitem(warranty.REVIEWED_SECTIONS, digest, "")
    assert warranty.repair_warranty_projection(guarded_section(original)) == ("warranty.work.terms", "")
    amended = [original[0].replace("согласованы.", "уточнены.")]
    assert warranty.repair_warranty_projection(guarded_section(amended)) is None


def test_new_template_explicitly_selects_separate_standard_and_additional_fields():
    fields = ["{{ warranty.work.months }} мес.", "{{ warranty.repair.standard }}", "{{ warranty.work.terms }}"]
    assert warranty.repair_warranty_projection(guarded_section(fields)) == (
        "warranty.repair.standard", warranty.FULL_STANDARD,
    )
    assert warranty.repair_warranty_projection(guarded_section(fields[:-1])) is None

def test_cached_repair_template_block_survives_customer_advisories():
    from types import SimpleNamespace
    from modules.documents.api.managed_documents_artifacts import _cached_customer_readiness

    readiness = {"checked": True, "can_issue": False, "issue_blocked_reason": warranty.CHECK_TEMPLATE,
                 "missing_fields": [{"field": "customer.full_name", "label": "Заказчик", "critical": False}]}
    doc = SimpleNamespace(doc_type="contract", render_snapshot={"meta": {"customer_readiness": readiness}})
    assert _cached_customer_readiness(doc).model_dump() == readiness
