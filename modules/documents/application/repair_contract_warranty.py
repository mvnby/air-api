"""Print standard repair terms once, independently of the manager's additional wording."""

import hashlib
import re
from io import BytesIO

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from modules.documents.infrastructure.renderers import NativeDocxRenderer


FULL_STANDARD = (
    "С даты подписания акта выполненных работ при соблюдении заказчиком правил эксплуатации оборудования. "
    "Гарантия распространяется на выполненные работы и комплектующие, предоставленные и установленные "
    "исполнителем при ремонте. Гарантия не распространяется на неисправности оборудования, "
    "не связанные с этими работами и комплектующими."
)
PARTS_AND_OPERATION = (
    "Гарантия действует при соблюдении заказчиком правил эксплуатации оборудования. "
    "Условие о гарантии на комплектующие относится к комплектующим, предоставленным и установленным "
    "исполнителем при ремонте."
)
# Digests cover only the reviewed conditional paragraphs (including tokens), not a tenant, template
# ID or source file. No partial phrase matching: formatting alone may change without altering scope.
REVIEWED_SECTIONS = {
    "4c7fdf667efb6c5c855233a8991cd594f8e585086d785c7f6222840f4774a2bf": PARTS_AND_OPERATION,
    "a6cf3cbda5dbdd026a05b34c15f00c12b3f1ffd52764f184a39c31d684838f61": "",
}


STANDARD_FIELD = "warranty.repair.standard"
CHECK_TEMPLATE = (
    "Проверьте гарантийный раздел выбранной редакции шаблона ремонта. Для автоматической печати "
    "поместите поля warranty.work.months, warranty.repair.standard и warranty.work.terms в условие "
    "warranty.work.present, уберите дублирующий типовой текст и выберите проверенную редакцию."
)


def has_repair_warranty(snapshot):
    return (snapshot.get("meta", {}).get("repair_warranty_standard") == 1
            and snapshot.get("conditions", {}).get("warranty.work.present"))


def repair_warranty_projection(source: bytes) -> tuple[str, str] | None:
    """Return the destination field and exactly the standard wording owned by the application."""
    body = Document(BytesIO(source))._element.body
    children = list(body)
    paragraphs = [
        " ".join(Paragraph(child, body).text.split()) if child.tag == qn("w:p") else None
        for child in children
    ]
    start, end = "{{#if warranty.work.present}}", "{{/if warranty.work.present}}"
    if paragraphs.count(start) != 1 or paragraphs.count(end) != 1:
        return None
    section_slice = slice(paragraphs.index(start) + 1, paragraphs.index(end))
    section = paragraphs[section_slice]
    if not section or None in section:
        return None
    if any(child.xpath(".//w:sdt | .//w:drawing | .//w:fldSimple | .//w:fldChar | .//w:ins | .//w:del")
           for child in children[section_slice]):
        return None
    counts = NativeDocxRenderer().discover_placeholder_counts(source)
    if counts.get("warranty.work.months") != 1 or counts.get("warranty.work.terms") != 1:
        return None
    section_text = "\n".join(section)
    if re.search(r"{{\s*[#/]", section_text):
        return None
    digest = hashlib.sha256(section_text.encode()).hexdigest()
    if digest in REVIEWED_SECTIONS and STANDARD_FIELD not in counts:
        return "warranty.work.terms", REVIEWED_SECTIONS[digest]
    fields = re.findall(r"{{\s*([a-z.]+)\s*}}", section_text)
    if counts.get(STANDARD_FIELD) == 1 and all(fields.count(field) == 1 for field in (
        "warranty.work.months", STANDARD_FIELD, "warranty.work.terms",
    )):
        return STANDARD_FIELD, FULL_STANDARD
    return None
