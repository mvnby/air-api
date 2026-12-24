"""Generate the opt-in source for manual native template version upload."""

from pathlib import Path
from docx import Document


def prepare(path: Path):
    doc = Document()
    doc.add_heading("ТН-2 · печать на бланке · v2", 1)
    doc.add_paragraph(
        "Фиксированная форма A4. Геометрию определяет сервер. "
        "Проверьте PDF на черновике перед выпуском."
    )
    for fields in (
        "waybill.tn2_stock_v2 document.issued_on",
        "seller.unp seller.legal_name seller.legal_address",
        "customer.unp customer.full_name customer.legal_address",
        "basis.type basis.number basis.date",
        "waybill.authorized_position waybill.authorized_name",
        "waybill.handed_position waybill.handed_name",
    ):
        doc.add_paragraph(" ".join("{{ " + key + " }}" for key in fields.split()))
    row = doc.add_table(rows=1, cols=5).rows[0]
    for cell, field in zip(
        row.cells, ("title", "unit", "quantity", "unit_price", "amount"), strict=True
    ):
        cell.text = "{{ line." + field + " }}"
    row.cells[0].text = "{{ lines }}" + row.cells[0].text + " {{ line.country }}"
    doc.save(path)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    prepare(parser.parse_args().destination)
