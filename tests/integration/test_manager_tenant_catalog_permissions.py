from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.security import create_access_token
from models import (
    Brand,
    Customer,
    CustomerEquipment,
    EquipmentComponent,
    Product,
    ProductAttachment,
    ProductCollection,
    ProductImage,
    ProductSeries,
    StaffUser,
    Storefront,
    Supplier,
    Tenant,
    TenantCatalogGrant,
    TenantMembership,
    TenantOffer,
)
from models.supplier import ProductSupplierMapping, SupplierOffer
from models.tenancy import StorefrontDomain


@pytest.mark.asyncio
async def test_product_reader_has_complete_safe_content_and_current_demo_selection(async_client, db):
    user, tenant, storefront, _ = await _create_tenant_manager(db)
    tenant.demo_read_only = True
    product = Product(
        title="Reader complete", slug="reader-complete", price=2000,
        product_kind="complete_split_system", main_image="/media/main.webp",
        images=["/media/main.webp", "/media/legacy.webp"],
        description="<p>Тихий <strong>кондиционер</strong></p><script>PRIVATE_SCRIPT</script><p>Для дома</p>",
        source_url="https://supplier.example/PRIVATE_SOURCE",
        specs={"area_m2": 35, "capacity_cooling_kw": 3.5, "inverter": True,
               "__supplier_secret": "PRIVATE_SPEC", "supplier_token": "PRIVATE_TOKEN"},
    )
    db.add_all([tenant, product])
    await db.flush()
    grant = TenantCatalogGrant(
        tenant_id=tenant.id, storefront_id=storefront.id, status="active",
        created_by_username="system:test", updated_by_username="system:test",
    )
    supplier = Supplier(name="Reader supplier", code="reader-supplier", is_active=True)
    db.add_all([grant, supplier])
    await db.flush()
    offer = TenantOffer(
        tenant_id=tenant.id, storefront_id=storefront.id, product_id=product.id,
        catalog_grant_id=grant.id, price=2200, status="active", is_published=True,
        created_by_username="system:test", updated_by_username="system:test",
    )
    db.add_all([
        offer,
        ProductImage(product_id=product.id, url="/media/gallery.webp"),
        ProductAttachment(product_id=product.id, kind="manual", title="Инструкция", url="/media/manual.pdf", source="PRIVATE_SOURCE"),
        ProductAttachment(product_id=product.id, kind="manual", title="Unsafe", url="javascript:alert(1)"),
        ProductAttachment(product_id=product.id, kind="private", title="PRIVATE_ATTACHMENT", url="/media/private.pdf"),
        SupplierOffer(supplier_id=supplier.id, external_id="READER-1", wholesale_value=700, wholesale_currency="BYN", rrc_byn=2000, qty=0),
        ProductSupplierMapping(product_id=product.id, supplier_id=supplier.id, external_id="READER-1"),
    ])
    await db.commit()
    membership = (await db.execute(select(TenantMembership).where(TenantMembership.staff_user_id == user.id))).scalar_one()
    membership.permissions = ["catalog.master.edit"]
    db.add(membership)
    await db.commit()
    order_options = await async_client.get("/api/manager/tenant-catalog/order-product-options",
                                           params={"search": "Reader complete"}, headers=_headers(user))
    assert order_options.status_code == 200, order_options.text
    [suggestion] = order_options.json()
    assert suggestion["price"] == 2200
    assert product.price == 2000
    assert "min_cost_byn" not in suggestion
    options = await async_client.get("/api/manager/product-collections/product-options",
                                     params={"search": "Reader complete"}, headers=_headers(user))
    assert options.status_code == 200, options.text
    [option] = options.json()["items"]
    assert option["price"] == 2200
    assert option["search_features"]["cooling_kw"] == 3.5
    assert not {"min_cost_byn", "recommended_price_byn", "vitebsk_qty", "minsk_qty"}.intersection(option)
    response = await async_client.get(f"/api/manager/tenant-catalog/products/{product.id}", headers=_headers(user))
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["description"] == "Тихий кондиционер Для дома"
    assert [item["url"] for item in payload["images"]] == ["/media/main.webp", "/media/gallery.webp", "/media/legacy.webp"]
    assert payload["manuals"] == [{"title": "Инструкция", "url": "/media/manual.pdf"}]
    items = {item["key"]: item for group in payload["specification_groups"] for item in group["items"]}
    assert items["capacity_cooling_kw"]["value"] == "3.5"
    assert items["area_m2"]["value"] == "35"
    assert payload["effective_price"] == 2200
    assert payload["allowed"] is True
    assert payload["selection_item"]["id"] == product.id
    assert payload["selection_item"]["availability"] == "out_of_stock"
    assert payload["selection_item"]["purchase_cost_byn"] == 1800
    assert payload["selection_item"]["public_site_url"] is None
    assert "PRIVATE" not in response.text
    assert "wholesale" not in response.text
    assert set(payload) == {
        "id", "title", "slug", "brand_title", "series_title", "main_image", "description",
        "images", "summary_fields", "specification_groups", "manuals", "effective_price", "allowed", "selection_item",
    }
    assert len((await db.execute(select(TenantOffer))).scalars().all()) == 1
    assert len((await db.execute(select(TenantCatalogGrant))).scalars().all()) == 1


