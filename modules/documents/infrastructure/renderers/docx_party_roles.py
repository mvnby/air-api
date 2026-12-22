"""Detect role metadata from historical templates."""
from __future__ import annotations

from io import BytesIO
import re

from docx import Document

from modules.documents.domain.roles import ROLE_FORMS
from .docx_conditions import DocxConditionProcessor


_PLACEHOLDER = re.compile(r"{{.*?}}", re.DOTALL)


def detect_template_role_type(source: bytes) -> str | None:
    """Infer only an unambiguous pair from template literals, never field values."""
    document = Document(BytesIO(source))
    text = "\n".join(
        _PLACEHOLDER.sub("", paragraph.text).lower()
        for paragraphs in DocxConditionProcessor()._all_paragraph_collections(document)
        for paragraph in paragraphs
    )
    words = set(re.findall(r"[а-яё]+", text))
    matches = [
        name for name, (seller, customer) in ROLE_FORMS.items()
        if words.intersection(seller.values()) and words.intersection(customer.values())
    ]
    return matches[0] if len(matches) == 1 else None
