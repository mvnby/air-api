"""Owner-only journal under the system company's mail router."""
from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.manager_api_errors import manager_http_error
from core.manager_error_codes import BAD_REQUEST
from core.security import require_system_manager_tenant_scope
from models.tenancy import TenantScope
from routers import manager_operation_ids as ids
from schemas_bank_operations import BankArchiveImportResponse, BankDirection, BankOperationListResponse
from services.bank_journal_service import BankJournalFilter, BankJournalService
from services.bank_mail_archive import BankMailArchive


router = APIRouter(prefix="/bank-operations", dependencies=[Depends(require_system_manager_tenant_scope)])


class BankCsvResponse(StreamingResponse):
    media_type = "text/csv"


def _filters(
    date_from: date | None = None,
    date_to: date | None = None,
    direction: BankDirection | None = None,
    currency: str | None = Query(None, pattern="^[a-zA-Z]{3}$"),
    q: str | None = Query(None, max_length=200),
) -> BankJournalFilter:
    if date_from and date_to and date_from > date_to:
        raise manager_http_error(status_code=400, endpoint="manager.mail.bank_operations", error_code=BAD_REQUEST,
                                 message="Дата начала позже даты окончания")
    return BankJournalFilter(date_from, date_to, direction, currency.upper() if currency else None, (q or "").strip())


@router.get("", response_model=BankOperationListResponse, operation_id=ids.LIST_MANAGER_BANK_OPERATIONS)
async def list_manager_bank_operations(
    response: Response,
    page: int = Query(1, ge=1, le=1000000),
    limit: int = Query(50, ge=1, le=100),
    filters: BankJournalFilter = Depends(_filters),
    session: AsyncSession = Depends(get_session),
):
    """List system bank email movements for the platform owner in the system company.
    Dates include both local bank days. Search matches counterparty, tax ID, account,
    document number or purpose. Totals cover the whole selection by account and currency.
    Voids and parse errors remain visible but have no financial effect. No CSV-only
    receipts. Safe to repeat. A reversed range returns 400, invalid filters return 422.
    """
    response.headers["Cache-Control"] = "private, no-store"
    return await BankJournalService.list_operations(session, filters, page=page, limit=limit)


@router.get("/export", response_class=BankCsvResponse, operation_id=ids.EXPORT_MANAGER_BANK_OPERATIONS)
async def export_manager_bank_operations(
    filters: BankJournalFilter = Depends(_filters),
    session: AsyncSession = Depends(get_session),
):
    """Export the full filtered journal to UTF-8 CSV with a BOM and semicolon separators.
    Platform owner in the system company only. Same local date, direction, currency
    and text filters as the journal. Voids and errors have no turnover. No writes or
    email delivery. Safe to repeat. Reversed range returns 400, invalid filters 422.
    """
    return BankCsvResponse(BankJournalService.csv_rows(session, filters), headers={
        "Content-Disposition": 'attachment; filename="bank-operations.csv"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@router.post("/import-archive", response_model=BankArchiveImportResponse,
             operation_id=ids.IMPORT_MANAGER_BANK_ARCHIVE)
async def import_manager_bank_archive(
    response: Response,
    dry_run: bool = True,
    session: AsyncSession = Depends(get_session),
    scope: TenantScope = Depends(require_system_manager_tenant_scope),
):
    """Preview or index supported notifications already saved in the system mailbox.
    Requires platform owner in the system company. Defaults to a read-only preview.
    With dry_run=false only missing journal entries are inserted atomically. Repeated
    runs are deduplicated. No IMAP, order payments, reassignment, mail updates or alerts.
    Failed parses are included in created and failed. Invalid flags return 422.
    """
    response.headers["Cache-Control"] = "private, no-store"
    return await BankMailArchive.import_saved(session, scope=scope, dry_run=dry_run)
