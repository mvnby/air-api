"""MCP adapter for explicit lifecycle commands on scoped native offers."""

from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession

from core.command_actor import CommandActor
from modules.documents.application.lifecycle_commands import (
    ManagedDocumentLifecycleReceipt,
    execute_document_lifecycle_command,
)
from schemas_connector_mcp import ConnectorWriteResult, WriteInput
from schemas_connector_service_order_offer import REVISION


class ConnectorOfferDraftActionInput(WriteInput):
    document_id: int = Field(gt=0)
    expected_document_revision: str = Field(pattern=REVISION)


OFFER_DRAFT_ACTIONS = {
    "detach_order_offer_replacement": "detach_replacement",
    "discard_order_offer_draft": "discard_draft",
}


async def execute_connector_offer_draft_action(
    session: AsyncSession, actor: CommandActor, name: str, inputs: ConnectorOfferDraftActionInput,
) -> ConnectorWriteResult[ManagedDocumentLifecycleReceipt]:
    outcome = await execute_document_lifecycle_command(
        session, actor=actor, document_id=inputs.document_id,
        action=OFFER_DRAFT_ACTIONS[name], expected_revision=inputs.expected_document_revision,
        idempotency_key=inputs.idempotency_key,
    )
    return ConnectorWriteResult(result=outcome.value, replayed=outcome.replayed)
