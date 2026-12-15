import base64
from hashlib import sha256

import pytest

from modules.documents.application.errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from services.connector_equipment_draft_preview import EquipmentDraftPreviewInput, preview_equipment_draft, preview_order_tn2_draft
from services.connector_service_order_document import prepare_service_order_contract
from tests.integration.test_connector_service_order_document import _setup, document_db


@pytest.mark.asyncio
async def test_exact_contract_preview(document_db, tmp_path, monkeypatch):
    actor, command, storage, _, _ = await _setup(document_db, tmp_path)
    saved = await prepare_service_order_contract(document_db, actor, command, template_storage=storage)
    monkeypatch.setattr("services.connector_equipment_draft_preview.PrivateTemplateSourceStorage", lambda _: storage)
    inputs = EquipmentDraftPreviewInput(order_id=command.order_id, proposal_id=command.proposal_id,
        document_id=saved.document_id, document_revision=saved.document_revision)
    result = await preview_equipment_draft(document_db, actor, inputs)
    content = base64.b64decode(result.content[1].resource.blob)
    assert content.startswith(b"PK") and result.structuredContent["sha256"] == sha256(content).hexdigest()
    with pytest.raises(ManagedDocumentNotFoundError):
        await preview_equipment_draft(document_db, actor, inputs.model_copy(update={"proposal_id": 999999}))
    with pytest.raises(ManagedDocumentConflictError):
        await preview_equipment_draft(document_db, actor, inputs.model_copy(update={"document_revision": "0" * 64}))
    with pytest.raises(ManagedDocumentNotFoundError):
        await preview_order_tn2_draft(document_db, actor, inputs)
    from models import OrderDocument
    doc = await document_db.get(OrderDocument, saved.document_id)
    doc.google_edit_url = "https://example.invalid/synthetic"
    await document_db.flush()
    with pytest.raises(ManagedDocumentConflictError, match="синхронизацию"):
        await preview_equipment_draft(document_db, actor, inputs)
