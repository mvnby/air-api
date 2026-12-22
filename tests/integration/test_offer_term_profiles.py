from io import BytesIO

import pytest
from docx import Document
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from models import DocumentLegalEntity
from modules.documents.application.legal_entities import DocumentLegalEntityService
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_connector_order_offer import OFFER_SCOPES, _configure_storage
from tests.integration.test_repair_offer_workflow import BASE, _legacy_owner_headers, seed_repair_offer


@pytest.mark.asyncio
async def test_mcp_profile_selection_and_price_refresh(db_engine, tmp_path, monkeypatch):
    _configure_storage(monkeypatch, tmp_path)
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, prepare, _, _, line = await seed_repair_offer(db, tmp_path)
        issuer = await db.scalar(select(DocumentLegalEntity))
        custom = {"key": "issuer_service", "label": "Сервис", "blocks": {
            "delivery": "Передача по согласованию.", "performance": "После обследования."}}
        await DocumentLegalEntityService.update(db, tenant_scope=scope, legal_entity_id=issuer.id,
            changes={"requisites": {"offer_term_profiles": [custom]}})
        token, *_ = await grant(db, scopes=OFFER_SCOPES)
        async with client_for(db, token) as client:
            catalog = success(await call(client, "list_offer_term_profiles", {"legal_entity_id": issuer.id}))
            key = catalog["profiles"][-1]["key"]
            assert key.startswith("issuer_service.")
            prepare["offer_terms"] = {"profile_key": key, "performance": {"mode": "hidden"}}
            draft = success(await call(client, "prepare_order_offer", prepare))["result"]
            blocks = draft["offer_terms"]
            assert blocks["delivery"]["source"] == "profile" and blocks["delivery"]["profile_label"] == "Сервис"
            assert blocks["performance"]["mode"] == "hidden"
            assert success(await call(client, "prepare_order_offer", prepare))["replayed"]
            custom["blocks"]["delivery"] = "Другой текст."
            await DocumentLegalEntityService.update(db, tenant_scope=scope, legal_entity_id=issuer.id,
                changes={"requisites": {"offer_term_profiles": [custom]}})
            args = {"document_id": draft["document_id"]}
            edit = {**args, "expected_document_revision": draft["document_revision"],
                "idempotency_key": "reject-stale-profile-version", "offer_terms": {"profile_key": key}}
            assert (await call(client, "update_order_offer", edit))["structuredContent"]["error"]["status"] == 409
            line.price += 100
            db.add(line)
            await db.commit()
            review = success(await call(client, "preview_order_offer_refresh", args))
            refreshed = success(await call(client, "refresh_order_offer", {**args,
                "expected_document_revision": review["document_revision"], "expected_version": review["proposal_version"],
                "expected_refresh_version": review["refresh_version"], "idempotency_key": "refresh-profile-prices"}))["result"]
            assert refreshed["offer_terms"]["delivery"] == blocks["delivery"]
            assert refreshed["offer_terms"]["performance"]["mode"] == "hidden"


@pytest.mark.asyncio
async def test_manager_reviewed_profile_and_individual_override(async_client, db, tmp_path, monkeypatch):
    _configure_storage(monkeypatch, tmp_path)
    scope, inputs, storage, artifacts, _ = await seed_repair_offer(db, tmp_path)
    headers = await _legacy_owner_headers(async_client)
    issuer_id = await db.scalar(select(DocumentLegalEntity.id))
    listing = await async_client.get(f"{BASE}/offer-term-profiles", params={"legal_entity_id": issuer_id}, headers=headers)
    assert listing.status_code == 200, listing.text
    saved = await async_client.post(f"{BASE}/orders/{inputs['order_id']}/documents/drafts", headers=headers, json={
        "legal_entity_id": issuer_id, "document_type": "offer", "issue_date": inputs["issue_date"],
        "proposal_id": inputs["proposal_id"], "expected_proposal_version": inputs["expected_version"],
        "offer_terms": {"payment": {"mode": "custom", "text": "Согласованный график оплаты."}}})
    assert saved.status_code == 200, saved.text
    draft = f"{BASE}/documents/{saved.json()['id']}"
    params = f"{draft}/draft/parameters"
    revision = (await async_client.get(params, headers=headers)).json()["revision"]
    edit = {"expected_revision": revision, "offer_terms": {"profile_key": "budget_postpayment"}}
    response = await async_client.patch(params, headers=headers, json=edit)
    assert response.status_code == 200, response.text
    blocks = response.json()["offer_terms"]
    assert blocks["payment"]["text"] == "Согласованный график оплаты."
    assert blocks["special"]["source"] == "profile"
    assert (await async_client.patch(params, headers=headers, json=edit)).status_code == 409
    docx = await async_client.get(f"{draft}/preview?format=docx", headers=headers)
    rendered = [p.text for p in Document(BytesIO(docx.content)).paragraphs]
    assert blocks["special"]["text"] in rendered and blocks["payment"]["text"] in rendered

    from modules.documents.application import ManagedDocumentService
    from tests.integration.test_managed_document_lifecycle import FakePdfConverter

    source_id = saved.json()["id"]
    await ManagedDocumentService.issue(db, tenant_scope=scope, document_id=source_id,
        template_storage=storage, artifact_storage=artifacts, pdf_converter=FakePdfConverter())
    url = f"{BASE}/orders/{inputs['order_id']}/documents"
    listing = await async_client.get(url, headers=headers)
    current = next(item for item in listing.json()["items"] if item["id"] == source_id)
    replacement = {"legal_entity_id": issuer_id, "document_type": "offer", "issue_date": inputs["issue_date"],
        "proposal_id": inputs["proposal_id"], "replaces_document_id": source_id,
        "expected_document_revision": current["revision"],
        "expected_proposal_version": inputs["expected_version"], "offer_terms": {"profile_key": "prepayment"}}
    reviewed = await async_client.post(f"{url}/readiness", headers=headers, json=replacement)
    assert reviewed.status_code == 200, reviewed.text
    corrected = await async_client.post(f"{url}/drafts", headers=headers, json=replacement)
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["offer_terms"] == reviewed.json()["offer_terms"] == blocks


