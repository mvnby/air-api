from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from crud.supplier import ProductLocalStockDAO, SupplierMappingDAO
from models.supplier import BIOCOND_MHI_SOURCE_TYPE, Supplier, SupplierOffer, SupplierPriceSource
from services.fx_rate_service import FxRateService
from services.supplier_availability import classify_availability


class ProductSupplyMetricsService:
    @staticmethod
    def _compute_cost_byn(
        wholesale_value: Decimal | None,
        wholesale_currency: str | None,
        fx_rate: Decimal | None,
        eur_byn_rate: Decimal | None = None,
    ) -> float | None:
        if wholesale_value is None:
            return None
        currency = (wholesale_currency or "").upper()
        if currency == "BYN":
            return float(wholesale_value.quantize(Decimal("0.01")))
        if currency == "USD" and fx_rate:
            return float((wholesale_value * fx_rate).quantize(Decimal("0.01")))
        if currency == "EUR" and eur_byn_rate:
            return float((wholesale_value * eur_byn_rate).quantize(Decimal("0.01")))
        return None

    @staticmethod
    async def compute_for_products(
        session: AsyncSession,
        products: list[Any],
        *,
        available_cost_only: bool = False,
    ) -> dict[int, dict[str, Any]]:
        product_ids = [int(p.id) for p in products if getattr(p, "id", None)]
        if not product_ids:
            return {}

        mappings = await SupplierMappingDAO.list_mappings_for_products(session, product_ids)
        if not mappings:
            local_stock_rows = await ProductLocalStockDAO.list_for_products(session, product_ids)
            vitebsk_map = {row.product_id: int(row.qty or 0) for row in local_stock_rows}
            return {
                pid: {
                    "min_cost_byn": None,
                    "recommended_price_byn": None,
                    "margin_abs_preview": None,
                    "margin_pct_preview": None,
                    "vitebsk_qty": vitebsk_map.get(pid, 0),
                    "minsk_qty": 0,
                    "availability_status": "in_stock_now" if vitebsk_map.get(pid, 0) > 0 else "out_of_stock",
                }
                for pid in product_ids
            }

        keys = {(m.supplier_id, m.external_id) for m in mappings}
        offer_clauses = [
            and_(
                SupplierOffer.supplier_id == supplier_id,
                SupplierOffer.external_id == external_id,
            )
            for supplier_id, external_id in keys
        ]
        offer_query = select(SupplierOffer).where(SupplierOffer.is_active.is_(True), or_(*offer_clauses))
        if available_cost_only:
            offer_query = offer_query.join(Supplier, Supplier.id == SupplierOffer.supplier_id).where(
                Supplier.is_active.is_(True)
            )
        offers_res = await session.execute(offer_query)
        offers = list(offers_res.scalars().all())
        offer_map = {(o.supplier_id, o.external_id): o for o in offers}
        fx_rate = None
        if any(
            offer.wholesale_value is not None
            and (offer.wholesale_currency or "").upper() == "USD"
            for offer in offers
        ):
            fx_rate = await FxRateService.get_supplier_usd_byn_rate(session)
        eur_byn_rate = None
        if any(offer.wholesale_value is not None and (offer.wholesale_currency or "").upper() == "EUR" for offer in offers):
            eur_byn_rate = await FxRateService.get_effective_eur_byn_rate(session)

        source_res = await session.execute(
            select(SupplierPriceSource).where(
                SupplierPriceSource.is_active.is_(True),
                SupplierPriceSource.supplier_id.in_({m.supplier_id for m in mappings}),
            )
        )
        sources = source_res.scalars().all()
        mhi_source_ids = {source.id for source in sources if source.source_type == BIOCOND_MHI_SOURCE_TYPE}
        supplier_city = {}
        for source in sources:
            supplier_city[source.supplier_id] = source.city_bucket or "minsk"

        local_stock_rows = await ProductLocalStockDAO.list_for_products(session, product_ids)
        vitebsk_map = {row.product_id: int(row.qty or 0) for row in local_stock_rows}

        metrics: dict[int, dict[str, Any]] = {}
        price_map = {int(p.id): int(p.price or 0) for p in products}
        for pid in product_ids:
            metrics[pid] = {
                "min_cost_byn": None,
                "min_cost_byn_fallback": None,
                "recommended_price_byn": None,
                "margin_abs_preview": None,
                "margin_pct_preview": None,
                "vitebsk_qty": vitebsk_map.get(pid, 0),
                "minsk_qty": 0,
                "minsk_incoming": False,
                "availability_status": "out_of_stock",
            }

        for mapping in mappings:
            offer = offer_map.get((mapping.supplier_id, mapping.external_id))
            if not offer:
                continue
            slot = metrics[int(mapping.product_id)]

            cost_byn = ProductSupplyMetricsService._compute_cost_byn(
                wholesale_value=offer.wholesale_value,
                wholesale_currency=offer.wholesale_currency,
                fx_rate=fx_rate,
                eur_byn_rate=eur_byn_rate,
            )
            if cost_byn is not None and (not available_cost_only or cost_byn > 0):
                if offer.qty > 0:
                    if slot["min_cost_byn"] is None or cost_byn < slot["min_cost_byn"]:
                        slot["min_cost_byn"] = cost_byn
                if slot["min_cost_byn_fallback"] is None or cost_byn < slot["min_cost_byn_fallback"]:
                    slot["min_cost_byn_fallback"] = cost_byn

            if offer.rrc_byn is not None:
                rrc = float(offer.rrc_byn)
                if slot["recommended_price_byn"] is None or rrc < slot["recommended_price_byn"]:
                    slot["recommended_price_byn"] = rrc

            city_bucket = supplier_city.get(mapping.supplier_id, "minsk")
            # The supplier explicitly locates this stock in Slutsk. Confirm delivery before promising a date.
            slutsk_stock = (
                offer.source_id in mhi_source_ids and offer.qty > 0
                and (offer.qty_raw or "").casefold().strip().endswith("(слуцк)")
            )
            if slutsk_stock:
                slot["minsk_incoming"] = True
            elif city_bucket == "minsk":
                slot["minsk_qty"] += int(offer.qty or 0)
                if classify_availability(offer.qty_raw) == "incoming":
                    slot["minsk_incoming"] = True

        for pid, slot in metrics.items():
            if not available_cost_only and slot["min_cost_byn"] is None:
                slot["min_cost_byn"] = slot["min_cost_byn_fallback"]
            slot.pop("min_cost_byn_fallback", None)
            site_price = float(price_map.get(pid, 0))
            min_cost = slot["min_cost_byn"]
            if min_cost is not None and site_price > 0:
                margin_abs = round(site_price - min_cost, 2)
                slot["margin_abs_preview"] = margin_abs
                slot["margin_pct_preview"] = round(margin_abs / site_price, 4)

            if slot["vitebsk_qty"] > 0:
                slot["availability_status"] = "in_stock_now"
            elif slot["minsk_qty"] > 0:
                slot["availability_status"] = "available_2_3_days"
            elif slot["minsk_incoming"]:
                slot["availability_status"] = "check_availability"
            else:
                slot["availability_status"] = "out_of_stock"

        return metrics
