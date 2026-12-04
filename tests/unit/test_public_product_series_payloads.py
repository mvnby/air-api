from pathlib import Path

import pytest
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlmodel import SQLModel

from crud.product import ProductDAO
from models import (
    Brand,
    Feature,
    FeatureCategory,
    Product,
    ProductLocalStock,
    ProductSeries,
    FeatureSeriesLink,
    ProductTagLink,
    Tag,
    TagGroup,
)
from models.tenancy import TenantScope
from routers import api_products
from services.catalog import CatalogService
from services.product_response_mapper import (
    map_product_to_response as map_public_product_projection_to_response,
)
from services.product_series_service import ProductSeriesService
from services.public_catalog_service import PublicCatalogService
from services.public_catalog_visibility_service import PublicCatalogVisibilityService


def map_product_to_response(product: Product):
    return map_public_product_projection_to_response(
        PublicCatalogVisibilityService.project_product(product)
    )


@pytest.fixture
async def sqlite_session(tmp_path: Path):
    db_path = tmp_path / "public_product_series_payloads.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    session_factory = sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session

    await engine.dispose()


async def _seed_series_products(session: AsyncSession) -> dict[str, Product]:
    category = FeatureCategory(slug="comfort", name="Comfort", sort_order=10)
    session.add(category)
    await session.flush()
    brand = Brand(title="MDV", slug="mdv", is_published=True)
    session.add(brand)
    await session.flush()

    series = ProductSeries(
        title="Elite",
        slug="elite",
        brand_id=brand.id,
        tagline="Quiet comfort",
        short_description="Short public intro",
        description="Quiet inverter product line",
        hero_image="/media/series/elite.webp",
        gallery_images=["/media/series/elite-hero.webp"],
        features=["Quiet mode", "Wi-Fi ready"],
        feature_blocks=[
            {
                "title": "Quiet mode",
                "text": "Low indoor unit noise",
                "image_url": "/media/series/quiet.webp",
                "icon": "volume_2",
                "footnote": "Depends on model",
            }
        ],
        content_blocks=[
            {
                "kind": "image_text",
                "title": "Comfort airflow",
                "text": "Stable airflow in living rooms",
                "image_url": "/media/series/airflow.webp",
                "layout": "text_right",
            }
        ],
        footnotes=["Performance depends on room conditions"],
        seo_title="MDV Elite series",
        seo_description="Quiet MDV Elite inverter air conditioners",
        source_url="https://example.com/mdv-elite",
        is_published=True,
    )
    session.add(series)
    await session.flush()

    brand_feature = Feature(
        brand_id=brand.id,
        category_id=category.id,
        scope_type="brand",
        name="Gentle Breeze",
        slug="gentle-breeze",
        full_description="Soft airflow without direct draft",
        image_url="/media/series/gentle-breeze.webp",
        icon="wind",
        footnote="Available on selected models",
        aliases=["soft airflow"],
        is_active=True,
        sort_order=5,
    )
    session.add(brand_feature)
    await session.flush()
    session.add(
        FeatureSeriesLink(
            series_id=series.id,
            feature_id=brand_feature.id,
            sort_order=10,
        )
    )
    await session.flush()

    main = Product(
        title="MDV Elite 35",
        slug="mdv-elite-35",
        price=1900,
        specs={"area_m2": 35},
        power_cooling=3.5,
        brand_id=brand.id,
        series_id=series.id,
        is_published=True,
    )
    sibling_25 = Product(
        title="MDV Elite 25",
        slug="mdv-elite-25",
        price=1500,
        specs={"area_m2": 25},
        power_cooling=2.6,
        brand_id=brand.id,
        series_id=series.id,
        is_published=True,
    )
    sibling_50 = Product(
        title="MDV Elite 50",
        slug="mdv-elite-50",
        price=2600,
        specs={"area_m2": 50},
        power_cooling=5.2,
        brand_id=brand.id,
        series_id=series.id,
        is_published=True,
    )
    other = Product(
        title="MDV Other 25",
        slug="mdv-other-25",
        price=1300,
        specs={"area_m2": 25},
        brand_id=brand.id,
        is_published=True,
    )
    session.add_all([main, sibling_25, sibling_50, other])
    await session.flush()

    session.add(
        ProductLocalStock(
            product_id=main.id,
            warehouse_code="vitebsk",
            qty=2,
            updated_by="test",
        )
    )
    await session.commit()

    return {
        "main": main,
        "sibling_25": sibling_25,
        "sibling_50": sibling_50,
        "other": other,
    }


