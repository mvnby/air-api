from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pytest
from pypdf import PdfReader

from modules.documents.application.tn2_stock import stock_files

FIXTURES = Path(__file__).parents[1] / "fixtures/tn2"


def example():
    return {
        "conditions": {"seller.is_not_vat_payer": True},
        "values": {
            "document.issued_on": "12.01.2000",
            "seller.legal_name": "Индивидуальный предприниматель Образцов Даниил Витальевич",
            "seller.unp": "000000000",
            "seller.legal_address": "000000, г. Примерск, ул. Образцовая, 12",
            "customer.full_name": "Унитарное предприятие «Учебный пример» ЗАО «Образец торговли»",
            "customer.unp": "000000001",
            "customer.legal_address": "000001, г. Примерск, ул. Демонстрационная, 12а",
            "basis.type": "Договор",
            "basis.number": "Д-2000-000",
            "basis.date": "01.01.2000",
            "waybill.authorized_position": "—",
            "waybill.authorized_name": "Образцов Д. В.",
            "waybill.handed_position": "—",
            "waybill.handed_name": "Образцов Д. В.",
        },
        "table_rows": {
            "lines": [
                {
                    "line.title": "Теплозавеса ABC-0000-00",
                    "line.country": "Россия",
                    "line.unit": "шт.",
                    "line.amount": "565.00",
                    "line.quantity": "1",
                    "line.unit_price": "565.00",
                }
            ]
        },
    }


def segments(page):
    result = []
    offset = 0
    for args, op in page.get_contents().operations:
        if op == b"cm":
            assert args[:4] == [1, 0, 0, 1] and args[5] == 0
            offset += float(args[4])
        elif op == b"w":
            weight = float(args[0])
        elif op == b"m":
            start = args
        elif op == b"l":
            coords = [
                ((offset + x) if i % 2 == 0 else x) * 25.4 / 72
                for i, x in enumerate(start + args)
            ]
            result.append(tuple(round(float(x), 2) for x in coords + [weight]))
        elif op == b"re":
            # The reference masks a single line with a white rectangle under "от".
            x, _, width, _ = [float(v) * 25.4 / 72 for v in args]
            line = next(r for r in result if r[:4] == (53, 89, 192, 89))
            result.remove(line)
            result.extend(
                [
                    (53, 89, round(x, 2), 89, line[4]),
                    (round(x + width, 2), 89, 192, 89, line[4]),
                ]
            )
    return sorted(result)


def text_positions(page, shift):
    result = []

    def visit(text, cm, tm, font, size):
        if text.strip():
            x = (cm[4] + tm[4]) * 25.4 / 72
            y = 297 - (cm[5] + tm[5]) * 25.4 / 72
            result.append(
                (
                    text.strip(),
                    round(y, 2),
                    round(x + (shift if y > 30 else 0), 2),
                    round(size, 3),
                    "Bold" in font["/BaseFont"],
                )
            )

    page.extract_text(visitor_text=visit)
    return sorted(result)


def test_print_matches_reference():
    ref = (FIXTURES / "TN2-reference.pdf").read_bytes()
    assert (
        sha256(ref).hexdigest()
        == "772447b975981fa2143b2e765c9cf31cd1759fa1b15dbff4526e410924c6a7c8"
    )
    source = PdfReader(BytesIO(ref)).pages[0]
    snapshot = example()
    _, pdf = stock_files(snapshot, pdf_only=True)
    assert stock_files(snapshot, pdf_only=True)[1] == pdf
    (page,) = PdfReader(BytesIO(pdf)).pages
    assert list(page.mediabox) == pytest.approx(list(source.mediabox))
    expected = []
    for x, y, end, bottom, w in segments(source):
        shift = 0 if y >= 270 else 5
        expected.append((x + shift, y, end + shift, bottom, w))
    assert len(expected) == 45
    for actual, target in zip(segments(page), sorted(expected), strict=True):
        assert actual == pytest.approx(target, abs=0.01)
    assert text_positions(page, 0) == text_positions(source, 5)
    assert page.get("/Resources")["/Font"]


def test_raster_alignment_at_300_dpi():
    from pdf2image import convert_from_bytes
    from PIL import ImageChops, ImageFilter

    (ref,) = convert_from_bytes(
        (FIXTURES / "TN2-reference.pdf").read_bytes(), dpi=300, grayscale=True
    )
    _, pdf = stock_files(example(), pdf_only=True)
    (actual,) = convert_from_bytes(pdf, dpi=300, grayscale=True)
    assert actual.size == ref.size
    split = round(40 * 300 / 25.4)
    ref.paste(ref.crop((0, split, *ref.size)), (round(5 * 300 / 25.4), split))
    # Every dark pixel must have a matching pixel within 2 px (0.17 mm)
    # in both directions. Allow for Poppler antialiasing and fractional translation.
    ink = [im.point(lambda x: 255 if x < 160 else 0) for im in (ref, actual)]
    for left, right in (ink, ink[::-1]):
        assert not ImageChops.subtract(
            left, right.filter(ImageFilter.MaxFilter(5))
        ).getbbox()


def test_ten_rows_long_names_and_pagination():
    snapshot = example()
    snapshot["values"]["seller.legal_address"] *= 3
    (row,) = snapshot["table_rows"]["lines"]
    snapshot["table_rows"]["lines"] = [
        {**row, "line.title": f"Товар-{i} " + "длинное название " * 7}
        for i in range(10)
    ]
    _, pdf = stock_files(snapshot, pdf_only=True)
    pages = PdfReader(BytesIO(pdf)).pages
    assert len(pages) > 1
    text = " ".join(page.extract_text() for page in pages)
    assert text.count("ИТОГО") == 1
    assert "5650,00" in pages[-1].extract_text()
    for i in range(10):
        assert text.count(f"Товар-{i}") == 1
    for page in pages:
        assert "УНП" in page.extract_text()
        assert all(
            20 < x <= 197 and y >= 11 and bottom >= 11
            for x, y, _, bottom, _ in segments(page)
        )
