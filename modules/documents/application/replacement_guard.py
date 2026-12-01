from typing import TypedDict

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from models import Order, OrderDocument
from models.tenancy import TenantScope
from modules.documents.domain import DocumentStatus

from .errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError


ACTIVE_REPLACEMENT_STATUSES = (
    DocumentStatus.DRAFT.value,
    DocumentStatus.ISSUED.value,
    DocumentStatus.SENT.value,
    DocumentStatus.SIGNED.value,
)
REPLACEABLE_STATUSES = frozenset(ACTIVE_REPLACEMENT_STATUSES[1:])


class ReplacementConflict(TypedDict):
    source_document_id: int
    message: str
    can_detach: bool


class DependentReplacementDraftError(ManagedDocumentConflictError):
    def __init__(self, draft_id: int):
        self.draft_id = draft_id
        super().__init__(
            f"У документа есть черновик замены №{draft_id}. "
            "Выпустите замену или завершите её черновик перед аннулированием."
        )


async def replacement_source(
    session: AsyncSession, *, tenant_scope: TenantScope, order_id: int,
    document_id: int, lock: bool = False,
) -> OrderDocument | None:
    query = select(OrderDocument).join(Order, Order.id == OrderDocument.order_id).where(
        OrderDocument.id == document_id,
        OrderDocument.order_id == order_id,
        OrderDocument.tenant_id == tenant_scope.tenant_id,
        Order.tenant_id == tenant_scope.tenant_id,
        Order.storefront_id == tenant_scope.storefront_id,
    )
    if lock:
        # The owning order is already locked by the lifecycle command.
        query = query.with_for_update(of=OrderDocument).execution_options(populate_existing=True)
    return (await session.execute(query)).scalar_one_or_none()


def describe_replacement_conflict(
    draft: OrderDocument, source: OrderDocument | None,
) -> ReplacementConflict | None:
    source_id = draft.replaces_document_id
    if draft.status != DocumentStatus.DRAFT or source_id is None:
        return None
    if source is not None and source.doc_type == draft.doc_type:
        if source.status in REPLACEABLE_STATUSES:
            return None
        if source.status == DocumentStatus.VOID and draft.doc_type == "offer":
            return ReplacementConflict(
                source_document_id=source_id, can_detach=True,
                message=f"Исходное КП №{source_id} аннулировано. Этот черновик можно сделать самостоятельным КП.",
            )
    return ReplacementConflict(
        source_document_id=source_id, can_detach=False,
        message=f"Исходный документ №{source_id} недоступен для замены. Проверьте его статус в истории заказа.",
    )


async def check_replacement_conflict(
    session: AsyncSession, *, tenant_scope: TenantScope, draft: OrderDocument,
) -> ReplacementConflict | None:
    if draft.status != DocumentStatus.DRAFT or getattr(draft, "replaces_document_id", None) is None:
        return None
    source = await replacement_source(
        session, tenant_scope=tenant_scope, order_id=draft.order_id,
        document_id=draft.replaces_document_id,
    )
    return describe_replacement_conflict(draft, source)


async def find_replacement_draft_id(
    session: AsyncSession, *, tenant_scope: TenantScope, source: OrderDocument,
) -> int | None:
    return await session.scalar(select(OrderDocument.id).where(
        OrderDocument.tenant_id == tenant_scope.tenant_id,
        OrderDocument.order_id == source.order_id,
        OrderDocument.replaces_document_id == source.id,
        OrderDocument.status == DocumentStatus.DRAFT,
    ))


async def require_no_replacement_draft(
    session: AsyncSession, *, tenant_scope: TenantScope, source: OrderDocument,
) -> None:
    draft_id = await find_replacement_draft_id(session, tenant_scope=tenant_scope, source=source)
    if draft_id is not None:
        raise DependentReplacementDraftError(draft_id)


async def lock_replacement_target(
    session: AsyncSession,
    *,
    tenant_scope: TenantScope,
    order_id: int,
    document_type: str,
    target_document_id: int,
    replacement_document_id: int | None = None,
) -> OrderDocument:
    target = await replacement_source(
        session, tenant_scope=tenant_scope, order_id=order_id,
        document_id=target_document_id, lock=True,
    )
    if target is None:
        raise ManagedDocumentNotFoundError("Заменяемый документ не найден")
    if target.status not in REPLACEABLE_STATUSES:
        raise ManagedDocumentConflictError(
            "Заменить можно только действующий выпущенный документ"
        )
    if target.doc_type != document_type:
        raise ManagedDocumentConflictError("Документ-замена должен иметь тот же тип")
    duplicate_query = select(OrderDocument.id).where(
        OrderDocument.tenant_id == tenant_scope.tenant_id,
        OrderDocument.replaces_document_id == target_document_id,
        OrderDocument.status.in_(ACTIVE_REPLACEMENT_STATUSES),
    )
    if replacement_document_id is not None:
        duplicate_query = duplicate_query.where(
            OrderDocument.id != replacement_document_id
        )
    duplicate = (await session.execute(duplicate_query.limit(1))).scalar_one_or_none()
    if duplicate is not None:
        raise ManagedDocumentConflictError(
            "Для документа уже готовится или выпущена замена"
        )
    return target
