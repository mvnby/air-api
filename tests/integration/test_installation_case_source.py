from copy import deepcopy
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlmodel import select

from models import OrderDocument, OrderServiceLink
from modules.documents.application import DocumentContextSelection, ManagedDocumentService
from modules.documents.domain import ConsumerDocumentTerms
from services.installation_case_source import InstallationCaseSource, read_installation_case
from tests.integration.test_managed_document_lifecycle import FakePdfConverter
from tests.integration.test_staged_installation_docx_lifecycle import _staged_fixture


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["b2c_supply_installation_act", "b2c_customer_equipment_installation_act"])
async def test_publication_requires_success_and_one_frozen_installation_act(db, tmp_path, kind):
    scope, order, issuer, proposal, template, storage, artifacts = await _staged_fixture(db, tmp_path, kind)
    service = await db.scalar(select(OrderServiceLink).where(OrderServiceLink.proposal_id == proposal.id))
    service.price = Decimal("200.15")
    await db.commit()
    day = date(2026, 9, 9)
    draft = await ManagedDocumentService.create_draft(
        db, tenant_scope=scope, template_id=template.id, template_storage=storage,
        selection=DocumentContextSelection(
            order_id=order.id, legal_entity_id=issuer.id, document_type=kind,
            issue_date=day, proposal_id=proposal.id, consumer_terms=ConsumerDocumentTerms(),
            scope_product_line_ids=() if kind == "b2c_customer_equipment_installation_act" else None,
        ),
    )
    order_id = order.id

    async def read(context=scope):
        return await read_installation_case(db, context, order_id)

    assert await read() is None
    result = await ManagedDocumentService.issue(
        db, tenant_scope=scope, document_id=draft.id, template_storage=storage,
        artifact_storage=artifacts, pdf_converter=FakePdfConverter(),
    )
    doc = result.document
    assert await read() is None
    order.status, order.closing_result = "closed", "lost"
    await db.flush()
    assert await read() is None
    order.closing_result = "won"
    await db.flush()
    assert await read() == InstallationCaseSource(doc.id, day, Decimal("400.30"))
    assert await read(replace(scope, tenant_id=2)) is None
    assert await read(replace(scope, storefront_id=2)) is None

    for status in ("draft", "void", "replaced"):
        doc.status = status
        await db.flush()
        assert await read() is None
    doc.status = "sent"
    doc.official_date = date.max
    await db.flush()
    assert await read() is None
    doc.official_date = day
    original = deepcopy(doc.render_snapshot)
    for section, key, value in [
        ("conditions", "installation.two_stages", True),
        ("values", "totals.amount", "100.00"),
        ("values", "totals.currency", "USD"),
        ("meta", "order_id", order_id + 1),
        ("table_rows", "lines", [{"line.kind": "service", "line.amount": "NaN"}]),
    ]:
        invalid = deepcopy(original)
        invalid[section][key] = value
        doc.render_snapshot = invalid
        await db.flush()
        assert await read() is None

    doc.render_snapshot = original
    await db.flush()
    assert (await read()).price_byn == Decimal("400.30")
    other = OrderDocument(
        tenant_id=scope.tenant_id, order_id=order_id, legal_entity_id=issuer.id,
        status="issued", internal_reference="doc_other", number="2", doc_type="contract_amendment",
        base_document_id=doc.id,
    )
    db.add(other)
    await db.flush()
    assert await read() is None
    other.doc_type = kind
    await db.flush()
    assert await read() is None
