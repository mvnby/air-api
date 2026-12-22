"""The two explicit B2B bases use the same draft lifecycle on both active stages."""

import asyncio
from io import BytesIO

import pytest
from docx import Document
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.config import settings
from models import DocumentLegalEntity, OrderDocument, OrderProductLink, OrderProposal, OrderServiceLink, OrderStatus
from modules.documents.application import NativeTemplateVersionService
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_managed_document_lifecycle import _seed, _template_docx
from tests.integration.test_manager_document_system_api import BASE, _legacy_owner_headers


@pytest.fixture
async def db(db_engine):
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        yield session


async def _equipment_template(db, scope, issuer, storage, scenario):
    template = await NativeTemplateVersionService.create_template(
        db, tenant_scope=scope, legal_entity_id=issuer.id, doc_type="contract",
        name="Договор с согласованным предметом", contract_scenario=scenario,
    )
    document = Document(BytesIO(_template_docx()))
    document.add_paragraph("{{ contract.subject }}")
    document.add_paragraph("{{ payment.summary }}")
    document.add_paragraph("{{ seller.role_nom }}. “Исполнитель” не является продавцом комплектующих “Заказчика”.")
    document.add_paragraph("Заказчик сохраняет гарантию продавца или изготовителя.")
    content = BytesIO()
    document.save(content)
    source = content.getvalue()
    version = await NativeTemplateVersionService.upload_native_docx_version(
        db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id,
        filename="contract.docx", content=source,
        placeholder_contract=discover_native_placeholder_contract(source), storage=storage,
    )
    await NativeTemplateVersionService.activate_version(
        db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id, version_id=version.id,
    )
    return template.id


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", [OrderStatus.NEGOTIATION, OrderStatus.EXECUTION])
@pytest.mark.parametrize("scenario", ["supply_installation", "installation", "repair"])
async def test_exact_equipment_contract_mcp_to_manager_docx(db, async_client, tmp_path, monkeypatch, stage, scenario):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    scope, order, issuer, storage, _ = await _seed(db, tmp_path)
    template_id = await _equipment_template(db, scope, issuer, storage, scenario)
    proposal = await db.scalar(select(OrderProposal).where(OrderProposal.order_id == order.id))
    product = await db.scalar(select(OrderProductLink).where(OrderProductLink.proposal_id == proposal.id))
    if scenario in {"installation", "repair"}:
        subject = "Установка с отдельно оценённым материалом подрядчика"
        db.add(OrderServiceLink(order_id=order.id, proposal_id=proposal.id, title="Монтаж",
                                quantity=1, price=275))
    else:
        subject = "Поставка кондиционера. Монтаж включён в цену товара."
        product.price = 3100
        product.client_description = "Монтаж включён в стоимость оборудования"
        assert not product.is_installation_included
    alternative = OrderProposal(order_id=order.id, name="Другой вариант", is_selected=False)
    db.add(alternative)
    await db.flush()
    db.add(OrderServiceLink(order_id=order.id, proposal_id=alternative.id, title="Работа другого варианта",
                            quantity=1, price=9999))
    order.status = stage
    if stage == OrderStatus.EXECUTION:
        proposal.status = "approved"
    order.total_amount = 1775 if scenario in {"installation", "repair"} else 3100
    await db.commit()
    original_order = order.model_dump(warnings=False)
    original_product = product.model_dump()
    original_proposal = proposal.model_dump()
    token, _, _, _ = await grant(db, scopes="kitlane:read kitlane:orders:write kitlane:contracts:drafts:write")
    args = {
        "order_id": order.id, "proposal_id": proposal.id, "legal_entity_id": issuer.id,
        "idempotency_key": "equipment-contract-draft-0001", "issue_date": "2026-11-05",
        "equipment_contract_terms": {
            "contract_scenario": scenario, "subject": subject,
            "payment_schedule": [{"share_percent": 100, "due_event": "after_acceptance"}],
        },
    }
    if scenario == "repair":
        args["equipment_contract_terms"].update(work_warranty_months=6, work_warranty_terms="Условие ремонта")
    async with client_for(db, token) as client:
        details = success(await call(client, "get_order_proposals", {"order_id": order.id, "proposal_id": proposal.id}))
        args["expected_version"] = details["proposal"]["proposal_version"]
        stale = await call(client, "prepare_service_order_contract", {**args, "expected_version": "0" * 64})
        assert stale["isError"] and stale["structuredContent"]["error"]["status"] == 409
        wrong_issuer = await call(client, "prepare_service_order_contract", {**args, "legal_entity_id": 999999})
        assert wrong_issuer["isError"] and wrong_issuer["structuredContent"]["error"]["status"] == 404
        mismatched = {**args, "idempotency_key": "equipment-contract-wrong-basis",
                      "equipment_contract_terms": {**args["equipment_contract_terms"],
                                                  "contract_scenario": "services" if scenario == "supply_installation" else "supply"}}
        invalid_shape = await call(client, "prepare_service_order_contract", mismatched)
        assert invalid_shape["isError"] and invalid_shape["structuredContent"]["error"]["status"] == 409
        # Two independent conversations start together with different keys.
        attempts = [args, {**args, "idempotency_key": "parallel-chat-equipment-draft"}]
        responses = await asyncio.gather(*(call(client, "prepare_service_order_contract", a) for a in attempts))
        assert sorted(r["isError"] for r in responses) == [False, True]
        winner = next(i for i, response in enumerate(responses) if not response["isError"])
        args = attempts[winner]
        reply = success(responses[winner])
        assert responses[1 - winner]["structuredContent"]["error"]["code"] == "equipment_contract_exists"
        assert not reply["replayed"]
        saved = reply["result"]
        replay = success(await call(client, "prepare_service_order_contract", args))
        assert replay == {"replayed": True, "result": saved}
        existing = await call(client, "prepare_service_order_contract", {
            **args, "idempotency_key": "different-chat-equipment-draft",
        })
        conflict = existing["structuredContent"]
        assert existing["isError"] and conflict["error"]["code"] == "equipment_contract_exists"
        assert conflict["document_id"] == saved["document_id"] and conflict["document_revision"] == saved["document_revision"]
        assert conflict["legal_entity_id"] == issuer.id
        assert conflict["document_status"] == "draft" and conflict["next_step"] == "preview_equipment_contract_or_act"
        different = await call(client, "prepare_service_order_contract", {**args, "issue_date": "2026-11-06"})
        assert different["structuredContent"]["error"]["code"] == "idempotency_conflict"

    document = await db.scalar(select(OrderDocument).where(OrderDocument.order_id == order.id))
    if scenario == "repair":
        assert document.render_snapshot["values"]["warranty.work.months"] == "6"
        assert document.render_snapshot["values"]["warranty.work.terms"] == "Условие ремонта"
    assert document.id == saved["document_id"]
    assert document.status == "draft" and document.official_number is None and document.google_file_id is None
    assert document.proposal_id == proposal.id and document.legal_entity_id == issuer.id
    assert document.document_template_id == template_id
    rows = document.render_snapshot["table_rows"]["lines"]
    assert [row["line.kind"] for row in rows] == (["product", "service"] if scenario in {"installation", "repair"} else ["product"])
    assert saved["total_byn"] == ("1775.00" if scenario in {"installation", "repair"} else "3100.00")
    headers = await _legacy_owner_headers(async_client)
    preview = await async_client.get(f"{BASE}/documents/{document.id}/preview?format=docx", headers=headers)
    assert preview.status_code == 200, preview.text
    rendered = Document(BytesIO(preview.content))
    paragraphs = [paragraph.text for paragraph in rendered.paragraphs]
    assert document.render_snapshot["values"]["seller.role_nom"] + ". “Исполнитель” не является продавцом комплектующих “Заказчика”." in paragraphs
    assert "Заказчик сохраняет гарантию продавца или изготовителя." in paragraphs
    assert subject in paragraphs
    assert saved["payment_terms"] in [paragraph.text for paragraph in rendered.paragraphs]
    assert len(rendered.tables[0].rows) == len(rows) + 1
    for row, rendered_row in zip(rows, rendered.tables[0].rows[1:], strict=True):
        assert row["line.title"] == rendered_row.cells[1].text
    await db.refresh(order)
    await db.refresh(product)
    await db.refresh(proposal)
    assert proposal.model_dump() == original_proposal
    assert order.model_dump(warnings=False) == original_order and product.model_dump() == original_product
    assert list((await db.execute(select(OrderDocument.id).where(OrderDocument.order_id == order.id))).scalars()) == [document.id]

    document.status = "signed"
    await db.commit()
    frozen = dict(document.render_snapshot)
    async with client_for(db, token) as client:
        signed = await call(client, "prepare_service_order_contract", {**args, "idempotency_key": "equipment-signed-source"})
        assert signed["isError"] and signed["structuredContent"]["document_id"] == document.id
        assert signed["structuredContent"]["next_step"] == "list_contract_amendment_bases"
    await db.refresh(document)
    assert document.status == "signed" and document.render_snapshot == frozen

    order.status = OrderStatus.CLOSED
    await db.commit()
    async with client_for(db, token) as client:
        closed = await call(client, "prepare_service_order_contract",
                            {**args, "idempotency_key": "equipment-contract-closed-0001"})
        assert closed["isError"] and closed["structuredContent"]["error"]["status"] == 409