@pytest.mark.asyncio
async def test_discontinued_model_keeps_its_url_and_leaves_canonical_catalog(sqlite_session):
    models = await _seed_series_products(sqlite_session)
    discontinued = models["main"]
    discontinued.is_discontinued = True
    sqlite_session.add(discontinued)
    await sqlite_session.commit()
    scope = TenantScope(tenant_id=1, storefront_id=1, is_canonical_storefront=True)

    catalog = await PublicCatalogService.get_catalog_page(sqlite_session, tenant_scope=scope)
    assert catalog["meta"]["total"] == 3
    assert discontinued.id not in {item.product.id for item in catalog["items"]}
    search = await PublicCatalogService.search(
        sqlite_session, tenant_scope=scope, query=discontinued.title, is_inverter=None,
    )
    assert discontinued.id not in {item.id for item in search}

    detail = await api_products.get_product_by_identifier(
        discontinued.slug, session=sqlite_session, tenant_scope=scope,
    )
    assert detail.is_published
    assert detail.availability_status == "discontinued"
    assert detail.public_stock_state == "out_of_stock"
    assert detail.price == detail.vitebsk_qty == detail.minsk_qty == 0
    assert detail.specs["area_m2"] == 35

    series_products = await PublicCatalogService.get_products_by_series_id(
        sqlite_session, tenant_scope=scope, series_id=discontinued.series_id,
    )
    assert {item.product.id for item in series_products} == {
        models["sibling_25"].id, models["sibling_50"].id,
    }
    assert await CatalogService.get_vitebsk_featured_products(sqlite_session) == []


@pytest.mark.asyncio
async def test_public_product_queries_eager_load_series_and_siblings(sqlite_session):
    seeded = await _seed_series_products(sqlite_session)

    detail = await ProductDAO.get_by_slug(
        sqlite_session,
        seeded["main"].slug,
        is_published=True,
        load_image_variants=True,
    )

    assert detail is not None
    assert "series" not in inspect(detail).unloaded
    assert "feature_links" not in inspect(detail.series).unloaded
    detail_payload = map_product_to_response(detail)
    assert detail_payload.series is not None
    assert detail_payload.series.model_dump() == {
        "id": detail.series_id,
        "title": "Elite",
        "slug": "elite",
        "tagline": "Quiet comfort",
        "short_description": "Short public intro",
        "description": "Quiet inverter product line",
        "hero_image": "/media/series/elite.webp",
        "gallery_images": ["/media/series/elite-hero.webp"],
        "features": ["Quiet mode", "Wi-Fi ready"],
            "brand_features": [
            {
                "id": detail_payload.series.brand_features[0].id,
                "title": "Gentle Breeze",
                "slug": "gentle-breeze",
                "text": "Soft airflow without direct draft",
                    "short_description": None,
                    "icon_caption": None,
                    "display_mode": "icon",
                "image_url": "/media/series/gentle-breeze.webp",
                "icon": "wind",
                "footnote": "Available on selected models",
                "source_url": None,
                "aliases": ["soft airflow"],
                "is_published": True,
                "sort_order": 10,
                }
            ],
            "catalog_features": [],
        "feature_blocks": [
            {
                "title": "Quiet mode",
                "text": "Low indoor unit noise",
                "image_url": "/media/series/quiet.webp",
                "icon": "volume_2",
                "footnote": "Depends on model",
            }
        ],
        "content_blocks": [
            {
                "kind": "image_text",
                "title": "Comfort airflow",
                "text": "Stable airflow in living rooms",
                "image_url": "/media/series/airflow.webp",
                "layout": "text_right",
            }
        ],
        "footnotes": ["Performance depends on room conditions"],
        "seo_title": "MDV Elite series",
        "seo_description": "Quiet MDV Elite inverter air conditioners",
        "source_url": "https://example.com/mdv-elite",
        "documents": [],
    }

    catalog_products = await ProductDAO.get_filtered(
        sqlite_session,
        is_published=True,
        sort="area_asc",
        limit=10,
        load_image_variants=True,
    )
    catalog_main = next(item for item in catalog_products if item.slug == seeded["main"].slug)
    assert "series" not in inspect(catalog_main).unloaded
    assert "feature_links" not in inspect(catalog_main.series).unloaded
    assert map_product_to_response(catalog_main).series.slug == "elite"
    assert map_product_to_response(catalog_main).series.brand_features[0].slug == "gentle-breeze"

    featured = await CatalogService.get_vitebsk_featured_products(sqlite_session, limit=3)
    featured_main = next(item for item in featured if item.slug == seeded["main"].slug)
    assert "series" not in inspect(featured_main).unloaded
    assert "feature_links" not in inspect(featured_main.series).unloaded
    assert map_product_to_response(featured_main).series.slug == "elite"
    assert map_product_to_response(featured_main).series.brand_features[0].slug == "gentle-breeze"

    siblings = await ProductSeriesService.get_series_siblings(sqlite_session, detail, limit=8)
    assert [item.slug for item in siblings] == ["mdv-elite-25", "mdv-elite-50"]


