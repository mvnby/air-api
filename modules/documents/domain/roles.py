"""Shared Russian party-role vocabulary for legacy and native documents."""
from __future__ import annotations

from dataclasses import dataclass
import re
from hashlib import sha256

from .reviewed_party_references import REVIEWED_PARTY_REFERENCES

DEFAULT_DOCUMENT_ROLE_TYPE = "seller_buyer"
PARTY_ROLE_DOCUMENT_TYPES = frozenset({"contract", "invoice", "act", "offer"})

@dataclass(frozen=True)
class RoleForms:
    nom: str
    gen: str
    dat: str
    acc: str
    ins: str
    prep: str

    def values(self) -> tuple[str, str, str, str, str, str]:
        return (self.nom, self.gen, self.dat, self.acc, self.ins, self.prep)


SELLER_FORMS = RoleForms("продавец", "продавца", "продавцу", "продавца", "продавцом", "продавце")
BUYER_FORMS = RoleForms("покупатель", "покупателя", "покупателю", "покупателя", "покупателем", "покупателе")
EXECUTOR_FORMS = RoleForms("исполнитель", "исполнителя", "исполнителю", "исполнителя", "исполнителем", "исполнителе")
PAYER_FORMS = RoleForms("плательщик", "плательщика", "плательщику", "плательщика", "плательщиком", "плательщике")

ROLE_FORMS: dict[str, tuple[RoleForms, RoleForms]] = {
    "seller_buyer": (SELLER_FORMS, BUYER_FORMS),
    "executor_customer": (
        EXECUTOR_FORMS,
        RoleForms("заказчик", "заказчика", "заказчику", "заказчика", "заказчиком", "заказчике"),
    ),
    "contractor_customer": (
        RoleForms("подрядчик", "подрядчика", "подрядчику", "подрядчика", "подрядчиком", "подрядчике"),
        RoleForms("заказчик", "заказчика", "заказчику", "заказчика", "заказчиком", "заказчике"),
    ),
    "seller_payer": (SELLER_FORMS, PAYER_FORMS),
    "executor_payer": (EXECUTOR_FORMS, PAYER_FORMS),
}

ROLE_LABELS: dict[str, str] = {
    "seller_buyer": "Продавец / Покупатель",
    "executor_customer": "Исполнитель / Заказчик",
    "contractor_customer": "Подрядчик / Заказчик",
    "seller_payer": "Продавец / Плательщик",
    "executor_payer": "Исполнитель / Плательщик",
}


def party_role_values(role_type: str) -> dict[str, str]:
    return {
        f"{party}.role_{case}": getattr(forms, case).capitalize()
        for party, forms in zip(("seller", "customer"), ROLE_FORMS[role_type])
        for case in ("nom", "gen", "dat", "acc", "ins", "prep")
    }

_ROLE_LABELS = {forms.nom for pair in ROLE_FORMS.values() for forms in pair}
_ROLE_PATTERN = "|".join(sorted(_ROLE_LABELS))
_HEADING_PAIR = re.compile(rf"({_ROLE_PATTERN})\s*(?:/|—|–|и)\s*({_ROLE_PATTERN})", re.IGNORECASE)
_DECLARED_ROLE = re.compile(
    rf"(?:именуем\w*|называем\w*|далее)(?:\s+в\s+дальнейшем)?[\s,():—–-]*[«“„\"]({_ROLE_PATTERN})[»”“\"]",
    re.IGNORECASE,
)


def check_declared_party_roles(text: str, role_type: str) -> None:
    """A literal heading or party declaration needs a marker if the selected role differs."""
    label = text.strip().strip('«»“”„":. ').casefold()
    declared = {label} if label in _ROLE_LABELS else set()
    paired = _HEADING_PAIR.fullmatch(label)
    if paired:
        declared.update(paired.groups())
    declared.update(match.group(1).casefold() for match in _DECLARED_ROLE.finditer(text))
    allowed = {forms.nom for forms in ROLE_FORMS[role_type]}
    if declared - allowed:
        raise ValueError("Обозначение стороны в шаблоне расходится с выбранными ролями. "
                         "Замените объявление или заголовок на {{ seller.role_nom }} или {{ customer.role_nom }}.")

_QUOTED_WORD = re.compile(r'[«“„"]([А-ЯЁа-яё]+)[»”“"]')


def declared_role_edits(paragraphs: list[str], role_type: str, *, reviewed_source: bool = False):
    """Relabel quoted defined terms only when both parties have formal definitions."""
    definitions = {match[1].casefold() for text in paragraphs for match in _DECLARED_ROLE.finditer(text)}
    sources = [pair for pair in ROLE_FORMS.values() if {forms.nom for forms in pair} == definitions]
    replacements = {}
    if len(sources) == 1:
        for old, new in zip(sources[0], ROLE_FORMS[role_type]):
            if old != new:
                replacements.update(zip(old.values(), new.values()))
    result = []
    for text in paragraphs:
        edits = []
        digest = sha256(text.strip().encode("utf-8")).hexdigest()
        reviewed_positions = REVIEWED_PARTY_REFERENCES.get(digest, ()) if reviewed_source else ()
        for index, match in enumerate(_QUOTED_WORD.finditer(text)):
            original = match[1]
            replacement = replacements.get(original.casefold())
            if replacement:
                if index not in reviewed_positions:
                    raise ValueError("Неоднозначное название организации или товара в кавычках. "
                                     "Выберите совместимый шаблон или обозначьте сторону полем {{ seller.role_nom }} / {{ customer.role_nom }} в нужном падеже.")
                if original.isupper():
                    replacement = replacement.upper()
                elif original.istitle():
                    replacement = replacement.capitalize()
                edits.append((*match.span(1), replacement))
        projected = text
        for start, end, replacement in reversed(edits):
            projected = projected[:start] + replacement + projected[end:]
        check_declared_party_roles(projected, role_type)
        # A remaining unquoted reference to a changing defined term could name
        # a contractual duty. Do not reinterpret it or emit a conflicting act.
        if any(word.casefold() in replacements for word in re.findall(r'[А-Яа-яЁё]+', projected)):
            raise ValueError("Неоднозначное обозначение стороны. Выберите шаблон для ролей основания "
                             "или замените ссылки на стороны падежными полями в новой версии шаблона.")
        result.append(edits)
    return result
