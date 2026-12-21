"""Platform-owner review of a procedure identified in an accessible incoming message."""

from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from core.command_actor import CommandActor
from core.database import get_session
from core.security import AuthenticatedUser, require_system_owner_access
from routers import manager_operation_ids as ids
from schemas_mail import MailTenderPreview
from schemas_manager_tender_evidence import ManagerTenderEvidenceInput, ManagerTenderEvidenceJob
from services.belzakupki_source_analysis import TenderAnalysisBusy
from services.mail_tender_service import MailTenderService

router = APIRouter(prefix="/messages/{message_id}/invitations/{procedure}")
_PRIVATE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


async def _read(request, response):
    response.headers.update(_PRIVATE)
    try:
        return await request
    except PermissionError as exc:
        raise HTTPException(403, "Доступ к письму запрещён") from exc
    except LookupError as exc:
        raise HTTPException(404, "Письмо, приглашение или оригинал не найдены") from exc
    except TenderAnalysisBusy as exc:
        raise HTTPException(429, str(exc), headers={"Retry-After": "5"}) from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status == 404:
            raise HTTPException(404, "Закупка или оригинал не найдены. Для поиска по номеру может понадобиться точная ссылка.") from exc
        if status == 409:
            raise HTTPException(409, "Номер неоднозначен. Нужна точная ссылка на закупку.") from exc
        raise HTTPException(503, "Источник закупки временно недоступен") from exc
    except (httpx.HTTPError, RuntimeError) as exc:
        raise HTTPException(502, "Не удалось получить подтверждённые данные закупки") from exc
    except ValueError as exc:
        raise HTTPException(400, "Проверьте выбранные файлы и их размер") from exc


@router.get("", response_model=MailTenderPreview, operation_id=ids.GET_MANAGER_MAIL_TENDER_PREVIEW)
async def mail_tender_preview(
    message_id: int, procedure: str, response: Response,
    auth: AuthenticatedUser = Depends(require_system_owner_access), session: AsyncSession = Depends(get_session),
):
    """Read the selected invitation from an accessible negative inbox message ID.

    Requires the system company owner. Use a procedure returned by message detail.
    No order, draft or analysis is created. An unindexed number needs a URL (404). Conflicting evidence returns 409.
    """
    return await _read(MailTenderService.preview(session, CommandActor.from_auth(auth), message_id, procedure), response)


@router.post("/evidence-jobs", response_model=ManagerTenderEvidenceJob, status_code=202,
             operation_id=ids.START_MANAGER_MAIL_TENDER_EVIDENCE_JOB)
async def start_mail_tender_evidence_job(
    message_id: int, procedure: str, payload: ManagerTenderEvidenceInput, response: Response,
    auth: AuthenticatedUser = Depends(require_system_owner_access), session: AsyncSession = Depends(get_session),
):
    """Explicitly verify up to eight invitation files and analyze their text using DeepSeek.

    Requires the system company owner and mailbox access. Identical active requests
    share a job. No message is sent. Neither the message nor an order is changed.
    """
    return await _read(MailTenderService.start(
        session, CommandActor.from_auth(auth), message_id, procedure, payload.document_ids,
    ), response)


@router.get("/evidence-jobs/{job_id}", response_model=ManagerTenderEvidenceJob,
            operation_id=ids.GET_MANAGER_MAIL_TENDER_EVIDENCE_JOB)
async def get_mail_tender_evidence_job(
    message_id: int, procedure: str, job_id: str, response: Response,
    auth: AuthenticatedUser = Depends(require_system_owner_access), session: AsyncSession = Depends(get_session),
):
    """Poll a verification in the same mailbox, storefront, message and invitation.

    Requires the system company owner. Missing or expired jobs return 404.
    Check document coverage and analysis status before relying on cited findings.
    """
    return await _read(MailTenderService.get(
        session, CommandActor.from_auth(auth), message_id, procedure, job_id,
    ), response)


@router.get("/documents/{document_id}", operation_id=ids.DOWNLOAD_MANAGER_MAIL_TENDER_DOCUMENT)
async def download_mail_tender_document(
    message_id: int, procedure: str, document_id: str, response: Response,
    auth: AuthenticatedUser = Depends(require_system_owner_access), session: AsyncSession = Depends(get_session),
):
    """Download a private original verified against this invitation's current file list.

    Requires system company owner and inbox access. Accepts only an ID returned
    by the selected source. Does not store the file in mail or CRM.
    """
    content, filename, mime = await _read(MailTenderService.document(
        session, CommandActor.from_auth(auth), message_id, procedure, document_id,
    ), response)
    return Response(content, media_type=mime, headers={
        **_PRIVATE, "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
    })