@pytest.mark.asyncio
async def test_public_series_navigation_builds_slug_sibling_map(sqlite_session):
    seeded = await _seed_series_products(sqlite_session)

    navigation = await ProductSeriesService.get_series_navigation(sqlite_session)

    main_item = navigation.products[seeded["main"].slug]
    assert main_item.series is not None
    assert main_item.series.slug == "elite"
    assert main_item.series.tagline == "Quiet comfort"
    assert main_item.series.brand_features[0].slug == "gentle-breeze"
    assert main_item.series.feature_blocks[0].title == "Quiet mode"
    assert [item.slug for item in main_item.series_siblings] == [
        "mdv-elite-25",
        "mdv-elite-50",
    ]

    sibling_item = navigation.products[seeded["sibling_25"].slug]
    assert [item.slug for item in sibling_item.series_siblings] == [
        "mdv-elite-35",
        "mdv-elite-50",
    ]
    assert seeded["other"].slug not in navigation.products


@pytest.mark.asyncio
async def test_public_series_navigation_covers_legacy_series_sources(sqlite_session):
    specs_main = Product(
        title="Legacy Line 35",
        slug="legacy-line-35",
        price=1700,
        specs={"area_m2": 35, "series": "Legacy Line"},
        is_published=True,
    )
    specs_sibling = Product(
        title="Legacy Line 25",
        slug="legacy-line-25",
        price=1400,
        specs={"area_m2": 25, "series": "Legacy Line"},
        is_published=True,
    )
    specs_single = Product(
        title="Solo Line 25",
        slug="solo-line-25",
        price=1200,
        specs={"area_m2": 25, "series": "Solo Line"},
        is_published=True,
    )
    tag_single = Product(
        title="Tagged Series 25",
        slug="tagged-series-25",
        price=1300,
        specs={"area_m2": 25},
        is_published=True,
    )
    tag_group = TagGroup(title="Series", slug="series")
    tag = Tag(title="Tagged Series", slug="tagged-series")
    sqlite_session.add_all([specs_main, specs_sibling, specs_single, tag_single, tag_group])
    await sqlite_session.flush()

    tag.group_id = tag_group.id
    sqlite_session.add(tag)
    await sqlite_session.flush()
    sqlite_session.add(ProductTagLink(product_id=tag_single.id, tag_id=tag.id))
    await sqlite_session.commit()

    navigation = await ProductSeriesService.get_series_navigation(sqlite_session)

    assert [item.slug for item in navigation.products[specs_main.slug].series_siblings] == [
        "legacy-line-25",
    ]
    assert navigation.products[specs_single.slug].series is None
    assert navigation.products[specs_single.slug].series_siblings == []
    assert navigation.products[tag_single.slug].series is None
    assert navigation.products[tag_single.slug].series_siblings == []
