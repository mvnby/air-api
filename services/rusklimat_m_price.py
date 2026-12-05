from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Iterator

from services.google_service import get_google_service


SUPPLIER_CODE = "rusklimat-m"
PRICE_SHEET = "1. Для заливки"
BALLU_SHEET = "6. Сплит-системы Ballu"
ELECTROLUX_SHEET = "3. Сплит-системы Electrolux"
STOCK_SHEET = "ОСТ. В"
SHEET_RANGES = {
    PRICE_SHEET: "A:H",
    BALLU_SHEET: "A:C",
    ELECTROLUX_SHEET: "A:C",
    STOCK_SHEET: "A:G",
}


@dataclass(frozen=True)
class RusklimatKit:
    sheet: str
    brand: str
    model: str
    price_code: str
    indoor_code: str
    outdoor_code: str | None

    @property
    def indoor_model(self) -> str:
        return self.model.replace("BSTI-", "BSTI/in-", 1) if self.brand == "Ballu" else f"{self.model}/in"

    @property
    def outdoor_model(self) -> str:
        return self.model.replace("BSTI-", "BSTI/out-", 1) if self.brand == "Ballu" else f"{self.model}/out"


# The price code can point to either block in the stock tab. Keep the two
# component codes explicit, including the outdoor-keyed Avalanche 09.
WAVE_ONE = (
    RusklimatKit(BALLU_SHEET, "Ballu", "BSTI-07HN8", "НС-1763645", "НС-1763645", "НС-1763651"),
    RusklimatKit(BALLU_SHEET, "Ballu", "BSTI-09HN8", "НС-1763646", "НС-1763646", "НС-1763652"),
    RusklimatKit(BALLU_SHEET, "Ballu", "BSTI-12HN8", "НС-1763647", "НС-1763647", "НС-1763653"),
    RusklimatKit(BALLU_SHEET, "Ballu", "BSTI-18HN8", "НС-1763648", "НС-1763648", "НС-1763654"),
    RusklimatKit(BALLU_SHEET, "Ballu", "BSTI-24HN8", "НС-1763650", "НС-1763650", "НС-1763655"),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-07HM/N8", "НС-1766669", "НС-1766669", "НС-1766674"),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-09HM/N8", "НС-1766670", "НС-1766670", "НС-1766675"),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-12HM/N8", "НС-1766671", "НС-1766671", "НС-1766676"),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-18HM/N8", "НС-1766672", "НС-1766672", None),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-24HM/N8", "НС-1766673", "НС-1766673", "НС-1766678"),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-09HAV/N8_22Y", "НС-1408736", "НС-1408754", "НС-1408736"),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-12HAV/N8_22Y", "НС-1408756", "НС-1408756", "НС-1408751"),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-18HAV/N8_22Y", "НС-1408757", "НС-1408757", "НС-1408752"),
    RusklimatKit(ELECTROLUX_SHEET, "Electrolux", "EACS/I-24HAV/N8_22Y", "НС-1408758", "НС-1408758", "НС-1408753"),
)


@dataclass(frozen=True)
class _SheetRow:
    number: int
    cells: list[dict]
    hidden: bool

    def display(self, col: int) -> str:
        return str(self.cells[col].get("formattedValue", "")).strip() if col < len(self.cells) else ""

    def price(self, col: int) -> Decimal | None:
        if col >= len(self.cells):
            return None
        cell = self.cells[col]
        value = cell.get("effectiveValue", {}).get("numberValue")
        if value is None:
            value = re.sub(r"\s+", "", self.display(col)).replace(",", ".")
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", str(value)):
            return None
        amount = Decimal(str(value))
        if not 0 < amount < Decimal("9999999999.995"):
            return None
        return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) or None


@dataclass(frozen=True)
class RusklimatPriceRow:
    kit: RusklimatKit
    price_row: int | None = None
    brand_row: int | None = None
    wholesale: Decimal | None = None
    rrc: Decimal | None = None
    wholesale_raw: str = ""
    rrc_raw: str = ""
    qty_raw: str = ""
    indoor_qty: int | None = None
    outdoor_qty: int | None = None
    issue: str | None = None

    @property
    def qty(self) -> int:
        return min(_quantity(self.qty_raw) or 0, self.indoor_qty or 0, self.outdoor_qty or 0)


