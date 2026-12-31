"""One projection for public RSS and the private inventory report."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from xml.etree import ElementTree as ET

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import select

from models import Product, ProductImage
from services.google_merchant_images import MerchantImage, merchant_images
from services.product_identity import public_product_identity
from services.product_read_service import ProductReadService
from services.public_taxonomy_service import PublicTaxonomyService
from services.yandex_business_feed_text import sanitize_yandex_description

NAMESPACE = "http://base.google.com/ns/1.0"
PRODUCT_TYPES = {
    "complete_split_system": "Кондиционеры > Сплит-системы",
    "indoor_unit": "Кондиционеры > Внутренние блоки",
    "outdoor_unit": "Кондиционеры > Наружные блоки",
}
# Keep the entire RSS document valid even for legacy imports with control characters.
_INVALID_XML = re.compile(
    r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]"
)


@dataclass(frozen=True)
class Offer:
    catalog_id: int
    title: str
    brand: str
    link: str
    price: int
    availability: str
    description: str
    google_category: str
    product_type: str
    images: list[MerchantImage]
    errors: list[str]
    model: str | None

    @property
    def pictures(self) -> list[str]:
        return [image.url for image in self.images if image.url][:11]


def availability(metrics: dict) -> str:
    status = metrics.get("availability_status")
    if status == "discontinued":
        return "out_of_stock"
    if (metrics.get("vitebsk_qty") or 0) > 0 or (metrics.get("minsk_qty") or 0) > 0:
        return "in_stock"
    if status in {"in_stock_now", "available_2_3_days"}:
        return "in_stock"
    return "out_of_stock" if status == "out_of_stock" else ""


def project(product: Product, metrics: dict) -> Offer:
    errors = []
    brand = PublicTaxonomyService.public_brand(product)
    brand_title = _INVALID_XML.sub("", brand.title).strip() if brand else ""
    title = _INVALID_XML.sub("", product.title or "").strip()
    stock = availability(metrics)
    slug = product.slug or ""
    images = merchant_images(product)
    if (
        not product.is_published
        or product.is_discontinued
        or product.product_kind == "service"
    ):
        errors.append("not_listed")
    if not product.id or product.id < 1:
        errors.append("invalid_id")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", slug) or (
        slug.isdigit() and slug != str(product.id)
    ):
        errors.append("invalid_url")
    if not title:
        errors.append("missing_title")
    if not brand_title or len(brand_title) > 70:
        errors.append("invalid_brand")
    if not product.price or product.price < 1:
        errors.append("invalid_price")
    if not stock:
        errors.append("unknown_availability")
    if not any(image.url for image in images):
        errors.append("no_image")
    description = sanitize_yandex_description(
        product.description, fallback=title, limit=5000
    )
    return Offer(
        catalog_id=product.id,
        title=title[:150],
        brand=brand_title,
        link=f"https://mvn.by/product/{slug}/",
        price=product.price,
        availability=stock,
        description=_INVALID_XML.sub("", description).strip() or title[:150],
        google_category="605"
        if product.product_kind == "complete_split_system"
        else "",
        product_type=PRODUCT_TYPES.get(product.product_kind, ""),
        images=images,
        errors=errors,
        model=public_product_identity(product.specs)["model_code"],
    )


async def offers(session: AsyncSession) -> AsyncIterator[Offer]:
    # The canonical storefront reads Product directly. Never join partner
    # listings, grants or partner price overrides. The PK and slug are unique.
    cursor = 0
    while True:
        statement = (
            select(Product)
            .where(Product.is_published.is_(True), Product.id > cursor)
            .options(
                selectinload(Product.brand),
                selectinload(Product.gallery_images).selectinload(
                    ProductImage.variants
                ),
            )
            .order_by(Product.id)
            .limit(100)
        )
        products = (await session.execute(statement)).scalars().all()
        if not products:
            return
        metrics = await ProductReadService.get_supply_metrics_map(session, products)
        for product in products:
            yield project(product, metrics.get(product.id, {}))
        cursor = products[-1].id


def item_xml(offer: Offer) -> bytes:
    if offer.errors:
        raise ValueError("Excluded product")
    item = ET.Element("item")
    cover, *additional = offer.pictures
    for name, value in (
        ("id", str(offer.catalog_id)),
        ("title", offer.title),
        ("description", offer.description),
        ("link", offer.link),
        ("price", f"{offer.price}.00 BYN"),
        ("availability", offer.availability),
        ("condition", "new"),
        ("brand", offer.brand),
        ("product_type", offer.product_type),
        ("google_product_category", offer.google_category),
        ("image_link", cover),
    ):
        if value:
            ET.SubElement(item, f"g:{name}").text = value
    for picture in additional:
        ET.SubElement(item, "g:additional_image_link").text = picture
    return ET.tostring(item, encoding="utf-8")


RSS_START = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    f'<rss version="2.0" xmlns:g="{NAMESPACE}"><channel>'
    "<title>MVN.by</title><link>https://mvn.by/</link>"
    "<description>Оборудование MVN.by</description>"
).encode()
RSS_END = b"</channel></rss>"


async def stream_xml(session: AsyncSession) -> AsyncIterator[bytes]:
    yield RSS_START
    async for offer in offers(session):
        if not offer.errors:
            yield item_xml(offer)
    yield RSS_END
