from datetime import date, datetime

import pytest

from models import CustomerContract
from modules.documents.api.draft_parameter_schemas import ManagedDocumentDraftParameterUpdate
from modules.documents.api.schemas import DocumentLegalEntityItem
from modules.documents.application import DocumentContextSelection, ManagedDocumentService
from modules.documents.application.draft_mutations import ManagedDocumentDraftMutationService
from modules.documents.application.draft_parameters import draft_revision
from tests.integration.test_managed_document_lifecycle import _seed


@pytest.mark.asyncio
async def test_tn2_sender_edits_use_frozen_issuer_and_respect_clears(db, tmp_path):
    scope, order, issuer, storage, _ = await _seed(db, tmp_path, document_type="tn2")
    issuer.entity_type = "individual_entrepreneur"
    issuer.legal_name = "ИП Образцов Дмитрий Викторович"
    basis = CustomerContract(
        customer_id=order.customer_id, legal_entity_id=issuer.id, number="ТН-1",
        valid_from=datetime(2026, 6, 1), valid_until=datetime(2026, 6, 30), status="active",
    )
    db.add(basis)
    await db.commit()
    assert DocumentLegalEntityItem.model_validate(issuer).tn2_personal_name == "Образцов Д. В."
    draft = await ManagedDocumentService.create_draft(
        db, tenant_scope=scope, template_storage=storage,
        selection=DocumentContextSelection(
            order_id=order.id, document_type="tn2", legal_entity_id=issuer.id,
            issue_date=date(2026, 6, 2), base_customer_contract_id=basis.id,
        ),
    )
    values = draft.render_snapshot["values"]
    assert values["waybill.authorized_position"] == values["waybill.handed_position"] == "—"
    assert values["waybill.authorized_name"] == values["waybill.handed_name"] == "Образцов Д. В."
    issuer.legal_name = "ИП Другой Иван Иванович"
    await db.commit()
    details = await ManagedDocumentDraftMutationService.get(db, tenant_scope=scope, document_id=draft.id)
    assert details["tn2_personal_name"] == "Образцов Д. В."

    async def patch(**fields):
        payload = ManagedDocumentDraftParameterUpdate(
            expected_revision=draft_revision(draft),
            transport_terms={"tn2_sender": {"legal_entity_id": issuer.id, "personally": True, **fields}},
        )
        saved = await ManagedDocumentDraftMutationService.update(
            db, tenant_scope=scope, document_id=draft.id, expected_revision=payload.expected_revision,
            changes=payload.model_dump(mode="json", exclude_unset=True, exclude={"expected_revision"}),
        )
        return saved.render_snapshot["values"]

    edited = await patch(authorized_position="Кладовщик", authorized_name="Свой А. Б.", handed_position="")
    assert edited["waybill.handed_position"] == ""
    assert edited["waybill.handed_name"] == "Образцов Д. В."
    disabled = await patch(personally=False)
    assert disabled["waybill.authorized_name"] == "Свой А. Б."
    assert disabled["waybill.handed_name"] == ""
    enabled = await patch(handed_name="")
    assert enabled["waybill.handed_name"] == enabled["waybill.handed_position"] == ""
    assert enabled["waybill.authorized_position"] == "Кладовщик"
    assert enabled["waybill.authorized_name"] == "Свой А. Б."
    with pytest.raises(ValueError, match="Отправитель"):
        await patch(legal_entity_id=issuer.id + 1)
