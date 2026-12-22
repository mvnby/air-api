"""Shared Russian party-role vocabulary for legacy and native documents."""
from __future__ import annotations

from dataclasses import dataclass
import re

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
