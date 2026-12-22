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