@pytest.mark.asyncio
async def test_explicit_reuse_from_void_offer_preserves_words_and_reads_new_prices(db_engine, tmp_path, monkeypatch):
    from copy import deepcopy

    from modules.documents.application import ManagedDocumentService
    from services.order_proposal_version import proposal_version
    from tests.integration.test_managed_document_lifecycle import FakePdfConverter

    _configure_storage(monkeypatch, tmp_path)
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, args, storage, artifacts, line = await seed_repair_offer(db, tmp_path)
        token, *_ = await grant(db, scopes=OFFER_SCOPES)
        async with client_for(db, token) as client:
            first = success(await call(client, "prepare_order_offer", args))["result"]
            source_id = first["document_id"]
            issued = await ManagedDocumentService.issue(db, tenant_scope=scope, document_id=source_id,
                template_storage=storage, artifact_storage=artifacts, pdf_converter=FakePdfConverter())
            frozen = deepcopy(issued.document.render_snapshot)
            again = {**args, "idempotency_key": "new-offer-after-void", "offer_terms": {
                "inherit_document_id": source_id, "profile_key": "budget_postpayment",
                "performance": {"mode": "custom", "text": "Новая согласованная дата."}}}
            assert (await call(client, "prepare_order_offer", again))["structuredContent"]["error"]["status"] == 409
            await ManagedDocumentService.void(db, tenant_scope=scope, document_id=source_id, reason="Синтетическая сверка")
            line.price += 100
            db.add(line)
            await db.commit()
            again["expected_version"] = await proposal_version(db, args["order_id"], args["proposal_id"])
            saved = success(await call(client, "prepare_order_offer", again))["result"]
            assert saved["total_byn"] == "1500.00" and saved["replaces_document_id"] is None
            blocks = saved["offer_terms"]
            assert blocks["payment"]["text"] == first["offer_terms"]["payment"]["text"]
            assert blocks["payment"]["inherited_document_id"] == source_id
            assert blocks["introduction"]["mode"] == "hidden"
            assert blocks["performance"]["text"] == "Новая согласованная дата."
            assert blocks["performance"]["inherited_document_id"] is None
            await db.refresh(issued.document)
            assert issued.document.render_snapshot == frozen


@pytest.mark.asyncio
async def test_manager_profile_settings_validate_and_isolate_tenants(async_client, db):
    from tests.integration.test_manager_document_system_api import _create_tenant_owner, _staff_headers

    _, _, owner = await _create_tenant_owner(db, slug="profile-owner", username="profile-owner")
    _, _, other = await _create_tenant_owner(db, slug="other-profile", username="other-profile")
    headers = _staff_headers(owner)
    profile = {"key": "issuer_support", "label": "Сервис по заявке", "blocks": {"special": "Условия по заявке."}}
    created = await async_client.post(f"{BASE}/legal-entities", headers=headers, json={
        "display_name": "Тестовый продавец", "requisites": {"offer_term_profiles": [profile]}})
    assert created.status_code == 200, created.text
    issuer_id = created.json()["id"]
    url = f"{BASE}/legal-entities/{issuer_id}"
    duplicate = await async_client.patch(url, headers=headers, json={"requisites": {"offer_term_profiles": [profile, profile]}})
    assert duplicate.status_code == 422
    listing = f"{BASE}/offer-term-profiles?legal_entity_id={issuer_id}"
    assert (await async_client.get(listing, headers=_staff_headers(other))).status_code == 404
    assert (await async_client.get(listing, headers=headers)).json()["profiles"][-1]["blocks"] == profile["blocks"]
