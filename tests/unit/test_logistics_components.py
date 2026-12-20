from types import SimpleNamespace

import pytest

from models import OrderProductLink, Product
from modules.documents.application.logistics_rows import build_logistics_rows, waybill_composition_source
from modules.documents.domain.waybill_composition import WaybillComposition
from services.documents.logistics import LogisticsSheetStrategy


@pytest.mark.parametrize(("form", "amount_column"), [("tn2", 13), ("ttn1", 12)])
def test_legacy_waybill_uses_exact_outbound_composition(form, amount_column):
    product = Product(title="Комплект", slug="synthetic-kit", price=99, specs={
        "logistics_components": [{"title": "Подсказка", "price_weight": 1}],
    })
    link = OrderProductLink(id=1, product_id=1, quantity=2, price=1803, cost=500)
    link.product = product
    strategy = LogisticsSheetStrategy(None, 1)
    strategy.order = SimpleNamespace(product_links=[link], service_links=[SimpleNamespace(price=250, quantity=1)])
    rows, _ = strategy._prepare_sheet_data(form)
    assert len(rows) == 2 and rows[0][0] == "Комплект"
    assert rows[-1][amount_column] == "3606.00"

    def selection(price):
        return WaybillComposition.model_validate({
            "source_revision": waybill_composition_source([link]).source_revision,
            "lines": [{"order_product_line_id": 1, "components": [
                {"title": "А", "unit": "шт.", "quantity_per_parent": 2, "unit_price": "600.01", "country": "BY"},
                {"title": "Б", "unit": "компл.", "quantity_per_parent": 1, "unit_price": price},
            ]}],
        })

    rows, totals = strategy._prepare_sheet_data(form, selection("602.98"))
    assert totals["{{total_amount}}"] == "3606.00"
    assert totals["{{sum_word}}"] == totals["{{total_amount_in_words}}"] == totals["{{total_with_vat_words}}"]
    assert totals["{{sum_word}}"] != totals["{{total_services_word}}"]
    assert [row[0] for row in rows] == ["А,\nстрана происх. BY", "Б", "ИТОГО"]
    assert [(row[8], row[9], row[10], row[amount_column]) for row in rows[:2]] == [
        ("шт.", "4", "600.01", "2400.04"), ("компл.", "2", "602.98", "1205.96"),
    ]
    assert rows[-1][amount_column] == "3606.00"
    with pytest.raises(ValueError, match="цены и количество"):
        strategy._prepare_sheet_data(form, selection("602.99"))


@pytest.mark.parametrize("specs", [
    # Rounding 0.335, 0.335 and 0.329 separately leaves -0.01 for the last part.
    [{"title": f"Блок {i}", "price_weight": weight} for i, weight in enumerate([335, 335, 329, 1])],
    [{"title": "Слишком длинная подсказка" * 25}],
])
def test_unusable_catalog_suggestion_does_not_block_whole_product(specs):
    link = OrderProductLink(id=1, product_id=1, quantity=2, price=1)
    link.product = Product(title="Комплект", slug="kit", price=1, specs={"logistics_components": specs})
    source = waybill_composition_source([link])
    assert source.lines[0].components is None
    rows = build_logistics_rows([link])
    assert [(row["line.title"], row["line.amount"]) for row in rows] == [("Комплект", "2.00")]

    # Invalid saved choices are never silently discarded like catalog suggestions.
    link.logistics_components = [{"title": "А", "unit_price": "-0.01"}]
    with pytest.raises(ValueError):
        build_logistics_rows([link])