@pytest.mark.asyncio
async def test_product_reader_keeps_partner_browse_scope_and_offer_grant_fences(async_client, db):
    user, tenant, storefront, other_storefront = await _create_tenant_manager(db)
    products = [
        Product(title=f"Reader {name}", slug=f"reader-{name}", price=2000,
                product_kind="complete_split_system", is_published=name != "unpublished")
        for name in ("foreign", "inactive", "disabled", "ungranted", "unpublished", "component")
    ]
    products[-1].product_kind = "indoor_unit"
    db.add_all(products)
    await db.flush()
    inactive = TenantCatalogGrant(tenant_id=tenant.id, storefront_id=storefront.id, status="disabled", created_by_username="system:test", updated_by_username="system:test")
    db.add(inactive)
    await db.flush()
    for index, product in enumerate(products):
        db.add(TenantOffer(
            tenant_id=tenant.id, storefront_id=other_storefront.id if index == 0 else storefront.id,
            product_id=product.id, catalog_grant_id=inactive.id if index == 1 else None,
            price=2200, status="disabled" if index == 2 else "active", is_published=True,
            created_by_username="system:test", updated_by_username="system:test",
        ))
    await db.commit()
    headers = _headers(user)
    for index, product in enumerate(products):
        response = await async_client.get(f"/api/manager/tenant-catalog/products/{product.id}", headers=headers)
        if index == 4:
            assert response.status_code == 404, response.text
            continue
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["selection_item"] is None
        assert payload["allowed"] is (index in (3, 5))
        assert payload["effective_price"] == (2200 if index in (3, 5) else None)
    assert (await async_client.get("/api/manager/tenant-catalog/products/99999", headers=headers)).status_code == 404
    assert (await async_client.get(f"/api/manager/tenant-catalog/products/{products[0].id}", headers={**headers, "X-MVN-Manager-Storefront": "outside-tenant"})).status_code == 403
    selected = await async_client.get(f"/api/manager/tenant-catalog/products/{products[0].id}", headers={**headers, "X-MVN-Manager-Storefront": other_storefront.slug})
    assert selected.status_code == 200
    assert selected.json()["allowed"] is True
    assert selected.json()["effective_price"] == 2200


