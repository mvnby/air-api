"""A selected invitation can be reviewed without granting generic collector access."""

from collections import OrderedDict
from dataclasses import replace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from sqlmodel import select

from core.config import settings
from core.database import get_session
from core.security import AuthenticatedUser, get_current_auth_context
from mail_workspace_test_support import _actor, mail_db, mail_db_engine
from models import Order, OutgoingEmail
from models.incoming_mail import IncomingMail
from models.tenancy import TenantScope
from routers.manager_mail import router
from services import tender_document_reader as reader
from services.incoming_mail_service import IncomingMailService
from services.mail_tender_invitations import invitations
from services.mail_tender_service import MailTenderService as Review
from services.manager_tender_evidence_service import ManagerTenderEvidenceService as Evidence

URL = "https://goszakupki.by/request/view/3959649"
PROC = "request-3959649"
FILE = "b" * 64
WORK = "Демонтаж и установка существующей сплит-системы."


def test_select_each_invitation_once_preserving_different_procedures_and_display_number():
    parsed = invitations(
        "Приглашение auc0003959649", f"Ссылка ({URL}?utm_source=test). Ещё AUC0003959650.",
        f'<a href="{URL}#lot">Заявка</a><a href="{URL.replace("request", "auction")}">Другой вид</a>',
    )
    assert [(p.procedure, p.display_number) for p in parsed] == [
        (PROC, "auc0003959649"), ("auction-3959649", "auc0003959649"), ("auc3959650", "AUC0003959650"),
    ]
    assert parsed[0].url == URL and parsed[2].url is None


@pytest.mark.parametrize("text", [
    "на Госзакупках № 3959649", "Госзакупки, номер закупки 3959649", "Goszakupki.by: процедура №3959649",
])
def test_bare_numbers_require_unambiguous_platform_context(text):
    item, = invitations("", text, "")
    assert item.external_id == "3959649" and item.procedure == "auc3959649"


@pytest.mark.parametrize("text", [
    "телефон +375 29 3959649", "УНП 395964954", "Госзакупки, номер 395964954",
    "Госзакупки тел. 3959649", "номер закупки 3959649", "Госзакупки № 3959649-12",
    "https://other.invalid/search?q=auc0003959649", "https://goszakupki.by.evil.test/request/view/3959649",
    "https://user:pass@goszakupki.by/request/view/3959649", "https://goszakupki.by/request/download/3959649",
])
def test_unrelated_numbers_and_untrusted_urls_are_not_procedures(text):
    assert not invitations(text, text, f'<a href="{text}">Открыть</a>')


