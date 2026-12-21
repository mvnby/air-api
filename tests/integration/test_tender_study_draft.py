"""Manager study API and a draft shared by independent PostgreSQL sessions."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from core import security
from core.database import get_session
from main import app
from models import LeadSource, Order, OrderStatus, TenderStudyDraft
from models.tenancy import TenantScope, utc_now
from schemas_tender_study_draft import TenderDraftAnalyze
from services import tender_study_draft_service as drafts
from services.belzakupki_enrichment_service import BelzakupkiEnrichmentService as Enrichment
from services.tender_study_draft_service import TenderDraftService as Service

pytestmark = pytest.mark.asyncio
BASE = "/api/manager/orders/147/source-"
TARGET = dict(scope=TenantScope(tenant_id=1, storefront_id=1, is_system=True), order_id=147)
URL = "https://goszakupki.by/single-source/view/147"


@pytest.fixture
async def draft_api(db_engine, monkeypatch):
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sessions() as session:
        session.add(Order(id=147, tenant_id=1, storefront_id=1, title="Обслуживание", status=OrderStatus.NEW_LEAD,
                          lead_source=LeadSource.BELZAKUPKI, technical_meta={"belzakupki": {
                              "source": "goszakupki_by", "external_tender_id": "147",
                              "tender": {"title": "Обслуживание", "source": "goszakupki_by"},
                          }}))
        await session.commit()

    async def session_override():
        async with sessions() as session:
            yield session

    owner = dict(username="fixture", role="admin", auth_source="jwt", is_platform_owner=True,
                 is_system_tenant=True, tenant_id=1, storefront_id=1)

    async def auth():
        return security.AuthenticatedUser(**owner)

    async def fetch(source, external_id, document_id=None, **kwargs):
        if document_id is not None:
            return httpx.Response(200, content=b"%PDF-v1")
        return httpx.Response(200, json={
            "source": source, "external_id": external_id, "source_url": URL + "?token=private",
            "documents": [{"id": "1", "name": "Условия.pdf", "source_url": URL + "?token=private",
                           "extracted_text": "Проверка кондиционеров"}],
            "document_inventory_complete": True,
        })

    calls = SimpleNamespace(sessions=sessions, owner=owner, fetch=AsyncMock(side_effect=fetch),
                            extract=AsyncMock(return_value=("Обслуживание", None)),
                            ai=AsyncMock(return_value=("Проверка фильтров", None, [])))
    monkeypatch.setattr(Enrichment, "_fetch", calls.fetch)
    monkeypatch.setattr(drafts, "async_session_maker", sessions)
    monkeypatch.setattr("services.belzakupki_enrichment_service.enrich_registry", AsyncMock())
    monkeypatch.setattr("services.belzakupki_enrichment_service.extract_missing_document_text", calls.extract)
    monkeypatch.setattr("services.belzakupki_enrichment_service.analyze_tender_text", calls.ai)
    monkeypatch.setitem(app.dependency_overrides, get_session, session_override)
    monkeypatch.setitem(app.dependency_overrides, security.get_current_auth_context, auth)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        calls.client = client
        yield calls
    for task in tuple(drafts._tasks):
        task.cancel()
    await asyncio.gather(*drafts._tasks, return_exceptions=True)


async def _prepare(api):
    response = await api.client.post(BASE + "draft/prepare")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["version"] == 1
    assert "private" not in response.text and data["preview"]["documents"][0]["extracted_text"] is None
    assert data["study"]["documents"][0]["id"] == "1"
    return data


async def test_conflict_retry_and_separate_apply(draft_api):
    api = draft_api
    client = api.client
    assert (await client.get(BASE + "draft")).json()["status"] == "new"
    assert not api.fetch.called
    prepared = await _prepare(api)
    assert (await client.post(BASE + "draft/prepare")).json() == prepared and api.fetch.await_count == 1
    values = {"work_summary": "Моя правка", "customer": {"inn": "12", "email": ""}, "document_ids": ["1"]}
    payload = {"expected_version": 1, "values": values}
    for _ in range(2):
        save = await client.put(BASE + "draft", json=payload)
        assert save.status_code == 200 and save.json()["version"] == 2
    stale = await client.put(BASE + "draft", json=dict(payload, values={"work_summary": "Другая вкладка"}))
    assert stale.status_code == 409
    assert (await client.put(BASE + "draft", json=dict(payload, values={"objects": [{}]}))).status_code == 422
    assert (await client.get(BASE + "draft")).json()["values"] == values
    apply = {"expected_draft_version": 1, "customer_action": "skip", "work_summary": values["work_summary"]}
    assert (await client.post(BASE + "apply", json=apply)).status_code == 409
    assert api.fetch.await_count == 1 and not api.ai.called
    async with api.sessions() as session:
        order = await session.get(Order, 147)
        assert order.status == OrderStatus.NEW_LEAD and not order.customer_id
        assert "enrichment" not in order.technical_meta["belzakupki"]
    apply.update(expected_draft_version=2, workflow_type="maintenance", service_type="maintenance")
    applied = await client.post(BASE + "apply", json=apply)
    assert applied.status_code == 200, applied.text
    reopened = (await client.get(BASE + "draft")).json()
    assert reopened["version"] == 3 and not reopened["values"]
    assert reopened["preview"]["analysis_source"] == "reviewed"
    assert reopened["preview"]["work_summary"] == values["work_summary"]
    assert (await client.post(BASE + "apply", json=apply)).status_code == 409


async def test_only_one_paid_attempt_and_restore_on_restart(draft_api):
    api = draft_api
    await _prepare(api)
    client = api.client
    edited = {"customer": {"email": ""}, "edited_fields": ["customer.email"], "scenario_changed": True,
              "scenario_key": "work", "document_ids": ["1"], "work_summary": "Заменить"}
    await client.put(BASE + "draft", json={"expected_version": 1, "values": edited})
    started, release = asyncio.Event(), asyncio.Event()

    async def analyze(text):
        started.set()
        await release.wait()
        return "Проверка фильтров", None, []

    api.ai.side_effect = analyze
    payload = dict(expected_version=2, document_ids=["1"])

    async def start():
        async with api.sessions() as session:
            return await Service.analyze(session, **TARGET, payload=TenderDraftAnalyze(**payload))

    first, replay = await asyncio.gather(start(), start())
    assert first.version == replay.version == 3
    await asyncio.wait_for(started.wait(), 3)
    assert (await client.get(BASE + "draft")).json()["status"] == "analyzing"
    release.set()
    await asyncio.gather(*drafts._tasks)
    counts = api.fetch.await_count, api.extract.await_count, api.ai.await_count
    assert counts[1:] == (1, 1)
    for _ in range(3):
        data = (await client.get(BASE + "draft")).json()
        assert data["version"] == 4 and data["status"] == "ready"
        assert data["values"] == {k: v for k, v in edited.items() if k != "work_summary"}
        assert data["preview"]["work_summary"] == "Проверка фильтров"
        assert (await start()).version == 4
    assert counts == (api.fetch.await_count, api.extract.await_count, api.ai.await_count)
    api.ai.side_effect = httpx.ReadTimeout("private")
    attempt = await client.post(BASE + "draft/analyze", json=dict(payload, expected_version=4, force=True))
    assert attempt.json()["status"] == "analyzing"
    await asyncio.gather(*drafts._tasks)
    data = (await client.get(BASE + "draft")).json()
    assert data["status"] == "uncertain" and data["preview"]["work_summary"] == "Проверка фильтров"
    assert (await start()).status == "uncertain" and api.ai.await_count == 2


async def test_owner_scope_download_and_expired_worker(draft_api):
    api = draft_api
    await _prepare(api)
    client = api.client
    async with api.sessions() as session:
        row = await session.get(TenderStudyDraft, (1, 1, 147))
        row.updated_at = utc_now() - timedelta(days=1)
        row.status = "analyzing"
        row.token = "lost"
        await session.commit()
    await drafts._run(147, TARGET["scope"], "lost", ["1"], False)
    assert not api.ai.called
    assert (await client.get(BASE + "draft")).json()["status"] == "uncertain"
    response = await client.get(BASE + "documents/1", params={"expected_sha256": "0"*64})
    assert response.status_code == 409 and b"%PDF" not in response.content
    for endpoint in ("draft", "study"):
        response = await client.get(BASE + endpoint)
        assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
        assert (await client.get(BASE.replace("147", "148") + endpoint)).status_code == 404
        api.owner["storefront_id"] = 2
        assert (await client.get(BASE + endpoint)).status_code == 404
        api.owner.update(storefront_id=1, is_platform_owner=False)
        assert (await client.get(BASE + endpoint)).status_code == 403
        api.owner.update(is_platform_owner=True)


async def test_batch_summary_is_private_and_mismatched_application_rolls_back(draft_api):
    api = draft_api
    await _prepare(api)
    client = api.client
    async with api.sessions() as session:
        from models import TenderStudyEvidence
        from services.tender_study_snapshot import source_key
        order = await session.get(Order, 147)
        row = await session.get(TenderStudyEvidence, (1, 1, 147, source_key(order)))
        row.status = "failed"
        row.headline = "Закрытые сведения"
        draft = await session.get(TenderStudyDraft, (1, 1, 147))
        draft.hashes = {"1": "a"*64}
        await session.commit()
    inbox = "/api/manager/leads/inbox"
    listing = await client.get(inbox)
    assert listing.json()["items"][0]["tender"]["study"]["headline"] == "Закрытые сведения"
    assert "no-store" in listing.headers["cache-control"]
    assert (await client.get(inbox + "/147")).json()["tender"]["study"]["headline"] == "Закрытые сведения"
    api.owner.update(is_platform_owner=False)
    listing = await client.get(inbox)
    assert listing.status_code == 200 and "Закрытые сведения" not in listing.text
    apply = dict(expected_draft_version=1, customer_action="skip", document_ids=["1"],
                 workflow_type="maintenance", service_type="maintenance")
    assert (await client.post(BASE + "apply", json=apply)).status_code == 403
    api.owner.update(is_platform_owner=True)
    response = await client.post(BASE + "apply", json=apply)
    assert response.status_code == 409, response.text
    async with api.sessions() as session:
        order = await session.get(Order, 147)
        assert order.status == OrderStatus.NEW_LEAD and "enrichment" not in order.technical_meta["belzakupki"]
