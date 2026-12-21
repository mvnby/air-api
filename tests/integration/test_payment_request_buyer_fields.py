from copy import deepcopy
from datetime import date
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from docx import Document

from models import Customer
from models.tenancy import TenantScope
from modules.documents.application.artifact_helpers import build_render_inputs
from modules.documents.application.context_builder import DocumentContextBuilder, DocumentContextSelection
from modules.documents.application.editable_draft import render_editable_draft
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from modules.documents.domain import BusinessDocumentTerms, PaymentScheduleItem
from modules.documents.infrastructure.renderers import NativeDocxRenderer
from scripts.prepare_b2b_payment_request_template import revise_body
from tests.integration.test_document_context_builder import _seed_order


def invoice_source(*, revised):
    doc = Document()
    doc.add_paragraph("Продавец: {{ seller.legal_name }}")
    payer = doc.add_paragraph("Плательщик: {{ customer.full_name }}, ")
    payer.add_run("{{ customer.legal_address }}")
    unp = doc.add_paragraph("УНП:")
    unp.add_run(" {{ customer.unp }}").add_break()
    unp.add_run("IBAN")
    unp.add_run(": {{ customer.iban }}, {{ customer.bank_name }}")
    bic = doc.add_paragraph("BIC")
    bic.add_run(": {{ customer.bic }}")
    bic.add_run("\t\n")
    doc.add_paragraph("Условия оплаты: {{ payment.summary }}.")
    raw = BytesIO()
    doc.save(raw)
    if not revised:
        return raw.getvalue()
    result = BytesIO()
    with ZipFile(raw) as source, ZipFile(result, "w") as target:
        for info in source.infolist():
            content = source.read(info)
            if info.filename == "word/document.xml":
                content = revise_body(content)
            target.writestr(info, content)
    return result.getvalue()


def render(source, snapshot, *, google=False, doc_type="invoice"):
    template = SimpleNamespace(id=1, doc_type=doc_type)
    schema = discover_native_placeholder_contract(source).as_persisted_schema()
    version = SimpleNamespace(version=1, source_filename="fixture.docx", placeholder_schema=schema)
    inputs = dict(template=template, version=version, source=source, snapshot=snapshot)
    if google:
        content = render_editable_draft(**inputs)
    else:
        content = NativeDocxRenderer().render(*build_render_inputs(**inputs)).content
    return [p.text for p in Document(BytesIO(content)).paragraphs]


@pytest.mark.asyncio
async def test_payment_request_buyer_lines_from_frozen_card(db):
    order, issuer, _, _ = await _seed_order(db)
    customer = await db.get(Customer, order.customer_id)
    customer.actual_address = "Фактический адрес для доставки"
    data = {"legal_address": "Учебная улица, 7", "bank_name": "Банк Макет", "iban": "BY00TEST", "bic": "TESTBIC"}
    source = invoice_source(revised=True)
    original = invoice_source(revised=False)
    scope = TenantScope(tenant_id=1, storefront_id=1, is_system=True)
    for chosen, missing in [
        ([], ""), (["legal_address"], ""), (["bank_name"], ""), (["iban"], ""),
        (["bic"], ""), (list(data), ""), ([], "  \t"), ([], "____ (поле клиента)"),
        (["bic"], "—"), (["bank_name"], "{{ старое_поле }}"),
    ]:
        for field, value in data.items():
            setattr(customer, field, value if field in chosen else missing)
        await db.flush()
        for role in ("payment_request", "offer"):
            snapshot = await DocumentContextBuilder.build(
                db, tenant_scope=scope, selection=DocumentContextSelection(
                    order_id=order.id, legal_entity_id=issuer.id, document_type="invoice",
                    business_role=role, issue_date=date(2026, 1, 1),
                ),
            )
            before = deepcopy(snapshot)
            previous = render(original, snapshot)
            expected = previous
            if role == "payment_request":
                payer = previous[1].split(": ", 1)[0] + ": " + customer.full_legal_name
                if "legal_address" in chosen:
                    payer += ", " + data["legal_address"]
                expected = [previous[0], payer, "УНП: " + customer.inn]
                for key, label in (("iban", "IBAN"), ("bank_name", "Банк"), ("bic", "BIC")):
                    if key in chosen:
                        expected.append(f"{label}: {data[key]}")
                expected.append(previous[-1])
            assert render(source, snapshot) == expected
            assert render(source, snapshot, google=True) == expected
            assert snapshot == before
            historical = deepcopy(snapshot)
            historical["conditions"] = {k: v for k, v in historical["conditions"].items() if not k.startswith("invoice.")}
            assert render(original, historical) == previous


