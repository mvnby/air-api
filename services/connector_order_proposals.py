"""MCP adapter for versioned order proposals, independent of order workflow type."""

from dataclasses import dataclass

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import or_
from sqlmodel import select

from core.config import settings
from models import Order, OrderDocument, OrderProposal
from modules.documents.domain.contract_amendment import BASIS_TYPES
from schemas_connector_order_proposals import (
    ConnectorProposalDetail,
    OrderProposalsResult,
    ProposalActionAvailability,
    ProposalCommandResult,
    ProposalSummary,
)
from schemas_manager_orders import OrderProposalCreatePayload, OrderProposalUpdatePayload
from services.authenticated_command_service import AuthenticatedCommandService
from services.connector_order_proposal_lines import (
    plan_proposal_line_changes,
    proposal_line_snapshots,
    proposal_total,
)
from services.maintenance_commercial_guard import approved_proposal_ids
from services.order_proposal_command_service import OrderProposalCommandService
from services.order_proposal_lifecycle import (
    PROPOSAL_STATUS_APPROVED, PROPOSAL_STATUS_READY, PROPOSAL_STATUS_SENT,
)
from services.order_proposal_version import proposal_version, proposals_version
from services.order_service import OrderService
from services.order_update.command import OrderUpdateCommandService
from services.public_write_idempotency_service import PublicWriteCommandResponse
from services.tenant_entity_access_service import TenantEntityAccessService


_COMMANDS = {
    "create_order_proposal": "create",
    "duplicate_order_proposal": "duplicate",
    "rename_order_proposal": "rename",
    "select_order_proposal": "select",
    "archive_order_proposal": "archive",
    "edit_order_proposal_lines": "edit_lines",
}
ORDER_PROPOSAL_TOOLS = {*_COMMANDS, "get_order_proposals", "preview_order_proposal_lines"}
_PROPOSAL_ACTIONS = ("duplicate", "rename", "select", "archive", "edit_lines")
_SIGNED_CONTRACT = "Изменения по подписанному договору оформляются как допсоглашение"


class ConnectorProposalConflict(ValueError):
    def __init__(self, message, *, code, order_id, proposals_version, proposal_id,
                 proposal_version, selected_proposal_id, next_step):
        super().__init__(message)
        self.code = code
        self.details = {
            "order_id": order_id,
            "proposal_id": proposal_id,
            "proposals_version": proposals_version,
            "proposal_version": proposal_version,
            "selected_proposal_id": selected_proposal_id,
            "next_step": next_step,
            "manager_url": _manager_url(order_id, proposal_id),
        }


def _manager_url(order_id: int, proposal_id: int | None = None) -> str:
    url = f"{settings.MANAGER_BASE_URL.rstrip('/')}/orders/{order_id}"
    return f"{url}?proposalId={proposal_id}" if proposal_id is not None else url


@dataclass(frozen=True)
class _OrderProposals:
    order: Order
    version: str
    maintenance_approved_ids: set[int]
    signed_basis_proposal_ids: set[int | None]
    has_native_signed_basis: bool
    read_only: bool

    @property
    def selected_id(self) -> int | None:
        return next((p.id for p in self.order.proposals if p.is_selected and not p.is_archived), None)

    @property
    def status(self) -> str:
        return OrderService._status_value(self.order.status)

    def get(self, proposal_id: int) -> OrderProposal:
        result = next((p for p in self.order.proposals if p.id == proposal_id), None)
        if result is None:
            raise HTTPException(404, "Вариант не найден в заказе")
        return result

    def blocked_reason(self, action, proposal=None):
        if self.read_only:
            return "Для этого рабочего пространства доступен только просмотр"
        if self.order.linked_order_id is not None:
            return "Откройте связанный действующий заказ"
        if self.status == "new_lead":
            return "Сначала переведите входящее обращение в переговоры"
        if self.status == "execution":
            if self.signed_basis_proposal_ids:
                return _SIGNED_CONTRACT
            return "Заказ в исполнении. Согласуйте дополнительные работы отдельно в Manager."
        if self.status == "closed":
            return "Завершённый заказ доступен для просмотра"
        if self.status != "negotiation":
            return "Изменения состава доступны для заказа в переговорах"
        if proposal is None:
            if (
                not any(not p.is_archived for p in self.order.proposals)
                and self.order.proposal_status in {PROPOSAL_STATUS_SENT, PROPOSAL_STATUS_APPROVED}
            ):
                return "Проверьте историческое предложение в Manager перед созданием варианта"
            return None
        if proposal.is_archived:
            return "Вариант находится в архиве"
        if action == "duplicate":
            return None
        signed = proposal.id in self.signed_basis_proposal_ids or (
            None in self.signed_basis_proposal_ids and proposal.id == self.selected_id
        )
        changes_selection = action == "select" or (action == "archive" and proposal.is_selected)
        if signed or (changes_selection and self.signed_basis_proposal_ids):
            return _SIGNED_CONTRACT
        if proposal.id in self.maintenance_approved_ids or (changes_selection and self.maintenance_approved_ids):
            return "Изменения состава согласованного ТО требуют нового предложения и явного согласия клиента"
        if action == "edit_lines" and proposal.status in {PROPOSAL_STATUS_SENT, PROPOSAL_STATUS_APPROVED, "accepted"}:
            return "Вариант отправлен или согласован. Скопируйте его в новый черновик."
        if action == "select" and proposal.is_selected:
            return "Вариант уже выбран"
        if action == "archive" and sum(not p.is_archived for p in self.order.proposals) == 1:
            return "Сначала создайте ещё один действующий вариант"
        return None

    def conflict(self, message, *, proposal=None, commercial_version=None,
                 code="proposal_conflict", next_step="get_order_proposals"):
        if message == _SIGNED_CONTRACT:
            next_step = "list_contract_amendment_bases" if self.has_native_signed_basis else "open_manager"
        return ConnectorProposalConflict(
            message, code=code, order_id=self.order.id, proposals_version=self.version,
            proposal_id=proposal.id if proposal is not None else None,
            proposal_version=commercial_version, selected_proposal_id=self.selected_id,
            next_step=next_step,
        )


