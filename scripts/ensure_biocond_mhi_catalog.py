"""Reconcile the reviewed Biocond MHI offer and catalog slice on the primary."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import re
import sys

from sqlalchemy import or_, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.database import engine  # noqa: E402
from crud.supplier import SupplierSourceDAO  # noqa: E402
from models.brand import Brand  # noqa: E402
from models.product import Product  # noqa: E402
from models.supplier import (  # noqa: E402
    BIOCOND_MHI_SOURCE_TYPE, ProductSupplierMapping, Supplier, SupplierOffer, SupplierPriceSource,
)
from services.biocond_mhi_price import (  # noqa: E402
    MhiPriceSnapshot, PRICE_RANGE, REVIEWED_CATALOG_PATH, SHEET_NAME, SUPPLIER_CODE, load_reviewed_kits,
    model_code, offer_key, read_mhi_price,
)
from services.biocond_mhi_sync import sync_mhi_source  # noqa: E402
from services.catalog_revision_service import CatalogRevisionService  # noqa: E402
from services.product_import_match_service import model_tokens_from_specs  # noqa: E402
from services.product_write_service import ProductWriteService  # noqa: E402
from services.supplier_offer_mapping_service import SupplierOfferMappingService  # noqa: E402


_BRAND_ID = 14
_BRAND_SLUG = "mitsubishi-heavy"
_PRODUCT_KIND = "complete_split_system"
_PLAN_AGE = timedelta(minutes=30)
_TITLE_PAIR = re.compile(
    r"(?<![A-Z0-9-])((?:SRK|FDE|FDTC|FDT|FDUM|FDU)[0-9][A-Z0-9-]*)\s*[/+]\s*"
    r"((?:SRC|FDC)[0-9][A-Z0-9-]*)(?![A-Z0-9-])",
    re.IGNORECASE,
)
_SOURCE_FIELDS = {
    "source_type": BIOCOND_MHI_SOURCE_TYPE,
    "sheet_name": SHEET_NAME,
    "range_a1": PRICE_RANGE,
    "city_bucket": "minsk",
    "header_row_index": 1,
    "col_external_id": "C",
    "col_title": "B",
    "col_wholesale": "F",
    "col_wholesale_currency": "F",
    "col_rrc_byn": "G",
    "col_qty": "H",
    "is_active": True,
}


def _digest(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def _slug(pair: tuple[str, str]) -> str:
    return _BRAND_SLUG + "-" + "-".join(pair).lower()


def _product_pairs(product: Product) -> set[tuple[str, str]]:
    pairs = {(model_code(indoor), model_code(outdoor)) for indoor, outdoor in _TITLE_PAIR.findall(product.title)}
    indoor, outdoor = model_tokens_from_specs(product.specs or {})
    if indoor and outdoor:
        pairs.add((model_code(indoor), model_code(outdoor)))
    return pairs


async def _build_plan(
    session: AsyncSession, supplier: Supplier, source: SupplierPriceSource | None,
    kits: list[dict], snapshot: MhiPriceSnapshot,
) -> dict:
    keys = [offer_key(tuple(kit["components"])) for kit in kits]
    product_slugs = [_slug(tuple(kit["components"][:2])) for kit in kits]
    candidates = (await session.execute(select(Product).where(or_(
        Product.brand_id == _BRAND_ID,
        Product.title.ilike("%mitsubishi%"),
        Product.slug.in_(product_slugs),
    )))).scalars().all()
    candidates_with_pairs = [(row, _product_pairs(row)) for row in candidates]
    occupied_slugs = {p.slug for p in candidates}

    offers = (await session.execute(select(SupplierOffer).where(
        SupplierOffer.supplier_id == supplier.id, SupplierOffer.external_id.in_(keys),
    ))).scalars().all()
    if any(source is None or offer.source_id != source.id for offer in offers):
        raise ValueError("A reviewed MHI offer key already belongs to a different source")

    mappings = (await session.execute(select(ProductSupplierMapping).where(
        ProductSupplierMapping.supplier_id == supplier.id, ProductSupplierMapping.external_id.in_(keys),
    ))).scalars().all()
    mapping_by_key = {mapping.external_id: mapping for mapping in mappings}
    actions = []
    for kit, key in zip(kits, keys, strict=True):
        pair = tuple(kit["components"][:2])
        price = snapshot.offers.get(key)
        matches = [(p, pairs) for p, pairs in candidates_with_pairs if pair in pairs]
        product = matches[0][0] if len(matches) == 1 else None
        mapping = mapping_by_key.get(key)
        slug = product.slug if product else _slug(pair)
        prior_mapping = {"id": mapping.id, "product_id": mapping.product_id, "active": mapping.is_active} if mapping else None

        reason = kit.get("hold")
        if not reason and len(matches) > 1:
            reason = "Несколько карточек с одной парой: " + ", ".join(str(p.id) for p, _ in matches)
        if not reason and kit.get("existing_product_id") and (product is None or kit["existing_product_id"] != product.id):
            reason = "Изменилась ранее подтверждённая карточка"
        if not reason and product and (
            matches[0][1] != {pair} or product.brand_id != _BRAND_ID
            or product.product_kind != _PRODUCT_KIND or not product.is_published or product.is_discontinued
        ):
            reason = "Карточка требует сверки состава, бренда, типа или публикации"
        if not reason and product is None and slug in occupied_slugs:
            reason = "Запланированный slug уже занят"
        if not reason and mapping and (product is None or mapping.product_id != product.id):
            reason = "Предложение уже сопоставлено с другой карточкой"
        if not reason and (price is None or price.qty < 1):
            reason = "Свежая строка с положительными ценами, наличием и точным составом отсутствует"
        if reason:
            action = "defer"
        elif product is None:
            action = "create"
        else:
            action = "keep" if mapping and mapping.is_active else "map"
        actions.append({
            "key": key, "components": kit["components"], "sheet_row": kit["sheet_row"],
            "live_offer": asdict(price) if price else None, "matches": sorted(p.id for p, _ in matches),
            "product_id": product.id if product else None, "slug": slug, "previous_mapping": prior_mapping,
            "action": action, "reason": reason, "reviewed_product": kit.get("product"),
        })
    return {
        "brand_id": _BRAND_ID, "supplier_id": supplier.id, "source_id": source.id if source else None,
        "source_fields": _SOURCE_FIELDS, "sheet_rows": snapshot.rows_total, "actions": actions,
        "accessory_offers": {key: asdict(price) for key, price in snapshot.offers.items() if len(price.components) == 1},
        "manifest_sha256": hashlib.sha256(REVIEWED_CATALOG_PATH.read_bytes()).hexdigest(),
    }


def _product_payload(record: dict, price: Decimal) -> dict:
    indoor, outdoor, *extras = record["components"]
    reviewed = dict(record["reviewed_product"])
    url = reviewed.pop("source_url")
    component_url = reviewed.pop("component_source_url", None)
    series_id = reviewed.pop("series_id", None)
    category = reviewed.pop("catalog_category")
    title = f"Mitsubishi Heavy Industries {indoor}/{outdoor}"
    description = (
        f"Инверторная сплит-система {title}. Внутренний блок {reviewed['indoor_type']}. "
        f"Номинальная мощность охлаждения {reviewed['capacity_cooling_kw']} кВт, "
        f"обогрева {reviewed['capacity_heating_kw']} кВт. Хладагент {reviewed['freon_type']}. "
        f"Питание {reviewed['power_supply']}."
    )
    if extras:
        description += " В комплекте " + ", ".join(extras) + "."
    manuals = [{"title": "Технические данные Mitsubishi Heavy Industries", "url": url, "source": url}]
    if component_url:
        manuals.append({"title": "Совместимые панели Mitsubishi Heavy Industries", "url": component_url, "source": component_url})
    return {
        "title": title, "slug": record["slug"], "description": description,
        "price": int(price.quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
        "brand_id": _BRAND_ID, "series_id": series_id, "is_published": True, "is_inverter": True,
        "product_kind": _PRODUCT_KIND, "source_url": url,
        "catalog_category_override": category,
        "specs": {
            "brand": "Mitsubishi Heavy Industries", "type": "сплит-система", "inverter": True,
            "model_indoor": indoor, "model_outdoor": outdoor,
            "includes_indoor_unit": True, "includes_outdoor_unit": True, "indoor_unit_count": 1,
            "modes": "охлаждение, обогрев",
            **reviewed,
        },
        "manuals": manuals,
    }


async def _apply(
    session: AsyncSession, supplier: Supplier, source: SupplierPriceSource | None, plan: dict,
    snapshot: MhiPriceSnapshot,
) -> dict:
    if source is None:
        source = await SupplierSourceDAO.create_source(session, {"supplier_id": supplier.id, **_SOURCE_FIELDS})
    sync = await sync_mhi_source(session, source, reviewed_snapshot=snapshot)
    if sync["status"] != "success" or sync["rows_upserted"] != len(snapshot.offers):
        raise RuntimeError(f"MHI sync failed: {sync['error']}")
    offer_ids = dict((await session.execute(select(SupplierOffer.external_id, SupplierOffer.id).where(
        SupplierOffer.source_id == source.id, SupplierOffer.is_active.is_(True),
    ))).all())
    results = []
    mapped_existing_product_ids = []
    for record in plan["actions"]:
        action, key, product_id = record["action"], record["key"], record["product_id"]
        if action == "create":
            payload = _product_payload(record, snapshot.offers[key].rrc_byn)
            product_id = (await ProductWriteService.create_product(session, payload))["id"]
        mapping_id = None
        if action in {"create", "map", "keep"}:
            mapping = await SupplierOfferMappingService.put_mapping(
                session, offer_id=offer_ids[key], product_id=product_id, replace_existing=False,
                expected_mapping_id=None, expected_product_id=None, mapped_by="biocond_mhi_rollout",
            )
            mapping_id = mapping["id"]
        if action == "map":
            mapped_existing_product_ids.append(product_id)
        results.append({
            "key": key, "action": action, "product_id": product_id, "slug": record["slug"],
            "offer_id": offer_ids.get(key), "mapping_id": mapping_id, "reason": record["reason"],
        })
    if mapped_existing_product_ids:
        await CatalogRevisionService.stage_invalidation(
            session, reason="biocond_mhi_mapping", product_ids=mapped_existing_product_ids,
        )
        await session.commit()
    return {"sync": sync, "results": results}


async def run(reviewed_digest: str | None, reviewed_plan: dict | None) -> dict:
    async with engine.begin() as connection:
        if reviewed_digest is None:
            await connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        if await connection.scalar(text("SELECT pg_is_in_recovery()")):
            raise RuntimeError("Run the Biocond MHI operation on the current PostgreSQL primary")
        if reviewed_digest is not None:
            await connection.execute(text("SET LOCAL lock_timeout = '10s'"))
            await connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('biocond-mhi-catalog'))"))
        async with AsyncSession(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
            brand = await session.get(Brand, _BRAND_ID)
            supplier = await session.get(Supplier, 1, with_for_update=reviewed_digest is not None)
            if (
                brand is None or brand.slug != _BRAND_SLUG or supplier is None or supplier.code != SUPPLIER_CODE
                or not supplier.is_active or not supplier.spreadsheet_id
            ):
                raise ValueError("The reviewed Mitsubishi Heavy brand or Biocond supplier does not match")
            source = await SupplierSourceDAO.get_source_by_supplier_sheet(session, supplier.id, SHEET_NAME)
            if source and reviewed_digest is not None:
                await session.refresh(source, with_for_update=True)
            if source and any(getattr(source, key) != value for key, value in _SOURCE_FIELDS.items()):
                raise ValueError("Existing MHI source must match the reviewed setup")
            snapshot = await asyncio.to_thread(read_mhi_price, supplier.spreadsheet_id)
            plan = await _build_plan(session, supplier, source, load_reviewed_kits(), snapshot)
            plan_digest = _digest(plan)
            now = datetime.now(timezone.utc)
            if reviewed_digest is None:
                return {"generated_at": now.isoformat(), "plan_digest": plan_digest, "plan": plan}
            requested_at = datetime.fromisoformat(reviewed_plan["generated_at"])
            if (
                requested_at > now or now - requested_at > _PLAN_AGE
                or reviewed_plan["plan_digest"] != reviewed_digest or _digest(reviewed_plan["plan"]) != reviewed_digest
                or plan_digest != reviewed_digest
            ):
                raise ValueError("The reviewed plan expired or the current sheet, catalog or mappings changed")
            result = await _apply(session, supplier, source, plan, snapshot)
        return {"plan_digest": plan_digest, **result}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute-plan-digest")
    args = parser.parse_args()
    reviewed = json.load(sys.stdin) if args.execute_plan_digest else None
    result = asyncio.run(run(args.execute_plan_digest, reviewed))
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
