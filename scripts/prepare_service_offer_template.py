"""Prepare a private new revision of the MVN B2B commercial offer form."""

import argparse
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Twips


def _paragraphs(before, model, field, size):
    for text in (f"{{{{#if offer.has_{field}}}}}", f"{{{{ offer.{field} }}}}", f"{{{{/if offer.has_{field}}}}}"):
        paragraph = before.insert_paragraph_before()
        if model._p.pPr is not None:
            paragraph._p.append(deepcopy(model._p.pPr))
        paragraph.paragraph_format.keep_together = False
        paragraph.paragraph_format.keep_with_next = False
        paragraph.add_run(text).font.size = Pt(size)


def revise_offer_form(source: bytes) -> bytes:
    document = Document(BytesIO(source))
    paragraphs = document.paragraphs
    expected = {
        9: "{{#if contract.has_subject}}",
        10: "Предмет предложения: {{ contract.subject }}",
        11: "{{/if contract.has_subject}}",
        14: "{{#if contract.has_delivery_deadline}}",
        15: "Срок поставки: до {{ contract.delivery_deadline }}.",
        16: "{{/if contract.has_delivery_deadline}}",
        17: "{{#if contract.has_no_delivery_deadline}}",
        18: "Срок поставки: в течение 10 банковских дней.",
        19: "{{/if contract.has_no_delivery_deadline}}",
        20: "Условия оплаты: {{ payment.summary }}.",
        27: "{{#if contract.has_additional_conditions}}",
        28: "{{ contract.additional_conditions }}",
        29: "{{/if contract.has_additional_conditions}}",
        30: "",
        31: "С уважением, {{ seller.signer_name }}",
        32: "",
        33: "м.п.",
    }
    if len(paragraphs) != 34 or any(paragraphs[idx].text.strip() != text for idx, text in expected.items()):
        raise ValueError("Unexpected source paragraphs. Review the selected template revision")
    table = document.tables[0]
    header = table.rows[0].cells[1].paragraphs[0]
    if header.text != "Наименование товара" or len(paragraphs[32]._p.xpath(".//w:drawing")) != 2:
        raise ValueError("Unexpected table header or signature objects")

    _paragraphs(paragraphs[9], paragraphs[10], "introduction", 11)
    _paragraphs(paragraphs[9], paragraphs[10], "equipment", 11)
    for field in ("payment", "performance", "delivery"):
        _paragraphs(paragraphs[14], paragraphs[20], field, 12)
    _paragraphs(paragraphs[21], paragraphs[28], "special", 12)
    for index in (*range(9, 12), *range(14, 21), *range(27, 30)):
        element = paragraphs[index]._p
        element.getparent().remove(element)

    first_run = header.runs[0]
    first_run.text = "{{ offer.line_title }}"
    for run in header.runs[1:]:
        run.text = ""
    # 630 twips clips «компл.» at 11 pt in LibreOffice. Keep the total table width.
    table.columns[1].width = Twips(6200)
    table.columns[2].width = Twips(880)
    for row in table.rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(11)
        unit = row.cells[2]._tc.get_or_add_tcPr()
        if unit.find(qn("w:noWrap")) is None:
            unit.append(OxmlElement("w:noWrap"))
    for index in (13, 22, 25):
        for run in paragraphs[index].runs:
            run.font.size = Pt(12)
    for index in (22, 25):
        paragraphs[index].paragraph_format.keep_with_next = True
    for index in (30, 31, 32):
        paragraphs[index].paragraph_format.keep_with_next = True

    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    source = args.source.read_bytes()
    if sha256(source).hexdigest() != args.expected_sha256:
        parser.error("The source checksum differs from the reviewed revision")
    with args.output.open("xb") as target:
        target.write(revise_offer_form(source))
    print(sha256(args.output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
