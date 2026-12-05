from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

from slugify import slugify

from services.rusklimat_m_price import RusklimatPriceRow


@dataclass(frozen=True)
class CatalogProduct:
    id: int
    title: str
    slug: str
    brand: str | None
    price: int
    product_kind: str
    is_discontinued: bool = False


@dataclass(frozen=True)
class CatalogAction:
    action: Literal["link", "create_draft", "review"]
    reason: str
    slug: str
    product_id: int | None = None
    retail_price: int | None = None


def plan_catalog_action(
    row: RusklimatPriceRow,
    products: list[CatalogProduct],
    mappings: dict[str, int],
    verified_draft_codes: set[str],
) -> CatalogAction:
    kit = row.kit
    slug = slugify(f"{kit.brand} {kit.model}")
    if row.issue:
        return CatalogAction("review", row.issue, slug)

    model_pattern = re.compile(rf"(?<![\w/.-]){re.escape(kit.model)}(?![\w/.-])", re.IGNORECASE)
    matches = [product for product in products if model_pattern.search(product.title) or product.slug == slug]
    mapped_id = mappings.get(kit.price_code)
    if len(matches) > 1:
        return CatalogAction("review", "multiple_catalog_matches", slug)
    if matches:
        product, = matches
        if (
            not model_pattern.search(product.title)
            or (product.brand or "").casefold() != kit.brand.casefold()
            or product.product_kind != "complete_split_system"
            or product.is_discontinued
            or mapped_id not in (None, product.id)
        ):
            return CatalogAction("review", "catalog_or_mapping_conflict", product.slug, product.id, product.price)
        reason = "already_linked" if mapped_id == product.id else "exact_catalog_match"
        return CatalogAction("link", reason, product.slug, product.id, product.price)
    if mapped_id is not None:
        return CatalogAction("review", "catalog_or_mapping_conflict", slug, mapped_id)
    if kit.price_code not in verified_draft_codes:
        return CatalogAction("review", "draft_evidence_incomplete", slug)
    if row.qty <= 0:
        return CatalogAction("review", "no_confirmed_kit_stock", slug)
    return CatalogAction("create_draft", "verified_kit_without_catalog_match", slug)
