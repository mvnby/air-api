import pytest

from modules.documents.domain.roles import ROLE_FORMS
from services.document_role_service import DocumentRoleService


@pytest.mark.parametrize("role_type", ROLE_FORMS)
def test_only_explicit_role_markers_are_replaced(role_type):
    replacements = DocumentRoleService.marker_replacements(role_type)
    seller, customer = ROLE_FORMS[role_type]
    assert replacements["{{seller.role_nom}}"] == seller.nom.capitalize()
    assert replacements["{{ customer.role_ins }}"] == customer.ins.capitalize()
    assert all(key.startswith("{{") and key.endswith("}}") for key in replacements)


def test_google_batch_only_substitutes_role_markers_in_template(monkeypatch):
    from unittest.mock import MagicMock
    from services.google_service import GoogleDocsService

    service = GoogleDocsService.__new__(GoogleDocsService)
    monkeypatch.setattr(service, "_require_credentials", lambda: object())
    api = MagicMock()
    monkeypatch.setattr("services.google_service.build", lambda *args, **kwargs: api)
    documents = api.documents()
    original = "{{ seller.role_nom }} не является продавцом оборудования. Гарантия продавца. {{name}}"
    paragraph = {"paragraph": {"elements": [{"textRun": {"content": original}}]}}
    documents.get.return_value.execute.return_value = {"body": {"content": [paragraph]}}
    replacements = {**DocumentRoleService.marker_replacements("executor_customer"),
                    "{{document_role_type}}": "executor_customer", "{{name}}": "ООО «Продавец»"}
    service.replace_placeholders("fixture", replacements)
    output = original
    for request in documents.batchUpdate.call_args.kwargs["body"]["requests"]:
        change = request["replaceAllText"]
        output = output.replace(change["containsText"]["text"], change["replaceText"])
    assert output == "Исполнитель не является продавцом оборудования. Гарантия продавца. ООО «Продавец»"
    documents.batchUpdate.reset_mock()
    paragraph["paragraph"]["elements"] = [{"textRun": {"content": "Про"}}, {"textRun": {"content": "давец:"}}]
    with pytest.raises(Exception, match="Обозначение стороны"):
        service.replace_placeholders("fixture", replacements)
    documents.batchUpdate.assert_not_called()
