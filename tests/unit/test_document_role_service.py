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
    replacements = {"{{name}}": "ООО «Продавец» {{ seller.role_nom }}",
                    **DocumentRoleService.marker_replacements("executor_customer"),
                    "{{document_role_type}}": "executor_customer"}
    service.replace_placeholders("fixture", replacements)
    output = original
    for request in documents.batchUpdate.call_args.kwargs["body"]["requests"]:
        change = request["replaceAllText"]
        output = output.replace(change["containsText"]["text"], change["replaceText"])
    assert output == "Исполнитель не является продавцом оборудования. Гарантия продавца. ООО «Продавец» {{ seller.role_nom }}"
    documents.batchUpdate.reset_mock()
    paragraph["paragraph"]["elements"] = [{"textRun": {"content": "Про"}}, {"textRun": {"content": "давец:"}}]
    with pytest.raises(Exception, match="Обозначение стороны"):
        service.replace_placeholders("fixture", replacements)
    documents.batchUpdate.assert_not_called()


@pytest.mark.parametrize("visible", [False, True])
def test_google_checks_projected_conditional_declaration(visible):
    from unittest.mock import MagicMock
    from services.google_service import GoogleDocsService
    from tests.unit.test_document_conditionals import _apply_delete_requests, _doc

    text = "{{#if alternative}}\nименуемый в дальнейшем «Продавец»\n{{/if}}\n{{ seller.role_nom }}\n"
    api = MagicMock()
    documents = api.documents()
    documents.get.return_value.execute.side_effect = lambda: _doc(text)
    def apply(*, documentId, body):
        nonlocal text
        text = _apply_delete_requests(text, body["requests"])
        return MagicMock()
    documents.batchUpdate.side_effect = apply
    service = GoogleDocsService.__new__(GoogleDocsService)
    replacements = {**DocumentRoleService.marker_replacements("executor_customer"),
                    "{{document_role_type}}": "executor_customer", "{{alternative}}": visible}
    if visible:
        with pytest.raises(ValueError, match="Обозначение стороны"):
            service.render_conditional_blocks(api, "fixture", replacements)
    else:
        service.render_conditional_blocks(api, "fixture", replacements)
        assert "Продавец" not in text
