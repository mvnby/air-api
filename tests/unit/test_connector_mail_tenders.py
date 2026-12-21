"""Invitation selectors belong to one accessible saved message."""
from email.message import EmailMessage
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from schemas_mail import MailTenderPreview
from schemas_manager_tender_evidence import ManagerTenderEvidenceJob
from services import connector_mcp_tools as tools
from services.mail_imap_service import MailImapService
from services.mail_tender_invitations import invitations


def test_plain_body_keeps_only_canonical_link_from_alternative_and_ignores_nested_mail():
    message = EmailMessage()
    message.set_content("Цена < 100 > 80. Открыть приглашение")
    message.add_alternative(
        '<a href="https://goszakupki.by/request/view/123?utm_campaign=private">Открыть</a>'
        '<a href="https://goszakupki.by.example.org/request/view/456">Другое</a>', subtype="html",
    )
    message.add_attachment(b'<a href="https://goszakupki.by/request/view/789">File</a>',
                           maintype="text", subtype="html", filename="other.html")
    other = EmailMessage()
    other.set_content("auc000987")
    message.add_attachment(other)
    text, html = MailImapService._incoming_bodies(message)
    assert text.strip() == "Цена < 100 > 80. Открыть приглашение"
    assert html == '<a href="https://goszakupki.by/request/view/123"></a>'
    assert [i.procedure for i in invitations("", text, html)] == ["request-123"]
    message = EmailMessage()
    message.set_content("Самостоятельное письмо")
    message.add_attachment(other)
    message.add_attachment(b'<a href="https://goszakupki.by/request/view/789">File</a>',
                           maintype="text", subtype="html")
    text, html = MailImapService._incoming_bodies(message)
    assert html is None
    assert invitations("", text, html) == []


def test_html_only_message_preserves_link_and_readable_text():
    message = EmailMessage()
    message.set_content('<a href="https://goszakupki.by/auction/view/123">Приглашение</a>', subtype="html")
    text, html = MailImapService._incoming_bodies(message)
    assert text == "Приглашение"
    assert invitations("", text, html)[0].procedure == "auction-123"


@pytest.mark.parametrize("override", [
    {"procedure": "https://example.org"}, {"url": "https://example.org"},
    {"message_id": 1}, {"message_id": 0}, {"document_ids": []}, {"document_ids": ["one"] * 9},
])
def test_invitation_mcp_rejects_bad_inputs(override):
    with pytest.raises(ValidationError):
        tools.TOOLS["start_mail_tender_analysis"].input_model.model_validate({
            "message_id": -123, "procedure": "auc123", "document_ids": ["one"], **override,
        })


@pytest.mark.asyncio
async def test_invitation_tools_pass_only_validated_selection_to_common_service(monkeypatch):
    session, actor = object(), object()
    check = AsyncMock()
    monkeypatch.setattr(tools, "require_analysis_access", check)
    args = {"message_id": -3, "procedure": "auc123"}
    job = ManagerTenderEvidenceJob(job_id="1" * 32, status="reading", processed=0, total=1)
    preview = MailTenderPreview(procedure="auc123", external_id="123", source_url="https://goszakupki.by/auction/view/123",
                                documents=[{"id": "test", "name": "Doc"}], document_inventory_complete=True)
    for name, method, extra, output in (
        ("get_mail_tender_preview", "preview", {}, preview),
        ("start_mail_tender_analysis", "start", {"document_ids": ["test"]}, job),
        ("get_mail_tender_analysis", "get", {"job_id": job.job_id}, job),
    ):
        action = AsyncMock(return_value=output)
        monkeypatch.setattr(tools.MailTenderService, method, action)
        result = await tools.execute_tool(session, actor, tools.TOOLS[name], {**args, **extra})
        assert result == output.model_dump(mode="json")
        check.assert_awaited_once_with(session, actor)
        check.reset_mock()
        action.assert_awaited_once_with(session, actor, **args, **extra)


@pytest.mark.asyncio
@pytest.mark.parametrize("status,expected", [(404, 404), (409, 409), (403, 503), (503, 503)])
async def test_invitation_lookup_does_not_expose_upstream_error(monkeypatch, status, expected):
    import httpx
    from fastapi import HTTPException

    request = httpx.Request("GET", "https://private.invalid")
    upstream = httpx.HTTPStatusError("sensitive", request=request, response=httpx.Response(status))
    monkeypatch.setattr(tools, "require_analysis_access", AsyncMock())
    monkeypatch.setattr(tools.MailTenderService, "preview", AsyncMock(side_effect=upstream))
    with pytest.raises(HTTPException) as problem:
        await tools.execute_tool(object(), object(), tools.TOOLS["get_mail_tender_preview"],
                                 {"message_id": -12, "procedure": "auc123"})
    assert problem.value.status_code == expected
    assert "sensitive" not in problem.value.detail and "private.invalid" not in problem.value.detail
    assert ("exact Goszakupki link" in problem.value.detail) == (expected in {404, 409})