@pytest.mark.asyncio
async def test_product_reader_allows_system_unpublished_content_but_no_selection(async_client, db):
    from core.config import settings
    from sqlalchemy.orm.attributes import set_committed_value

    product = Product(title="Reader draft", slug="reader-draft", price=2000,
                      is_published=False, product_kind="complete_split_system")
    db.add(product)
    await db.flush()
    manual = ProductAttachment(product_id=product.id, title="Legacy manual", url="/media/legacy-manual.pdf")
    db.add(manual)
    await db.commit()
    # Fresh schemas require these fields, but historical reads can contain NULL.
    # Simulate loaded legacy values without relaxing the physical test schema.
    set_committed_value(product, "slug", None)
    set_committed_value(manual, "title", None)
    login = await async_client.post("/login/access-token", data={"username": settings.ADMIN_USERNAME, "password": settings.ADMIN_PASSWORD})
    assert login.status_code == 200
    response = await async_client.get(f"/api/manager/tenant-catalog/products/{product.id}", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert response.status_code == 200, response.text
    assert response.json()["allowed"] is False
    assert response.json()["selection_item"] is None
    assert response.json()["effective_price"] == 2000
    assert response.json()["slug"] == ""
    assert response.json()["manuals"] == [{"title": "Инструкция", "url": "/media/legacy-manual.pdf"}]


@pytest.mark.asyncio
async def test_product_reader_requires_live_manager_access(async_client, db):
    user, tenant, _, _ = await _create_tenant_manager(db)
    product = Product(title="Reader access", slug="reader-access", price=1)
    db.add(product)
    await db.commit()
    url = f"/api/manager/tenant-catalog/products/{product.id}"
    assert (await async_client.get(url)).status_code == 401
    assert (await async_client.get(url, headers=_headers(user))).status_code == 200
    membership = (await db.execute(select(TenantMembership).where(TenantMembership.tenant_id == tenant.id, TenantMembership.staff_user_id == user.id))).scalar_one()
    membership.status = "suspended"
    db.add(membership)
    await db.commit()
    assert (await async_client.get(url, headers=_headers(user))).status_code == 403


async def _create_tenant_manager(
    session: AsyncSession,
) -> tuple[StaffUser, Tenant, Storefront, Storefront]:
    tenant = Tenant(
        slug="polotsk-test",
        display_name="Dvina Climate",
        status="active",
        is_system=False,
    )
    session.add(tenant)
    await session.flush()
    storefront = Storefront(
        tenant_id=int(tenant.id),
        slug="main",
        display_name="Dvina Climate",
        status="active",
        is_default=True,
    )
    other_storefront = Storefront(
        tenant_id=int(tenant.id),
        slug="other",
        display_name="Other storefront",
        status="active",
        is_default=False,
    )
    user = StaffUser(
        display_name="Polotsk Manager",
        status="active",
        roles=["manager"],
        primary_role="manager",
        username="polotsk-manager-test",
    )
    session.add_all([storefront, other_storefront, user])
    await session.flush()
    session.add(
        TenantMembership(
            tenant_id=int(tenant.id),
            staff_user_id=int(user.id),
            role="manager",
            status="active",
        )
    )
    await session.flush()
    return user, tenant, storefront, other_storefront


def _headers(user: StaffUser) -> dict[str, str]:
    token = create_access_token(
        {
            "sub": user.username,
            "staff_user_id": user.id,
            "auth_version": user.auth_version,
            "auth_source": "tenant-catalog-test",
        },
        expires_delta=timedelta(minutes=10),
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_partner_catalog_decision_uses_only_granted_storefront_offers_and_demo_cost(
    async_client: AsyncClient,
    db: AsyncSession,
):
    user, tenant, storefront, other_storefront = await _create_tenant_manager(db)
    brand = Brand(title="Decision partner brand", slug="decision-partner-brand")
    db.add(brand)
    await db.flush()
    visible = Product(title="Decision visible", slug="decision-visible", price=2000,
                      product_kind="complete_split_system", brand_id=brand.id, is_published=True)
    foreign = Product(title="Decision foreign", slug="decision-foreign", price=2000,
                      product_kind="complete_split_system", is_published=True)
    ungranted = Product(title="Decision ungranted", slug="decision-ungranted", price=2000,
                        product_kind="complete_split_system", is_published=True)
    db.add_all([visible, foreign, ungranted])
    await db.flush()
    grant = TenantCatalogGrant(tenant_id=tenant.id, storefront_id=storefront.id,
                               status="active", created_by_username="system:test", updated_by_username="system:test")
    db.add(grant)
    await db.flush()
    db.add_all([
        TenantOffer(tenant_id=tenant.id, storefront_id=storefront.id, product_id=visible.id,
                    catalog_grant_id=grant.id, price=2200, status="active", is_published=True,
                    created_by_username="system:test", updated_by_username="system:test"),
        TenantOffer(tenant_id=tenant.id, storefront_id=other_storefront.id, product_id=foreign.id,
                    price=2300, status="active", is_published=True,
                    created_by_username="system:test", updated_by_username="system:test"),
        TenantOffer(tenant_id=tenant.id, storefront_id=storefront.id, product_id=ungranted.id,
                    price=2400, status="active", is_published=True,
                    created_by_username="system:test", updated_by_username="system:test"),
    ])
    supplier = Supplier(name="Decision supplier", code="decision-supplier", is_active=True)
    db.add(supplier)
    await db.flush()
    db.add(SupplierOffer(supplier_id=supplier.id, external_id="DECISION-1", wholesale_value=700,
                         wholesale_currency="BYN", rrc_byn=2000, qty=4))
    db.add(ProductSupplierMapping(product_id=visible.id, supplier_id=supplier.id,
                                  external_id="DECISION-1"))
    db.add_all([
        StorefrontDomain(storefront_id=storefront.id, hostname="primary.partner.test", status="active",
                         is_primary=True, verified_at=datetime.now(timezone.utc)),
        StorefrontDomain(storefront_id=other_storefront.id, hostname="other.partner.test", status="active",
                         is_primary=True, verified_at=datetime.now(timezone.utc)),
    ])
    await db.commit()
    headers = _headers(user)
    response = await async_client.get("/api/manager/catalog-decision/products?include_orderable=true&search=Decision", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["meta"]["total"] == 1
    item = response.json()["items"][0]
    assert item["id"] == visible.id
    assert item["retail_price_byn"] == 2200
    assert item["purchase_cost_byn"] == 700
    assert item["public_site_url"] == "https://primary.partner.test/product/decision-visible/"
    reader = await async_client.get(f"/api/manager/tenant-catalog/products/{visible.id}", headers=headers)
    assert reader.status_code == 200, reader.text
    assert reader.json()["selection_item"]["public_site_url"] == item["public_site_url"]
    options = await async_client.get("/api/manager/catalog-decision/filter-options", headers=headers)
    assert options.status_code == 200
    assert {value["id"] for value in options.json()["brands"]} == {brand.id}
    created = await async_client.post("/api/manager/catalog-decision/orders", headers=headers, json={
        "product_ids": [visible.id], "idempotency_key": "partner-decision-order",
    })
    assert created.status_code == 200, created.text
    line = created.json()["proposals"][0]["product_lines"][0]
    assert line["price"] == 2200
    assert line["cost"] == 700
    collection = await async_client.post("/api/manager/catalog-decision/collections", headers=headers, json={
        "title": "Подбор партнёра", "product_ids": [visible.id],
    })
    assert collection.status_code == 200, collection.text
    assert collection.json()["storefront_id"] == storefront.id

    tenant.slug = "test1"
    db.add(tenant)
    await db.commit()
    demo = await async_client.get("/api/manager/catalog-decision/products?include_orderable=true&search=Decision", headers=headers)
    assert demo.status_code == 200, demo.text
    demo_item = demo.json()["items"][0]
    assert demo_item["purchase_cost_byn"] == 1800
    assert demo_item["margin_abs_byn"] == 400
    assert demo_item["margin_pct"] == pytest.approx(400 / 2200, abs=0.0001)
    tenant.demo_read_only = True
    db.add(tenant)
    await db.commit()
    read_only = await async_client.get("/api/manager/catalog-decision/products?include_orderable=true&search=Decision", headers=headers)
    assert read_only.json()["items"][0]["purchase_cost_byn"] == 1800
    assert (await async_client.post("/api/manager/catalog-decision/orders", headers=headers, json={
        "product_ids": [visible.id], "idempotency_key": "demo-decision-order",
    })).status_code == 403


@pytest.mark.asyncio
async def test_tenant_catalog_is_published_supplier_free_and_exactly_storefront_scoped(
    async_client: AsyncClient,
    db: AsyncSession,
):
    user, tenant, storefront, other_storefront = await _create_tenant_manager(db)
    brand = Brand(title="Safe Brand", slug="safe-brand", is_published=True)
    db.add(brand)
    await db.flush()
    series = ProductSeries(
        brand_id=int(brand.id),
        title="Safe Series",
        slug="safe-series",
        is_published=True,
    )
    db.add(series)
    await db.flush()
    allowed_product = Product(
        title="Allowed Model",
        slug="allowed-model",
        brand_id=int(brand.id),
        series_id=int(series.id),
        price=1700,
        is_published=True,
        source_url="https://supplier.example/secret",
    )
    foreign_offer_product = Product(
        title="Foreign Offer Model",
        slug="foreign-offer-model",
        price=1800,
        is_published=True,
    )
    disabled_product = Product(
        title="Disabled Offer Model",
        slug="disabled-offer-model",
        price=1900,
        is_published=True,
    )
    unpublished_product = Product(
        title="Unpublished Model",
        slug="unpublished-model",
        price=2000,
        is_published=False,
    )
    db.add_all(
        [
            allowed_product,
            foreign_offer_product,
            disabled_product,
            unpublished_product,
        ]
    )
    await db.flush()
    db.add_all(
        [
            TenantOffer(
                tenant_id=int(tenant.id),
                storefront_id=int(storefront.id),
                product_id=int(allowed_product.id),
                price=1750,
                is_published=True,
                status="active",
                created_by_username="system:test",
                updated_by_username="system:test",
            ),
            TenantOffer(
                tenant_id=int(tenant.id),
                storefront_id=int(other_storefront.id),
                product_id=int(foreign_offer_product.id),
                price=1850,
                is_published=True,
                status="active",
                created_by_username="system:test",
                updated_by_username="system:test",
            ),
            TenantOffer(
                tenant_id=int(tenant.id),
                storefront_id=int(storefront.id),
                product_id=int(disabled_product.id),
                price=1950,
                is_published=True,
                status="disabled",
                created_by_username="system:test",
                updated_by_username="system:test",
            ),
            TenantOffer(
                tenant_id=int(tenant.id),
                storefront_id=int(storefront.id),
                product_id=int(unpublished_product.id),
                price=2050,
                is_published=True,
                status="active",
                created_by_username="system:test",
                updated_by_username="system:test",
            ),
        ]
    )
    await db.commit()

    response = await async_client.get(
        "/api/manager/tenant-catalog/products",
        headers=_headers(user),
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    by_slug = {item["slug"]: item for item in payload["items"]}
    assert set(by_slug) == {
        "allowed-model",
        "foreign-offer-model",
        "disabled-offer-model",
    }
    assert by_slug["allowed-model"] == {
        "id": allowed_product.id,
        "title": "Allowed Model",
        "slug": "allowed-model",
        "brand_title": "Safe Brand",
        "series_title": "Safe Series",
        "main_image": None,
        "product_kind": "unknown",
        "is_inverter": False,
        "power_cooling": None,
        "search_features": dict.fromkeys(("indoor_form", "cooling_kw", "inverter", "heating_min_c", "wifi")),
        "offer_id": by_slug["allowed-model"]["offer_id"],
        "offer_status": "active",
        "offer_is_published": True,
        "effective_price": 1750,
        "allowed": True,
    }
    assert by_slug["foreign-offer-model"]["offer_id"] is None
    assert by_slug["foreign-offer-model"]["effective_price"] is None
    assert by_slug["foreign-offer-model"]["allowed"] is False
    assert by_slug["disabled-offer-model"]["offer_status"] == "disabled"
    assert by_slug["disabled-offer-model"]["effective_price"] is None
    assert by_slug["disabled-offer-model"]["allowed"] is False

    prohibited_fields = {
        "price",
        "old_price",
        "source_url",
        "supplier_id",
        "min_cost_byn",
        "recommended_price_byn",
        "margin_abs_preview",
        "margin_pct_preview",
        "vitebsk_qty",
        "minsk_qty",
        "availability_status",
    }
    assert not prohibited_fields.intersection(by_slug["allowed-model"])

    allowed_only = await async_client.get(
        "/api/manager/tenant-catalog/products",
        headers=_headers(user),
        params={"allowed": "true"},
    )
    assert allowed_only.status_code == 200
    assert [item["slug"] for item in allowed_only.json()["items"]] == [
        "allowed-model"
    ]

    for legacy_path in (
        "/api/manager/products/list",
        "/api/manager/products/smart-search?q=Allowed",
        f"/api/manager/products/{allowed_product.id}",
    ):
        denied = await async_client.get(legacy_path, headers=_headers(user))
        assert denied.status_code == 403, legacy_path


@pytest.mark.asyncio
async def test_tenant_catalog_hides_grant_offer_until_exact_grant_is_active(
    async_client: AsyncClient,
    db: AsyncSession,
):
    user, tenant, storefront, other_storefront = await _create_tenant_manager(db)
    scoped_product = Product(
        title="Grant Scoped Model",
        slug="grant-scoped-model",
        price=3100,
        is_published=True,
    )
    cross_scope_product = Product(
        title="Cross Scope Grant Model",
        slug="cross-scope-grant-model",
        price=3200,
        is_published=True,
    )
    db.add_all([scoped_product, cross_scope_product])
    await db.flush()
    scoped_grant = TenantCatalogGrant(
        tenant_id=int(tenant.id),
        storefront_id=int(storefront.id),
        status="syncing",
        created_by_username="system:test",
        updated_by_username="system:test",
    )
    cross_scope_grant = TenantCatalogGrant(
        tenant_id=int(tenant.id),
        storefront_id=int(other_storefront.id),
        status="active",
        created_by_username="system:test",
        updated_by_username="system:test",
    )
    db.add_all([scoped_grant, cross_scope_grant])
    await db.flush()
    scoped_offer = TenantOffer(
        tenant_id=int(tenant.id),
        storefront_id=int(storefront.id),
        product_id=int(scoped_product.id),
        catalog_grant_id=int(scoped_grant.id),
        price=3150,
        is_published=True,
        status="active",
        price_source="inherited_master",
        created_by_username="system:test",
        updated_by_username="system:test",
    )
    cross_scope_offer = TenantOffer(
        tenant_id=int(tenant.id),
        storefront_id=int(other_storefront.id),
        product_id=int(cross_scope_product.id),
        catalog_grant_id=int(cross_scope_grant.id),
        price=3250,
        is_published=True,
        status="active",
        price_source="inherited_master",
        created_by_username="system:test",
        updated_by_username="system:test",
    )
    db.add_all([scoped_offer, cross_scope_offer])
    await db.commit()

    async def catalog_items(*, allowed: bool | None = None) -> dict[str, dict]:
        params = {} if allowed is None else {"allowed": str(allowed).lower()}
        response = await async_client.get(
            "/api/manager/tenant-catalog/products",
            headers=_headers(user),
            params=params,
        )
        assert response.status_code == 200, response.text
        return {item["slug"]: item for item in response.json()["items"]}

    async def assert_grant_offers_hidden() -> None:
        items = await catalog_items()
        for slug in ("grant-scoped-model", "cross-scope-grant-model"):
            assert items[slug]["offer_id"] is None
            assert items[slug]["offer_status"] is None
            assert items[slug]["offer_is_published"] is None
            assert items[slug]["effective_price"] is None
            assert items[slug]["allowed"] is False
        assert await catalog_items(allowed=True) == {}

    await assert_grant_offers_hidden()

    scoped_grant.status = "disabled"
    db.add(scoped_grant)
    await db.commit()
    await assert_grant_offers_hidden()

    scoped_grant.status = "active"
    db.add(scoped_grant)
    await db.commit()
    items = await catalog_items()
    assert items["grant-scoped-model"]["offer_id"] == scoped_offer.id
    assert items["grant-scoped-model"]["offer_status"] == "active"
    assert items["grant-scoped-model"]["offer_is_published"] is True
    assert items["grant-scoped-model"]["effective_price"] == 3150
    assert items["grant-scoped-model"]["allowed"] is True
    assert items["cross-scope-grant-model"]["offer_id"] is None
    assert items["cross-scope-grant-model"]["allowed"] is False
    assert list(await catalog_items(allowed=True)) == ["grant-scoped-model"]


@pytest.mark.asyncio
async def test_system_tenant_catalog_keeps_canonical_master_behavior(
    async_client: AsyncClient,
    db: AsyncSession,
):
    system_user = StaffUser(
        display_name="System Catalog Manager",
        status="active",
        roles=["manager"],
        primary_role="manager",
        username="system-catalog-manager-test",
    )
    product = Product(
        title="Canonical System Model",
        slug="canonical-system-model",
        price=4100,
        is_published=True,
    )
    db.add_all([system_user, product])
    await db.flush()
    db.add(
        TenantMembership(
            tenant_id=1,
            staff_user_id=int(system_user.id),
            role="manager",
            status="active",
        )
    )
    await db.commit()

    response = await async_client.get(
        "/api/manager/tenant-catalog/products",
        headers=_headers(system_user),
        params={"search": "Canonical System Model", "allowed": "true"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"] == [
        {
            "id": product.id,
            "title": "Canonical System Model",
            "slug": "canonical-system-model",
            "brand_title": None,
            "series_title": None,
            "main_image": None,
            "product_kind": "unknown",
            "is_inverter": False,
            "power_cooling": None,
            "offer_id": None,
            "offer_status": None,
            "offer_is_published": None,
            "search_features": dict.fromkeys(("indoor_form", "cooling_kw", "inverter", "heating_min_c", "wifi")),
            "effective_price": 4100,
            "allowed": True,
        }
    ]


@pytest.mark.asyncio
async def test_system_decision_product_link_uses_exact_public_storefront(async_client, db):
    user = StaffUser(display_name="System Link Manager", status="active", roles=["manager"],
                     primary_role="manager", username="system-link-manager-test")
    secondary = Storefront(tenant_id=1, slug="copy-secondary", display_name="Secondary",
                           status="active", is_default=False)
    visible = Product(title="Copy primary", slug="copy-primary", price=1000,
                      product_kind="complete_split_system", is_published=True)
    hidden = Product(title="Copy draft", slug="copy-draft", price=1100,
                     product_kind="complete_split_system", is_published=False)
    db.add_all([user, secondary, visible, hidden])
    await db.flush()
    verified_at = datetime.now(timezone.utc)
    db.add_all([
        TenantMembership(tenant_id=1, staff_user_id=user.id, role="manager", status="active"),
        StorefrontDomain(storefront_id=1, hostname="mvn.by", status="active", is_primary=True,
                         verified_at=verified_at),
        StorefrontDomain(storefront_id=secondary.id, hostname="secondary.mvn.test", status="active",
                         is_primary=True, verified_at=verified_at),
    ])
    await db.commit()
    url = "/api/manager/catalog-decision/products"
    headers = _headers(user)
    params = {"search": "Copy", "include_orderable": "true"}
    primary = await async_client.get(url, params=params, headers=headers)
    assert primary.status_code == 200, primary.text
    assert {item["id"]: item["public_site_url"] for item in primary.json()["items"]} == {
        visible.id: "https://mvn.by/product/copy-primary/", hidden.id: None,
    }
    scoped_headers = {**headers, "X-MVN-Manager-Storefront": secondary.slug}
    before_offer = await async_client.get(url, params=params, headers=scoped_headers)
    assert before_offer.status_code == 200, before_offer.text
    assert {item["id"]: item["public_site_url"] for item in before_offer.json()["items"]} == {
        visible.id: None, hidden.id: None,
    }

    db.add(TenantOffer(
        tenant_id=1, storefront_id=secondary.id, product_id=visible.id, price=1200,
        status="active", is_published=True, created_by_username="system:test",
        updated_by_username="system:test",
    ))
    await db.commit()
    after_offer = await async_client.get(url, params=params, headers=scoped_headers)
    assert after_offer.status_code == 200, after_offer.text
    assert {item["id"]: item["public_site_url"] for item in after_offer.json()["items"]} == {
        visible.id: "https://secondary.mvn.test/product/copy-primary/", hidden.id: None,
    }


@pytest.mark.asyncio
async def test_non_system_tenant_cannot_mutate_offer_or_equipment_supplier_fields(
    async_client: AsyncClient,
    db: AsyncSession,
):
    user, tenant, storefront, _ = await _create_tenant_manager(db)
    product = Product(
        title="Protected Offer Model",
        slug="protected-offer-model",
        price=1000,
        is_published=True,
    )
    customer = Customer(
        tenant_id=int(tenant.id),
        name="Polotsk Customer",
        phone="+375291110099",
    )
    supplier = Supplier(name="Sensitive Supplier", code="sensitive-supplier")
    system_user = StaffUser(
        display_name="System Manager",
        status="active",
        roles=["manager"],
        primary_role="manager",
        username="system-equipment-manager-test",
    )
    system_customer = Customer(
        tenant_id=1,
        name="System Customer",
        phone="+375291110098",
    )
    db.add_all([product, customer, supplier, system_user, system_customer])
    await db.flush()
    db.add(
        TenantMembership(
            tenant_id=1,
            staff_user_id=int(system_user.id),
            role="manager",
            status="active",
        )
    )
    offer = TenantOffer(
        tenant_id=int(tenant.id),
        storefront_id=int(storefront.id),
        product_id=int(product.id),
        price=1100,
        is_published=True,
        status="active",
        created_by_username="system:test",
        updated_by_username="system:test",
    )
    equipment = CustomerEquipment(customer_id=int(customer.id), display_name="Split")
    system_equipment = CustomerEquipment(
        customer_id=int(system_customer.id),
        display_name="System Split",
    )
    db.add_all([offer, equipment, system_equipment])
    await db.flush()
    component = EquipmentComponent(
        equipment_id=int(equipment.id),
        title="Existing component",
        supplier_id=int(supplier.id),
        supplier_invoice_number="TENANT-SECRET-INV",
        supplier_invoice_date=datetime(2026, 8, 1),
    )
    system_component = EquipmentComponent(
        equipment_id=int(system_equipment.id),
        title="System component",
        supplier_id=int(supplier.id),
        supplier_invoice_number="SYSTEM-VISIBLE-INV",
        supplier_invoice_date=datetime(2026, 8, 2),
    )
    db.add_all([component, system_component])
    await db.commit()
    headers = _headers(user)

    tenant_detail = await async_client.get(
        f"/api/manager/equipment/{equipment.id}",
        headers=headers,
    )
    assert tenant_detail.status_code == 200, tenant_detail.text
    tenant_component = tenant_detail.json()["components"][0]
    assert tenant_component["supplier_id"] is None
    assert tenant_component["supplier_invoice_number"] is None
    assert tenant_component["supplier_invoice_date"] is None

    tenant_safe_patch = await async_client.patch(
        f"/api/manager/equipment/{equipment.id}/components/{component.id}",
        headers=headers,
        json={"title": "Tenant-visible title"},
    )
    assert tenant_safe_patch.status_code == 200, tenant_safe_patch.text
    assert tenant_safe_patch.json()["supplier_id"] is None
    assert tenant_safe_patch.json()["supplier_invoice_number"] is None
    assert tenant_safe_patch.json()["supplier_invoice_date"] is None

    system_detail = await async_client.get(
        f"/api/manager/equipment/{system_equipment.id}",
        headers=_headers(system_user),
    )
    assert system_detail.status_code == 200, system_detail.text
    visible_system_component = system_detail.json()["components"][0]
    assert visible_system_component["supplier_id"] == supplier.id
    assert visible_system_component["supplier_invoice_number"] == "SYSTEM-VISIBLE-INV"
    assert visible_system_component["supplier_invoice_date"].startswith("2026-08-02")

    create_offer = await async_client.post(
        "/api/manager/tenant-offers",
        headers=headers,
        json={"product_id": product.id, "price": 1},
    )
    patch_offer = await async_client.patch(
        f"/api/manager/tenant-offers/{offer.id}",
        headers=headers,
        json={"price": 1},
    )
    create_component = await async_client.post(
        f"/api/manager/equipment/{equipment.id}/components",
        headers=headers,
        json={"title": "Denied", "supplier_id": 999999},
    )
    patch_component = await async_client.patch(
        f"/api/manager/equipment/{equipment.id}/components/{component.id}",
        headers=headers,
        json={"supplier_invoice_number": "SECRET-INV"},
    )
    create_equipment = await async_client.post(
        "/api/manager/equipment",
        headers=headers,
        json={"customer_id": customer.id, "supplier_id": 999999},
    )
    create_from_order = await async_client.post(
        "/api/manager/equipment/from-order/999999",
        headers=headers,
        json={"supplier_id": 999999},
    )

    assert create_offer.status_code == 403
    assert patch_offer.status_code == 403
    assert create_component.status_code == 403
    assert patch_component.status_code == 403
    assert create_equipment.status_code == 403
    assert create_from_order.status_code == 403

    await db.refresh(offer)
    await db.refresh(component)
    assert offer.price == 1100
    assert component.supplier_id == supplier.id
    assert component.supplier_invoice_number == "TENANT-SECRET-INV"
    components = list(
        (
            await db.execute(
                select(EquipmentComponent).where(
                    EquipmentComponent.equipment_id == equipment.id
                )
            )
        ).scalars()
    )
    assert [item.id for item in components] == [component.id]


@pytest.mark.asyncio
async def test_tenant_manager_me_exposes_only_minimal_server_capabilities(
    async_client: AsyncClient,
    db: AsyncSession,
):
    user, tenant, storefront, _ = await _create_tenant_manager(db)
    await db.commit()

    response = await async_client.get("/api/manager/me", headers=_headers(user))

    assert response.status_code == 200
    assert response.json()["tenant_id"] == tenant.id
    assert response.json()["storefront_id"] == storefront.id
    assert response.json()["is_system_tenant"] is False
    assert response.json()["capabilities"] == [
        "crm.manage",
        "catalog.master.read",
        "storefront.offers.read",
        "storefront.collections.manage",
        "services.manage",
    ]

    listed = await async_client.get(
        "/api/manager/product-collections",
        headers=_headers(user),
    )
    assert listed.status_code == 200, listed.text
    assert listed.json() == {"items": []}

    created = await async_client.post(
        "/api/manager/product-collections",
        headers=_headers(user),
        json={
            "internal_name": "Tenant-owned selection",
            "public_title": "Tenant-owned selection",
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["tenant_id"] == tenant.id
    assert created.json()["storefront_id"] == storefront.id


@pytest.mark.asyncio
async def test_tenant_manager_cannot_write_or_read_internal_stock_collection_rules(
    async_client: AsyncClient,
    db: AsyncSession,
):
    user, tenant, storefront, _ = await _create_tenant_manager(db)
    legacy = ProductCollection(
        tenant_id=int(tenant.id),
        storefront_id=int(storefront.id),
        slug="legacy-stock-rule",
        internal_name="Legacy stock rule",
        public_title="Legacy stock rule",
        mode="automatic",
        rule_config={
            "product_kinds": ["complete_split_system"],
            "public_stock_states": ["supplier_stock"],
        },
    )
    db.add(legacy)
    await db.commit()
    headers = _headers(user)

    legacy_response = await async_client.get(
        f"/api/manager/product-collections/{legacy.id}",
        headers=headers,
    )
    assert legacy_response.status_code == 200, legacy_response.text
    assert legacy_response.json()["rule_config"]["product_kinds"] == [
        "complete_split_system"
    ]
    assert legacy_response.json()["rule_config"]["public_stock_states"] == []

    denied_create = await async_client.post(
        "/api/manager/product-collections",
        headers=headers,
        json={
            "internal_name": "Denied stock rule",
            "public_title": "Denied stock rule",
            "mode": "automatic",
            "rule_config": {"public_stock_states": ["local_stock"]},
        },
    )
    assert denied_create.status_code == 403, denied_create.text

    safe_create = await async_client.post(
        "/api/manager/product-collections",
        headers=headers,
        json={
            "internal_name": "Safe tenant rule",
            "public_title": "Safe tenant rule",
            "mode": "automatic",
            "rule_config": {"product_kinds": ["complete_split_system"]},
        },
    )
    assert safe_create.status_code == 200, safe_create.text
    safe_id = safe_create.json()["id"]

    denied_update = await async_client.patch(
        f"/api/manager/product-collections/{safe_id}",
        headers=headers,
        json={"rule_config": {"public_stock_states": ["out_of_stock"]}},
    )
    assert denied_update.status_code == 403, denied_update.text
    unchanged = await async_client.get(
        f"/api/manager/product-collections/{safe_id}",
        headers=headers,
    )
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["rule_config"]["product_kinds"] == [
        "complete_split_system"
    ]
    assert unchanged.json()["rule_config"]["public_stock_states"] == []