@pytest.fixture
async def mailbox(mail_db, monkeypatch):
    actor = await _actor(mail_db)
    mail_db.add_all([
        IncomingMail(id=i, tenant_id=1, source_key=str(i), subject="Письмо",
                     body_text="Второе приглашение auc0003959650", body_html=f'<a href="{URL}">Ссылка</a>')
        for i in (1, 2)
    ])
    await mail_db.commit()
    calls = []
    detail = {
        "source": "goszakupki_by", "external_id": "3959649", "source_url": URL,
        "documents": [{"id": FILE, "name": "Условия.pdf", "source_url": "https://other.invalid/file"}],
        "document_inventory_complete": True,
    }

    def handle(request):
        assert request.url.host == "collector.test" and request.headers["Authorization"] == "Bearer fixture"
        calls.append((request.url.path, dict(request.url.params)))
        if "/documents/" in request.url.path:
            return httpx.Response(200, content=b"%PDF-invitation")
        return httpx.Response(200, json=detail)

    monkeypatch.setattr(settings, "BELZAKUPKI_API_BASE_URL", "https://collector.test")
    monkeypatch.setattr(settings, "BELZAKUPKI_INTEGRATION_KEY", "fixture")
    monkeypatch.setattr("services.belzakupki_enrichment_service.collector_client",
                        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(Evidence, "_jobs", {})
    monkeypatch.setattr(Evidence, "_analyses", OrderedDict())
    monkeypatch.setattr(reader, "_extraction_cache", OrderedDict())
    monkeypatch.setattr(reader, "_extract_in_worker", AsyncMock(return_value={
        "status": "complete", "total_chars": len(WORK),
        "fragments": [{"method": "embedded", "page": 2, "fragment": 1, "offset": 0, "text": WORK}],
    }))
    provider = AsyncMock(return_value=([{"kind": "work_scope", "fragment": 0, "quote": WORK}], "test"))
    monkeypatch.setattr("services.tender_qualification._request_candidates", provider)
    return mail_db, actor, detail, calls, provider


@pytest.mark.asyncio
async def test_mail_access_manager_gate_and_original_download(mailbox):
    db, actor, detail, calls, provider = mailbox
    app = FastAPI()
    app.include_router(router)
    auth = AuthenticatedUser(actor.username, "test", actor.staff_user_id, role="manager",
                             tenant_id=1, storefront_id=1, is_system_tenant=True)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_current_auth_context] = lambda: auth
    path = f"/api/manager/mail/messages/-1/invitations/{PROC}"
    async with httpx.AsyncClient(base_url="https://kitlane.test", transport=httpx.ASGITransport(app=app)) as client:
        for route in [path, path + "/documents/" + FILE, path + "/evidence-jobs/job"]:
            assert (await client.get(route)).status_code == 403
        assert (await client.post(path + "/evidence-jobs", json={"document_ids": [FILE]})).status_code == 403
        auth = replace(auth, is_platform_owner=True)
        for route in [path.replace("-1", "1"), path.replace("-1", "-3"), path.replace(PROC, "request-99")]:
            assert (await client.get(route)).status_code == 404
        assert not calls
        preview = await client.get(path)
        assert preview.status_code == 200 and "other.invalid" not in preview.text
        assert preview.json()["documents"] == [{"id": FILE, "name": "Условия.pdf"}]
        downloaded = await client.get(path + "/documents/" + FILE)
        assert downloaded.content == b"%PDF-invitation"
        assert "no-store" in downloaded.headers["Cache-Control"]
        assert "attachment" in downloaded.headers["Content-Disposition"]
        assert (await client.get(path + "/documents/missing")).status_code == 404
    assert all(params == {"kind": "request"} for _, params in calls)
    assert sum("/documents/" in route for route, _ in calls) == 1
    provider.assert_not_awaited()


@pytest.mark.asyncio
async def test_invitation_job_is_scoped_read_only_and_uses_verified_kind(mailbox):
    db, actor, detail, calls, provider = mailbox
    mail = await IncomingMailService.get_message(db, actor=actor, email_id=-1)
    assert len(mail.tender_invitations) == 2 and not calls
    assert not (await IncomingMailService.list_messages(db, actor=actor))[0][0].tender_invitations
    provider.assert_not_awaited()
    detail.update(external_id="3959650", source_url=URL.replace("3959649", "3959650"))
    selector = "auc3959650"
    job = await Review.start(db, actor, -1, selector, [FILE])
    task = Evidence._jobs[job.job_id].task
    if task:
        await task
    report = (await Review.get(db, actor, -1, selector, job.job_id)).report
    assert report.document_coverage_complete and report.findings[0].evidence
    provider.assert_awaited_once()
    prefix = "/api/v1/invitations/tenders/goszakupki_by/3959650"
    assert calls == [(prefix, {}), (prefix + "/documents/" + FILE, {"kind": "request"})]
    assert Evidence.get(order_id=1, scope=actor.tenant_scope, job_id=job.job_id) is None
    for email_id, procedure in [(-2, selector), (-1, PROC)]:
        with pytest.raises(LookupError):
            await Review.get(db, actor, email_id, procedure, job.job_id)
    with pytest.raises(PermissionError):
        await Review.get(db, replace(actor, tenant_scope=TenantScope(99, 3)), -1, selector, job.job_id)
    assert not (await db.execute(select(Order))).scalars().all()
    assert not (await db.execute(select(OutgoingEmail))).scalars().all()


@pytest.mark.asyncio
async def test_changed_publication_or_file_never_falls_back_to_crm(mailbox):
    db, actor, detail, calls, provider = mailbox
    detail["source_url"] = URL.replace("request", "auction")
    with pytest.raises(RuntimeError):
        await Review.preview(db, actor, -1, PROC)
    detail["source_url"] = URL
    job = await Review.start(db, actor, -1, PROC, ["changed"])
    await Evidence._jobs[job.job_id].task
    result = await Review.get(db, actor, -1, PROC, job.job_id)
    assert result.status == "failed" and result.report is None
    assert all("/documents/" not in path for path, _ in calls)
    provider.assert_not_awaited()
