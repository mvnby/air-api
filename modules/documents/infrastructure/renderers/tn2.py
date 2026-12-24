"""Fixed stock coordinates in mm, measured from the top left of portrait A4."""

from io import BytesIO
from pathlib import Path
from threading import Lock

from docx import Document
from docx.shared import Mm
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from pdf2image import convert_from_bytes, pdfinfo_from_bytes
from pdf2image.exceptions import (
    PDFInfoNotInstalledError,
    PDFPageCountError,
    PDFPopplerTimeoutError,
)
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

REGULAR, BOLD = "LiberationSans-Regular", "LiberationSans-Bold"
X = (18, 64, 76, 90, 106, 125, 139, 155, 175, 192)
HEAD = (
    "Наименование товара",
    "Ед.\nизм.",
    "Коли-\nчество",
    "Цена,\nруб.",
    "Стоимость,\nруб.",
    "Ставка\nНДС",
    "Сумма\nНДС, руб.",
    "Стоимость\nс НДС, руб.",
    "Приме-\nчание",
)
# ReportLab stores dynamic font subsets per document on shared TTFont instances.
_FONT_LOCK = Lock()


class LayoutError(ValueError):
    pass


def wrap(text, width, font=BOLD, size=9):
    result = []
    for paragraph in text.split("\n"):
        line = ""
        for word in paragraph.split():
            candidate = (line + " " + word).strip()
            if pdfmetrics.stringWidth(candidate, font, size) <= width * mm:
                line = candidate
                continue
            if line:
                result.append(line)
            line = ""
            for char in word:
                if pdfmetrics.stringWidth(line + char, font, size) > width * mm:
                    result.append(line)
                    line = ""
                line += char
        result.append(line)
    return result


def cells(row, font):
    output = []
    for left, right, value in zip(X[:-1], X[1:], row, strict=True):
        width = right - left - 1.5
        size = 9
        if value and "\n" not in value:
            fit = width * mm / pdfmetrics.stringWidth(value, font, size) * size
            if fit >= 7:
                size = min(size, fit)
        output.append(
            ((left + right) / 2, wrap(value, width + 0.0001, font, size), size)
        )
    return output


def height(row, minimum):
    return max(minimum, max(len(lines) for _, lines, _ in row) * 3.7 + 3)


