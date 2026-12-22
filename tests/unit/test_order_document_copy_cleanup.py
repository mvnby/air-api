from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from services import document_service
from services.document_service import DocumentService


@pytest.fixture
def legacy_contract(monkeypatch):
    session = Mock(spec=AsyncSession)
    google = Mock()
    google.copy_template.return_value = {"file_id": "copy", "edit_url": "synthetic-url"}
    strategy = SimpleNamespace(
        order=SimpleNamespace(document_role_type="seller_buyer"), fetch_order=AsyncMock(),
        _prepare_base_variables=AsyncMock(return_value={"{{document_role_type}}": "seller_buyer"}),
        _append_placeholder_aliases=Mock(),
    )
    monkeypatch.setattr(document_service, "get_google_service", lambda: google)
    monkeypatch.setattr(document_service.DocumentFactory, "get_strategy", lambda *args: strategy)
    monkeypatch.setattr(document_service.DocumentTemplateService, "resolve_template_for_generation",
                        AsyncMock(return_value=(None, "source")))
    monkeypatch.setattr(DocumentService, "_get_next_number", AsyncMock(return_value="1"))
    monkeypatch.setattr(DocumentService, "_resolve_base_document", AsyncMock(return_value=(None, None)))
    monkeypatch.setattr(DocumentService, "_apply_proposal_lines", lambda *args: None)
    monkeypatch.setattr(DocumentService, "_build_document_scope", AsyncMock(return_value={}))
    return session, google


@pytest.mark.parametrize(("stage", "trash"), [
    ("replace", True), ("flush", True), ("commit_rejected", True), ("commit_unknown", False), ("refresh", False),
])
async def test_order_document_only_trashes_definitely_uncommitted_copy(legacy_contract, stage, trash):
    session, google = legacy_contract
    error = IntegrityError("COMMIT", None, Exception("rejected")) if stage == "commit_rejected" else RuntimeError(stage)
    stages = {"replace": google.replace_placeholders, "flush": session.flush, "commit_rejected": session.commit,
              "commit_unknown": session.commit, "refresh": session.refresh}
    stages[stage].side_effect = error
    with pytest.raises(type(error)) as exc:
        await DocumentService._create_new_document(session, order_id=1, doc_type="contract")
    assert exc.value is error
    if trash:
        google.delete_file.assert_called_once_with("copy")
    else:
        google.delete_file.assert_not_called()
    if stage == "refresh":
        session.commit.assert_awaited_once()


@pytest.mark.parametrize("bad_id", [None, "", " ", "source", " source "])
async def test_unconfirmed_copy_id_never_writes_or_trashes_source(legacy_contract, bad_id):
    session, google = legacy_contract
    google.copy_template.return_value["file_id"] = bad_id
    with pytest.raises(ValueError, match="отдельной копии"):
        await DocumentService._create_new_document(session, order_id=1, doc_type="contract")
    google.replace_placeholders.assert_not_called()
    google.delete_file.assert_not_called()
    session.commit.assert_not_awaited()
