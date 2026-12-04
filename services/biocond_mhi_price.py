from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import json
from pathlib import Path
import re
from typing import Any

from services.google_service import get_google_service


SUPPLIER_CODE = "biokond"
SHEET_NAME = "MHI"
PRICE_RANGE = "A:H"
REVIEWED_CATALOG_PATH = Path(__file__).resolve().parents[1] / "config/biocond_mhi_equipment.json"

_CURRENCY = re.compile(r"\b(USD|EUR)\s*$", re.IGNORECASE)
_SYSTEM = re.compile(r"^(?:(?:потолочные|кассетные|канальные)\s+)?сплит-систем[аы]", re.IGNORECASE)
_INDOOR = re.compile(r"(?:SRK|FDE|FDTC|FDT|FDUM|FDU)[0-9][A-Z0-9-]*")
_OUTDOOR = re.compile(r"(?:SRC|FDC)[0-9][A-Z0-9-]*")
_COUNT = re.compile(r"([0-9]+)(?:\s*шт\.?)?", re.IGNORECASE)
_IN_STOCK = re.compile(r"в наличии(?:\s*\([^)]+\))?", re.IGNORECASE)
_ACCESSORY_ZERO_STOCK = {"по запросу", "под заказ", "нет в наличии"}
_ELECTRICAL_NOTE = re.compile(r"\(\s*[13]\s*ф\s*;\s*(?:220|380)\s*В\s*\)", re.IGNORECASE)
_MODEL_CHARACTERS = str.maketrans({"А": "A", "−": "-", "–": "-", "‑": "-", "—": "-"})


def model_code(raw: str) -> str:
    return re.sub(r"\s+", "", raw.upper().translate(_MODEL_CHARACTERS))


def component_codes(raw: str) -> tuple[str, ...]:
    cleaned = _ELECTRICAL_NOTE.sub("", raw)
    return tuple(model_code(part.strip().removeprefix("(").removesuffix(")")) for part in cleaned.split("+"))


def offer_key(components: tuple[str, ...]) -> str:
    if len(components) == 1:
        return f"MHI:ACCESSORY:{components[0]}"
    return "MHI:" + "+".join(components[:2])


def load_reviewed_kits() -> list[dict[str, Any]]:
    kits = json.loads(REVIEWED_CATALOG_PATH.read_text(encoding="utf-8"))["kits"]
    keys = [offer_key(tuple(kit["components"])) for kit in kits]
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("Biocond MHI reviewed kit identities are missing or duplicated")
    return kits


def load_reviewed_accessories() -> dict[str, str]:
    rows = json.loads(REVIEWED_CATALOG_PATH.read_text(encoding="utf-8"))["accessories"]
    accessories = {row["code"]: row["currency"] for row in rows}
    if len(accessories) != len(rows) or any(
        not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", code) or currency not in {"USD", "EUR"}
        for code, currency in accessories.items()
    ):
        raise ValueError("Invalid or duplicated Biocond MHI accessory identities")
    return accessories


@dataclass(frozen=True)
class MhiPriceOffer:
    row: int
    components: tuple[str, ...]
    wholesale_currency: str
    wholesale_value: Decimal
    wholesale_raw: str
    rrc_byn: Decimal
    rrc_raw: str
    qty: int
    qty_raw: str

    @property
    def external_id(self) -> str:
        return offer_key(self.components)


@dataclass(frozen=True)
class MhiPriceSnapshot:
    offers: dict[str, MhiPriceOffer]
    rows_total: int


def _display(cell: dict) -> str:
    return str(cell.get("formattedValue", "")).strip()


def _positive_price(cell: dict) -> Decimal | None:
    value = cell.get("effectiveValue", {}).get("numberValue")
    if value is None:
        value = re.sub(r"\s+", "", _display(cell)).replace(",", ".")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", str(value)):
        return None
    price = Decimal(str(value))
    return price if price > 0 else None


def _quantity(raw: str) -> int:
    if match := _COUNT.fullmatch(raw):
        return int(match.group(1))
    # A textual stock confirmation proves at least one unit, with the original wording retained.
    return 1 if _IN_STOCK.fullmatch(raw) else 0


def _accessory_code(cell: dict) -> str:
    # A standalone accessory has its exact SKU in the name, before the free-text description.
    return model_code(_display(cell).partition("(")[0])


def parse_mhi_price_grid(
    grid: dict,
    reviewed_kits: list[dict[str, Any]],
    reviewed_accessories: dict[str, str] | None = None,
) -> MhiPriceSnapshot:
    reviewed = {
        offer_key(tuple(kit["components"])): (tuple(kit["components"]), kit["currency"])
        for kit in reviewed_kits
    }
    reviewed.update({
        offer_key((code,)): ((code,), currency) for code, currency in (reviewed_accessories or {}).items()
    })
    seen: dict[str, int] = defaultdict(int)
    parsed: dict[str, MhiPriceOffer] = {}
    headers: set[str] = set()
    currency = None
    rows = grid.get("rowData", [])
    metadata = grid.get("rowMetadata", [])
    for index, row in enumerate(rows):
        cells = (row.get("values", []) + [{}] * 8)[:8]
        _, name, kit, _, _, wholesale, retail, stock = cells
        if _display(wholesale).casefold().startswith("дилерская цена"):
            match = _CURRENCY.search(_display(wholesale))
            if not match or "BYN" not in _display(retail).upper().split():
                raise ValueError("Unrecognized Biocond MHI price header")
            currency = match.group(1).upper()
            headers.add(currency)
            continue

        flags = metadata[index] if index < len(metadata) else {}
        if flags.get("hiddenByUser") or flags.get("hiddenByFilter"):
            continue
        is_accessory = not _SYSTEM.match(_display(name))
        if is_accessory:
            components = (_accessory_code(name),)
        else:
            components = component_codes(_display(kit))
            if len(components) < 2 or not _INDOOR.fullmatch(components[0]) or not _OUTDOOR.fullmatch(components[1]):
                continue
        key = offer_key(components)
        expected = reviewed.get(key)
        if expected is None:
            continue
        seen[key] += 1
        if expected != (components, currency):
            continue
        if is_accessory and _display(kit) and _accessory_code(kit) != components[0]:
            continue
        cost, rrc = _positive_price(wholesale), _positive_price(retail)
        if cost is None or rrc is None:
            continue
        qty_raw = _display(stock)
        if is_accessory and not (
            _COUNT.fullmatch(qty_raw) or _IN_STOCK.fullmatch(qty_raw)
            or qty_raw.casefold() in _ACCESSORY_ZERO_STOCK
        ):
            continue
        parsed[key] = MhiPriceOffer(
            row=grid.get("startRow", 0) + index + 1,
            components=components,
            wholesale_currency=currency,
            wholesale_value=cost,
            wholesale_raw=_display(wholesale),
            rrc_byn=rrc,
            rrc_raw=_display(retail),
            qty=_quantity(qty_raw),
            qty_raw=qty_raw,
        )

    if headers != {"USD", "EUR"}:
        raise ValueError("Biocond MHI must contain the USD and EUR price sections")
    return MhiPriceSnapshot({key: value for key, value in parsed.items() if seen[key] == 1}, len(rows))


def read_mhi_price(spreadsheet_id: str) -> MhiPriceSnapshot:
    grid = get_google_service().read_sheet_grid(spreadsheet_id, sheet_name=SHEET_NAME, range_a1=PRICE_RANGE)
    return parse_mhi_price_grid(grid, load_reviewed_kits(), load_reviewed_accessories())
