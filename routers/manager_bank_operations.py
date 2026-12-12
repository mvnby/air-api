"""Owner-only journal under the system company's mail router."""
from datetime import date

from fastapi import APIRouter, Depends, Path, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.manager_api_errors import manager_http_error
from core.manager_error_codes import BAD_REQUEST
from core.security import require_system_manager_tenant_scope
from models.tenancy import TenantScope
from routers import manager_operation_ids as ids
from schemas_bank_operations import (
    BankArchiveImportResponse, BankDirection, BankExpenseCategoryChange, BankExpenseFilter, BankOperationListResponse,
)
from services.bank_journal_service import BankJournalFilter, BankJournalService, ExpenseCategoryConflict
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
    category: BankExpenseFilter | None = None,
) -> BankJournalFilter:
    if date_from and date_to and date_from > date_to:
        raise manager_http_error(status_code=400, endpoint="manager.mail.bank_operations", error_code=BAD_REQUEST,
                                 message="Дата начала позже даты окончания")
    return BankJournalFilter(date_from, date_to, direction, currency.upper() if currency else None,
                             (q or "").strip(), category)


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
    The category filter selects posted expenses only, including untagged debits
    with category=uncategorized. Category totals cover all pages, separately per currency.
    Voids and parse errors remain visible without a category filter but have no financial effect. No CSV-only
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
    Platform owner in the system company only. Same local date, direction, currency,
    text and expense category filters as the journal. The final column is the expense
    category label. Voids and errors have no turnover. No writes or
    email delivery. Safe to repeat. Reversed range returns 400, invalid filters 422.
    """
    return BankCsvResponse(BankJournalService.csv_rows(session, filters), headers={
        "Content-Disposition": 'attachment; filename="bank-operations.csv"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@router.put("/{operation_key}/expense-category", status_code=204,
            operation_id=ids.SET_MANAGER_BANK_EXPENSE_CATEGORY)
async def set_manager_bank_expense_category(
    payload: BankExpenseCategoryChange,
    operation_key: str = Path(pattern=r"^mail:[1-9][0-9]{0,9}$"),
    session: AsyncSession = Depends(get_session),
):
    """Set one manual category on a posted bank debit for the platform owner in the system company.
    Supply the list item's key, current expected_category and desired category (null clears it).
    Repeating the same target is safe. No payment, mail, balance or order updates.
    Unknown or ineligible debit returns 404, stale selection 409, invalid key or category 422.
    """
    try:
        found = await BankJournalService.set_expense_category(session, operation_key, payload)
    except ExpenseCategoryConflict as exc:
        raise manager_http_error(
            status_code=409, endpoint=ids.SET_MANAGER_BANK_EXPENSE_CATEGORY, error_code="bank_category_conflict",
            message="Категория уже изменилась. Проверьте текущий выбор.",
        ) from exc
    if not found:
        raise manager_http_error(
            status_code=404, endpoint=ids.SET_MANAGER_BANK_EXPENSE_CATEGORY, error_code="bank_expense_not_found",
            message="Расход не найден или исключён из итогов.",
        )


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
