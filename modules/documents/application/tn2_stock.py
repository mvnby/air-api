"""Only a frozen v2 template version can select this printer."""

from modules.documents.infrastructure.renderers import tn2

from .errors import ManagedDocumentConflictError
from .tn2_values import tn2_values


def is_stock_v2(document_type, schema):
    return document_type == "tn2" and "waybill.tn2_stock_v2" in (schema or {}).get(
        "fields", ()
    )


def stock_files(snapshot, *, pdf_only=False):
    try:
        pdf = tn2.render_pdf(tn2_values(snapshot))
        return None if pdf_only else tn2.fixed_docx(pdf), pdf
    except tn2.LayoutError as exc:
        raise ManagedDocumentConflictError(str(exc)) from exc
