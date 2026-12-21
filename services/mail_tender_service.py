"""Review one exact Goszakupki invitation without creating or changing an order."""

from urllib.parse import urlsplit

from schemas_mail import MailTenderInvitation, MailTenderPreview
from services.belzakupki_canonical_identity import canonical_procurement_url
from services.belzakupki_enrichment_service import BelzakupkiEnrichmentService as Collector
from services.incoming_mail_service import IncomingMailService
from services.manager_tender_evidence_service import ManagerTenderEvidenceService as Evidence
from services.tender_document_reader import load_invitation_original
from services.tender_source_reference import TenderReviewSource

_SOURCE = "goszakupki_by"


def _kind(url: str) -> str:
    return urlsplit(url).path.split("/")[1]


async def _selected(session, actor, message_id: int, procedure: str) -> MailTenderInvitation:
    # Manager and MCP each require the platform owner before calling this service.
    if not actor.tenant_scope.is_system or actor.tenant_scope.demo_read_only:
        raise PermissionError("Проверка приглашений недоступна в этой компании")
    if message_id >= 0:
        raise LookupError("Нужно входящее письмо")
    mail = await IncomingMailService.get_message(session, actor=actor, email_id=message_id)
    for invitation in mail.tender_invitations:
        if invitation.procedure == procedure:
            return invitation
    raise LookupError("Приглашение не найдено в письме")


async def _preview(invitation: MailTenderInvitation) -> MailTenderPreview:
    kind = _kind(invitation.url) if invitation.url else None
    response = await Collector._fetch(_SOURCE, invitation.external_id, invitation=True, kind=kind)
    try:
        data = response.json()
        url = canonical_procurement_url(data.get("source_url")) if isinstance(data, dict) else None
        if (not url or not url.startswith("https://goszakupki.by/")
                or url.rsplit("/", 1)[-1] != invitation.external_id
                or (invitation.url and url != invitation.url)
                or data.get("source") != _SOURCE or data.get("external_id") != invitation.external_id):
            raise ValueError("Mismatched invitation")
        # Never pass a source document URL from the API to the client or to an HTTP downloader.
        preview = MailTenderPreview.model_validate({
            **data, "source_url": url, "procedure": invitation.procedure,
            "document_inventory_complete": data.get("document_inventory_complete") is True,
        })
        if len({doc.id for doc in preview.documents}) != len(preview.documents):
            raise ValueError("Ambiguous document ID")
    except ValueError as exc:
        raise RuntimeError("Не удалось сверить приглашение с закупкой") from exc
    return preview


def _review(preview: MailTenderPreview) -> TenderReviewSource:
    return TenderReviewSource(
        preview.model_dump(), (_SOURCE, preview.external_id), documents_source_url=preview.source_url,
    )


def _key(scope, message_id, procedure):
    return scope.tenant_id, scope.storefront_id, "mail", message_id, procedure


class MailTenderService:
    @staticmethod
    async def preview(session, actor, message_id, procedure):
        return await _preview(await _selected(session, actor, message_id, procedure))

    @classmethod
    async def document(cls, session, actor, message_id, procedure, document_id):
        preview = await cls.preview(session, actor, message_id, procedure)
        review = _review(preview)
        return await Collector._download_document(
            review.detail, review.document_identity, document_id, invitation_kind=_kind(preview.source_url),
        )

    @staticmethod
    async def start(session, actor, message_id, procedure, document_ids):
        invitation = await _selected(session, actor, message_id, procedure)
        scope = actor.tenant_scope

        async def review():
            return _review(await _preview(invitation))

        async def read(source, document_id):
            return await load_invitation_original(scope, document_id, source, _kind(source.documents_source_url))

        return Evidence.start_source(_key(scope, message_id, procedure), document_ids, review, read)

    @staticmethod
    async def get(session, actor, message_id, procedure, job_id):
        await _selected(session, actor, message_id, procedure)
        job = Evidence.get_source(_key(actor.tenant_scope, message_id, procedure), job_id)
        if job is None:
            raise LookupError("Проверка приглашения не найдена")
        return job
