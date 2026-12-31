import csv
import io
from xml.etree import ElementTree as ET

import pytest

from models import Brand, Product, ProductImage, ProductImageVariant
from scripts.report_google_merchant import report
from services.google_merchant_feed import NAMESPACE, project

G = f"{{{NAMESPACE}}}"


def photo(number, **attrs):
    digest = f"{number:064x}"
    url = f"https://cdn.mvn.by/products/shared/{digest}.webp"
    image = ProductImage(url=url)
    image.variants = [
        ProductImageVariant(
            variant_type="google_merchant",
            processing_status="ready",
            url=url,
            source_url=url,
            width=1000,
            height=800,
            content_hash=digest,
            source_content_hash=digest,
        )
    ]
    for key, value in attrs.items():
        setattr(image.variants[0], key, value)
    return image


def equipment(slug, **fields):
    product = Product(
        title="Система & <Блок>",
        slug=slug,
        price=829,
        description="<p>Сплит &amp; дом</p>\x01<script>SECRET</script>",
        product_kind="complete_split_system",
        specs={"supplier_sku": "SECRET"},
    )
    product.brand = Brand(title="Бренд & Co", slug=slug)
    product.gallery_images = [photo(1)]
    product.main_image = product.gallery_images[0].url
    for key, value in fields.items():
        setattr(product, key, value)
    return product


@pytest.mark.asyncio
async def test_public_feed_and_private_report(db, async_client):
    product = equipment("eln07pn")
    product.gallery_images = [
        photo(1, height=352),
        photo(2),
        photo(3, processing_status="failed"),
    ]
    others = [
        equipment("hidden", is_published=False),
        equipment("removed", is_discontinued=True),
        equipment("no-price", price=0),
        equipment("broken", gallery_images=[]),
        equipment("installation", product_kind="service"),
        equipment(
            "private-brand",
            brand=Brand(title="SECRET", slug="private", is_published=False),
        ),
        equipment("bad/path"),
    ]
    db.add_all([product, *others])
    await db.commit()
    response = await async_client.get(
        "/api/v1/feeds/google-merchant.xml?tenant_id=88&storefront_id=91"
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/xml; charset=utf-8"
    assert "max-age=300" in response.headers["cache-control"]
    root = ET.fromstring(response.content)
    assert root.tag == "rss" and root.get("version") == "2.0"
    (item,) = root.findall("channel/item")
    assert item.findtext(G + "id") == str(product.id)
    assert item.findtext(G + "link") == "https://mvn.by/product/eln07pn/"
    assert item.findtext(G + "title") == product.title
    assert item.findtext(G + "description") == "Сплит & дом"
    assert item.findtext(G + "brand") == "Бренд & Co"
    assert item.findtext(G + "price") == "829.00 BYN"
    assert item.findtext(G + "availability") == "out_of_stock"
    assert item.findtext(G + "google_product_category") == "605"
    assert item.findtext(G + "condition") == "new"
    assert [x.text for x in item.findall(G + "image_link")] == [photo(2).url]
    assert not item.findall(G + "additional_image_link")
    assert "SECRET" not in response.text and "invalid_price" not in response.text
    for field in ("gtin", "mpn", "identifier_exists", "shipping", "sale_price"):
        assert item.find(G + field) is None
    private = io.StringIO()
    sample = io.BytesIO()
    summary = await report(db, csv.writer(private), sample, [product.id])
    assert (
        summary["published"] == 7
        and summary["included"] == 1
        and summary["skipped"] == 6
    )
    assert summary["average_exported"] == 1
    assert summary["reasons"]["cover_replaced"] == 1
    assert (
        "below_minimum" in private.getvalue() and "failed_variant" in private.getvalue()
    )
    assert ET.fromstring(sample.getvalue()).findtext("channel/item/" + G + "id") == str(
        product.id
    )


def test_cover_order_limit_and_equipment_price():
    product = equipment("mdv", id=867, price=2350)
    product.gallery_images = [photo(i) for i in range(14)]
    product.main_image = photo(4).url
    product.gallery_images.insert(2, photo(1))
    result = project(
        product, {"availability_status": "available_2_3_days", "min_cost_byn": 999}
    )
    assert result.availability == "in_stock" and result.price == 2350
    assert result.pictures == [photo(i).url for i in [4, 0, 1, 2, 3, 5, 6, 7, 8, 9, 10]]
    assert project(product, {"vitebsk_qty": 1}).availability == "in_stock"
    assert (
        "unknown_availability"
        in project(product, {"availability_status": "check_availability"}).errors
    )
    product.id = None
    assert "invalid_id" in project(product, {}).errors


@pytest.mark.asyncio
async def test_keyset_batches_keep_unique_ids_and_bound_queries(db, async_client):
    from sqlalchemy import event

    products = [equipment(f"ac-{n}") for n in range(101)]
    db.add_all(products)
    await db.commit()
    queries = []

    def track(connection, cursor, statement, *args):
        if statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement)

    event.listen(db.bind.sync_engine, "before_cursor_execute", track)
    try:
        response = await async_client.get("/api/v1/feeds/google-merchant.xml")
    finally:
        event.remove(db.bind.sync_engine, "before_cursor_execute", track)
    items = ET.fromstring(response.content).findall("channel/item")
    assert [int(item.findtext(G + "id")) for item in items] == sorted(
        p.id for p in products
    )
    assert 0 < len(queries) < 30
