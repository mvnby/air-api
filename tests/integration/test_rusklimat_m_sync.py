from dataclasses import replace
from decimal import Decimal
from unittest.mock import Mock

import pytest
from sqlmodel import select

from models.product import Product
from models.supplier import ProductSupplierMapping, Supplier, SupplierOffer, SupplierPriceSource
from services.rusklimat_m_price import PRICE_SHEET, SUPPLIER_CODE, WAVE_ONE, RusklimatPriceRow
from services.supplier_offer_mapping_service import SupplierOfferMappingService
from services.supplier_sync_service import SupplierSyncService


@pytest.mark.asyncio
async def test_rusklimat_sync_replays_without_changing_catalog_price_or_mapping(db, monkeypatch):
    kit = next(row for row in WAVE_ONE if row.model == "EACS/I-09HAV/N8_22Y")
    row = RusklimatPriceRow(
        kit=kit, wholesale=Decimal("1010.50"), rrc=Decimal("2020.00"), wholesale_raw="1011",
        rrc_raw="2020", qty_raw="наличие уточняйте", indoor_qty=8, outdoor_qty=9,
    )
    read = Mock(return_value=[row])
    monkeypatch.setattr("services.rusklimat_m_sync.read_rusklimat_m_price", read)
    supplier = Supplier(name="Русклимат-М", code=SUPPLIER_CODE, spreadsheet_id="TEST-SHEET", is_active=False)
    product = Product(title=kit.model, slug="seeded-avalanche-09-22y", price=2416, old_price=2550)
    db.add_all([supplier, product])
    await db.flush()
    source = SupplierPriceSource(supplier_id=supplier.id, sheet_name=PRICE_SHEET)
    other_source = SupplierPriceSource(supplier_id=supplier.id, sheet_name="Different source", is_active=False)
    db.add_all([source, other_source])
    await db.flush()
    other = SupplierOffer(supplier_id=supplier.id, source_id=other_source.id, external_id="OTHER", qty=6)
    db.add(other)
    await db.commit()
    product_id = product.id

    blocked = await SupplierSyncService.sync_source_by_id(db, source.id)
    assert blocked["status"] == "error"
    read.assert_not_called()
    assert (await db.execute(select(SupplierOffer))).scalars().all() == [other]

    supplier.is_active = True
    await db.commit()
    first = await SupplierSyncService.sync_source_by_id(db, source.id)
    assert (first["status"], first["rows_upserted"]) == ("success", 1)
    offer = (await db.execute(select(SupplierOffer).where(SupplierOffer.source_id == source.id))).scalar_one()
    assert (offer.wholesale_value, offer.wholesale_currency, offer.rrc_byn) == (
        Decimal("1010.50"), "BYN", Decimal("2020.00"),
    )
    assert (offer.qty, offer.qty_raw) == (0, "наличие уточняйте")

    mapping_args = {
        "offer_id": offer.id, "product_id": product_id, "replace_existing": False,
        "expected_mapping_id": None, "expected_product_id": None, "mapped_by": "test-manager",
    }
    mapping = await SupplierOfferMappingService.put_mapping(db, **mapping_args)
    second = await SupplierSyncService.sync_source_by_id(db, source.id)
    assert second["status"] == "success"
    assert second["run_id"] != first["run_id"]
    assert await SupplierOfferMappingService.put_mapping(db, **mapping_args) == mapping
    assert (await db.execute(select(SupplierOffer).where(SupplierOffer.source_id == source.id))).scalars().all() == [offer]
    assert len((await db.execute(select(ProductSupplierMapping))).scalars().all()) == 1

    read.return_value = [replace(row, issue="hidden_price_row")]
    hidden = await SupplierSyncService.sync_source_by_id(db, source.id)
    assert (hidden["rows_upserted"], hidden["rows_deactivated"]) == (0, 1)
    await db.refresh(offer)
    await db.refresh(other)
    assert not offer.is_active
    assert other.is_active
    await db.refresh(product)
    assert (product.id, product.slug, product.price, product.old_price) == (
        mapping["product_id"], "seeded-avalanche-09-22y", 2416, 2550,
    )
