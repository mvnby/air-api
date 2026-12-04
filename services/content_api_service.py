"""Service-layer helpers for public content/services/config endpoints."""

from typing import Any, Dict, List

from bs4 import BeautifulSoup

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from crud.canonical_public_catalog import CanonicalPublicCatalogDAO
from crud.public_catalog import PublicCatalogDAO
from models import Brand, Feature, FeatureBrandLink, GlobalConfig, Product, ProductSeries, Service
from models.tenancy import TenantScope
from schemas import ProductSeriesBrandFeatureResponse
from services.feature_scope_policy import FeatureScopePolicy
from services.public_catalog_disclosure import (
    CANONICAL_PUBLIC_DISCLOSURE,
    TENANT_NEUTRAL_PUBLIC_DISCLOSURE,
    PublicCatalogDisclosurePolicy,
)
from services.public_catalog_visibility_service import PublicCatalogVisibilityService
from services.service_catalog_scope import (
    canonical_service_catalog_clause,
    service_catalog_scope_clause,
)
from services.storefront_settings_service import StorefrontSettingsService


class ContentApiService:
    _SERVICE_CATEGORY_DIRECTIONS = {
        "installation_option": "installation",
        "installation": "installation",
        "pre_install": "pre_install",
        "dismantling": "dismantling",
        "maintenance": "maintenance",
        "repair": "repair",
    }
    PUBLIC_CONFIG_KEYS = frozenset(
        {
            "phone",
            "phone_clean",
            "email",
            "address",
            "work_hours",
            "install_discount",
        }
    )
    _ALLOWED_HTML_TAGS = {
        "p", "br", "ul", "ol", "li", "strong", "b", "em", "i", "a", "h2", "h3", "h4", "blockquote",
    }
    _ALLOWED_HTML_ATTRS = {
        "a": {"href", "title", "target", "rel"},
    }
    _DANGEROUS_URI_SCHEMES = ("javascript:", "data:", "vbscript:")

    @staticmethod
    def _sanitize_service_description(value: str | None) -> str | None:
        if value is None:
            return None

        raw = str(value).strip()
        if not raw:
            return None

        soup = BeautifulSoup(raw, "html.parser")

        for dangerous_tag in soup.find_all(["script", "style", "iframe", "object", "embed"]):
            dangerous_tag.decompose()

        for tag in soup.find_all(True):
            if tag.name not in ContentApiService._ALLOWED_HTML_TAGS:
                tag.unwrap()
                continue

            allowed_attrs = ContentApiService._ALLOWED_HTML_ATTRS.get(tag.name, set())
            for attr_name in list(tag.attrs.keys()):
                attr_name_l = attr_name.lower()
                if attr_name_l.startswith("on") or attr_name_l not in allowed_attrs:
                    del tag.attrs[attr_name]

            if tag.name == "a":
                href = str(tag.get("href") or "").strip()
                if not href or href.lower().startswith(ContentApiService._DANGEROUS_URI_SCHEMES):
                    tag.attrs.pop("href", None)
                target = str(tag.get("target") or "").strip().lower()
                if target == "_blank":
                    rel_parts = tag.get("rel") or []
                    if isinstance(rel_parts, str):
                        rel_parts = rel_parts.split()
                    rel_set = {str(part).strip().lower() for part in rel_parts if str(part).strip()}
                    rel_set.update({"noopener", "noreferrer"})
                    tag.attrs["rel"] = sorted(rel_set)
                else:
                    tag.attrs.pop("rel", None)

        sanitized = str(soup).strip()
        return sanitized or None

    @staticmethod
    def _serialize_service(service: Service) -> Dict[str, Any]:
        return {
            "id": service.id,
            "title": service.title,
            "slug": service.slug,
            "category": service.category,
            "is_active": service.is_active,
            "image": service.image,
            "description": ContentApiService._sanitize_service_description(service.description),
            "base_price": service.base_price,
        }

    @staticmethod
    def _serialize_brand_feature(
        feature: Feature,
        *,
        disclosure_policy: PublicCatalogDisclosurePolicy,
    ) -> ProductSeriesBrandFeatureResponse:
        payload = ProductSeriesBrandFeatureResponse(
            id=int(feature.id),
            title=feature.name,
            short_description=feature.short_description,
            icon_caption=feature.icon_caption,
            slug=feature.slug,
            text=feature.full_description,
            image_url=feature.image_url,
            icon=feature.icon,
            footnote=feature.footnote,
            source_url=feature.source_url,
            aliases=feature.aliases or [],
            is_published=feature.is_active,
            sort_order=int(feature.sort_order or 0),
        )
        payload._disclose_source_url = disclosure_policy.expose_source_provenance
        return payload

    @staticmethod
    def _serialize_brand_features(
        brand: Brand,
        *,
        disclosure_policy: PublicCatalogDisclosurePolicy,
    ) -> List[ProductSeriesBrandFeatureResponse]:
        features = list(getattr(brand, "__dict__", {}).get("_resolved_brand_features") or [])
        published = [feature for feature in features if getattr(feature, "is_active", False)]
        published.sort(
            key=lambda feature: (
                int(getattr(feature, "sort_order", 0) or 0),
                str(getattr(feature, "name", "") or "").casefold(),
                int(getattr(feature, "id", 0) or 0),
            )
        )
        return [
            ContentApiService._serialize_brand_feature(
                feature,
                disclosure_policy=disclosure_policy,
            )
            for feature in published
        ]

    @staticmethod
    async def _load_public_featured_series(
        session: AsyncSession,
        brand_ids: List[int],
        *,
        is_canonical: bool,
    ) -> Dict[int, List[ProductSeries]]:
        normalized_ids = [int(value) for value in dict.fromkeys(brand_ids) if value]
        if not normalized_ids:
            return {}
        statement = (
            select(ProductSeries)
            .where(
                ProductSeries.brand_id.in_(normalized_ids),
                ProductSeries.is_featured.is_(True),
                ProductSeries.is_published.is_(True),
            )
            .order_by(
                ProductSeries.brand_id.asc(),
                ProductSeries.sort_order.asc(),
                ProductSeries.title.asc(),
                ProductSeries.id.asc(),
            )
        )
        if is_canonical:
            statement = statement.where(CanonicalPublicCatalogDAO.series_visible_in_listing())
        rows = (await session.execute(statement)).scalars().all()
        result: Dict[int, List[ProductSeries]] = {}
        for series in rows:
            if series.brand_id is None:
                continue
            result.setdefault(int(series.brand_id), []).append(series)
        return result

    @staticmethod
    def _serialize_brand(
        brand: Brand,
        *,
        products_count: int,
        featured_series: List[ProductSeries] | None = None,
        include_features: bool = False,
        disclosure_policy: PublicCatalogDisclosurePolicy = CANONICAL_PUBLIC_DISCLOSURE,
    ) -> Dict[str, Any]:
        payload = {
            "id": brand.id,
            "title": brand.title,
            "slug": brand.slug,
            "logo_url": brand.logo_url,
            "short_description": brand.short_description,
            "description": brand.description,
            "products_count": int(products_count or 0),
            "sort_order": brand.sort_order,
            "featured_series": [
                {
                    "name": series.title,
                    "slug": series.slug,
                    "sort_order": int(series.sort_order or 0),
                }
                for series in featured_series or []
            ],
        }
        if include_features:
            payload["features"] = ContentApiService._serialize_brand_features(
                brand,
                disclosure_policy=disclosure_policy,
            )
        return payload

    @staticmethod
    async def get_active_services(
        session: AsyncSession,
        *,
        tenant_scope: TenantScope | None = None,
    ) -> List[Dict[str, Any]]:
        scope_clause = (
            canonical_service_catalog_clause(Service)
            if tenant_scope is None
            else service_catalog_scope_clause(Service, tenant_scope)
        )
        stmt = (
            select(Service)
            .where(Service.is_active == True, scope_clause)
            .order_by(Service.id)
        )
        result = await session.execute(stmt)
        services = list(result.scalars().all())
        if tenant_scope is not None and not tenant_scope.is_canonical_storefront:
            settings = await StorefrontSettingsService.get_settings(
                session,
                tenant_scope=tenant_scope,
            )
            enabled = {item.key for item in settings.services if item.enabled}
            services = [
                service
                for service in services
                if ContentApiService._SERVICE_CATEGORY_DIRECTIONS.get(
                    service.category
                )
                in enabled
            ]
        return [ContentApiService._serialize_service(service) for service in services]

    @staticmethod
    async def get_service_options(
        session: AsyncSession,
        category: str = "installation_option",
        *,
        tenant_scope: TenantScope | None = None,
    ) -> List[Dict[str, Any]]:
        if tenant_scope is not None and not tenant_scope.is_canonical_storefront:
            service_kind = ContentApiService._SERVICE_CATEGORY_DIRECTIONS.get(category)
            if service_kind is None or not await StorefrontSettingsService.is_service_enabled(
                session,
                tenant_scope=tenant_scope,
                service_kind=service_kind,
            ):
                return []
        scope_clause = (
            canonical_service_catalog_clause(Service)
            if tenant_scope is None
            else service_catalog_scope_clause(Service, tenant_scope)
        )
        stmt = (
            select(Service)
            .where(Service.is_active == True)
            .where(Service.category == category)
            .where(scope_clause)
            .order_by(Service.base_price)
        )
        result = await session.execute(stmt)
        return [ContentApiService._serialize_service(service) for service in result.scalars().all()]

    @staticmethod
    async def get_public_brands(
        session: AsyncSession,
        *,
        tenant_scope: TenantScope | None = None,
    ) -> List[Dict[str, Any]]:
        is_canonical = (
            tenant_scope is None
            or await PublicCatalogVisibilityService.is_canonical_scope(session, tenant_scope)
        )
        if not is_canonical:
            rows = await PublicCatalogDAO.list_brand_counts(
                session,
                tenant_scope=tenant_scope,
            )
        else:
            stmt = (
                select(Brand, func.count(Product.id).label("products_count"))
                .join(Product, Product.brand_id == Brand.id)
                .where(Brand.is_published == True)
                .where(Product.is_published.is_(True), Product.is_discontinued.is_(False))
                .group_by(Brand.id)
                .having(func.count(Product.id) > 0)
                .order_by(Brand.sort_order.asc(), Brand.title.asc())
            )
            rows = list((await session.execute(stmt)).all())
        featured_map = await ContentApiService._load_public_featured_series(
            session,
            [int(brand.id) for brand, _ in rows if brand.id is not None],
            is_canonical=is_canonical,
        )
        return [
            ContentApiService._serialize_brand(
                brand,
                products_count=products_count,
                featured_series=featured_map.get(int(brand.id or 0), []),
            )
            for brand, products_count in rows
        ]

    @staticmethod
    async def get_public_brand_by_slug(
        session: AsyncSession,
        slug: str,
        *,
        tenant_scope: TenantScope | None = None,
    ) -> Dict[str, Any] | None:
        is_canonical = (
            tenant_scope is None
            or await PublicCatalogVisibilityService.is_canonical_scope(
                session,
                tenant_scope,
            )
        )
        if not is_canonical:
            rows = await PublicCatalogDAO.list_brand_counts(
                session,
                tenant_scope=tenant_scope,
                brand_slug=slug,
            )
            row = rows[0] if rows else None
        else:
            stmt = (
                select(Brand, func.count(Product.id).label("products_count"))
                .join(Product, Product.brand_id == Brand.id)
                .where(Brand.is_published == True)
                .where(Brand.slug == slug)
                .where(Product.is_published.is_(True), Product.is_discontinued.is_(False))
                .group_by(Brand.id)
                .having(func.count(Product.id) > 0)
            )
            row = (await session.execute(stmt)).one_or_none()
        if row is None:
            return None
        brand, products_count = row
        featured_map = await ContentApiService._load_public_featured_series(
            session,
            [int(brand.id)] if brand.id is not None else [],
            is_canonical=is_canonical,
        )
        features = list(
            (
                await session.execute(
                    select(Feature)
                    .join(FeatureBrandLink, FeatureBrandLink.feature_id == Feature.id)
                    .where(
                        FeatureBrandLink.brand_id == brand.id,
                        FeatureBrandLink.is_enabled.is_(True),
                        Feature.is_active.is_(True),
                    )
                    .order_by(FeatureBrandLink.sort_order, Feature.sort_order, Feature.name)
                )
            ).scalars().all()
        )
        features = [
            feature
            for feature in features
            if FeatureScopePolicy.allows_target(
                feature,
                target_type="brand",
                brand_id=int(brand.id),
            )
        ]
        brand.__dict__["_resolved_brand_features"] = features
        payload = ContentApiService._serialize_brand(
            brand,
            products_count=products_count,
            featured_series=featured_map.get(int(brand.id or 0), []),
            include_features=True,
            disclosure_policy=(
                CANONICAL_PUBLIC_DISCLOSURE
                if is_canonical
                else TENANT_NEUTRAL_PUBLIC_DISCLOSURE
            ),
        )
        from services.catalog_document_service import CatalogDocumentService

        payload["documents"] = await CatalogDocumentService.get_effective_documents(
            session, target_type="brand", target_id=int(brand.id), public_only=True,
        )
        return payload

    @staticmethod
    async def get_global_config_map(
        session: AsyncSession,
        *,
        tenant_scope: TenantScope | None = None,
    ) -> Dict[str, str]:
        if tenant_scope is not None:
            settings = await StorefrontSettingsService.get_settings(
                session,
                tenant_scope=tenant_scope,
            )
            if settings.version > 0 or not tenant_scope.is_canonical_storefront:
                site = settings.site
                phone_clean = "".join(char for char in site.phone if char.isdigit())
                return {
                    "phone": site.phone,
                    "phone_clean": phone_clean,
                    "email": site.email,
                    "address": site.address,
                    "work_hours": site.work_hours,
                    "support_telegram_url": site.support_telegram_url,
                    "display_name": site.display_name,
                    "city": site.city,
                }
        stmt = select(GlobalConfig).where(GlobalConfig.key.in_(ContentApiService.PUBLIC_CONFIG_KEYS))
        result = await session.execute(stmt)
        configs = result.scalars().all()
        return {
            config.key: config.value
            for config in configs
            if config.key in ContentApiService.PUBLIC_CONFIG_KEYS
        }