class Stock:
    def __init__(self, pdf, data):
        self.pdf, self.data = pdf, data

    def line(self, x, y, end, bottom=None, thickness=0.45):
        self.pdf.setLineWidth(thickness)
        self.pdf.line(x * mm, (297 - y) * mm, end * mm, (297 - (bottom or y)) * mm)

    def text(self, x, y, value, size=9, font=BOLD, center=False):
        self.pdf.setFont(font, size)
        draw = self.pdf.drawCentredString if center else self.pdf.drawString
        draw(x * mm, (297 - y) * mm, value)

    def header(self):
        d = self.data
        for y in (12, 18, 25):
            self.line(72, y, 160)
        for x in (72, 116, 160):
            self.line(x, 12, x, 25)
        self.text(63, 23, "УНП")
        for x, label, unp in (
            (94, "Грузоотправитель", d.seller_unp),
            (138, "Грузополучатель", d.customer_unp),
        ):
            self.text(x, 16.1, label, 8, center=True)
            if pdfmetrics.stringWidth(unp, BOLD, 11) > 42 * mm:
                raise LayoutError("Проверьте длину УНП")
            self.text(x, 23, unp, 11, center=True)
        # One translation per page. showPage resets the transformation.
        self.pdf.translate(5 * mm, 0)
        self.text(18, 61, d.date, 10)
        y = 66
        for label, name, address in (
            ("Грузоотправитель", d.seller, d.seller_address),
            ("Грузополучатель", d.customer, d.customer_address),
            ("Основание отпуска", d.basis, None),
        ):
            self.text(18, y, label, 8.5)
            for value, font in ((name, BOLD), (address, REGULAR)):
                if value is not None:
                    for part in wrap(value, 138, font):
                        self.text(53, y, part, 9, font)
                        self.line(52, y + 1, 192)
                        y += 5
            y += 2
        self.text(105, y + 1, "I. ТОВАРНЫЙ РАЗДЕЛ", 10, center=True)
        top = y + 4
        for offset, weight in ((0, 0.8), (12, 0.4), (16, 0.4)):
            self.line(18, top + offset, 192, thickness=weight)
        for i, label in enumerate(HEAD):
            x = (X[i] + X[i + 1]) / 2
            for n, part in enumerate(label.splitlines()):
                self.text(
                    x,
                    top + 7 + (n - 0.5 * label.count("\n")) * 3.7,
                    part,
                    8,
                    center=True,
                )
            self.text(x, top + 15, str(i + 1), 7, REGULAR, True)
        return top

    def row(self, y, row, h, totals=False):
        for x, lines, size in row:
            for n, part in enumerate(lines):
                baseline = (
                    y
                    + h / 2
                    + (1.1 if totals else 1)
                    + (n - (len(lines) - 1) / 2) * 3.7
                )
                self.text(x, baseline, part, size, BOLD if totals else REGULAR, True)
        return y + h

    def footer(self, y, draw):
        d = self.data
        for label, value in (
            ("Всего сумма НДС", d.vat_words),
            ("Всего стоимость с НДС", d.amount_words),
        ):
            y += 8
            if draw:
                self.text(18, y, label, 8.5)
            for i, part in enumerate(wrap(value, 131)):
                y += 4 if i else 0
                if draw:
                    self.text(60, y, part)
            if draw:
                self.line(59, y + 1, 192)
                self.text(125, y + 4, "прописью", 7, REGULAR, True)
        y += 16
        for label, position, name in (
            ("Отпуск разрешил", d.authorized_position, d.authorized_name),
            ("Сдал грузоотправитель", d.handed_position, d.handed_name),
            ("Товар к доставке принял", "", ""),
            ("Принял грузополучатель", "", ""),
        ):
            parts = [wrap(position, 51, REGULAR), wrap(name, 47, REGULAR)]
            y += 4 * (max(map(len, parts)) - 1)
            if draw:
                self.text(18, y, label, 8.5)
                for x, lines in zip((86, 139), parts):
                    for i, part in enumerate(lines):
                        self.text(
                            x,
                            y - 4 * (len(lines) - i - 1),
                            part,
                            10 if part == "—" else 9,
                            REGULAR,
                            True,
                        )
                for left, right, caption in (
                    (60, 112, "должность служащего (профессия рабочего)"),
                    (115, 163, "фамилия, инициалы"),
                    (166, 192, "подпись"),
                ):
                    self.line(left, y + 1, right)
                    self.text((left + right) / 2, y + 4.3, caption, 7, REGULAR, True)
            if label == "Товар к доставке принял":
                if draw:
                    self.text(18, y + 11, "По доверенности №", 8.5)
                    self.text(103, y + 11, "от", 8.5, REGULAR)
                    self.line(53, y + 12, 99)
                    self.line(111, y + 12, 192)
                    self.text(18, y + 20, "Выданной", 8.5)
                    self.line(37, y + 21, 192)
                    self.text(115, y + 24.3, "кем и кому выдана", 7, REGULAR, True)
                y += 20
            y += 14
        if draw:
            self.text(18, y, "С товаром переданы документы", 8.5)
            self.line(70, y + 1, 192)
            self.line(18, y + 10, 192)
        return y + 10

    def render(self):
        totals = cells(self.data.totals, BOLD)
        total_h = height(totals, 7)
        reserve = total_h + self.footer(0, False)
        top = self.header()
        y = top + 16
        rows = self.data.rows
        if not rows or y + reserve + 12 > 286:
            raise LayoutError("Проверьте состав накладной и длину реквизитов")
        for i, values in enumerate(rows):
            row = cells(values, REGULAR)
            last = i == len(rows) - 1
            while True:
                available = 286 - y
                h = height(row, 12)
                if h + (reserve if last else 0) <= available:
                    y = self.row(y, row, h)
                    self.line(18, y, 192, thickness=0.8 if last else 0.4)
                    break
                if y == top + 16:
                    # An exceptional long description continues without duplicating money.
                    count = min(
                        int((available - 3) / 3.7),
                        max(len(lines) for _, lines, _ in row) - 1,
                    )
                    if count < 1:
                        raise LayoutError("Строка не помещается на бланке")
                    first = [(x, lines[:count], s) for x, lines, s in row]
                    row = [(x, lines[count:], s) for x, lines, s in row]
                    y = self.row(y, first, height(first, 12))
                    self.line(18, y, 192, thickness=0.4)
                self.finish(top, y)
                top = self.header()
                y = top + 16
        y = self.row(y, totals, total_h, True)
        self.line(18, y, 192, thickness=0.8)
        self.footer(y, True)
        self.finish(top, y)

    def finish(self, top, y):
        for x in X:
            self.line(x, top, x, y, 0.7 if x in (18, 192) else 0.4)
        self.pdf.showPage()


def render_pdf(data):
    with _FONT_LOCK:
        for name in (REGULAR, BOLD):
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(
                    TTFont(
                        name, str(Path(__file__).with_name("fonts") / (name + ".ttf"))
                    )
                )
        out = BytesIO()
        pdf = Canvas(out, pagesize=A4, invariant=True)
        pdf.setViewerPreference("PrintScaling", "None")
        Stock(pdf, data).render()
        pdf.save()
        return out.getvalue()


def fixed_docx(pdf):
    """One full-size page-anchored picture per sheet. Never reflow stock in Word."""
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    try:
        for page in range(1, pdfinfo_from_bytes(pdf, timeout=30)["Pages"] + 1):
            (image,) = convert_from_bytes(
                pdf,
                dpi=300,
                first_page=page,
                last_page=page,
                grayscale=True,
                timeout=30,
            )
            png = BytesIO()
            image.save(png, "PNG")
            p = doc.add_paragraph()
            p.paragraph_format.page_break_before = page > 1
            shape = p.add_run().add_picture(png, width=Mm(210), height=Mm(297))
            # Inline drawings inherit baseline and printer margins. Anchor at
            # the physical page origin, independent of the paragraph metrics.
            inline = shape._inline
            anchor = parse_xml(f"""
                <wp:anchor {nsdecls("wp")} simplePos="0" relativeHeight="0"
                    behindDoc="1" locked="1" layoutInCell="1" allowOverlap="1"
                    distT="0" distB="0" distL="0" distR="0">
                  <wp:simplePos x="0" y="0"/>
                  <wp:positionH relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionH>
                  <wp:positionV relativeFrom="page"><wp:posOffset>0</wp:posOffset></wp:positionV>
                </wp:anchor>""")
            for child in list(inline):
                if child.tag == qn("wp:docPr"):
                    anchor.append(parse_xml(f"<wp:wrapNone {nsdecls('wp')}/>"))
                anchor.append(child)
            inline.getparent().replace(inline, anchor)
    except (
        PDFInfoNotInstalledError,
        PDFPageCountError,
        PDFPopplerTimeoutError,
        OSError,
    ) as exc:
        raise LayoutError("Не удалось подготовить копию ТН-2 в DOCX") from exc
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
