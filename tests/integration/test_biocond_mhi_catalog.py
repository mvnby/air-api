from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from crud.supplier import SupplierSourceDAO
from models.brand import Brand
from models.content import GlobalConfig
from models.product import Product
from models.supplier import ProductSupplierMapping, Supplier, SupplierOffer, SupplierPriceSource
from scripts.ensure_biocond_mhi_catalog import _SOURCE_FIELDS, _apply, _build_plan
from services import biocond_mhi_sync
from services.biocond_mhi_price import MhiPriceOffer, MhiPriceSnapshot, load_reviewed_kits
from services.catalog_decision_projection import CatalogDecisionQueryService
from services.fx_rate_service import FxRateService
from services.product_supply_metrics_service import ProductSupplyMetricsService
from services.supplier_sync_service import SupplierSyncService
from services.supply_request_service import SupplyRequestService
from services.tenant_scope_service import TenantScope


def _price(kit, *, qty_raw="2 шт"):
    return MhiPriceOffer(
        row=kit["sheet_row"], components=tuple(kit["components"]), wholesale_currency=kit["currency"],
        wholesale_value=Decimal("1000"), wholesale_raw="1000", rrc_byn=Decimal("6000"), rrc_raw="6000",
        qty=1 if "Слуцк" in qty_raw else 2, qty_raw=qty_raw,
    )


@pytest.mark.asyncio
async def test_rollout_binds_exact_catalog_and_reconciles_only_its_source(db, monkeypatch):
    kits = [kit for kit in load_reviewed_kits() if kit["sheet_row"] in (30, 149, 154)]
    titanium, undecided, cassette = kits
    prices = [_price(titanium, qty_raw="в наличии (Слуцк)"), _price(undecided), _price(cassette)]
    accessory = MhiPriceOffer(
        row=160, components=("T-PSAE-5AW-E",), wholesale_currency="EUR", wholesale_value=Decimal("390"),
        wholesale_raw="390", rrc_byn=Decimal("1882"), rrc_raw="1882", qty=0, qty_raw="по запросу",
    )
    prices.append(accessory)
    snapshot = MhiPriceSnapshot({price.external_id: price for price in prices}, 150)
    db.add_all([
        Supplier(id=1, name="Биоконд", code="biokond", spreadsheet_id="TEST-SHEET"),
        Supplier(id=8, name="Scanson", code="scanson"),
        Brand(id=14, title="Mitsubishi Heavy", slug="mitsubishi-heavy"),
    ])
    await db.flush()
    existing = Product(
        id=811, title="Mitsubishi Heavy Industries SRK50ZS-WT/SRC50ZS-W", slug="titanium-50",
        price=9500, brand_id=14, product_kind="complete_split_system",
    )
    db.add(existing)
    biocond_other = await SupplierSourceDAO.create_source(db, {"supplier_id": 1, "sheet_name": "TCL"})
    other_offer = SupplierOffer(source_id=biocond_other.id, supplier_id=1, external_id="TCL-1", qty=8)
    scanson_offer = SupplierOffer(supplier_id=8, external_id="SC-TITANIUM", qty=0)
    db.add_all([other_offer, scanson_offer])
    await db.flush()
    db.add(ProductSupplierMapping(product_id=811, supplier_id=8, external_id="SC-TITANIUM"))
    await db.commit()
    supplier = await db.get(Supplier, 1)

    plan = await _build_plan(db, supplier, None, kits, snapshot)
    assert [row["action"] for row in plan["actions"]] == ["map", "defer", "create"]
    assert plan["accessory_offers"][accessory.external_id]["rrc_byn"] == Decimal("1882")
    result = await _apply(db, supplier, None, plan, snapshot)

    source_id = result["sync"]["source_id"]
    active_sources = await SupplierSourceDAO.list_active_sync_sources_for_supplier(db, 1)
    assert {source.id for source in active_sources} == {source_id, biocond_other.id}
    assert result["results"][0]["product_id"] == 811
    assert result["results"][1]["mapping_id"] is None
    product = await db.get(Product, result["results"][2]["product_id"])
    assert product.specs["model_outdoor"] == "FDC100VNX-W"
    assert product.price == 6000
    assert product.is_published
    assert product.product_kind == "complete_split_system"
    assert product.catalog_category_override == "cat-industrial"
    mhi_offers = (await db.execute(select(SupplierOffer).where(SupplierOffer.source_id == source_id))).scalars().all()
    panel_offer = next(offer for offer in mhi_offers if offer.external_id == accessory.external_id)
    assert (panel_offer.title_raw, panel_offer.qty, panel_offer.qty_raw) == (
        "Mitsubishi Heavy Industries T-PSAE-5AW-E", 0, "по запросу",
    )
    cassette_offer = next(offer for offer in mhi_offers if offer.external_id == prices[2].external_id)
    assert (cassette_offer.wholesale_currency, cassette_offer.wholesale_value, cassette_offer.rrc_byn) == (
        "EUR", Decimal("1000.00"), Decimal("6000.00"),
    )
    db.add(GlobalConfig(key="fx_rate_source", value="nbrb"))
    await db.flush()
    monkeypatch.setattr(
        FxRateService, "_fetch_nbrb_rates", AsyncMock(return_value=(Decimal("3.0021"), Decimal("3.2856"), None)),
    )
    metrics = await ProductSupplyMetricsService.compute_for_products(db, [existing, product])
    assert metrics[811]["minsk_qty"] == 0
    assert metrics[811]["availability_status"] == "check_availability"
    assert metrics[811]["min_cost_byn"] == 3062.10
    assert metrics[product.id]["min_cost_byn"] == 3285.60
    assert await SupplyRequestService._offer_cost_decimal(db, cassette_offer) == Decimal("3285.60")
    priced_products = await CatalogDecisionQueryService.get_product_snapshots(
        db, tenant_scope=TenantScope(tenant_id=1, storefront_id=1, is_system=True), product_ids=[811, product.id],
    )
    assert priced_products[product.id].purchase_cost_byn == 3286
    assert priced_products[811].purchase_cost_byn == 3062
    monkeypatch.setattr(FxRateService, "get_effective_eur_byn_rate", AsyncMock(return_value=None))
    assert await SupplyRequestService._offer_cost_decimal(db, cassette_offer) is None
    source = await db.get(SupplierPriceSource, source_id)
    assert source.source_type == _SOURCE_FIELDS["source_type"]
    replay = await _build_plan(db, supplier, source, kits, snapshot)
    assert [row["action"] for row in replay["actions"]] == ["keep", "defer", "keep"]

    monkeypatch.setattr(biocond_mhi_sync, "read_mhi_price", lambda _id: MhiPriceSnapshot({}, 150))
    refresh = await SupplierSyncService.sync_source_by_id(db, source_id)
    assert (refresh["status"], refresh["rows_deactivated"]) == ("success", 4)
    await db.refresh(cassette_offer)
    await db.refresh(panel_offer)
    await db.refresh(other_offer)
    await db.refresh(scanson_offer)
    assert not cassette_offer.is_active
    assert not panel_offer.is_active
    assert other_offer.is_active
    assert scanson_offer.is_active
    scanson_mapping = (await db.execute(
        select(ProductSupplierMapping).where(ProductSupplierMapping.supplier_id == 8),
    )).scalar_one()
    assert (scanson_mapping.product_id, scanson_mapping.is_active) == (811, True)
