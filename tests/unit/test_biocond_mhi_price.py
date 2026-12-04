from decimal import Decimal

import pytest

from services.biocond_mhi_price import load_reviewed_kits, parse_mhi_price_grid


def _row(name, composition, wholesale, retail, stock):
    return {"values": [
        {"formattedValue": str(value), "effectiveValue": {"numberValue": value} if isinstance(value, int) else {}}
        for value in ("", name, composition, "", "", wholesale, retail, stock)
    ]}


def _header(currency):
    return _row("Наименование системы", "Состав системы", f"Дилерская цена c НДС, {currency}", "РРЦ c НДС, BYN", "")


def test_price_grid_uses_composition_visibility_and_section_currency():
    rows = [
        _header("USD"),
        _row("Сплит-система SRK35ZS-WT", "SRK 35 ZS-WFT + SRC35ZS-W", 1680, 6490, "в наличии"),
        _row("Сплит-система SRK25ZS-WF", "SRK25ZS-WF + SRC25ZS-W2", 1255, 5090, "в наличии"),
        _header("USD"),
        _row("Сплит-система SRK25ZTL-W", "SRK25ZTL-W + SRC25ZTL-W", 1010, 4480, "в наличии"),
        _header("EUR"),
        _row("Кассетные сплит-системы FDTC35VH1", "FDTC35VH1 + SRC 35 ZS-W1 + (TC-PSA-5АW-E) + RC-E5", 1327, 6406, "2 шт"),
        _row("Сплит-система SRK71ZTL-W", "SRK71ZTL-W + SRC71ZTL-W", 100, 800, "в наличии"),
        _row("Кассетные сплит-системы FDT140VN", "FDT140VH + FDC140VNA-W (1ф; 220 В) + T-PSA-5AW-E + RC-E5", 0, 17318, "1 шт"),
        _row("Канальные сплит-системы FDUM140VNA-W", "FDUM140VH + FDC140VNA-W (1ф; 220 В) + RC-E5", 3401, 16416, "нет в наличии"),
    ]
    metadata = [{}, {}, {"hiddenByFilter": True}, {}, {"hiddenByUser": True}]

    snapshot = parse_mhi_price_grid({"rowData": rows, "rowMetadata": metadata}, load_reviewed_kits())

    assert set(snapshot.offers) == {
        "MHI:SRK35ZS-WFT+SRC35ZS-W", "MHI:FDTC35VH1+SRC35ZS-W1", "MHI:FDUM140VH+FDC140VNA-W",
    }
    titanium = snapshot.offers["MHI:SRK35ZS-WFT+SRC35ZS-W"]
    assert (titanium.qty, titanium.qty_raw, titanium.wholesale_currency) == (1, "в наличии", "USD")
    cassette = snapshot.offers["MHI:FDTC35VH1+SRC35ZS-W1"]
    assert cassette.wholesale_value == Decimal("1327")
    assert cassette.rrc_byn == Decimal("6406")
    assert (cassette.qty, cassette.wholesale_currency) == (2, "EUR")
    assert snapshot.offers["MHI:FDUM140VH+FDC140VNA-W"].qty == 0


def test_price_grid_requires_the_reviewed_variant_and_a_unique_visible_row():
    name = "Кассетные сплит-системы FDTC35VH1"
    expected = "FDTC35VH1 + SRC35ZS-W1 + TC-PSA-5AW-E + RC-E5"
    rows = [
        _header("USD"), _header("EUR"),
        _row(name, expected.replace("-W1", "-W2"), 1327, 6406, "2 шт"),
        _row(name, expected, 1327, 6406, "2 шт"),
        _row(name, expected.replace("RC-E5", "RC-EX3"), 1327, 6406, "2 шт"),
    ]

    result = parse_mhi_price_grid({"rowData": rows}, load_reviewed_kits())

    assert result.offers == {}
    with pytest.raises(ValueError, match="USD and EUR"):
        parse_mhi_price_grid({"rowData": rows[1:]}, load_reviewed_kits())
