"""Prepare a private payment-request DOCX from Kitlane template 49, version 8."""

import argparse
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from lxml import etree


SOURCE_SHA256 = "3219a76558152dd42cb754cd08418989237db0dfef04a8ca74d894f8ef9b7833"


def marker(flag, opening):
    p = OxmlElement("w:p")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "{{" + ("#if " if opening else "/if ") + flag + "}}"
    run.append(text)
    p.append(run)
    return p


def conditional(flag, *paragraphs):
    return [marker(flag, True), *paragraphs, marker(flag, False)]


def revise_body(xml):
    root = parse_xml(xml)
    paragraphs = root.body.findall(qn("w:p"))

    def find(text):
        return next(p for p in paragraphs if p.text == text)

    payer = find("Плательщик: {{ customer.full_name }}, {{ customer.legal_address }}")
    unp = find("УНП: {{ customer.unp }}\nIBAN: {{ customer.iban }}, {{ customer.bank_name }}")
    bic = find("BIC: {{ customer.bic }}\t\n")

    compact_payer = deepcopy(payer)
    name, address = compact_payer.xpath("./w:r/w:t")
    name.text = name.text.removesuffix(", ") + "{{#if invoice.has_buyer_legal_address}}, "
    address.text += "{{/if invoice.has_buyer_legal_address}}"

    compact_unp = deepcopy(unp)
    runs = compact_unp.findall(qn("w:r"))
    runs[1].remove(runs[1].find(qn("w:br")))
    for run in runs[2:]:
        compact_unp.remove(run)

    compact_details = [compact_unp]
    for field, label in (("iban", "IBAN"), ("bank_name", "Банк"), ("bic", "BIC")):
        detail = deepcopy(bic)
        label_run, value_run, trailing_break = detail.findall(qn("w:r"))
        label_run.find(qn("w:t")).text = label
        value_run.find(qn("w:t")).text = ": {{ customer." + field + " }}"
        detail.remove(trailing_break)
        compact_details.extend(conditional("invoice.has_buyer_" + field, detail))

    # Keep the subject between the payer and UNP and preserve original runs in
    # the standard branch (including its manual line breaks).
    for original, compact in ((payer, [compact_payer]), (unp, compact_details), (bic, [])):
        if compact:
            for node in conditional("invoice.itemize_buyer", *compact):
                original.addprevious(node)
        original.addprevious(marker("invoice.use_standard_buyer", True))
        original.addnext(marker("invoice.use_standard_buyer", False))
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def revise_template(source):
    if sha256(source).hexdigest() != SOURCE_SHA256:
        raise ValueError("Expected the immutable DOCX from template 49, version 8")
    output = BytesIO()
    with ZipFile(BytesIO(source)) as original, ZipFile(output, "w") as revised:
        for part in original.infolist():
            data = original.read(part)
            if part.filename == "word/document.xml":
                data = revise_body(data)
            revised.writestr(part, data)
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = revise_template(args.source.read_bytes())
    with args.output.open("xb") as target:
        target.write(result)
    print(sha256(result).hexdigest(), args.output)


if __name__ == "__main__":
    main()
