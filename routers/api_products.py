"""Public product/catalog endpoints split from the main API router."""

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api_contracts.public_catalog import PublicCatalogSitemapResponse
from core.database import get_session
from core.security import get_current_username
from core.tenant_scope import get_public_tenant_scope, verify_public_storefront_request
from models.tenancy import TenantScope
from schemas import (
    CatalogResponse,
    FiltersConfigResponse,
    Meta,
    ProductSeriesNavigationResponse,
    ProductResponse,
    SpecsKeysResponse,
    SpecRegistryResponse,
)
from services.description_generator import DescriptionGeneratorService
from services.product_response_mapper import map_product_to_response
from services.product_service import ProductService
from services.feature_resolver_service import FeatureResolverService
from services.public_catalog_service import PublicCatalogService
from services.public_catalog_enrichment_service import enrich_public_products
from services.warranty_policy_resolver import WarrantyPolicyResolver

router = APIRouter(tags=["api"])
_PUBLIC_STOREFRONT_DEPENDENCIES = [Depends(verify_public_storefront_request)]


@router.get(
    "/v1/specs/keys",
    response_model=SpecsKeysResponse,
    operation_id="get_public_spec_keys",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
async def get_public_spec_keys(
    session: AsyncSession = Depends(get_session),
    tenant_scope: TenantScope = Depends(get_public_tenant_scope),
):
    """
    List specification keys available in the resolved storefront catalog, for building
    supported filters.

    Access and scope: storefront context is resolved by the public gateway; tenant-aware
    operations use that storefront. Signed headers are verified outside OpenAPI. See
    [storefront
    authentication](https://github.com/mvnby/air-api/blob/main/docs/storefront-context-contract.md#resolution-and-compatibility).
    """
    payload = await PublicCatalogService.get_public_spec_keys(
        session,
        tenant_scope=tenant_scope,
    )
    return SpecsKeysResponse(**payload)


@router.get(
    "/v1/specs/registry",
    response_model=SpecRegistryResponse,
    operation_id="get_public_spec_registry",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
async def get_public_spec_registry():
    """
    Return the shared canonical specification registry and aliases; this dictionary is
    global rather than a tenant product listing.

    Access and scope: storefront context is resolved by the public gateway; tenant-aware
    operations use that storefront. Signed headers are verified outside OpenAPI. See
    [storefront
    authentication](https://github.com/mvnby/air-api/blob/main/docs/storefront-context-contract.md#resolution-and-compatibility).
    """
    payload = ProductService.get_specs_registry()
    return SpecRegistryResponse(**payload)


@router.get(
    "/v1/filters/config",
    response_model=FiltersConfigResponse,
    operation_id="get_filters_config",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
async def get_filters_config(
    session: AsyncSession = Depends(get_session),
    tenant_scope: TenantScope = Depends(get_public_tenant_scope),
):
    """
    Return filter choices derived from the resolved storefront catalog; use these choices
    when constructing product queries.

    Access and scope: storefront context is resolved by the public gateway; tenant-aware
    operations use that storefront. Signed headers are verified outside OpenAPI. See
    [storefront
    authentication](https://github.com/mvnby/air-api/blob/main/docs/storefront-context-contract.md#resolution-and-compatibility).
    """
    return await PublicCatalogService.get_filters_config(
        session,
        tenant_scope=tenant_scope,
    )


@router.post("/products/{product_id}/generate-description")
async def generate_product_description(
    product_id: int,
    session: AsyncSession = Depends(get_session),
    username: str = Depends(get_current_username),
):
    """
    Generate product description text from shared product tags/specifications without saving
    it. A missing product is returned as description error text with HTTP success, not 404.
    Requires Manager authentication via get_current_username; operates on the shared product
    catalog, outside the public storefront read contract.
    """
    text = await DescriptionGeneratorService.generate(session, product_id)
    return {"description": text}


@router.get(
    "/v1/catalog/sitemap",
    response_model=PublicCatalogSitemapResponse,
    operation_id="get_public_catalog_sitemap",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
async def get_public_catalog_sitemap(
    session: AsyncSession = Depends(get_session),
    tenant_scope: TenantScope = Depends(get_public_tenant_scope),
) -> PublicCatalogSitemapResponse:
    """
    List the product, brand and series route slugs for the resolved storefront catalog.

    The route contains only published listing entries and their public taxonomy.
    Access and scope: storefront context is resolved by the public gateway; tenant-aware
    operations use that storefront. Signed headers are verified outside OpenAPI. See
    [storefront authentication](https://github.com/mvnby/air-api/blob/main/docs/storefront-context-contract.md#resolution-and-compatibility).
    """
    return await PublicCatalogService.get_sitemap(session, tenant_scope=tenant_scope)


@router.get(
    "/v1/catalog",
    response_model=CatalogResponse,
    operation_id="get_products",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
@router.get(
    "/v1/products",
    response_model=CatalogResponse,
    operation_id="get_products_v1",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
async def get_catalog(
    page: int = 1,
    limit: int = 20,
    sort: str = "recommended",
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    area_min: Optional[int] = None,
    area_max: Optional[int] = None,
    heating_min: Optional[int] = None,
    has_wifi: Optional[bool] = None,
    has_fresh_air: Optional[bool] = None,
    color: Optional[Literal["black"]] = Query(
        None,
        description="Canonical indoor unit color family",
    ),
    indoor_types: Optional[List[str]] = Query(
        None,
        description="Canonical indoor unit types (duct/cassette/floor_ceiling/column/console)",
    ),
    tag_slugs: Optional[List[str]] = Query(None),
    brand_slugs: Optional[List[str]] = Query(None, description="Canonical brand slugs to include"),
    is_inverter: Optional[bool] = None,
    q: Optional[str] = Query(None, description="Smart search query"),
    session: AsyncSession = Depends(get_session),
    tenant_scope: TenantScope = Depends(get_public_tenant_scope),
):
    """
    Return a filtered, sorted storefront product page, with public prices, supply metrics,
    features and warranty projection. /v1/catalog is an alias of /v1/products with a
    distinct operation ID. page starts at 1 and limit is 1–100; the service rejects
    out-of-range values with 400. Response meta describes the filtered result set.

    Access and scope: storefront context is resolved by the public gateway; tenant-aware
    operations use that storefront. Signed headers are verified outside OpenAPI. See
    [storefront
    authentication](https://github.com/mvnby/air-api/blob/main/docs/storefront-context-contract.md#resolution-and-compatibility).
    """
    try:
        ProductService.validate_public_pagination(page, limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload = await PublicCatalogService.get_catalog_page(
        session,
        tenant_scope=tenant_scope,
        page=page,
        limit=limit,
        sort=sort,
        min_price=min_price,
        max_price=max_price,
        area_min=area_min,
        area_max=area_max,
        heating_min=heating_min,
        has_wifi=has_wifi,
        has_fresh_air=has_fresh_air,
        color=color,
        indoor_types=indoor_types,
        tag_slugs=tag_slugs,
        brand_slugs=brand_slugs,
        is_inverter=is_inverter,
        search=q,
    )
    products = [projection.product for projection in payload["items"]]
    await FeatureResolverService.resolve_for_products(session, products)
    await enrich_public_products(session, products, tenant_scope=tenant_scope)
    warranties = await WarrantyPolicyResolver.resolve_public(session, products)

    return CatalogResponse(
        items=[
            map_product_to_response(
                projection,
                supply_metrics=projection.supply_metrics,
                warranties=warranties,
            )
            for projection in payload["items"]
        ],
        meta=Meta(**payload["meta"]),
    )


@router.get(
    "/v1/products/vitebsk-featured",
    response_model=List[ProductResponse],
    operation_id="get_vitebsk_featured_products",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
async def get_vitebsk_featured_products(
    session: AsyncSession = Depends(get_session),
    tenant_scope: TenantScope = Depends(get_public_tenant_scope),
):
    """
    Return up to six featured storefront product projections with public supply, feature and
    warranty information.

    Access and scope: storefront context is resolved by the public gateway; tenant-aware
    operations use that storefront. Signed headers are verified outside OpenAPI. See
    [storefront
    authentication](https://github.com/mvnby/air-api/blob/main/docs/storefront-context-contract.md#resolution-and-compatibility).
    """
    projections = await PublicCatalogService.get_vitebsk_featured_products(
        session,
        tenant_scope=tenant_scope,
        limit=6,
    )
    products = [projection.product for projection in projections]
    await FeatureResolverService.resolve_for_products(session, products)
    await enrich_public_products(session, products, tenant_scope=tenant_scope)
    warranties = await WarrantyPolicyResolver.resolve_public(session, products)
    return [
        map_product_to_response(
            projection,
            supply_metrics=projection.supply_metrics,
            warranties=warranties,
        )
        for projection in projections
    ]


@router.get(
    "/v1/product-series/navigation",
    response_model=ProductSeriesNavigationResponse,
    operation_id="get_product_series_navigation",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
async def get_product_series_navigation(
    session: AsyncSession = Depends(get_session),
    tenant_scope: TenantScope = Depends(get_public_tenant_scope),
):
    """
    Return the series navigation visible in the resolved storefront catalog.

    Access and scope: storefront context is resolved by the public gateway; tenant-aware
    operations use that storefront. Signed headers are verified outside OpenAPI. See
    [storefront
    authentication](https://github.com/mvnby/air-api/blob/main/docs/storefront-context-contract.md#resolution-and-compatibility).
    """
    return await PublicCatalogService.get_series_navigation(
        session,
        tenant_scope=tenant_scope,
    )


@router.get(
    "/v1/products/{identifier}",
    response_model=ProductResponse,
    operation_id="get_product",
    dependencies=_PUBLIC_STOREFRONT_DEPENDENCIES,
)
async def get_product_by_identifier(
    identifier: str,
    session: AsyncSession = Depends(get_session),
    tenant_scope: TenantScope = Depends(get_public_tenant_scope),
):
    """
    Resolve one storefront-visible product by identifier and include its visible series
    siblings. A missing or unavailable product returns 404; this does not expose a product
    from another storefront.

    Access and scope: storefront context is resolved by the public gateway; tenant-aware
    operations use that storefront. Signed headers are verified outside OpenAPI. See
    [storefront
    authentication](https://github.com/mvnby/air-api/blob/main/docs/storefront-context-contract.md#resolution-and-compatibility).
    """
    page = await PublicCatalogService.get_product_page(
        session,
        tenant_scope=tenant_scope,
        identifier=identifier,
    )
    if not page:
        raise HTTPException(status_code=404, detail=f"Product with identifier '{identifier}' not found")
    product = page.product.product
    siblings = [projection.product for projection in page.siblings]
    visible_products = [product, *siblings]
    await FeatureResolverService.resolve_for_products(session, [product])
    await enrich_public_products(session, [product], tenant_scope=tenant_scope)
    warranties = await WarrantyPolicyResolver.resolve_public(
        session,
        visible_products,
    )
    return map_product_to_response(
        page.product,
        series_siblings=page.siblings,
        supply_metrics=page.product.supply_metrics,
        warranties=warranties,
    )
