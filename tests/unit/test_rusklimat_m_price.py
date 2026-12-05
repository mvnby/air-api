from decimal import Decimal

import pytest

from services.rusklimat_m_price import (
    BALLU_SHEET, ELECTROLUX_SHEET, PRICE_SHEET, STOCK_SHEET, WAVE_ONE, parse_rusklimat_m_price,
)


def _grid(rows, *, flags=None):
    return {
        "rowData": [
            {"values": [value if isinstance(value, dict) else {"formattedValue": value} for value in row]}
            for row in rows
        ],
        "rowMetadata": flags or [],
    }


@pytest.fixture
def grids():
    ballu = WAVE_ONE[0]
    avalanche = next(kit for kit in WAVE_ONE if kit.model == "EACS/I-09HAV/N8_22Y")
    return {
        PRICE_SHEET: _grid([
            ["нс-код", "Модель", "Наличие", "Розница, BYN", "Дилер, BYN", "", "Серия", "Бренд"],
            [ballu.price_code, ballu.model, "8", "2000", {
                "formattedValue": "801",
                "effectiveValue": {"numberValue": 800.5},
            }, "", "Tessey DC", ballu.brand],
            [avalanche.price_code, avalanche.model, "наличие уточняйте, 5 дней", "2000", "1200",
             "", "Avalanche", avalanche.brand],
            ["НС-1111111", "EACS/I-09HAV/N8_V2/WF", "14", "2100", "1150", "", "Avalanche", avalanche.brand],
        ]),
        BALLU_SHEET: _grid([["", "НС код", "МОДЕЛЬ"], ["", ballu.price_code, ballu.model]]),
        ELECTROLUX_SHEET: _grid([["", "НС код", "МОДЕЛЬ"], ["", avalanche.price_code, avalanche.model]]),
        STOCK_SHEET: _grid([
            [f"Блок внутренний {ballu.indoor_model} сплит-системы", ballu.indoor_code, "", "", "", "", "8"],
            [f"Блок наружный {ballu.outdoor_model} сплит-системы", ballu.outdoor_code, "", "", "", "", "3"],
            [f"Блок внутренний {avalanche.indoor_model}", avalanche.indoor_code, "", "", "", "", "7"],
            [f"Блок наружный {avalanche.outdoor_model}", avalanche.outdoor_code, "", "", "", "", "7"],
        ]),
    }


def _offers(grids):
    return {row.kit.model: row for row in parse_rusklimat_m_price(grids) if row.issue is None}


def test_price_keeps_fractional_wholesale_and_caps_quantity_at_complete_pairs(grids):
    offers = _offers(grids)
    assert set(offers) == {"BSTI-07HN8", "EACS/I-09HAV/N8_22Y"}
    ballu = offers["BSTI-07HN8"]
    assert (ballu.wholesale, ballu.rrc) == (Decimal("800.50"), Decimal("2000.00"))
    assert (ballu.qty_raw, ballu.indoor_qty, ballu.outdoor_qty, ballu.qty) == ("8", 8, 3, 3)
    avalanche = offers["EACS/I-09HAV/N8_22Y"]
    assert avalanche.qty_raw == "наличие уточняйте, 5 дней"
    assert avalanche.qty == 0


@pytest.mark.parametrize("sheet", [PRICE_SHEET, BALLU_SHEET])
@pytest.mark.parametrize("flag", ["hiddenByUser", "hiddenByFilter"])
def test_hides_offers_when_either_price_row_is_hidden(grids, sheet, flag):
    grids[sheet]["rowMetadata"] = [{}, {flag: True}]
    assert set(_offers(grids)) == {"EACS/I-09HAV/N8_22Y"}


def test_duplicate_price_code_has_no_offer_even_if_one_row_is_hidden(grids):
    prices = grids[PRICE_SHEET]
    prices["rowData"].append(prices["rowData"][1])
    prices["rowMetadata"] = [{}, {}, {}, {}, {"hiddenByUser": True}]
    assert set(_offers(grids)) == {"EACS/I-09HAV/N8_22Y"}


def test_hidden_or_changed_components_do_not_supply_stock(grids):
    stock = grids[STOCK_SHEET]
    stock["rowMetadata"] = [{}, {"hiddenByFilter": True}]
    assert _offers(grids)["BSTI-07HN8"].qty == 0
    stock["rowMetadata"] = []
    stock["rowData"][1]["values"][0]["formattedValue"] = "Блок наружный BSTI/out-07HN8_V2"
    assert _offers(grids)["BSTI-07HN8"].qty == 0


def test_same_price_code_cannot_switch_to_v2_wf(grids):
    grids[PRICE_SHEET]["rowData"][2]["values"][1]["formattedValue"] = "EACS/I-09HAV/N8_V2/WF"
    assert set(_offers(grids)) == {"BSTI-07HN8"}
