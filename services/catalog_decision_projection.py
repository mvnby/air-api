"""Server-side catalog decision query with storefront-scoped visibility."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from sqlalchemy import Float, Numeric, String, and_, case, cast, exists, func, literal, not_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from crud.product import ProductDAO
from crud.public_catalog import PublicCatalogDAO
from crud.tenancy import TenancyDAO
from models import Brand, Product, ProductSeries, ProductTagLink, Tag, Tenant, TenantOffer
from models.product_constants import BTU_MAPPING
from models.supplier import ProductLocalStock, ProductSupplierMapping, Supplier, SupplierOffer
from models.tenancy import TenantScope
from services.fx_rate_service import FxRateService
from services.catalog_form_factor import indoor_form_factor_expr
from services.catalog_decision_search import split_catalog_decision_search
from services.catalog_purge_service import build_catalog_purge_paths
from services.product_kind_service import SPEC_BOOLEAN_FALSE_VALUES
from services.public_catalog_visibility_service import PublicCatalogVisibilityService
from services.storefront_context_service import InvalidStorefrontHostError, StorefrontContextService


SUPPORTED_COOLING_BTU_CLASSES = frozenset({7, 9, 12, 18, 24, 30, 36, 42, 60})


@dataclass(frozen=True)
class CatalogDecisionFilters:
    search: str | None = None
    cooling_btu_classes: tuple[int, ...] = ()
    cooling_min_kw: float | None = None
    cooling_max_kw: float | None = None
    retail_min_byn: float | None = None
    retail_max_byn: float | None = None
    area_min: float | None = None
    area_max: float | None = None
    category: Literal["household", "multi", "semi_industrial"] | None = None
    indoor_form_factor: Literal["wall", "cassette", "duct", "floor_ceiling", "column", "console"] | None = None
    heating_min: int | None = None
    brand_ids: tuple[int, ...] = ()
    series_ids: tuple[int, ...] = ()
    is_inverter: bool | None = None
    has_wifi: bool | None = None
    wifi: Literal["builtin", "ready", "none"] | None = None
    availability: Literal["in_stock", "out_of_stock"] | None = None
    is_published: bool | None = None
    product_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class CatalogDecisionProductSnapshot:
    product: Product
    retail_price_byn: int
    purchase_cost_byn: int


class CatalogDecisionQueryService:
    """A storefront-scoped projection with metrics before pagination."""

    _CATEGORY_SLUGS = {
        "household": "cat-household",
        "multi": "cat-multi",
        "semi_industrial": "cat-industrial",
    }

    @staticmethod
    def _visible_offer_conditions(tenant_scope: TenantScope):
        if tenant_scope.is_system:
            return ()
        return (
            Product.is_published.is_(True),
            *PublicCatalogDAO.visible_offer_conditions(
                tenant_scope, require_catalog_grant=True,
            ),
        )

    @staticmethod
    def _retail_price(tenant_scope: TenantScope):
        return cast(Product.price if tenant_scope.is_system else TenantOffer.price, Float)

    @staticmethod
    async def _uses_demo_cost(session: AsyncSession, tenant_scope: TenantScope) -> bool:
        if tenant_scope.demo_read_only:
            return True
        if tenant_scope.is_system:
            return False
        slug = (await session.execute(
            select(Tenant.slug).where(Tenant.id == tenant_scope.tenant_id)
        )).scalar_one_or_none()
        # The private recording tenant stays writable while using the same
        # synthetic cost projection as the shared demo. Never match a prefix.
        return slug in {"test1", "training-kitlane"}

    @staticmethod
    def _purchase_cost(demo_cost: bool, metrics, retail):
        if demo_cost:
            # Demo accounts see a plausible 10% discount from RRC, never supplier cost.
            return func.coalesce(cast(metrics.c.recommended_price_byn, Float), retail) * 0.9
        return metrics.c.purchase_cost_byn

    @staticmethod
    def _validate_filters(filters: CatalogDecisionFilters) -> None:
        if filters.category == "multi":
            raise ValueError("Multi-split products are outside the complete split selection")
        if filters.cooling_min_kw is not None and filters.cooling_max_kw is not None and filters.cooling_min_kw > filters.cooling_max_kw:
            raise ValueError("cooling_min_kw cannot exceed cooling_max_kw")
        if filters.retail_min_byn is not None and filters.retail_max_byn is not None and filters.retail_min_byn > filters.retail_max_byn:
            raise ValueError("retail_min_byn cannot exceed retail_max_byn")
        unsupported_btu_classes = set(filters.cooling_btu_classes) - SUPPORTED_COOLING_BTU_CLASSES
        if unsupported_btu_classes:
            raise ValueError("Unsupported cooling BTU class")

    @staticmethod
    def _specs_cte(session: AsyncSession, *, product_ids=(), complete_only: bool = True, text_conditions=()):
        # Product.specs is stored as JSON. Repeated casts inside numeric guards,
        # filters and ordering reparse each large document dozens of times.
        # PostgreSQL must materialize this conversion once per candidate row.
        specs = Product.specs
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import JSONB
            specs = cast(specs, JSONB)
        statement = select(Product.id, specs.label("specs"))
        if complete_only:
            statement = statement.where(Product.product_kind == "complete_split_system")
        if product_ids:
            statement = statement.where(Product.id.in_(product_ids))
        if text_conditions:
            statement = (
                statement
                .outerjoin(Brand, Brand.id == Product.brand_id)
                .outerjoin(ProductSeries, ProductSeries.id == Product.series_id)
                .where(*text_conditions)
            )
        return statement.cte("catalog_decision_specs").prefix_with("MATERIALIZED", dialect="postgresql")

    @staticmethod
    def _json_float_path(session: AsyncSession, *path: str, specs=None):
        specs = Product.specs if specs is None else specs
        # The normalizer persists these canonical numeric keys.  The dialect
        # branch keeps unit tests on SQLite while production uses PostgreSQL.
        if session.bind is not None and session.bind.dialect.name == "sqlite":
            raw_value = func.json_extract(specs, "$." + ".".join(path))
            normalized = func.replace(func.trim(cast(raw_value, String)), ",", ".")
            # SQLite silently casts arbitrary text to 0.0; reject values with
            # non-numeric characters before casting so malformed history never
            # turns into a false match for a low-temperature filter.
            numeric = case(
                (
                    and_(
                        normalized.op("GLOB")("*[0-9]*"),
                        normalized.op("NOT GLOB")("*[^0-9.+-]*"),
                        func.json_type(specs, "$." + ".".join(path)).in_(("integer", "real", "text")),
                    ),
                    normalized,
                ),
                else_=None,
            )
            return cast(numeric, Float)
        from sqlalchemy.dialects.postgresql import JSONB
        raw_value = func.jsonb_extract_path_text(cast(specs, JSONB), *path)
        # Production catalog history includes values such as "0.88 кВт".  A
        # direct PostgreSQL cast makes one legacy value fail the whole page.
        # Cast only canonical numeric strings; malformed values stay NULL.
        normalized = func.replace(func.btrim(raw_value), ",", ".")
        numeric = case(
            (normalized.op("~")(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$"), normalized),
            else_=None,
        )
        # Guard before the float cast: a corrupt but numeric JSON value can
        # exceed double precision and must not fail the entire catalog query.
        finite = case(
            (func.abs(cast(numeric, Numeric)) <= Decimal(str(sys.float_info.max)), numeric),
            else_=None,
        )
        return cast(finite, Float)

    @classmethod
    def _json_float(cls, session: AsyncSession, key: str, *, specs=None):
        return cls._json_float_path(session, key, specs=specs)

    @staticmethod
    def _json_text_path(session: AsyncSession, *path: str, specs=None):
        specs = Product.specs if specs is None else specs
        if session.bind is not None and session.bind.dialect.name == "sqlite":
            return func.json_extract(specs, "$." + ".".join(path))
        from sqlalchemy.dialects.postgresql import JSONB
        return func.jsonb_extract_path_text(cast(specs, JSONB), *path)

    @classmethod
    def _json_text(cls, session: AsyncSession, key: str, *, specs=None):
        return cls._json_text_path(session, key, specs=specs)

    @staticmethod
    def _positive_finite(value):
        # PostgreSQL orders NaN above Infinity; the upper bound rejects both.
        return case((and_(value > 0, value < float("inf")), value), else_=None)

    @classmethod
    def _complete_split_condition(cls, session: AsyncSession, *, specs=None):
        """Retain manual kind choices, but veto explicit component contradictions."""
        def spec_value(key):
            return func.coalesce(
                cls._json_text(session, key, specs=specs),
                cls._json_text_path(session, "__typed_specs", key, "value", specs=specs),
                cls._json_text_path(session, "__typed_specs", key, "raw", specs=specs),
            )

        system_type = func.lower(func.trim(spec_value("type")))
        indoor_count = func.trim(spec_value("indoor_units_count"))
        # Missing/unknown data does not negate an existing manual complete kind.
        # Any explicit denial, including typed evidence, blocks every selector.
        component_conditions = [
            func.coalesce(func.lower(func.trim(cls._json_text_path(session, *path, specs=specs))), "").notin_(SPEC_BOOLEAN_FALSE_VALUES)
            for key in ("includes_indoor_unit", "includes_outdoor_unit")
            for path in ((key,), ("__typed_specs", key, "value"), ("__typed_specs", key, "raw"))
        ]
        multi_category = exists(
            select(ProductTagLink.product_id)
            .join(Tag, Tag.id == ProductTagLink.tag_id)
            .where(ProductTagLink.product_id == Product.id, Tag.slug == cls._CATEGORY_SLUGS["multi"])
        )
        return and_(
            Product.product_kind == "complete_split_system",
            or_(system_type.is_(None), system_type.notin_((
                "внутренний блок", "наружный блок", "мульти-сплит-система", "мобильный",
            ))),
            or_(indoor_count.is_(None), indoor_count == "1"),
            *component_conditions,
            not_(multi_category),
        )

    @classmethod
    async def eligible_system_product_ids(cls, session: AsyncSession, product_ids: list[int]) -> set[int]:
        if not product_ids:
            return set()
        return set((await session.execute(
            select(Product.id).where(Product.id.in_(product_ids), cls._complete_split_condition(session))
        )).scalars().all())

    @classmethod
    def _metrics_cte(
        cls, *, usd_byn_rate: Decimal | None, eur_byn_rate: Decimal | None = None,
        include_supplier_details: bool = True,
    ):
        active = (
            ProductSupplierMapping.is_active.is_(True),
            SupplierOffer.is_active.is_(True),
            Supplier.is_active.is_(True),
        )
        columns = [
            ProductSupplierMapping.product_id.label("product_id"),
            func.coalesce(func.sum(SupplierOffer.qty), 0).label("supplier_qty"),
        ]
        if include_supplier_details:
            # A rate must retain its precision in PostgreSQL binds instead of inheriting the amount's scale.
            usd_rate = literal(usd_byn_rate, type_=Numeric())
            eur_rate = literal(eur_byn_rate, type_=Numeric())
            cost = case(
                (SupplierOffer.wholesale_currency == "BYN", SupplierOffer.wholesale_value),
                (SupplierOffer.wholesale_currency == "USD", SupplierOffer.wholesale_value * usd_rate),
                (SupplierOffer.wholesale_currency == "EUR", SupplierOffer.wholesale_value * eur_rate),
                else_=None,
            )
            # Prefer the cheapest active offer with stock, then any active offer.
            in_stock_cost = func.min(case((SupplierOffer.qty > 0, cost), else_=None))
            columns.extend([
                func.coalesce(in_stock_cost, func.min(cost)).label("purchase_cost_byn"),
                func.min(SupplierOffer.rrc_byn).label("recommended_price_byn"),
                func.min(Supplier.name).label("supplier_name"),
            ])
        return (
            select(*columns)
            .select_from(ProductSupplierMapping)
            .join(
                SupplierOffer,
                and_(
                    SupplierOffer.supplier_id == ProductSupplierMapping.supplier_id,
                    SupplierOffer.external_id == ProductSupplierMapping.external_id,
                ),
            )
            .join(Supplier, Supplier.id == SupplierOffer.supplier_id)
            .where(*active)
            .group_by(ProductSupplierMapping.product_id)
            .cte("catalog_decision_metrics")
        )

    @staticmethod
    def _local_stock_cte():
        return (
            select(
                ProductLocalStock.product_id.label("product_id"),
                func.coalesce(func.sum(ProductLocalStock.qty), 0).label("local_qty"),
            )
            .group_by(ProductLocalStock.product_id)
            .cte("catalog_decision_local_stock")
        )

    @staticmethod
    def _text_search_conditions(tokens: list[str]):
        conditions = []
        for token in tokens:
            if token in BTU_MAPPING:
                continue
            pattern = f"%{token}%"
            conditions.append(or_(
                Product.title.ilike(pattern), Product.slug.ilike(pattern), Brand.title.ilike(pattern),
                ProductSeries.title.ilike(pattern), Product.tags.any(Tag.title.ilike(pattern)),
            ))
        return conditions

    @classmethod
    def _conditions(
        cls, session: AsyncSession, filters: CatalogDecisionFilters, *,
        availability, retail, cooling_nominal, cooling_min, cooling_max, area, heating_min,
        specs=None, text_search_applied: bool = False,
    ):
        tokens, exact_capacities = split_catalog_decision_search(filters.search or "")
        conditions = [cooling_nominal == capacity for capacity in exact_capacities]
        if not text_search_applied:
            conditions.extend(cls._text_search_conditions(tokens))
        for token in tokens:
            ranges = BTU_MAPPING.get(token)
            if ranges:
                conditions.append(or_(
                    area.between(ranges["area"][0], ranges["area"][1]),
                    and_(cooling_min <= ranges["power"][1], cooling_max >= ranges["power"][0]),
                    Product.title.ilike(f"%{token}%"),
                ))
        if filters.cooling_btu_classes:
            btu_conditions = []
            for btu in filters.cooling_btu_classes:
                ranges = BTU_MAPPING.get(str(btu))
                if ranges:
                    power_min, power_max = ranges["power"]
                    # Manager nominal pills identify equipment size. A product
                    # with a known nominal must match the canonical kW band;
                    # modulation range and digits in its title are not size.
                    # Area is a data-completeness fallback only when nominal
                    # cooling capacity is absent.
                    btu_conditions.append(or_(
                        and_(cooling_nominal.is_not(None), cooling_nominal.between(power_min, power_max)),
                        and_(cooling_nominal.is_(None), area.between(ranges["area"][0], ranges["area"][1])),
                    ))
            if btu_conditions:
                conditions.append(or_(*btu_conditions))
        if filters.cooling_min_kw is not None:
            conditions.append(cooling_nominal >= filters.cooling_min_kw)
        if filters.cooling_max_kw is not None:
            conditions.append(cooling_nominal <= filters.cooling_max_kw)
        if filters.retail_min_byn is not None:
            conditions.append(retail >= filters.retail_min_byn)
        if filters.retail_max_byn is not None:
            conditions.append(retail <= filters.retail_max_byn)
        if filters.area_min is not None:
            conditions.append(area >= filters.area_min)
        if filters.area_max is not None:
            conditions.append(area <= filters.area_max)
        if filters.heating_min is not None:
            # "-25" means a model is specified to heat down to -25 C or
            # colder, so -30 is included and absent/malformed values are not.
            conditions.append(heating_min <= filters.heating_min)
        if filters.category:
            conditions.append(exists(select(ProductTagLink.product_id).join(Tag, Tag.id == ProductTagLink.tag_id).where(ProductTagLink.product_id == Product.id, Tag.slug == cls._CATEGORY_SLUGS[filters.category])))
        if filters.indoor_form_factor:
            conditions.append(indoor_form_factor_expr(session, specs=specs) == filters.indoor_form_factor)
        if filters.brand_ids:
            conditions.append(Product.brand_id.in_(filters.brand_ids))
        if filters.series_ids:
            conditions.append(Product.series_id.in_(filters.series_ids))
        if filters.is_inverter is not None:
            conditions.append(Product.is_inverter.is_(filters.is_inverter))
        if filters.has_wifi or filters.wifi:
            wifi = func.coalesce(ProductDAO.wifi_state_expr(session, specs=specs), "none")
            if filters.has_wifi:
                conditions.append(wifi.in_(("builtin", "ready")))
            if filters.wifi:
                conditions.append(wifi == filters.wifi)
        if filters.availability:
            conditions.append(availability == filters.availability)
        if filters.is_published is not None:
            conditions.append(Product.is_published.is_(filters.is_published))
        if filters.product_ids:
            conditions.append(Product.id.in_(filters.product_ids))
        return conditions

    @classmethod
    async def filtered_products_query(
        cls, session: AsyncSession, *, tenant_scope: TenantScope, filters: CatalogDecisionFilters,
        include_supplier_details: bool = True,
    ):
        """Eligible products with authoritative technical, stock and retail values before pagination."""
        cls._validate_filters(filters)
        tokens, _ = split_catalog_decision_search(filters.search or "")
        # Restrict plain-text matches before converting the often large specs documents.
        specs_cte = cls._specs_cte(
            session, product_ids=filters.product_ids, text_conditions=cls._text_search_conditions(tokens),
        )
        specs = specs_cte.c.specs
        usd_byn_rate, eur_byn_rate = (
            await FxRateService.get_supplier_purchase_rates(session) if include_supplier_details else (None, None)
        )
        metrics = cls._metrics_cte(
            usd_byn_rate=usd_byn_rate, eur_byn_rate=eur_byn_rate,
            include_supplier_details=include_supplier_details,
        )
        local_stock = cls._local_stock_cte()
        retail = cls._retail_price(tenant_scope)
        total_qty = func.coalesce(metrics.c.supplier_qty, 0) + func.coalesce(local_stock.c.local_qty, 0)
        availability = case((total_qty > 0, "in_stock"), else_="out_of_stock").label("availability")
        area = cls._json_float(session, "area_m2", specs=specs)
        # Historical power_cooling can contain electrical consumption. The
        # Only a positive finite nominal can override a valid core fallback,
        # matching nominal_cooling_capacity in the import/write paths.
        cooling_nominal = func.coalesce(
            cls._positive_finite(cls._json_float(session, "capacity_cooling_kw", specs=specs)),
            cls._positive_finite(Product.power_cooling),
        ).label("cooling_power_kw")
        cooling_min = func.coalesce(cls._json_float(session, "capacity_cooling_min_kw", specs=specs), cooling_nominal).label("cooling_min_kw")
        cooling_max = func.coalesce(cls._json_float(session, "capacity_cooling_max_kw", specs=specs), cooling_nominal).label("cooling_max_kw")
        heating_min = func.coalesce(
            cls._json_float_path(session, "__typed_specs", "temp_range_heat", "min", specs=specs),
            cls._json_float(session, "__filter_min_heat", specs=specs),
        ).label("heating_min_c")
        indoor_form = indoor_form_factor_expr(session, specs=specs)
        conditions = cls._conditions(
            session, filters, availability=availability, retail=retail, cooling_nominal=cooling_nominal,
            cooling_min=cooling_min, cooling_max=cooling_max, area=area, heating_min=heating_min, specs=specs,
            text_search_applied=True,
        )
        conditions.append(cls._complete_split_condition(session, specs=specs))
        base = (
            select(
                Product.id, Product.title, Product.slug, Product.main_image, Product.is_inverter, Product.is_published,
                Brand.title.label("brand_title"), ProductSeries.title.label("series_title"),
                retail.label("retail_price_byn"), availability, cooling_nominal, cooling_min, cooling_max, heating_min,
                area.label("area_m2"),
                indoor_form.label("indoor_form_factor"),
                ProductDAO.wifi_state_expr(session, specs=specs).label("wifi_state"),
            )
            .select_from(Product)
            .join(specs_cte, specs_cte.c.id == Product.id)
            .outerjoin(Brand, Brand.id == Product.brand_id)
            .outerjoin(ProductSeries, ProductSeries.id == Product.series_id)
            .outerjoin(metrics, metrics.c.product_id == Product.id)
            .outerjoin(local_stock, local_stock.c.product_id == Product.id)
            .where(*conditions)
        )
        if include_supplier_details:
            purchase = cls._purchase_cost(await cls._uses_demo_cost(session, tenant_scope), metrics, retail)
            base = base.add_columns(
                purchase.label("purchase_cost_byn"), metrics.c.recommended_price_byn,
                metrics.c.supplier_name, metrics.c.supplier_qty,
                case((purchase.is_not(None), retail - purchase), else_=None).label("margin_abs_byn"),
                case((and_(purchase.is_not(None), retail > 0), (retail - purchase) / retail), else_=None).label("margin_pct"),
            )
        if not tenant_scope.is_system:
            base = base.join(TenantOffer, TenantOffer.product_id == Product.id).where(
                *cls._visible_offer_conditions(tenant_scope),
            )
        return base

    @staticmethod
    def product_order(base, filters: CatalogDecisionFilters, sort: str, direction: str):
        columns = base.selected_columns
        sort_columns = {
            "retail_price": "retail_price_byn", "purchase_cost": "purchase_cost_byn",
            "rrc": "recommended_price_byn", "margin_abs": "margin_abs_byn",
            "margin_pct": "margin_pct", "availability": "availability",
            "cooling_power": "cooling_power_kw", "title": "title", "recommended": "title",
        }
        sort_column = columns[sort_columns[sort]]
        order_value = sort_column.asc() if direction == "asc" else sort_column.desc()
        preferred_form = (
            [case((columns.indoor_form_factor == "wall", 0), else_=1).asc()]
            if sort == "recommended" and filters.indoor_form_factor is None
            else []
        )
        # Nulls are always last, and product id makes every page boundary stable.
        return (*preferred_form, sort_column.is_(None).asc(), order_value, Product.id.asc())

    @classmethod
    async def list_products(
        cls, session: AsyncSession, *, tenant_scope: TenantScope, filters: CatalogDecisionFilters,
        page: int, limit: int, sort: str, direction: Literal["asc", "desc"], include_supplier_details: bool = True,
    ) -> dict:
        base = await cls.filtered_products_query(
            session, tenant_scope=tenant_scope, filters=filters, include_supplier_details=include_supplier_details,
        )
        page_query = (
            base.add_columns(func.count().over().label("total_count"))
            .order_by(*cls.product_order(base, filters, sort, direction))
            .offset((page - 1) * limit)
            .limit(limit)
        )
        rows = (await session.execute(page_query)).all()
        if rows:
            total = rows[0].total_count
        elif page == 1:
            total = 0
        else:
            # A page past the end has no row carrying the window count.
            total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        public_urls = await cls._public_site_urls(session, tenant_scope, {
            row.id: row.slug for row in rows
            if row.is_published and row.slug and row.slug not in {".", ".."}
        })
        items = []
        for row in rows:
            wifi = row.wifi_state if row.wifi_state in ("builtin", "ready") else "none"
            category = None
            # Category is a display hint only; filtering remains the canonical tag EXISTS above.
            item = {
                "id": row.id, "title": row.title, "slug": row.slug, "main_image": row.main_image,
                "brand_title": row.brand_title, "series_title": row.series_title,
                "retail_price_byn": float(row.retail_price_byn),
                "availability": row.availability,
                "cooling_power_kw": float(row.cooling_power_kw) if row.cooling_power_kw is not None else None,
                "cooling_min_kw": float(row.cooling_min_kw) if row.cooling_min_kw is not None else None,
                "cooling_max_kw": float(row.cooling_max_kw) if row.cooling_max_kw is not None else None,
                "heating_min_c": int(row.heating_min_c) if row.heating_min_c is not None else None,
                "area_m2": float(row.area_m2) if row.area_m2 is not None else None, "category": category,
                "indoor_form_factor": row.indoor_form_factor, "is_inverter": bool(row.is_inverter), "wifi": wifi,
                "is_published": bool(row.is_published),
                "public_site_url": public_urls.get(row.id),
            }
            if include_supplier_details:
                item.update({
                    "purchase_cost_byn": round(float(row.purchase_cost_byn), 2) if row.purchase_cost_byn is not None else None,
                    "recommended_price_byn": float(row.recommended_price_byn) if row.recommended_price_byn is not None else None,
                    "margin_abs_byn": round(float(row.margin_abs_byn), 2) if row.margin_abs_byn is not None else None,
                    "margin_pct": round(float(row.margin_pct), 4) if row.margin_pct is not None else None,
                    "supplier_name": row.supplier_name, "supplier_qty": int(row.supplier_qty or 0),
                })
            items.append(item)
        return {"items": items, "meta": {"page": page, "limit": limit, "total": total, "pages": max(1, (total + limit - 1) // limit)}}

    @staticmethod
    async def _public_site_urls(
        session: AsyncSession, tenant_scope: TenantScope, candidates: dict[int, str],
    ) -> dict[int, str]:
        if not candidates:
            return {}
        domains = await TenancyDAO.active_primary_domains(
            session, storefront_ids=[tenant_scope.storefront_id],
        )
        try:
            hostname = StorefrontContextService.normalize_hostname(domains.get(tenant_scope.storefront_id) or "")
        except InvalidStorefrontHostError:
            return {}

        # Partner rows already require a visible, granted storefront offer.
        # A system Manager can also browse master products on other storefronts.
        visible_ids = set(candidates)
        if tenant_scope.is_system and not await PublicCatalogVisibilityService.is_canonical_scope(session, tenant_scope):
            visible_ids = set((await session.execute(
                select(TenantOffer.product_id).where(
                    TenantOffer.product_id.in_(candidates),
                    *PublicCatalogDAO.visible_offer_conditions(tenant_scope),
                )
            )).scalars().all())

        return {
            product_id: f"https://{hostname}{path}"
            for product_id in visible_ids
            for path in build_catalog_purge_paths(product_slugs=[candidates[product_id]])
            if path.startswith("/product/")
        }

    @classmethod
    async def get_product_snapshots(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        product_ids: list[int] | tuple[int, ...],
        allowed_accessory_ids: list[int] | tuple[int, ...] = (),
    ) -> dict[int, CatalogDecisionProductSnapshot]:
        """Resolve authoritative order-line price/cost snapshots in one query.

        Explicit accessory IDs are for callers that already checked product
        compatibility and public visibility; the default remains complete splits.
        """
        ids = tuple(dict.fromkeys(int(product_id) for product_id in product_ids))
        if not ids:
            return {}
        usd_byn_rate, eur_byn_rate = await FxRateService.get_supplier_purchase_rates(session)
        metrics = cls._metrics_cte(usd_byn_rate=usd_byn_rate, eur_byn_rate=eur_byn_rate)
        retail = cls._retail_price(tenant_scope)
        purchase = cls._purchase_cost(
            await cls._uses_demo_cost(session, tenant_scope), metrics, retail,
        ).label("purchase_cost_byn")
        statement = (
            select(Product, retail.label("retail_price_byn"), purchase)
            .outerjoin(metrics, metrics.c.product_id == Product.id)
            .where(Product.id.in_(ids), or_(
                cls._complete_split_condition(session),
                and_(Product.id.in_(allowed_accessory_ids), Product.product_kind == "accessory",
                     Product.is_published.is_(True)),
            ))
        )
        if not tenant_scope.is_system:
            statement = statement.join(TenantOffer, TenantOffer.product_id == Product.id).where(
                *cls._visible_offer_conditions(tenant_scope),
            )
        rows = list((await session.execute(statement)).all())
        return {
            int(row[0].id): CatalogDecisionProductSnapshot(
                product=row[0],
                retail_price_byn=int(round(float(row.retail_price_byn or 0))),
                purchase_cost_byn=(
                    int(round(float(row.purchase_cost_byn)))
                    if row.purchase_cost_byn is not None
                    else 0
                ),
            )
            for row in rows
        }

    @classmethod
    async def list_filter_options(cls, session: AsyncSession, *, tenant_scope: TenantScope) -> dict:
        """Small master-catalog dictionaries for the workspace filter controls."""
        specs_cte = cls._specs_cte(session)
        brand_query = (
            select(Brand.id, Brand.title)
            .join(Product, Product.brand_id == Brand.id)
            .join(specs_cte, specs_cte.c.id == Product.id)
            .where(cls._complete_split_condition(session, specs=specs_cte.c.specs))
            .group_by(Brand.id, Brand.title)
            .order_by(Brand.title.asc())
        )
        series_query = (
            select(ProductSeries.id, ProductSeries.title, ProductSeries.brand_id)
            .join(Product, Product.series_id == ProductSeries.id)
            .join(specs_cte, specs_cte.c.id == Product.id)
            .where(cls._complete_split_condition(session, specs=specs_cte.c.specs))
            .group_by(ProductSeries.id, ProductSeries.title, ProductSeries.brand_id)
            .order_by(ProductSeries.brand_id.asc(), ProductSeries.title.asc())
        )
        if not tenant_scope.is_system:
            brand_query = brand_query.join(TenantOffer, TenantOffer.product_id == Product.id).where(
                *cls._visible_offer_conditions(tenant_scope),
            )
            series_query = series_query.join(TenantOffer, TenantOffer.product_id == Product.id).where(
                *cls._visible_offer_conditions(tenant_scope),
            )
        brands = list((await session.execute(brand_query)).all())
        series = list((await session.execute(series_query)).all())
        return {
            "brands": [{"id": int(item.id), "title": item.title} for item in brands],
            "series": [{"id": int(item.id), "title": item.title, "brand_id": int(item.brand_id) if item.brand_id is not None else None} for item in series],
        }