@pytest.mark.asyncio
async def test_legacy_service_contract_receipt_uses_original_payload(db, tmp_path, monkeypatch):
    from hashlib import sha256
    import json

    from models.public_write_idempotency import PublicWriteIdempotency
    from tests.integration.test_connector_service_order_document import _setup

    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    _, inputs, _, _, _ = await _setup(db, tmp_path)
    token, _, _, _ = await grant(db, scopes="kitlane:read kitlane:contracts:drafts:write")
    # Exact JSON shape of the request fingerprint stored by the original command.
    original = {
        "order_id": inputs.order_id, "proposal_id": inputs.proposal_id, "expected_version": inputs.expected_version,
        "legal_entity_id": inputs.legal_entity_id, "document_type": "contract", "consumer_terms": None,
        "replaces_document_id": None, "expected_document_revision": None, "business_role": None,
        "issue_date": inputs.issue_date.isoformat(), "template_id": None,
    }
    async with client_for(db, token) as client:
        args = {**original, "idempotency_key": inputs.idempotency_key}
        saved = success(await call(client, "prepare_service_order_contract", args))
        receipt = await db.scalar(select(PublicWriteIdempotency).where(
            PublicWriteIdempotency.command_name == "authenticated:prepare_service_order_contract"))
        assert receipt.request_fingerprint == sha256(
            json.dumps(original, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        replay = success(await call(client, "prepare_service_order_contract", {**args, "equipment_contract_terms": None}))
        assert replay["replayed"] and replay["result"] == saved["result"]


@pytest.mark.asyncio
async def test_existing_manager_contract_can_be_previewed_from_another_chat(db, async_client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    scope, order, issuer, storage, _ = await _seed(db, tmp_path)
    proposal = await db.scalar(select(OrderProposal).where(OrderProposal.order_id == order.id))
    product = await db.scalar(select(OrderProductLink).where(OrderProductLink.proposal_id == proposal.id))
    product.price = 3100
    product.client_description = "Монтаж включён в стоимость оборудования"
    order.total_amount, order.status, proposal.status = 3100, OrderStatus.EXECUTION, "approved"
    await db.commit()
    await _equipment_template(db, scope, issuer, storage, "supply")
    terms = {
        "contract_scenario": "supply", "subject": product.client_description,
        "payment_schedule": [{"share_percent": 100, "due_event": "after_supply"}],
    }
    selection = {"proposal_id": proposal.id, "legal_entity_id": issuer.id, "issue_date": "2026-11-05"}
    headers = await _legacy_owner_headers(async_client)
    response = await async_client.post(f"{BASE}/orders/{order.id}/documents/drafts", headers=headers,
                                       json={**selection, "document_type": "contract", "business_terms": terms})
    assert response.status_code == 200, response.text
    saved_id = response.json()["id"]
    token, _, _, _ = await grant(db, scopes="kitlane:read kitlane:orders:write kitlane:contracts:drafts:write")
    async with client_for(db, token) as client:
        target = {"order_id": order.id, "proposal_id": proposal.id}
        version = success(await call(client, "get_order_proposals", target))["proposal"]["proposal_version"]
        conflict = await call(client, "prepare_service_order_contract", {
            **selection, **target, "expected_version": version,
            "equipment_contract_terms": terms, "idempotency_key": "manager-saved-existing-contract",
        })
        details = conflict["structuredContent"]
        assert conflict["isError"] and details["document_id"] == saved_id
        preview = success(await call(client, details["next_step"], {
            **target, "document_id": saved_id, "document_revision": details["document_revision"],
        }))
        assert preview["is_preview"] and preview["document_id"] == saved_id
        # A saved draft from another issuer cannot become the user's selected contract.
        other_issuer = DocumentLegalEntity(tenant_id=scope.tenant_id, slug="other-seller",
                                          display_name="Другой продавец", legal_name="ООО Другой продавец")
        db.add(other_issuer)
        await db.commit()
        unavailable_template = await call(client, "prepare_service_order_contract", {
            **selection, **target, "legal_entity_id": other_issuer.id, "expected_version": version,
            "equipment_contract_terms": terms, "idempotency_key": "other-seller-missing-template",
        })
        assert unavailable_template["isError"]
        assert unavailable_template["structuredContent"]["error"]["code"] == "request_rejected"
        assert "document_id" not in unavailable_template["structuredContent"]
    assert list((await db.execute(select(OrderDocument.id).where(OrderDocument.order_id == order.id))).scalars()) == [saved_id]
    await db.refresh(proposal)
    assert proposal.status == "approved"
