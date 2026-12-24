"""Print projection of the frozen ТН-2 composition. Never query live order or seller data."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from pydantic import TypeAdapter, ValidationError

from modules.documents.domain.transport_terms import TN2VatRate

from .errors import ManagedDocumentConflictError
from .value_formatters import amount_in_words, money, quantity

_MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
_CENT = Decimal("0.01")
_VAT_RATE = TypeAdapter(TN2VatRate)


@dataclass(frozen=True, slots=True)
class TN2Values:
    seller_unp: str
    customer_unp: str
    date: str
    seller: str
    seller_address: str
    customer: str
    customer_address: str
    basis: str
    rows: tuple[tuple[str, ...], ...]
    totals: tuple[str, ...]
    vat_words: str
    amount_words: str
    authorized_position: str
    authorized_name: str
    handed_position: str
    handed_name: str


def validate_tn2_vat(snapshot: dict) -> Decimal | None:
    flags = snapshot.get("conditions", {})
    payer = flags.get("seller.is_vat_payer")
    exempt = flags.get("seller.is_not_vat_payer")
    rate = str(snapshot["values"].get("waybill.vat_rate") or "").strip()
    if payer is None and exempt is not None:
        payer = not exempt
    if payer is None or payer == exempt:
        raise ManagedDocumentConflictError("Проверьте признак плательщика НДС в накладной")
    if not payer:
        if rate:
            raise ManagedDocumentConflictError("Уберите ставку НДС для продавца без НДС")
        return None
    try:
        return Decimal(_VAT_RATE.validate_python(rate))
    except ValidationError as exc:
        raise ManagedDocumentConflictError("Укажите ставку НДС, включённого в цену товаров ТН-2") from exc


def _price(value: Decimal) -> str:
    return money(value).replace(".", ",")


def _included_vat(gross: Decimal, rate: Decimal | None) -> Decimal:
    if rate is None:
        return Decimal(0)
    return (gross * rate / (100 + rate)).quantize(_CENT, rounding=ROUND_HALF_UP)


def tn2_values(snapshot: dict) -> TN2Values:
    values = snapshot["values"]
    rate = validate_tn2_vat(snapshot)
    try:
        issued = datetime.strptime(values.get("document.issued_on") or "", "%d.%m.%Y")
    except ValueError as exc:
        raise ManagedDocumentConflictError("Проверьте дату отгрузки в ТН-2") from exc
    basis = " ".join(filter(None, (
        values.get("basis.type"),
        f"№ {values['basis.number']}" if values.get("basis.number") else "",
        f"от {values['basis.date']}" if values.get("basis.date") else "",
    )))
    rows = []
    total = total_vat = count = Decimal(0)
    for line in snapshot["table_rows"]["lines"]:
        if line.get("line.kind", "product") != "product":
            continue
        try:
            qty = Decimal(line["line.quantity"])
            unit = Decimal(line["line.unit_price"])
            gross = Decimal(line["line.amount"])
            if not (qty > 0 and unit >= 0 and gross.is_finite() and gross == qty * unit):
                raise ValueError
        except (InvalidOperation, ValueError, KeyError, TypeError) as exc:
            raise ManagedDocumentConflictError("Проверьте количество, цену и сумму товара ТН-2") from exc
        # The saved price includes tax. Sum the rounded tax of each printed row
        # so the totals always reconcile with the original shipment to the cent.
        vat = _included_vat(gross, rate)
        title = line["line.title"]
        country = (line.get("line.country") or "").strip(" /")
        rows.append((
            f"{title}\n/{country}/" if country else title,
            line["line.unit"],
            quantity(qty).replace(".", ","),
            _price(unit - _included_vat(unit, rate)),
            _price(gross - vat),
            f"{quantity(rate).replace('.', ',')}%" if rate is not None else "без НДС",
            _price(vat) if rate is not None else "—",
            _price(gross),
            line.get("line.note") or "—",
        ))
        count += qty
        total += gross
        total_vat += vat
    if not rows:
        raise ManagedDocumentConflictError("В составе ТН-2 нет товаров")

    return TN2Values(
        seller_unp=values.get("seller.unp", ""),
        customer_unp=values.get("customer.unp", ""),
        date=f"{issued.day} {_MONTHS[issued.month - 1]} {issued.year} г.",
        seller=values.get("seller.legal_name") or values.get("seller.display_name", ""),
        seller_address=values.get("seller.legal_address", ""),
        customer=values.get("customer.full_name") or values.get("customer.display_name", ""),
        customer_address=values.get("customer.legal_address", ""),
        basis=basis,
        rows=tuple(rows),
        totals=(
            "ИТОГО", "", quantity(count).replace(".", ","), "",
            _price(total - total_vat), "", _price(total_vat) if rate is not None else "—",
            _price(total), "",
        ),
        vat_words=amount_in_words(total_vat) if rate is not None else "—",
        amount_words=amount_in_words(total),
        authorized_position=values.get("waybill.authorized_position", ""),
        authorized_name=values.get("waybill.authorized_name", ""),
        handed_position=values.get("waybill.handed_position", ""),
        handed_name=values.get("waybill.handed_name", ""),
    )
