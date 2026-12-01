"""MCP adapter for explicit lifecycle commands on scoped native offers."""

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from core.command_actor import CommandActor
from modules.documents.application.lifecycle_commands import (
    DocumentAction,
    ManagedDocumentLifecycleReceipt,
    execute_document_lifecycle_command,
)
from schemas_connector_mcp import ConnectorWriteResult, WriteInput
from schemas_connector_service_order_offer import REVISION


class ConnectorOfferDraftActionInput(WriteInput):
    document_id: int = Field(gt=0)
    expected_document_revision: str = Field(pattern=REVISION)


class ConnectorOfferVoidInput(ConnectorOfferDraftActionInput):
    reason: str = Field(min_length=1, max_length=1000)


OFFER_ACTIONS: dict[str, DocumentAction] = {
    "detach_order_offer_replacement": "detach_replacement",
    "discard_order_offer_draft": "discard_draft",
    "void_order_offer": "void",
}


async def execute_connector_offer_action(
    session: AsyncSession, actor: CommandActor, name: str, inputs: ConnectorOfferDraftActionInput,
) -> ConnectorWriteResult[ManagedDocumentLifecycleReceipt]:
    outcome = await execute_document_lifecycle_command(
        session, actor=actor, document_id=inputs.document_id,
        action=OFFER_ACTIONS[name], expected_revision=inputs.expected_document_revision,
        idempotency_key=inputs.idempotency_key,
        reason=inputs.reason if isinstance(inputs, ConnectorOfferVoidInput) else None,
    )
    return ConnectorWriteResult(result=outcome.value, replayed=outcome.replayed)
