"""Private evidence for a Manager-confirmed installation example."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from models import Customer, Order, OrderDocument, OrderStatus
from models.common import ClosingResult
from models.tenancy import TenantScope
from modules.documents.domain.consumer_terms import STAGED_INSTALLATION_DOCUMENT_TYPES
from modules.documents.domain.contract_amendment import ACTIVE_STATUSES, TYPE as AMENDMENT_TYPE
from services.tenant_entity_access_service import TenantEntityAccessService


@dataclass(frozen=True, slots=True)
class InstallationCaseSource:
    document_id: int
    completed_on: date
    price_byn: Decimal


def _amount(value: object) -> Decimal:
    # Native commercial rows are emitted by value_formatters.money in BYN.
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}\.[0-9]{2}", value):
        raise ValueError("Invalid frozen amount")
    return Decimal(value)


def _work_price(snapshot: dict, *, tenant_id: int, order_id: int, doc_type: str) -> Decimal | None:
    try:
        meta = snapshot["meta"]
        if (meta["tenant_id"], meta["order_id"], meta["document_type"]) != (tenant_id, order_id, doc_type):
            return None
        # A two-stage act documents only the first acceptance.
        conditions = snapshot["conditions"]
        if conditions["installation.single_stage"] is not True or conditions["installation.two_stages"] is not False:
            return None
        values = snapshot["values"]
        if values["totals.currency"] != "BYN":
            return None
        lines = snapshot["table_rows"]["lines"]
        if not isinstance(lines, list):
            return None
        work = total = Decimal("0.00")
        for line in lines:
            amount = _amount(line["line.amount"])
            if line["line.kind"] == "service":
                work += amount
            elif line["line.kind"] != "product":
                return None
            total += amount
        if work > 0 and total == _amount(values["totals.amount"]):
            return work
    except (KeyError, TypeError, ValueError):
        # Legacy/incomplete snapshots cannot support an exact public amount.
        return None
    return None


async def read_installation_case(
    session: AsyncSession, tenant_scope: TenantScope, order_id: int,
) -> InstallationCaseSource | None:
    """Read the dated service subtotal of an unambiguous active installation act.

    Issuance alone proves neither signature nor permission to publish. The caller
    must independently confirm completion and consent and bind the document ID.
    """
    query = (
        select(
            OrderDocument.id, OrderDocument.doc_type, OrderDocument.official_date,
            OrderDocument.official_number, OrderDocument.issued_at, OrderDocument.render_snapshot,
        )
        .join(Order, Order.id == OrderDocument.order_id)
        .outerjoin(Customer, Customer.id == Order.customer_id)
        .where(
            TenantEntityAccessService.order_clause(tenant_scope),
            TenantEntityAccessService.order_customer_clause(tenant_scope),
            Order.id == order_id,
            Order.status == OrderStatus.CLOSED,
            Order.closing_result == ClosingResult.WON,
            Order.linked_order_id.is_(None),
            OrderDocument.tenant_id == tenant_scope.tenant_id,
            OrderDocument.origin.is_(None),
            OrderDocument.status.in_(ACTIVE_STATUSES),
            OrderDocument.voided_at.is_(None),
            # Another act or amendment makes a single historical price ambiguous.
            OrderDocument.doc_type.in_((*STAGED_INSTALLATION_DOCUMENT_TYPES, AMENDMENT_TYPE)),
        )
        .limit(2)
    )
    rows = (await session.execute(query)).all()
    if len(rows) != 1:
        return None
    document_id, kind, day, number, issued_at, snapshot = rows[0]
    if kind not in STAGED_INSTALLATION_DOCUMENT_TYPES or not number or not issued_at:
        return None
    if day is None or day > datetime.now(ZoneInfo("Europe/Minsk")).date():
        return None
    price = _work_price(snapshot, tenant_id=tenant_scope.tenant_id, order_id=order_id, doc_type=kind)
    if price is None:
        return None
    return InstallationCaseSource(document_id=document_id, completed_on=day, price_byn=price)