def _quantity(raw: str) -> int | None:
    if re.fullmatch(r"[0-9]{1,10}", raw):
        value = int(raw)
        if value <= 2_147_483_647:
            return value
    return None


def _rows(grid: dict) -> Iterator[_SheetRow]:
    metadata = grid.get("rowMetadata", [])
    for index, row in enumerate(grid.get("rowData", [])):
        flags = metadata[index] if index < len(metadata) else {}
        yield _SheetRow(
            grid.get("startRow", 0) + index + 1,
            row.get("values", []),
            bool(flags.get("hiddenByUser") or flags.get("hiddenByFilter")),
        )


def _rows_by_code(rows: list[_SheetRow], col: int) -> dict[str, list[_SheetRow]]:
    result: dict[str, list[_SheetRow]] = defaultdict(list)
    for row in rows:
        code = row.display(col).upper()
        if code.startswith("НС-"):
            result[code].append(row)
    return result


def _kit_rows(rows: list[_SheetRow], kit: RusklimatKit, code_col: int, model_col: int) -> list[_SheetRow]:
    model = kit.model.upper()
    return [
        row for row in rows
        if row.display(code_col).upper() == kit.price_code or row.display(model_col).upper() == model
    ]


def _block_qty(rows: list[_SheetRow], model: str) -> int | None:
    if len(rows) != 1 or rows[0].hidden or model.casefold() not in rows[0].display(0).casefold().split():
        return None
    return _quantity(rows[0].display(6))


def _price_issue(kit: RusklimatKit, prices: list[_SheetRow], published: list[_SheetRow]) -> str | None:
    if not prices or not published:
        return "missing_price_row"
    if len(prices) != 1 or len(published) != 1:
        return "duplicate_price_code"
    price, = prices
    brand_row, = published
    if price.hidden or brand_row.hidden:
        return "hidden_price_row"
    if (
        price.display(0).upper() != kit.price_code
        or brand_row.display(1).upper() != kit.price_code
        or price.display(1).upper() != kit.model.upper()
        or brand_row.display(2).upper() != kit.model.upper()
        or price.display(7).casefold() != kit.brand.casefold()
    ):
        return "model_changed"
    if not kit.outdoor_code:
        return "unconfirmed_kit"
    if price.price(3) is None or price.price(4) is None:
        return "invalid_price"
    return None


def parse_rusklimat_m_price(grids: dict[str, dict]) -> list[RusklimatPriceRow]:
    prices = list(_rows(grids[PRICE_SHEET]))
    if not prices or tuple(prices[0].display(col).casefold() for col in (0, 1, 3, 4)) != (
        "нс-код", "модель", "розница, byn", "дилер, byn",
    ):
        raise ValueError("Unexpected Rusklimat-M price headers")
    published = {}
    for name in (BALLU_SHEET, ELECTROLUX_SHEET):
        rows = list(_rows(grids[name]))
        if not rows or rows[0].display(2).casefold() != "модель":
            raise ValueError(f"Unexpected Rusklimat-M model column in {name}")
        published[name] = rows
    stock = _rows_by_code(list(_rows(grids[STOCK_SHEET])), 1)

    result = []
    for kit in WAVE_ONE:
        price_rows = _kit_rows(prices, kit, 0, 1)
        brand_rows = _kit_rows(published[kit.sheet], kit, 1, 2)
        issue = _price_issue(kit, price_rows, brand_rows)
        price = price_rows[0] if len(price_rows) == 1 else None
        result.append(RusklimatPriceRow(
            kit=kit,
            price_row=price.number if price else None,
            brand_row=brand_rows[0].number if len(brand_rows) == 1 else None,
            wholesale=price.price(4) if price else None,
            rrc=price.price(3) if price else None,
            wholesale_raw=price.display(4) if price else "",
            rrc_raw=price.display(3) if price else "",
            qty_raw=price.display(2) if price else "",
            indoor_qty=_block_qty(stock.get(kit.indoor_code, []), kit.indoor_model),
            outdoor_qty=_block_qty(stock.get(kit.outdoor_code or "", []), kit.outdoor_model),
            issue=issue,
        ))
    return result


def read_rusklimat_m_price(spreadsheet_id: str) -> list[RusklimatPriceRow]:
    grids = get_google_service().read_sheet_grids(spreadsheet_id, SHEET_RANGES)
    return parse_rusklimat_m_price(grids)
