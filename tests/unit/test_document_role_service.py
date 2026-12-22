import pytest

from modules.documents.domain.roles import ROLE_FORMS
from services.document_role_service import DocumentRoleService
from tests.unit.test_document_conditionals import _doc as _single_doc


def _tab(id_, body, children=()):
    return {"tabProperties": {"tabId": id_}, "documentTab": {"body": body}, "childTabs": list(children)}


def _doc(text):
    return {"tabs": [_tab("main", _single_doc(text)["body"])]}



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
    documents.get.return_value.execute.return_value = {"tabs": [_tab("main", {"content": [paragraph]})], "revisionId": "copy-r1"}
    replacements = {"{{name}}": "ООО «Продавец» {{ seller.role_nom }}",
                    **DocumentRoleService.marker_replacements("executor_customer"),
                    "{{document_role_type}}": "executor_customer"}
    service.replace_placeholders("fixture", replacements)
    assert documents.batchUpdate.call_args.kwargs["body"]["writeControl"] == {"requiredRevisionId": "copy-r1"}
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
    from tests.unit.test_document_conditionals import _apply_delete_requests

    text = "{{#if alternative}}\nименуемый в дальнейшем «Продавец»\n{{/if}}\n{{ seller.role_nom }}\n"
    api = MagicMock()
    documents = api.documents()
    documents.get.return_value.execute.side_effect = lambda: {**_doc(text), "revisionId": text_revision}
    text_revision = "before-conditions"
    def apply(*, documentId, body):
        nonlocal text, text_revision
        assert body["writeControl"] == {"requiredRevisionId": text_revision}
        text_revision = "after-conditions"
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
        control = service.render_conditional_blocks(api, "fixture", replacements)
        assert control == {"writeControl": {"requiredRevisionId": "after-conditions"}}
        assert "Продавец" not in text


def test_legacy_preflight_rejects_ambiguous_reference_without_writing(monkeypatch):
    from unittest.mock import MagicMock
    from services.google_service import GoogleDocsService

    service = GoogleDocsService.__new__(GoogleDocsService)
    monkeypatch.setattr(service, "_require_credentials", lambda: object())
    api = MagicMock()
    monkeypatch.setattr("services.google_service.build", lambda *args, **kwargs: api)
    text = 'далее — “Исполнитель”, далее — “Заказчик”. Работу принимает Заказчик.'
    api.documents().get.return_value.execute.return_value = _doc(text)
    with pytest.raises(ValueError, match="Неоднозначное"):
        service.preflight_party_roles("synthetic", {"{{document_role_type}}": "seller_buyer"})
    api.documents().batchUpdate.assert_not_called()
    api.files().copy.assert_not_called()


def test_unreviewed_google_declarations_require_explicit_markers_before_copy(monkeypatch):
    from unittest.mock import MagicMock
    from services.google_service import GoogleDocsService

    service = GoogleDocsService.__new__(GoogleDocsService)
    monkeypatch.setattr(service, "_require_credentials", lambda: object())
    api = MagicMock()
    monkeypatch.setattr("services.google_service.build", lambda *args, **kwargs: api)
    doc = api.documents().get.return_value.execute
    doc.return_value = _doc('далее — “Исполнитель”, далее — “Заказчик”.')
    replacements = {"{{document_role_type}}": "seller_buyer"}
    with pytest.raises(ValueError, match='seller.role_nom'):
        service.preflight_party_roles("synthetic", replacements)
    doc.return_value = _doc('далее — “{{ seller.role_nom }}”, далее — “{{ customer.role_nom }}”.')
    service.preflight_party_roles("synthetic", replacements)
    api.documents().batchUpdate.assert_not_called()
    api.files().copy.assert_not_called()


@pytest.mark.parametrize("story", ["body", "headers", "footers", "footnotes"])
def test_hidden_child_tab_mismatch_rejected_before_copy_or_write(monkeypatch, story):
    from unittest.mock import MagicMock
    from services.google_service import GoogleDocsService

    service = GoogleDocsService.__new__(GoogleDocsService)
    monkeypatch.setattr(service, "_require_credentials", lambda: object())
    api = MagicMock()
    monkeypatch.setattr("services.google_service.build", lambda *a, **kw: api)
    child = _tab("child", {"content": []})
    content = _single_doc('именуемый в дальнейшем «Продавец»')["body"]
    child["documentTab"][story] = content if story == "body" else {"segment": content}
    doc = {"revisionId": "r1", "tabs": [_tab("main", _single_doc("Основной текст")["body"], [child])]}
    api.documents().get.return_value.execute.return_value = doc
    replacements = {**DocumentRoleService.marker_replacements("executor_customer"),
                    "{{document_role_type}}": "executor_customer"}
    for action in (service.preflight_party_roles, service.replace_placeholders):
        with pytest.raises(ValueError, match="Обозначение стороны"):
            action("file", replacements)
    assert all(c.kwargs["includeTabsContent"] is True for c in api.documents().get.call_args_list)
    api.documents().batchUpdate.assert_not_called()
    api.files().copy.assert_not_called()


def test_conditional_in_child_footer_uses_its_own_utf16_indices_and_revisions(monkeypatch):
    from unittest.mock import MagicMock
    from services.google_service import GoogleDocsService

    api = MagicMock()
    service = GoogleDocsService.__new__(GoogleDocsService)
    monkeypatch.setattr(service, "_require_credentials", lambda: object())
    monkeypatch.setattr("services.google_service.build", lambda *a, **kw: api)
    prefix = "📄 "
    hidden = "{{#if other}}именуемый в дальнейшем «Продавец»{{/if}}"
    def doc(revision, text):
        child = _tab("child", _single_doc("{{ seller.role_nom }}")["body"])
        child["documentTab"]["footers"] = {"foot": _single_doc(text)["body"]}
        return {"revisionId": revision, "tabs": [_tab("main", _single_doc("{{customer.role_nom}}")["body"], [child])]}
    api.documents().get.return_value.execute.side_effect = [doc("r1", prefix + hidden), doc("r2", prefix)]
    replacements = {**DocumentRoleService.marker_replacements("executor_customer"),
                    "{{document_role_type}}": "executor_customer", "{{other}}": ""}
    service.replace_placeholders("file", replacements)
    first, second = [call.kwargs["body"] for call in api.documents().batchUpdate.call_args_list]
    assert first == {"writeControl": {"requiredRevisionId": "r1"}, "requests": [
        {"deleteContentRange": {"range": {"tabId": "child", "segmentId": "foot",
                                         "startIndex": 4, "endIndex": 4 + len(hidden)}}}]}
    assert second["writeControl"] == {"requiredRevisionId": "r2"}
    assert all("replaceAllText" in op for op in second["requests"])
    assert all(c.kwargs["includeTabsContent"] is True for c in api.documents().get.call_args_list)
