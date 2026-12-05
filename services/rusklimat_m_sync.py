from __future__ import annotations

import asyncio
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import or_, select

from crud.supplier import SupplierOfferDAO, SupplierSyncRunDAO
from models.supplier import ProductSupplierMapping, Supplier, SupplierOffer, SupplierPriceSource, SupplierSyncRun
from services.catalog_revision_service import CatalogRevisionService
from services.rusklimat_m_price import PRICE_SHEET, SUPPLIER_CODE, read_rusklimat_m_price
from services.supplier_match_service import supplier_offer_match_payload


async def sync_rusklimat_m_source(session: AsyncSession, source: SupplierPriceSource) -> dict:
    source_id = source.id
    run = await SupplierSyncRunDAO.create_run(session, source_id)
    run_id, started_at = run.id, run.started_at
    total = upserted = deactivated = 0
    error = None

    try:
        # Serialize snapshots and recheck activation after acquiring the locks.
        source = await session.get(SupplierPriceSource, source_id, with_for_update=True, populate_existing=True)
        if source is None or not source.is_active or source.source_type != "google_sheet":
            raise ValueError("Rusklimat-M Google Sheets source is missing or disabled")
        supplier = await session.get(Supplier, source.supplier_id, with_for_update=True, populate_existing=True)
        if supplier is None or supplier.code != SUPPLIER_CODE or not supplier.is_active:
            raise ValueError("Rusklimat-M supplier is missing or disabled")
        if (
            not supplier.spreadsheet_id
            or source.sheet_name != PRICE_SHEET
            or source.range_a1 not in (None, "", "A:H")
        ):
            raise ValueError(f"Rusklimat-M requires its attached workbook and {PRICE_SHEET}!A:H")

        rows = await asyncio.to_thread(read_rusklimat_m_price, supplier.spreadsheet_id)
        total = len(rows)
        offers = {row.kit.price_code: row for row in rows if row.issue is None}
        previous = (await session.execute(select(SupplierOffer).where(
            SupplierOffer.supplier_id == supplier.id,
            or_(SupplierOffer.source_id == source_id, SupplierOffer.external_id.in_(offers)),
        ))).scalars().all()
        if any(offer.source_id != source_id for offer in previous):
            raise ValueError("A Rusklimat-M price code already belongs to a different source")
        by_code = {offer.external_id: offer for offer in previous}
        changed = {offer.external_id for offer in previous if offer.is_active and offer.external_id not in offers}

        seen_at = datetime.now()
        for code, row in offers.items():
            old = by_code.get(code)
            if old is None or not old.is_active or (
                old.qty, old.qty_raw, old.wholesale_value, old.wholesale_currency, old.rrc_byn,
            ) != (
                row.qty, row.qty_raw or None, row.wholesale, "BYN", row.rrc,
            ):
                changed.add(code)
            kit = row.kit
            title = f"{kit.brand} {kit.model} ({kit.indoor_model} + {kit.outdoor_model})"
            await SupplierOfferDAO.upsert_offer(session, {
                "supplier_id": supplier.id,
                "source_id": source_id,
                "external_id": code,
                "title_raw": title,
                **supplier_offer_match_payload(title),
                "qty_raw": row.qty_raw or None,
                "qty": row.qty,
                "wholesale_raw": row.wholesale_raw,
                "wholesale_value": row.wholesale,
                "wholesale_currency": "BYN",
                "rrc_raw": row.rrc_raw,
                "rrc_byn": row.rrc,
                "is_active": True,
                "last_seen_at": seen_at,
            })

        upserted = len(offers)
        deactivated = await SupplierOfferDAO.deactivate_missing_offers(
            session, supplier.id, set(offers), source_id=source_id,
        )
        if changed:
            product_ids = list((await session.execute(select(ProductSupplierMapping.product_id).where(
                ProductSupplierMapping.supplier_id == supplier.id,
                ProductSupplierMapping.external_id.in_(changed),
                ProductSupplierMapping.is_active.is_(True),
            ).distinct())).scalars())
            if product_ids:
                await CatalogRevisionService.stage_invalidation(
                    session, reason="rusklimat_m_price_sync", product_ids=product_ids,
                )
        source.last_sync_at = seen_at
        source.last_sync_status = "success"
        source.last_sync_error = None
        source.updated_at = seen_at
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
            source.updated_at = source.last_sync_at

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
