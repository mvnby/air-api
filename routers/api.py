"""Main API router that composes split public/admin route modules."""
from fastapi import APIRouter

from routers.integrations_tenders import router as integrations_tenders_router

from routers.api_admin import router as admin_router
from routers.api_catalog_revision import router as catalog_revision_router
from routers.api_content import router as content_router
from routers.api_personal_offers import router as personal_offers_router
from routers.api_product_collections import router as product_collections_router
from routers.api_leads import router as leads_router
from routers.api_orders import router as orders_router
from routers.api_products import router as products_router
from routers.api_proxy import router as proxy_router
from routers.api_storefront import router as storefront_router
from routers.api_storefront_settings import router as storefront_settings_router
from routers.api_service_pricing import router as service_pricing_router
from routers.api_google_merchant import router as google_merchant_router
from routers.api_yandex_business import router as yandex_business_router
from routers.api_multi_split import router as multi_split_router

router = APIRouter(prefix="/api", tags=["api"])
router.include_router(admin_router)
router.include_router(catalog_revision_router)
router.include_router(content_router)
router.include_router(leads_router)
router.include_router(orders_router)
router.include_router(products_router)
router.include_router(proxy_router)
router.include_router(personal_offers_router)
router.include_router(product_collections_router)
router.include_router(storefront_router)
router.include_router(storefront_settings_router)
router.include_router(service_pricing_router)
router.include_router(google_merchant_router)
router.include_router(yandex_business_router)
router.include_router(multi_split_router)

router.include_router(integrations_tenders_router)
