"""Transactional Manager order deletion with durable external cleanup."""

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from models.order import (
    BankReceipt,
    Order,
    OrderDocument,
    OrderInstaller,
    OrderProductLink,
    OrderProposal,
    OrderServiceLink,
    OrderWorkStage,
    OutgoingEmail,
    Payment,
)
from models.maintenance_continuation import MaintenanceContinuation
from models.maintenance_observation import MaintenanceObservation
from models.order_inspection import OrderInspectionRevision
from models.incoming_mail import IncomingMail
from models.service_asset import EquipmentOrderLink
from models.order_document_external_file import OrderDocumentExternalFile
from services.bank_receipt_locking import enter_receipt_write
from services.command_transaction import command_transaction
from services.document_service import DocumentService
from services.order_document_cleanup_service import OrderDocumentCleanupService
from services.tenant_entity_access_service import TenantEntityAccessService
from services.tenant_scope_service import TenantScope


class OrderHasMaintenanceObservations(Exception):
    """The source order is immutable provenance and cannot be hard-deleted."""


class OrderHasDiagnosticInspections(Exception):
    """Saved diagnostic provenance must remain attached to its source order."""


class OrderHasExternalEvidence(Exception):
    """The order is needed to retain its private evidence history."""


class OrderDeleteCommandService:
    @staticmethod
    async def delete_order(
        session: AsyncSession,
        order_id: int,
        *,
        tenant_scope: TenantScope,
    ) -> bool:
        async with command_transaction(session):
            await enter_receipt_write(session, batch=True)
            order = await TenantEntityAccessService.get_order(
                session,
                order_id,
                tenant_scope=tenant_scope,
                for_update=True,
            )
            if not order:
                raise ValueError(f"Order {order_id} not found")

            # Serialize with observation creation on the same order lock. Refuse
            # before document cleanup, audit detachment or dependent-row writes.
            if await session.scalar(sa.select(MaintenanceObservation.id).where(
                MaintenanceObservation.source_order_id == order_id
            ).limit(1)) is not None:
                raise OrderHasMaintenanceObservations(
                    "Нельзя удалить исходный заказ: сохранены замечания ТО. "
                    "Заказ необходим для сохранения их истории."
                )

            if await session.scalar(sa.select(MaintenanceContinuation.id).where(
                (MaintenanceContinuation.source_order_id == order_id) | (MaintenanceContinuation.order_id == order_id)
            ).limit(1)) is not None:
                raise OrderHasMaintenanceObservations("Нельзя удалить связанное продолжение ТО: сохранены источники дефектных актов.")

            if await session.scalar(sa.select(OrderInspectionRevision.id).where(
                OrderInspectionRevision.order_id == order_id
            ).limit(1)) is not None:
                raise OrderHasDiagnosticInspections("Нельзя удалить заказ с сохранёнными осмотрами оборудования.")
            external_files = sa.exists().where(OrderDocumentExternalFile.document_id == OrderDocument.id)
            if await session.scalar(sa.select(OrderDocument.id).where(
                OrderDocument.order_id == order_id,
                sa.or_(OrderDocument.origin == "external_upload", external_files),
            ).limit(1)) is not None:
                raise OrderHasExternalEvidence("Нельзя удалить заказ с сохранёнными внешними документами.")

            documents = await DocumentService.list_order_documents(
                session,
                order_id,
                tenant_scope=tenant_scope,
            )
            await OrderDocumentCleanupService.enqueue_order_documents(
                session,
                order_id=order_id,
                documents=documents or [],
                tenant_scope=tenant_scope,
            )

            # Keep audit/history rows but detach them from the hard-deleted order.
            await session.execute(
                sa.update(BankReceipt)
                .where(BankReceipt.matched_order_id == order_id)
                .values(
                    status="requires_review",
                    matched_order_id=None,
                    matched_payment_id=None,
                    match_meta={
                        "reason": "matched_order_deleted",
                        "deleted_order_id": order_id,
                    },
                )
            )
            await session.execute(
                sa.update(OutgoingEmail)
                .where(OutgoingEmail.order_id == order_id)
                .values(order_id=None)
            )
            await session.execute(
                sa.update(IncomingMail)
                .where(IncomingMail.order_id == order_id)
                .values(order_id=None)
            )
            await session.execute(
                sa.delete(OrderProductLink).where(
                    OrderProductLink.order_id == order_id
                )
            )
            await session.execute(
                sa.delete(OrderServiceLink).where(
                    OrderServiceLink.order_id == order_id
                )
            )
            await session.execute(
                sa.delete(OrderWorkStage).where(OrderWorkStage.order_id == order_id)
            )
            await session.execute(
                sa.delete(OrderInstaller).where(OrderInstaller.order_id == order_id)
            )
            await session.execute(
                sa.delete(Payment).where(Payment.order_id == order_id)
            )
            await session.execute(
                sa.delete(OrderDocument).where(OrderDocument.order_id == order_id)
            )
            await session.execute(
                sa.delete(OrderProposal).where(OrderProposal.order_id == order_id)
            )
            await session.execute(
                sa.delete(EquipmentOrderLink).where(EquipmentOrderLink.order_id == order_id)
            )
            await session.execute(sa.delete(Order).where(Order.id == order_id))
            await session.flush()

        return True
