"""Saved multipart invitation is usable without an imported tender or external mail."""
from email.message import EmailMessage

import pytest

from mail_workspace_test_support import _actor, smtp_settings
from schemas_mail import MailDraftCreatePayload
from services.incoming_mail_service import IncomingMailService as Inbox
from services.mail_workspace_service import MailWorkspaceService as Mail


@pytest.mark.asyncio
async def test_multipart_invitation_to_reply_draft_and_identical_recapture(db):
    actor = await _actor(db)
    letter = EmailMessage()
    letter["From"] = "organizer@example.test"
    letter["Reply-To"] = "tenders@example.test"
    letter["Message-ID"] = "<request-123@example.test>"
    letter["Subject"] = "Приглашение"
    letter.set_content("Подробности по ссылке")
    letter.add_alternative('<a href="https://goszakupki.by/request/view/123?utm_source=org">Ссылка</a>',
                           subtype="html")
    raw = letter.as_bytes()
    row, created = await Inbox.capture_result(db, tenant_scope=actor.tenant_scope, message=letter, raw_email=raw)
    assert created and row.body_html and "utm_source" not in row.body_html
    row.body_html = None
    await db.flush()
    again, created = await Inbox.capture_result(db, tenant_scope=actor.tenant_scope, message=letter, raw_email=raw)
    assert again.id == row.id and not created
    mail = await Mail.get_message(db, actor=actor, message_id=-row.id)
    assert mail.body_text.strip() == "Подробности по ссылке"
    assert [item.procedure for item in mail.tender_invitations] == ["request-123"]
    assert mail.order_id is None and mail.reply_to == ["tenders@example.test"]
    draft = (await Mail.create_draft(db, actor=actor, payload=MailDraftCreatePayload(
        account_id=mail.account_id, to=mail.reply_to, subject="Re: " + mail.subject,
        body_text="Благодарим за приглашение по закупке №123.",
        in_reply_to=mail.message_id, references=[mail.message_id],
    ), idempotency_key="mail-invitation-reply-001")).value
    assert draft.in_reply_to == "<request-123@example.test>" and draft.to == mail.reply_to
    assert draft.order_id is None and draft.folder == "drafts"
