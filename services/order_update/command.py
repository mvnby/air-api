"""Transactional command boundary for a full Manager order update."""

from typing import Any, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from services.command_transaction import command_transaction
from services.worker_assignment_legacy_sync import WorkerAssignmentLegacySync
from services.order_projection_service import OrderProjectionService
from services.order_service import OrderService
from services.order_update.commercial_lines import CommercialLinePatch, apply_commercial_lines
from services.order_update.context import OrderUpdateContext
from services.order_update.customer_fields import apply_customer_fields
from services.order_update.finalize import finalize_order_update
from services.order_update.order_fields import apply_order_fields
from services.tenant_entity_access_service import TenantEntityAccessService
from services.tenant_scope_service import TenantScope


class OrderUpdateCommandService:
    @staticmethod
    def _context(session, order, payload, tenant_scope, fields_set, **kwargs):
        return OrderUpdateContext(
            session=session,
            order_id=order.id,
            order=order,
            payload=payload,
            tenant_scope=tenant_scope,
            fields_set=set(fields_set),
            previous_workflow_type=OrderService._normalize_workflow_type(order.workflow_type),
            previous_status=order.status,
            previous_negotiation_status=OrderService._normalize_negotiation_status(order.negotiation_status),
            previous_execution_status=OrderService._normalize_execution_status(order.execution_status),
            previous_delivery_address=order.delivery_address,
            **kwargs,
        )

    @staticmethod
    async def patch_proposal_lines(
        session: AsyncSession, order, payload, *, tenant_scope: TenantScope, patch: CommercialLinePatch,
    ) -> None:
        """Mutate selected rows only. The caller owns the locked order and transaction."""
        context = OrderUpdateCommandService._context(
            session, order, payload, tenant_scope, payload.model_fields_set,
        )
        await apply_commercial_lines(context, patch=patch)

    @staticmethod
    async def update_order_for_manager(
        session: AsyncSession,
        order_id: int,
        payload: Any,
        *,
        tenant_scope: TenantScope,
        repair_legacy_state: bool = True,
        reconcile_unchanged_payments: bool = True,
    ) -> Optional[Dict[str, Any]]:
        async with command_transaction(session):
            fields_set = getattr(payload, "model_fields_set", None)
            if fields_set is None:
                fields_set = getattr(payload, "__fields_set__", set())
            if {"is_on_hold", "on_hold_reason"} & set(fields_set):
                raise ValueError("Изменяйте ожидание через команду /waiting с актуальной ревизией заказа")
            worker_profiles = {}
            if "installer_id" in fields_set:
                worker_profiles = await WorkerAssignmentLegacySync.prepare(
                    session, tenant_scope, [getattr(payload, "installer_id", None)]
                )
            order = await TenantEntityAccessService.get_order(
                session,
                order_id,
                tenant_scope=tenant_scope,
                for_update=True,
            )
            if not order:
                return None

            from services.maintenance_commercial_guard import guard_order_update
            await guard_order_update(session, order, payload, fields_set)

            if "status" in fields_set and getattr(payload, "status", None) is not None:
                from services.inbox_eligibility import require_unarchived_inbox
                await require_unarchived_inbox(session, "order", order_id)

            context = OrderUpdateCommandService._context(
                session, order, payload, tenant_scope, fields_set, worker_profiles=worker_profiles,
            )

            await apply_order_fields(context)
            await apply_customer_fields(context)
            await apply_commercial_lines(context, reconcile_unchanged_payments=reconcile_unchanged_payments)
            await finalize_order_update(context)
            from services.order_workflow_revision import bump_order_workflow_revision
            await bump_order_workflow_revision(session, order)

        return await OrderProjectionService.get_order_detail_for_manager(
            session,
            order_id,
            tenant_scope=tenant_scope,
            repair_legacy_state=repair_legacy_state,
        )
