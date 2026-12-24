"""Prepare a private DOCX for review. Never upload, activate or overwrite a revision."""

import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph


def _replace_once(document, literal: str, replacement: str) -> Paragraph:
    matches = [p for p in document.paragraphs if literal in p.text]
    if not literal.strip() or len(matches) != 1 or matches[0].text.count(literal) != 1:
        raise ValueError("Ожидалось одно точное совпадение в основном абзаце договора")
    paragraph = matches[0]
    if any(node.tag not in (qn("w:pPr"), qn("w:r")) for node in paragraph._p) or any(
        node.tag not in (qn("w:rPr"), qn("w:t")) for run in paragraph.runs for node in run._r
    ):
        raise ValueError("В абзаце есть вложенные объекты. Проверьте и измените его вручную")
    start = paragraph.text.index(literal)
    end = start + len(literal)
    offset = 0
    for run in paragraph.runs:
        text = run.text
        next_offset = offset + len(text)
        if offset < end and start < next_offset:
            run.text = (text[:start - offset] + replacement if offset <= start else "") + text[end - offset:]
        offset = next_offset
    return paragraph


def revise_contract_form(source: bytes, *, funding: str, payment: str | None = None) -> bytes:
    """Replace only the reviewed text spans. Preserve numbering, styles and adjoining runs."""
    document = Document(BytesIO(source))
    if payment is not None:
        _replace_once(document, payment, "{{ payment.summary }}")
    paragraph = _replace_once(document, funding, "{{ contract.funding_source }}")
    if "{{" in paragraph.text.replace("{{ contract.funding_source }}", "", 1):
        raise ValueError("Для источника финансирования нужен отдельный абзац без других полей")
    paragraph.insert_paragraph_before("{{#if contract.has_funding_source}}")
    end = paragraph.insert_paragraph_before("{{/if contract.has_funding_source}}")
    paragraph._p.addnext(end._p)
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--funding", required=True, help="Дословный источник средств в отдельном абзаце")
    parser.add_argument("--payment", help="Дословное условие оплаты, если в шаблоне ещё нет payment.summary")
    args = parser.parse_args()
    source = args.source.read_bytes()
    if sha256(source).hexdigest() != args.expected_sha256:
        parser.error("Контрольная сумма отличается от проверенной редакции")
    result = revise_contract_form(source, funding=args.funding, payment=args.payment)
    with args.output.open("xb") as target:
        target.write(result)
    print(sha256(result).hexdigest())


if __name__ == "__main__":
    main()