async def _load(session, actor, order_id: int) -> _OrderProposals:
    try:
        order = await OrderProposalCommandService.load_order(
            session, order_id, tenant_scope=actor.tenant_scope,
        )
    except ValueError as exc:
        raise HTTPException(404, "Заказ не найден") from exc
    signed_bases = (await session.execute(select(OrderDocument.proposal_id, OrderDocument.status).where(
        OrderDocument.order_id == order.id,
        OrderDocument.tenant_id == actor.tenant_scope.tenant_id,
        OrderDocument.doc_type.in_(BASIS_TYPES),
        or_(OrderDocument.status == "signed", OrderDocument.external_status == "signed"),
    ))).all()
    return _OrderProposals(
        order, proposals_version(order), await approved_proposal_ids(session, order.id),
        {row.proposal_id for row in signed_bases},
        any(row.status == "signed" for row in signed_bases), actor.tenant_scope.demo_read_only,
    )


def _availability(reason):
    return ProposalActionAvailability(allowed=reason is None, reason=reason)


def _summary(state, proposal):
    actions = {action: _availability(state.blocked_reason(action, proposal)) for action in _PROPOSAL_ACTIONS}
    substitute = (
        OrderProposalCommandService.replacement_for_archive(state.order, proposal)
        if actions["archive"].allowed else None
    )
    return ProposalSummary(
        id=proposal.id, name=proposal.name, status=proposal.status,
        is_selected=proposal.is_selected, is_archived=proposal.is_archived,
        sort_order=proposal.sort_order, actions=actions,
        archive_selects_proposal_id=substitute.id if substitute else None,
    )


async def _read(session, actor, inputs):
    state = await _load(session, actor, inputs.order_id)
    order = state.order
    detail = None
    if inputs.proposal_id is not None:
        proposal = state.get(inputs.proposal_id)
        version = await proposal_version(session, order.id, proposal.id)
        products, services = await proposal_line_snapshots(session, order, proposal.id)
        detail = ConnectorProposalDetail(
            **_summary(state, proposal).model_dump(),
            proposal_version=version,
            products=products, services=services, total_byn=proposal_total(order, proposal.id),
        )
    return OrderProposalsResult(
        order_id=order.id, order_status=state.status, workflow_type=order.workflow_type,
        service_type=(order.technical_meta or {}).get("service_type"),
        selected_proposal_id=state.selected_id, proposals_version=state.version,
        create=_availability(state.blocked_reason("create")), proposal=detail,
        proposals=[_summary(state, p) for p in sorted(order.proposals, key=lambda p: (p.sort_order, p.id))],
        manager_url=_manager_url(order.id, inputs.proposal_id),
    )