@pytest.mark.parametrize("entity,uses_optional_fields", [
    ("organization", True), ("individual_entrepreneur", True), ("individual", False),
])
def test_only_business_buyers_use_optional_requisites(entity, uses_optional_fields):
    from modules.documents.domain.customer_facts import invoice_buyer_conditions

    flags = invoice_buyer_conditions(
        business_role="payment_request", entity_type=entity, legal_address=None,
        bank_name="Банк Макет", iban="", bic="",
    )
    assert flags["invoice.has_buyer_bank_name"] is uses_optional_fields
    assert flags["invoice.use_standard_buyer"] is (not uses_optional_fields)


@pytest.mark.asyncio
async def test_actual_address_preserves_legacy_contract_and_invoice_offer(db):
    order, issuer, _, _ = await _seed_order(db)
    customer = await db.get(Customer, order.customer_id)
    customer.legal_address = None
    customer.actual_address = "Учебный адрес доставки"
    await db.flush()

    paragraph = Document()
    paragraph.add_paragraph("Адрес: {{ customer.legal_address }}")
    output = BytesIO()
    paragraph.save(output)
    for kind, role in (("contract", None), ("invoice", "offer"), ("invoice", "payment_request")):
        snapshot = await DocumentContextBuilder.build(
            db, tenant_scope=TenantScope(tenant_id=1, storefront_id=1, is_system=True),
            selection=DocumentContextSelection(
                order_id=order.id, legal_entity_id=issuer.id, document_type=kind,
                business_role=role, issue_date=date(2026, 1, 1),
                business_terms=BusinessDocumentTerms(
                    contract_scenario="supply",
                    payment_schedule=(PaymentScheduleItem(Decimal("100"), "before_supply"),),
                ) if kind == "contract" else None,
            ),
        )
        if kind == "contract":
            printed = render(output.getvalue(), snapshot, doc_type=kind)
            assert printed == ["Адрес: Учебный адрес доставки"]
        else:
            printed = render(invoice_source(revised=True), snapshot)
            assert (customer.actual_address in printed[1]) is (role == "offer")


@pytest.mark.asyncio
async def test_invoice_conditions_rejected_on_contract_upload(db, tmp_path):
    from modules.documents.application.template_versions import (
        NativeTemplateVersionService, TemplateVersionError,
    )
    from modules.documents.infrastructure.template_source_storage import PrivateTemplateSourceStorage
    from services.private_attachment_storage_service import LocalPrivateAttachmentStorage

    _, issuer, _, _ = await _seed_order(db)
    scope = TenantScope(tenant_id=1, storefront_id=1, is_system=True)
    source = invoice_source(revised=True)
    contract = discover_native_placeholder_contract(source)
    storage = PrivateTemplateSourceStorage(LocalPrivateAttachmentStorage(tmp_path / "private"))

    async def upload(kind):
        template = await NativeTemplateVersionService.create_template(
            db, tenant_scope=scope, legal_entity_id=issuer.id, name=kind, doc_type=kind,
        )
        return await NativeTemplateVersionService.upload_native_docx_version(
            db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id,
            filename="invoice.docx", content=source, placeholder_contract=contract, storage=storage,
        )

    with pytest.raises(TemplateVersionError, match="invoice"):
        await upload("contract")
    assert not (tmp_path / "private").exists()
    version = await upload("invoice")
    assert "invoice.itemize_buyer" in version.placeholder_schema["conditions"]


@pytest.mark.asyncio
async def test_individual_template_audit_preview_prints_standard_payer(monkeypatch):
    from modules.documents.application import template_audit_preview

    source = invoice_source(revised=True)
    contract = discover_native_placeholder_contract(source)
    template = SimpleNamespace(id=1, doc_type="invoice", document_role_type=None)
    version = SimpleNamespace(version=1, source_filename="invoice.docx")
    report = SimpleNamespace(legal_sources_hash="a" * 64, context_hash="b" * 64)
    proposal = SimpleNamespace(source_hash="c" * 64, context_hash=report.context_hash,
                               legal_sources_hash=report.legal_sources_hash)

    async def material(*args, **kwargs):
        return report, template, proposal, version, source, contract

    monkeypatch.setattr(template_audit_preview, "proposal_material", material)
    context = await template_audit_preview.fictional_preview_context(None, None, 1, 1)
    output = await template_audit_preview.render_proposal_preview(
        None, None, 1, 1, context.model_copy(update={"format": "docx"}), pdf_converter=None,
    )
    paragraphs = [p.text for p in Document(BytesIO(output)).paragraphs]
    assert [p for p in paragraphs if p.startswith("Плательщик:")] == [
        f"Плательщик: {context.values['customer.full_name']}, {context.values['customer.legal_address']}"
    ]
