from __future__ import annotations

import asyncio
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import or_, select

from crud.supplier import SupplierDAO, SupplierOfferDAO, SupplierSyncRunDAO
from models.supplier import (
    BIOCOND_MHI_SOURCE_TYPE, ProductSupplierMapping, SupplierOffer, SupplierPriceSource, SupplierSyncRun,
)
from services.biocond_mhi_price import MhiPriceSnapshot, PRICE_RANGE, SHEET_NAME, SUPPLIER_CODE, read_mhi_price
from services.catalog_revision_service import CatalogRevisionService
from services.supplier_match_service import supplier_offer_match_payload


async def sync_mhi_source(
    session: AsyncSession,
    source: SupplierPriceSource,
    *,
    reviewed_snapshot: MhiPriceSnapshot | None = None,
) -> dict:
    source_id = source.id
    run = await SupplierSyncRunDAO.create_run(session, source_id)
    run_id = run.id
    started_at = run.started_at
    total = upserted = deactivated = 0
    error = None

    try:
        # Serialize reading and applying snapshots when manual and scheduled syncs overlap.
        source = await session.get(SupplierPriceSource, source_id, with_for_update=True, populate_existing=True)
        if source is None or not source.is_active or source.source_type != BIOCOND_MHI_SOURCE_TYPE:
            raise ValueError("Biocond MHI source is inactive, missing or has changed type")
        supplier = await SupplierDAO.get_supplier(session, source.supplier_id)
        if (
            supplier is None or not supplier.is_active or supplier.code != SUPPLIER_CODE
            or not supplier.spreadsheet_id or source.sheet_name != SHEET_NAME or source.range_a1 != PRICE_RANGE
        ):
            raise ValueError("Biocond MHI source must use the active Biocond supplier and MHI!A:H")

        snapshot = reviewed_snapshot
        if snapshot is None:
            snapshot = await asyncio.to_thread(read_mhi_price, supplier.spreadsheet_id)
        total = snapshot.rows_total
        offers = snapshot.offers
        previous = (await session.execute(select(SupplierOffer).where(
            SupplierOffer.supplier_id == supplier.id,
            or_(SupplierOffer.source_id == source_id, SupplierOffer.external_id.in_(offers)),
        ))).scalars().all()
        if any(offer.source_id != source_id for offer in previous):
            raise ValueError("A Biocond MHI offer key already belongs to a different source")
        by_key = {offer.external_id: offer for offer in previous}
        changed_keys = {offer.external_id for offer in previous if offer.is_active and offer.external_id not in offers}

        seen_at = datetime.now()
        for key, price in offers.items():
            old = by_key.get(key)
            if old is None or not old.is_active or (
                old.qty, old.qty_raw, old.rrc_byn, old.wholesale_value, old.wholesale_currency,
            ) != (
                price.qty, price.qty_raw or None, price.rrc_byn, price.wholesale_value, price.wholesale_currency,
            ):
                changed_keys.add(key)
            title = "Mitsubishi Heavy Industries " + " + ".join(price.components)
            await SupplierOfferDAO.upsert_offer(session, {
                "supplier_id": supplier.id,
                "source_id": source.id,
                "external_id": key,
                "title_raw": title,
                **supplier_offer_match_payload(title),
                "qty_raw": price.qty_raw or None,
                "qty": price.qty,
                "wholesale_raw": price.wholesale_raw,
                "wholesale_value": price.wholesale_value,
                "wholesale_currency": price.wholesale_currency,
                "rrc_raw": price.rrc_raw,
                "rrc_byn": price.rrc_byn,
                "is_active": True,
                "last_seen_at": seen_at,
            })
        upserted = len(offers)
        deactivated = await SupplierOfferDAO.deactivate_missing_offers(
            session, supplier.id, set(offers), source_id=source_id,
        )
        if changed_keys:
            product_ids = list((await session.execute(select(ProductSupplierMapping.product_id).where(
                ProductSupplierMapping.supplier_id == supplier.id,
                ProductSupplierMapping.external_id.in_(changed_keys),
                ProductSupplierMapping.is_active.is_(True),
            ).distinct())).scalars())
            if product_ids:
                await CatalogRevisionService.stage_invalidation(
                    session, reason="biocond_mhi_price_sync", product_ids=product_ids,
                )
        source.last_sync_at = seen_at
        source.last_sync_status = "success"
        source.last_sync_error = None
        await session.flush()
    except Exception as exc:
        await session.rollback()
        upserted = deactivated = 0
        error = str(exc)
        run = await session.get(SupplierSyncRun, run_id)
        source = await session.get(SupplierPriceSource, source_id, with_for_update=True, populate_existing=True)
        if source is not None and (source.last_sync_at is None or source.last_sync_at < started_at):
            source.last_sync_at = datetime.now()
            source.last_sync_status = "error"
            source.last_sync_error = error[:500]

    run = await SupplierSyncRunDAO.finish_run(
        session, run, status="error" if error is not None else "success",
        rows_total=total, rows_upserted=upserted, rows_skipped=total - upserted,
        rows_deactivated=deactivated, error=error,
    )
    return {
        "run_id": run.id,
        "source_id": run.source_id,
        "status": run.status,
        "rows_total": run.rows_total,
        "rows_upserted": run.rows_upserted,
        "rows_skipped": run.rows_skipped,
        "rows_deactivated": run.rows_deactivated,
        "error": run.error,
    }
