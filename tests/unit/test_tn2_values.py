from copy import deepcopy

import pytest

from modules.documents.application.errors import ManagedDocumentConflictError
from modules.documents.application.tn2_values import tn2_values


@pytest.fixture
def snapshot():
    return {
        "conditions": {"seller.is_vat_payer": False, "seller.is_not_vat_payer": True},
        "values": {
            "document.issued_on": "12.01.2000",
            "basis.type": "Договор",
            "basis.date": "01.01.2000",
            "basis.number": "Д-2000-000",
            "seller.legal_name": "ИП Образцов Даниил Витальевич",
            "seller.unp": "000000000",
            "seller.legal_address": "г. Примерск",
            "seller.signer_name": "Другой подписант",
            "customer.full_name": "ЗАО «Образец торговли»",
            "customer.unp": "000000001",
            "customer.legal_address": "ул. Демонстрационная, 12а",
            "waybill.authorized_position": "—",
            "waybill.authorized_name": "Образцов Д. В.",
            "waybill.handed_position": "Кладовщик",
            "waybill.handed_name": "",
        },
        "table_rows": {"lines": [
            {
                "line.kind": "product", "line.title": "Теплозавеса ABC-0000-00",
                "line.country": "Россия", "line.unit": "компл.", "line.quantity": "1",
                "line.unit_price": "565.00", "line.amount": "565.00",
            },
            {"line.kind": "service", "line.title": "Монтаж", "line.amount": "100.00"},
        ]},
    }


def test_frozen_goods_only_and_separate_dates(snapshot):
    before = deepcopy(snapshot)
    data = tn2_values(snapshot)
    assert data == tn2_values(snapshot)
    assert snapshot == before
    assert data.date == "12 января 2000 г."
    assert data.basis == "Договор № Д-2000-000 от 01.01.2000"
    assert (data.seller_unp, data.customer_unp) == ("000000000", "000000001")
    assert data.authorized_name == "Образцов Д. В."
    assert (data.handed_name, data.handed_position) == ("", "Кладовщик")
    assert data.rows == ((
        "Теплозавеса ABC-0000-00\n/Россия/", "компл.", "1",
        "565,00", "565,00", "без НДС", "—", "565,00", "—",
    ),)
    assert data.totals == ("ИТОГО", "", "1", "", "565,00", "", "—", "565,00", "")
    assert data.vat_words == "—"
    assert data.amount_words == "Пятьсот шестьдесят пять белорусских рублей 00 копеек"


def test_vat_uses_frozen_gross_and_adds_rounded_line_amounts(snapshot):
    snapshot["conditions"] = {"seller.is_vat_payer": True}
    snapshot["values"]["waybill.vat_rate"] = "20.00"
    snapshot["table_rows"]["lines"].append({
        "line.title": "Блок", "line.unit": "шт.", "line.quantity": "2",
        "line.unit_price": "0.01", "line.amount": "0.02",
    })
    data = tn2_values(snapshot)
    assert data.rows[0][3:8] == ("470,83", "470,83", "20%", "94,17", "565,00")
    assert data.rows[1][0] == "Блок"
    assert data.totals == ("ИТОГО", "", "3", "", "470,85", "", "94,17", "565,02", "")
    assert data.vat_words == "Девяносто четыре белорусских рубля 17 копеек"
    snapshot["values"]["waybill.vat_rate"] = "0"
    assert tn2_values(snapshot).rows[0][5:7] == ("0%", "0,00")


@pytest.mark.parametrize(("payer", "rate"), [(False, "20"), (True, ""), (True, "120"), (True, "-1")])
def test_never_infer_tax_from_an_unconfirmed_rate(snapshot, payer, rate):
    snapshot["conditions"] = {"seller.is_vat_payer": payer}
    snapshot["values"]["waybill.vat_rate"] = rate
    with pytest.raises(ManagedDocumentConflictError, match="НДС"):
        tn2_values(snapshot)


def test_refuse_inconsistent_shipment_amount(snapshot):
    snapshot["table_rows"]["lines"][0]["line.quantity"] = "2"
    with pytest.raises(ManagedDocumentConflictError, match="сумму"):
        tn2_values(snapshot)


def test_vat_rounding_is_per_row_not_on_the_sum(snapshot):
    snapshot["conditions"] = {"seller.is_vat_payer": True}
    snapshot["values"]["waybill.vat_rate"] = "20"
    line = snapshot["table_rows"]["lines"][0]
    line.update({"line.unit_price": "1.22", "line.amount": "1.22"})
    snapshot["table_rows"]["lines"] = [line, dict(line)]
    data = tn2_values(snapshot)
    # 2.44 * 20 / 120 = 0.4066... but each row prints 0.20.
    assert data.totals[4:8] == ("2,04", "", "0,40", "2,44")