async def _checked_command(session, actor, inputs, action):
    state = await _load(session, actor, inputs.order_id)
    proposal = state.get(inputs.proposal_id) if hasattr(inputs, "proposal_id") else None
    commercial_version = await proposal_version(session, state.order.id, proposal.id) if proposal else None
    expected_commercial = getattr(inputs, "expected_proposal_version", None)
    if inputs.expected_proposals_version != state.version or (
        expected_commercial is not None and expected_commercial != commercial_version
    ):
        raise state.conflict(
            "Заказ или вариант изменился. Прочитайте актуальные данные перед повтором.",
            proposal=proposal, commercial_version=commercial_version, code="version_conflict",
        )
    reason = state.blocked_reason(action, proposal)
    if reason is not None:
        raise state.conflict(reason, proposal=proposal, commercial_version=commercial_version)
    return state, proposal, commercial_version


async def _line_plan(session, actor, state, proposal, version, inputs):
    try:
        plan = await plan_proposal_line_changes(session, actor.tenant_scope, state.order, inputs)
    except ValidationError:
        raise
    except ValueError as exc:
        raise state.conflict(str(exc), proposal=proposal, commercial_version=version) from exc
    if proposal.status == PROPOSAL_STATUS_READY and plan.preview.total_byn <= 0:
        raise state.conflict(
            "У готового к отправке варианта сумма должна быть больше нуля. Создайте черновик.",
            proposal=proposal, commercial_version=version,
        )
    return plan


async def _edit_lines(session, actor, state, proposal, version, inputs):
    plan = await _line_plan(session, actor, state, proposal, version, inputs)
    expected_preview = inputs.expected_preview_fingerprint
    if (expected_preview or plan.needs_preview_confirmation) and expected_preview != plan.preview.preview_fingerprint:
        raise state.conflict(
            "Откройте актуальный предпросмотр изменений цены и подтвердите его",
            proposal=proposal, commercial_version=version,
            code="preview_required", next_step="preview_order_proposal_lines",
        )
    await OrderUpdateCommandService.patch_proposal_lines(
        session, state.order, plan.payload, tenant_scope=actor.tenant_scope, patch=plan.patch,
    )


async def _mutation(session, actor, inputs, action):
    state, proposal, version = await _checked_command(session, actor, inputs, action)
    order = state.order
    try:
        if action == "edit_lines":
            await _edit_lines(session, actor, state, proposal, version, inputs)
        elif action in {"create", "duplicate"}:
            source_id = proposal.id if proposal is not None else None
            proposal = await OrderProposalCommandService.apply_creation(
                session, order, OrderProposalCreatePayload(name=inputs.name, duplicate_from_proposal_id=source_id),
            )
        elif action == "select":
            await OrderProposalCommandService.set_selection(session, order, proposal, record_send_timestamp=False)
        else:
            payload = (
                OrderProposalUpdatePayload(name=inputs.name) if action == "rename"
                else OrderProposalUpdatePayload(is_archived=True)
            )
            await OrderProposalCommandService.apply_update(
                session, order, proposal.id, payload, record_send_timestamp=False,
            )
    except (ConnectorProposalConflict, ValidationError):
        raise
    except ValueError as exc:
        raise state.conflict(str(exc), proposal=proposal, commercial_version=version) from exc
    if action != "edit_lines":
        await OrderService._refresh_order_financials(session, order, reconcile_payment_state=False)
    return ProposalCommandResult(
        action=action, order_id=order.id, proposal_id=proposal.id, proposal_status=proposal.status,
        selected_proposal_id=state.selected_id, proposals_version=proposals_version(order),
        proposal_version=await proposal_version(session, order.id, proposal.id),
        total_byn=proposal_total(order, proposal.id), manager_url=_manager_url(order.id, proposal.id),
    )


async def execute_order_proposal_tool(session, actor, name, inputs):
    if name == "get_order_proposals":
        return await _read(session, actor, inputs)
    if name == "preview_order_proposal_lines":
        state, proposal, version = await _checked_command(session, actor, inputs, "edit_lines")
        return (await _line_plan(session, actor, state, proposal, version, inputs)).preview

    async def operation():
        result = await _mutation(session, actor, inputs, _COMMANDS[name])
        return PublicWriteCommandResponse(result, resource_type="order_proposal", resource_id=result.proposal_id)

    outcome = await AuthenticatedCommandService.execute(
        session, actor=actor, command_name=name, idempotency_key=inputs.idempotency_key,
        payload=inputs.model_dump(mode="json", exclude={"idempotency_key"}, exclude_unset=True),
        response_model=ProposalCommandResult, operation=operation,
    )
    if outcome.replayed and await TenantEntityAccessService.get_order(
        session, outcome.value.order_id, tenant_scope=actor.tenant_scope,
    ) is None:
        raise HTTPException(404, "Заказ не найден")
    return {"result": outcome.value, "replayed": outcome.replayed}
