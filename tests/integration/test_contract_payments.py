"""One order, two priced rows. Exercise the same preview used by the Manager editor."""

from io import BytesIO

import pytest
from docx import Document
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.config import settings
from models import OrderProposal, OrderProductLink, OrderServiceLink, Product
from modules.documents.application import NativeTemplateVersionService
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from tests.integration.test_managed_document_lifecycle import _seed, _template_docx
from tests.integration.test_manager_document_system_api import BASE, _legacy_owner_headers


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["category", "fixed", "percent"])
async def test_contract_edited_from_preview(db_engine, async_client, tmp_path, monkeypatch, mode):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, order, issuer, storage, _ = await _seed(db, tmp_path)
        link = await db.scalar(select(OrderProductLink).where(OrderProductLink.order_id == order.id))
        product = await db.get(Product, link.product_id)
        product.product_kind = "complete_split_system"
        link.price = 466
        link.is_installation_included = True
        link.installation_price = 200
        db.add(
            OrderServiceLink(
                order_id=order.id, proposal_id=link.proposal_id, title="Монтаж", quantity=2, price=100
            )
        )
        await db.commit()

        scenario = "repair" if mode == "percent" else "supply_installation"
        template = await NativeTemplateVersionService.create_template(
            db,
            tenant_scope=scope,
            legal_entity_id=issuer.id,
            doc_type="contract",
            name="Согласованные условия",
            contract_scenario=scenario,
        )
        doc = Document(BytesIO(_template_docx()))
        doc.add_paragraph("{{#if warranty.work.present}}")
        doc.add_paragraph(
            "{{ warranty.work.months }} {{ warranty.repair.standard }} {{ warranty.work.terms }}"
        )
        doc.add_paragraph("{{/if warranty.work.present}}")
        doc.add_paragraph("Источник финансирования — {{ contract.funding_source }}")
        doc.add_paragraph("Оплата — {{ payment.summary }}")
        content = BytesIO()
        doc.save(content)
        data = content.getvalue()
        version = await NativeTemplateVersionService.upload_native_docx_version(
            db,
            tenant_scope=scope,
            legal_entity_id=issuer.id,
            template_id=template.id,
            filename="contract.docx",
            content=data,
            storage=storage,
            placeholder_contract=discover_native_placeholder_contract(data),
        )
        await NativeTemplateVersionService.activate_version(
            db,
            tenant_scope=scope,
            legal_entity_id=issuer.id,
            template_id=template.id,
            version_id=version.id,
        )
        headers = await _legacy_owner_headers(async_client)
        url = f"{BASE}/orders/{order.id}/documents"

        async def preview(**payload):
            result = await async_client.post(f"{url}/payment-preview", headers=headers, json=payload)
            assert result.status_code == 200, result.text
            return result.json()

        first = await preview()
        assert first["total"] == "666.00"
        profile = "budget_postpay" if mode == "percent" else "supply_installation"
        terms = dict(first["profiles"][profile], contract_scenario=scenario)
        if mode == "fixed":
            terms.update(
                payment_mode="fixed",
                payment_profile=None,
                payment_schedule=[
                    {"amount": "466", "due_event": "before_supply", "note": "Товар"},
                    {"amount": "200", "due_event": "after_act"},
                ],
            )
        if mode != "percent":
            terms.update(funding_source="manual", funding_text="Согласованный источник")
        before = await preview(business_terms=terms)
        assert before["error"] is None
        response = await async_client.post(
            f"{url}/drafts",
            headers=headers,
            json={
                "template_id": template.id,
                "legal_entity_id": issuer.id,
                "document_type": "contract",
                "expected_proposal_version": before["proposal_version"],
                "business_terms": terms,
                "issue_date": "2026-06-02",
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["customer_readiness"]["can_issue"]
        doc_id = response.json()["id"]
        base = f"{BASE}/documents/{doc_id}"
        params = f"{base}/draft/parameters"

        async def read():
            result = await async_client.get(params, headers=headers)
            assert result.status_code == 200, result.text
            return result.json()

        async def patch(saved, status=200, **changes):
            result = await async_client.patch(
                params,
                headers=headers,
                json={
                    "expected_revision": saved["revision"],
                    **changes,
                },
            )
            assert result.status_code == status, result.text
            return result.text

        saved = await read()
        await patch(saved, business_terms=saved["business_terms"])
        assert (await read())["revision"] == saved["revision"]
        link.price = 480
        await db.commit()
        assert (await preview(document_id=doc_id, business_terms=terms))["total"] == "666.00"
        live = await preview(document_id=doc_id, business_terms=terms, refresh_proposal=True)
        assert live["total"] == "680.00"
        readiness = await async_client.get(f"{base}/readiness", headers=headers)
        assert not readiness.json()["can_issue"]
        assert "Предложение изменилось" in readiness.json()["issue_blocked_reason"]
        await patch(saved, 409, expected_proposal_version=before["proposal_version"], business_terms=terms)
        if mode == "fixed":
            assert live["remaining"] == "14.00"
            error = await patch(
                saved, 400, expected_proposal_version=live["proposal_version"], business_terms=terms
            )
            assert "14.00" in error
            terms["payment_schedule"][0]["amount"] = "480"
        elif mode == "category":
            assert live["amounts"] == ["480.00", "200.00"]
        await patch(saved, expected_proposal_version=live["proposal_version"], business_terms=terms)
        await patch(saved, 409, business_terms={"subject": "Изменение из другой вкладки"})
        fresh = await read()
        assert fresh["total_amount"] == "680.00"
        await patch(fresh, business_terms={"subject": "Новая редакция"})
        assert (await read())["business_terms"]["payment_schedule"] == fresh["business_terms"][
            "payment_schedule"
        ]
        result = await async_client.get(f"{base}/preview?format=docx", headers=headers)
        assert result.status_code == 200, result.content[:300]
        printed = "\n".join(p.text for p in Document(BytesIO(result.content)).paragraphs)
        assert before["payer_name"] in printed and before["funding_label"] in printed
        if mode == "percent":
            assert "100% после подписания акта" in printed and "до начала работ" not in printed
        else:
            assert "480.00 BYN" in printed and "200.00 BYN" in printed and "%" not in printed

        proposal = await db.get(OrderProposal, link.proposal_id)
        proposal.status = "rejected"
        await db.commit()
        rejected = await async_client.post(
            f"{url}/payment-preview", headers=headers,
            json=dict(document_id=doc_id, refresh_proposal=True, business_terms=terms),
        )
        assert rejected.status_code == 409 and "отклонённого" in rejected.text
        latest = await read()
        denied = await patch(latest, 409, expected_proposal_version=live["proposal_version"], business_terms=terms)
        assert "отклонённого" in denied
        assert (await read())["revision"] == latest["revision"]
