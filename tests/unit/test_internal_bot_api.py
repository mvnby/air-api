from datetime import datetime
from unittest.mock import AsyncMock, create_autospec

import pytest
from httpx import ASGITransport, AsyncClient

from core.config import settings
from core.database import get_session
from services.bot_business_context import bind_bot_business_context, get_bot_request_scope
from core.tenant_scope import get_system_tenant_scope
from main import app
from services.bot_access_service import BotAccessContext, BotAccessService
from services.bot_catalog_service import BotCatalogAccessDeniedError, BotCatalogService
from services.bot_customer_requisites_api_service import (
    BotCustomerRequisitesActionResult,
    BotCustomerRequisitesApiService,
)
from services.bot_quick_order_api_service import (
    BotQuickOrderApiService,
    BotQuickOrderCreateResult,
)
from services.bot_quick_order_draft_service import BotQuickOrderDraftService
from services.bot_task_read_service import BotTaskAccessDeniedError, BotTaskReadService
from services.bot_task_mutation_service import (
    BotTaskAttachmentMutationResult,
    BotTaskMutationAccessDeniedError,
    BotTaskMutationConflictError,
    BotTaskMutationService,
    BotTaskReportMutationResult,
    BotTaskStatusMutationResult,
)
from services.bot_catalog_operations_api_service import BotCatalogOperationsApiService
from services.bot_runtime_api_service import BotRuntimeApiService
from models import OrderStageStatus
from models.tenancy import TenantScope


TEST_TENANT_SCOPE = TenantScope(
    tenant_id=1,
    storefront_id=1,
    is_system=True,
)


@pytest.fixture(autouse=True)
def _system_tenant_scope_override():
    # These router units isolate service forwarding; real context authorization
    # is exercised through HTTP in test_bot_staff_selection.py.
    app.dependency_overrides[bind_bot_business_context] = lambda: None
    app.dependency_overrides[get_bot_request_scope] = lambda: TEST_TENANT_SCOPE
    app.dependency_overrides[get_system_tenant_scope] = lambda: TEST_TENANT_SCOPE
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_system_tenant_scope, None)
        app.dependency_overrides.pop(bind_bot_business_context, None)
        app.dependency_overrides.pop(get_bot_request_scope, None)


async def _request(
    path: str,
    *,
    token: str | None = None,
    method: str = "GET",
    json: dict | None = None,
):
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.request(method, path, headers=headers, json=json)


async def test_internal_bot_api_fails_closed_when_token_is_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "")

    response = await _request("/api/internal/bot/v1/health", token="anything")

    assert response.status_code == 503
    assert response.json() == {"detail": "Bot API token is not configured"}


async def test_internal_bot_api_rejects_missing_and_invalid_tokens(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    missing = await _request("/api/internal/bot/v1/health")
    invalid = await _request("/api/internal/bot/v1/health", token="wrong-token")

    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert invalid.headers["www-authenticate"] == "Bearer"


async def test_internal_bot_api_rejects_request_before_opening_db_session(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")
    session_opened = False

    async def guarded_session():
        nonlocal session_opened
        session_opened = True
        yield object()

    app.dependency_overrides[get_session] = guarded_session
    try:
        response = await _request("/api/internal/bot/v1/staff/context/123", token="wrong-token")
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 401
    assert session_opened is False


async def test_internal_bot_api_health_uses_dedicated_bearer_token(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    response = await _request("/api/internal/bot/v1/health", token="expected-token")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "api_version": "v1"}


def test_internal_bot_api_openapi_contract_is_versioned_and_secured():
    schema = app.openapi()

    health = schema["paths"]["/api/internal/bot/v1/health"]["get"]
    staff_context = schema["paths"]["/api/internal/bot/v1/staff/context/{telegram_id}"]["get"]
    catalog_search = schema["paths"]["/api/internal/bot/v1/catalog/search"]["post"]
    catalog_product = schema["paths"]["/api/internal/bot/v1/catalog/products/{product_id}"]["get"]
    task_list = schema["paths"]["/api/internal/bot/v1/tasks/my"]["post"]
    task_status = schema["paths"]["/api/internal/bot/v1/tasks/stages/{stage_id}/status"]["post"]
    task_report = schema["paths"]["/api/internal/bot/v1/tasks/stages/{stage_id}/report"]["post"]
    task_attachment = schema["paths"][
        "/api/internal/bot/v1/tasks/stages/{stage_id}/attachments"
    ]["post"]
    quick_order_parse = schema["paths"]["/api/internal/bot/v1/quick-orders/parse"]["post"]
    quick_order_create = schema["paths"]["/api/internal/bot/v1/quick-orders"]["post"]
    requisites_text = schema["paths"]["/api/internal/bot/v1/customers/requisites/recognize-text"]["post"]
    requisites_file = schema["paths"]["/api/internal/bot/v1/customers/requisites/recognize-file"]["post"]
    requisites_action = schema["paths"]["/api/internal/bot/v1/customers/requisites/{recognition_id}/action"]["post"]
    new_paths = (
        "/api/internal/bot/v1/orders/recent",
        "/api/internal/bot/v1/repair-nameplates/recognize",
        "/api/internal/bot/v1/warranty-nameplates/apply",
        "/api/internal/bot/v1/catalog/selection",
        "/api/internal/bot/v1/repair-context/apply",
        "/api/internal/bot/v1/fsm/update",
        "/api/internal/bot/v1/runtime-leases/acquire",
    )

    assert health["operationId"] == "get_internal_bot_api_health_v1"
    assert staff_context["operationId"] == "get_internal_bot_staff_context_v1"
    assert catalog_search["operationId"] == "search_internal_bot_catalog_v1"
    assert catalog_product["operationId"] == "get_internal_bot_catalog_product_v1"
    assert task_list["operationId"] == "list_internal_bot_my_tasks_v1"
    assert task_status["operationId"] == "update_internal_bot_task_status_v1"
    assert task_report["operationId"] == "save_internal_bot_task_report_v1"
    assert task_attachment["operationId"] == "attach_internal_bot_task_stage_file_v1"
    assert quick_order_parse["operationId"] == "parse_internal_bot_quick_order_v1"
    assert quick_order_create["operationId"] == "create_internal_bot_quick_order_v1"
    assert requisites_text["operationId"] == "recognize_internal_bot_customer_requisites_text_v1"
    assert requisites_file["operationId"] == "recognize_internal_bot_customer_requisites_file_v1"
    assert requisites_action["operationId"] == "apply_internal_bot_customer_requisites_action_v1"
    assert health["security"] == [{"BotServiceBearer": []}]
    assert staff_context["security"] == [{"BotServiceBearer": []}]
    assert catalog_search["security"] == [{"BotServiceBearer": []}]
    assert task_attachment["security"] == [{"BotServiceBearer": []}]
    assert "multipart/form-data" in task_attachment["requestBody"]["content"]
    assert catalog_product["security"] == [{"BotServiceBearer": []}]
    assert task_list["security"] == [{"BotServiceBearer": []}]
    assert task_status["security"] == [{"BotServiceBearer": []}]
    assert task_report["security"] == [{"BotServiceBearer": []}]
    assert quick_order_parse["security"] == [{"BotServiceBearer": []}]
    assert quick_order_create["security"] == [{"BotServiceBearer": []}]
    assert requisites_text["security"] == [{"BotServiceBearer": []}]
    assert requisites_file["security"] == [{"BotServiceBearer": []}]
    assert requisites_action["security"] == [{"BotServiceBearer": []}]
    for path in new_paths:
        method = next(iter(schema["paths"][path].values()))
        assert method["security"] == [{"BotServiceBearer": []}], path
    assert schema["components"]["securitySchemes"]["BotServiceBearer"] == {
        "type": "http",
        "description": "Dedicated bearer token used only by the MVN Telegram bot service.",
        "scheme": "bearer",
    }


async def test_internal_bot_product_price_mutation_uses_authorized_service(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")
    update = AsyncMock(return_value=True)
    monkeypatch.setattr(BotCatalogOperationsApiService, "update_price", update)

    async def fake_session():
        yield object()

    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/catalog/products/42/price",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123, "price": 3200},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)
    assert response.status_code == 200
    assert response.json() == {"product_id": 42, "changed": True}
    update.assert_awaited_once()


async def test_internal_bot_runtime_lease_endpoint_uses_api_database_service(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")
    acquire = AsyncMock(
        return_value={
            "name": "mvn:telegram_bot",
            "owner_id": "node:1",
            "acquired": True,
            "expires_at": "2026-07-17T18:00:00",
        }
    )
    monkeypatch.setattr(BotRuntimeApiService, "acquire_lease", acquire)

    async def fake_session():
        yield object()

    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/runtime-leases/acquire",
            token="expected-token",
            method="POST",
            json={"name": "mvn:telegram_bot", "owner_id": "node:1", "ttl_seconds": 45},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)
    assert response.status_code == 200
    assert response.json()["acquired"] is True
    acquire.assert_awaited_once()


async def test_internal_bot_staff_context_maps_backend_permissions(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_get_context(_session, telegram_id):
        assert telegram_id == 123456
        return BotAccessContext(
            telegram_id=telegram_id,
            is_staff=True,
            display_name="Монтажник",
            primary_role="installer",
            roles=["installer", "repair"],
            legacy_installer_id=42,
        )

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotAccessService, "get_context", fake_get_context)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/staff/context/123456",
            token="expected-token",
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {
        "telegram_id": 123456,
        "is_staff": True,
        "display_name": "Монтажник",
        "primary_role": "installer",
        "roles": ["installer", "repair"],
        "legacy_installer_id": 42,
        "is_manager": False,
        "is_executor": True,
        **dict.fromkeys(('staff_user_id','tenant_id','tenant_slug','tenant_name','storefront_id','storefront_slug','storefront_name','context_version')),
        "can_switch_context": False,
    }


async def test_internal_bot_catalog_search_returns_stable_product_projection(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_search(_session, *, telegram_id, query, limit):
        assert (telegram_id, query, limit) == (123456, "Midea 12", 5)
        return [
            {
                "id": 42,
                "title": "Midea 12",
                "slug": "midea-12",
                "price": 3200,
                "specs": {"area_m2": 35, "private_backend_detail": "not part of bot contract"},
                "main_image": "/media/midea.webp",
                "vitebsk_qty": 1,
                "availability_status": "in_stock_now",
            }
        ]

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotCatalogService, "search_for_staff", fake_search)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/catalog/search",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "query": "Midea 12", "limit": 5},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "id": 42,
                "title": "Midea 12",
                "slug": "midea-12",
                "description": "",
                "price": 3200,
                "specs": {"area_m2": 35.0},
                "main_image": "/media/midea.webp",
                "categories": [],
                "vitebsk_qty": 1,
                "minsk_qty": 0,
                "availability_status": "in_stock_now",
            }
        ]
    }


async def test_internal_bot_catalog_product_can_report_missing_item(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_get(_session, *, telegram_id, product_id):
        assert (telegram_id, product_id) == (123456, 404)
        return None

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotCatalogService, "get_product_for_staff", fake_get)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/catalog/products/404?telegram_id=123456",
            token="expected-token",
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {"product": None}


async def test_internal_bot_catalog_product_returns_card_detail(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_get(_session, *, telegram_id, product_id):
        assert (telegram_id, product_id) == (123456, 42)
        return {
            "id": 42,
            "title": "Midea 12",
            "slug": "midea-12",
            "description": "Тихий инвертор",
            "price": 3200,
            "specs": {"area_m2": 35},
            "main_image": "/media/midea.webp",
            "categories": ["Настенные"],
            "vitebsk_qty": 0,
            "minsk_qty": 2,
            "availability_status": "available_2_3_days",
        }

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotCatalogService, "get_product_for_staff", fake_get)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/catalog/products/42?telegram_id=123456",
            token="expected-token",
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json()["product"] == {
        "id": 42,
        "title": "Midea 12",
        "slug": "midea-12",
        "description": "Тихий инвертор",
        "price": 3200,
        "specs": {"area_m2": 35.0},
        "main_image": "/media/midea.webp",
        "categories": ["Настенные"],
        "vitebsk_qty": 0,
        "minsk_qty": 2,
        "availability_status": "available_2_3_days",
    }


async def test_internal_bot_catalog_denies_non_staff_identity(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_search(_session, **_kwargs):
        raise BotCatalogAccessDeniedError("Staff catalog access is required")

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotCatalogService, "search_for_staff", fake_search)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/catalog/search",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "query": "Midea"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403
    assert response.json() == {"detail": "Staff catalog access is required"}


async def test_internal_bot_task_list_returns_stable_projection(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_list(
        _session,
        *,
        telegram_id,
        limit,
        date_from,
        date_to,
        statuses,
        tenant_scope,
    ):
        assert (telegram_id, limit) == (123456, 10)
        assert date_from is None
        assert date_to is None
        assert statuses == []
        assert tenant_scope == TEST_TENANT_SCOPE
        return [
            {
                "kind": "stage",
                "id": 7,
                "order_id": 42,
                "stage_id": 7,
                "title": "Монтаж",
                "status": "planned",
                "start_time": "2026-07-20T12:00:00",
                "address": "Победы 15",
                "customer_name": "Иван",
                "customer_phone": "+375291234567",
                "comment": "Позвонить заранее",
                "manager_url": "https://api.mvn.by/manager/orders/kanban?orderId=42",
                "private_field": "must not leak",
            }
        ]

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotTaskReadService, "list_for_staff", fake_list)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/tasks/my",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "limit": 10},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "kind": "stage",
                "id": 7,
                "order_id": 42,
                "stage_id": 7,
                "title": "Монтаж",
                "status": "planned",
                "start_time": "2026-07-20T12:00:00",
                "address": "Победы 15",
                "customer_name": "Иван",
                "customer_phone": "+375291234567",
                "comment": "Позвонить заранее",
                "manager_url": "https://api.mvn.by/manager/orders/kanban?orderId=42",
                "work_url": None,
                "money_url": None,
            }
        ]
    }


async def test_internal_bot_task_list_forwards_today_filters(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_list(_session, **kwargs):
        assert kwargs["telegram_id"] == 123456
        assert kwargs["date_from"] == datetime(2026, 7, 20, 0, 0)
        assert kwargs["date_to"] == datetime(2026, 7, 20, 23, 59, 59)
        assert kwargs["statuses"] == ["planned", "in_progress"]
        assert kwargs["tenant_scope"] == TEST_TENANT_SCOPE
        return []

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotTaskReadService, "list_for_staff", fake_list)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/tasks/my",
            token="expected-token",
            method="POST",
            json={
                "telegram_id": 123456,
                "date_from": "2026-07-20T00:00:00",
                "date_to": "2026-07-20T23:59:59",
                "statuses": ["planned", "in_progress"],
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {"items": []}


async def test_internal_bot_task_list_denies_non_staff_identity(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_list(_session, **_kwargs):
        raise BotTaskAccessDeniedError("Staff task access is required")

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotTaskReadService, "list_for_staff", fake_list)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/tasks/my",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403
    assert response.json() == {"detail": "Staff task access is required"}


async def test_internal_bot_task_list_validates_body(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    response = await _request(
        "/api/internal/bot/v1/tasks/my",
        token="expected-token",
        method="POST",
        json={"telegram_id": 0, "limit": 21},
    )

    assert response.status_code == 422


async def test_internal_bot_task_status_mutation_uses_authorized_service(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_update(_session, **kwargs):
        assert kwargs == {
            "telegram_id": 123456,
            "stage_id": 7,
            "status": OrderStageStatus.COMPLETED,
            "tenant_scope": TEST_TENANT_SCOPE,
        }
        return BotTaskStatusMutationResult(
            stage_id=7,
            status=OrderStageStatus.COMPLETED,
            changed=True,
        )

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotTaskMutationService, "update_stage_status", fake_update)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/tasks/stages/7/status",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "status": "completed"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {
        "stage_id": 7,
        "status": "completed",
        "changed": True,
    }


async def test_internal_bot_task_status_maps_access_and_conflict(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_session():
        yield object()

    app.dependency_overrides[get_session] = fake_session
    try:
        async def deny(*_args, **_kwargs):
            raise BotTaskMutationAccessDeniedError("denied")

        monkeypatch.setattr(BotTaskMutationService, "update_stage_status", deny)
        denied = await _request(
            "/api/internal/bot/v1/tasks/stages/7/status",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "status": "completed"},
        )

        async def conflict(*_args, **_kwargs):
            raise BotTaskMutationConflictError("terminal")

        monkeypatch.setattr(BotTaskMutationService, "update_stage_status", conflict)
        conflicted = await _request(
            "/api/internal/bot/v1/tasks/stages/7/status",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "status": "in_progress"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert denied.status_code == 403
    assert conflicted.status_code == 409


async def test_internal_bot_task_report_normalizes_and_saves(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_save(_session, **kwargs):
        assert kwargs == {
            "telegram_id": 123456,
            "stage_id": 7,
            "report": "Работа выполнена",
            "tenant_scope": TEST_TENANT_SCOPE,
        }
        return BotTaskReportMutationResult(stage_id=7, changed=False)

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotTaskMutationService, "save_stage_report", fake_save)
    app.dependency_overrides[get_session] = fake_session
    try:
        response = await _request(
            "/api/internal/bot/v1/tasks/stages/7/report",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "report": "  Работа выполнена  "},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {"stage_id": 7, "changed": False}


async def test_internal_bot_task_attachment_uses_typed_authorized_service(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_attach(_session, **kwargs):
        assert kwargs == {
            "telegram_id": 123456,
            "stage_id": 7,
            "file_id": "telegram-file-7",
            "filename": "report.jpg",
            "mime_type": "image/jpeg",
            "content": b"photo-content",
            "telegram_chat_id": -100,
            "telegram_message_id": 55,
            "tenant_scope": TEST_TENANT_SCOPE,
        }
        return BotTaskAttachmentMutationResult(
            stage_id=7,
            order_id=42,
            already_attached=False,
        )

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotTaskMutationService, "attach_stage_attachment", fake_attach)
    app.dependency_overrides[get_session] = fake_session
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/internal/bot/v1/tasks/stages/7/attachments",
                headers={"Authorization": "Bearer expected-token"},
                data={
                    "telegram_id": "123456",
                    "file_id": "telegram-file-7",
                    "telegram_chat_id": "-100",
                    "telegram_message_id": "55",
                },
                files={"file": ("report.jpg", b"photo-content", "image/jpeg")},
            )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 200
    assert response.json() == {
        "stage_id": 7,
        "order_id": 42,
        "already_attached": False,
    }


async def test_internal_bot_task_attachment_maps_stage_access_denial(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def deny(*_args, **_kwargs):
        raise BotTaskMutationAccessDeniedError("not assigned")

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotTaskMutationService, "attach_stage_attachment", deny)
    app.dependency_overrides[get_session] = fake_session
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/internal/bot/v1/tasks/stages/7/attachments",
                headers={"Authorization": "Bearer expected-token"},
                data={"telegram_id": "123456", "file_id": "telegram-file-7"},
                files={"file": ("report.jpg", b"photo-content", "image/jpeg")},
            )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert response.status_code == 403
    assert response.json() == {"detail": "not assigned"}


async def test_internal_bot_quick_order_parse_and_create_use_stable_contract(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")

    async def fake_parse(_session, *, telegram_id, text):
        assert (telegram_id, text) == (123456, "ТО Иван")
        return {
            "name": "Иван",
            "phone": "+375291234567",
            "address": "Победы 15",
            "service_type": "maintenance",
            "service_label": "Обслуживание",
            "target_date": "2026-07-20T14:00:00",
            "request_text": text,
            "parser": "fallback",
        }

    async def fake_create(_session, *, telegram_id, idempotency_key, draft):
        assert telegram_id == 123456
        assert idempotency_key == "telegram:-100:55"
        assert draft.service_type == "maintenance"
        return BotQuickOrderCreateResult(order_id=42, customer_id=7, created=True)

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotQuickOrderApiService, "parse_for_manager", fake_parse)
    monkeypatch.setattr(BotQuickOrderApiService, "create_for_manager", fake_create)
    app.dependency_overrides[get_session] = fake_session
    try:
        parsed = await _request(
            "/api/internal/bot/v1/quick-orders/parse",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "text": " ТО Иван "},
        )
        created = await _request(
            "/api/internal/bot/v1/quick-orders",
            token="expected-token",
            method="POST",
            json={
                "telegram_id": 123456,
                "idempotency_key": "telegram:-100:55",
                "draft": parsed.json()["draft"],
            },
        )
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert parsed.status_code == 200
    assert parsed.json()["draft"]["service_label"] == "Обслуживание"
    assert created.status_code == 200
    assert created.json() == {"order_id": 42, "customer_id": 7, "created": True}


@pytest.mark.parametrize("context", [{}, {"expected_context_version": 3}])
@pytest.mark.parametrize(
    ("method", "path", "service_method", "fields"),
    [
        ("POST", "/drafts", "start", {"text": "ТО Иван", "customer_id": 7}),
        ("POST", "/customers/search", "search_customers", {"query": "Иван"}),
        (
            "PATCH", "/drafts/{draft_id}", "patch",
            {"expected_version": 1, "text": "Уточни адрес", "changes": {"address": "Победы 15"}},
        ),
        ("POST", "/drafts/{draft_id}/cancel", "cancel", {"expected_version": 1}),
        ("POST", "/drafts/{draft_id}/create", "create", {"expected_version": 1}),
    ],
)
async def test_internal_bot_draft_routes_forward_only_service_arguments(
    monkeypatch, context, method, path, service_method, fields
):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")
    session = object()
    draft_id = "a" * 32
    draft = {
        "draft_id": draft_id,
        "version": 1,
        "status": "active",
        "draft": {"service_label": "Обслуживание", "request_text": "ТО Иван"},
        "expires_at": "2026-07-20T14:00:00",
    }
    responses = {
        "start": draft,
        "patch": draft,
        "cancel": {**draft, "status": "cancelled"},
        "search_customers": {"items": []},
        "create": {"order_id": 42, "customer_id": 7, "created": True},
    }
    service = create_autospec(
        getattr(BotQuickOrderDraftService, service_method),
        return_value=responses[service_method],
    )
    monkeypatch.setattr(BotQuickOrderDraftService, service_method, service)

    async def fake_session():
        yield session

    monkeypatch.setitem(app.dependency_overrides, get_session, fake_session)
    response = await _request(
        f"/api/internal/bot/v1/quick-orders{path.format(draft_id=draft_id)}",
        token="expected-token",
        method=method,
        json={"telegram_id": 123456, **fields, **context},
    )

    assert response.status_code == 200
    path_arguments = {"draft_id": draft_id} if "{draft_id}" in path else {}
    service.assert_awaited_once_with(session, telegram_id=123456, **path_arguments, **fields)


async def test_internal_bot_requisites_returns_original_text_without_storage_path(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")
    recognition = {
        "id": 12,
        "revision": "0123456789abcdef",
        "status": "recognized",
        "source": "telegram_text",
        "raw_text": "private raw OCR text",
        "local_file_url": "/private/file.pdf",
        "extracted": {"name": "ООО Тест", "inn": "123456789"},
        "validation_flags": {},
        "duplicate_customer": None,
        "confirmed_customer_id": None,
        "confirmed_action": None,
        "created_at": "2026-07-17T12:00:00",
    }

    async def fake_recognize(_session, **kwargs):
        assert kwargs["telegram_id"] == 123456
        assert kwargs["telegram_chat_id"] == -100
        return recognition

    async def fake_action(_session, **kwargs):
        assert kwargs["action"] == "create"
        confirmed = dict(recognition, status="confirmed", confirmed_customer_id=7, confirmed_action="create")
        return BotCustomerRequisitesActionResult(
            recognition=confirmed,
            customer={"id": 7, "name": "ООО Тест", "inn": "123456789"},
            changed=True,
        )

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotCustomerRequisitesApiService, "recognize_text_for_manager", fake_recognize)
    monkeypatch.setattr(BotCustomerRequisitesApiService, "apply_action_for_manager", fake_action)
    app.dependency_overrides[get_session] = fake_session
    app.dependency_overrides[get_system_tenant_scope] = lambda: TEST_TENANT_SCOPE
    try:
        recognized = await _request(
            "/api/internal/bot/v1/customers/requisites/recognize-text",
            token="expected-token",
            method="POST",
            json={
                "telegram_id": 123456,
                "text": "ООО Тест УНП 123456789 банковские реквизиты",
                "telegram_chat_id": -100,
                "telegram_message_id": 55,
            },
        )
        action = await _request(
            "/api/internal/bot/v1/customers/requisites/12/action",
            token="expected-token",
            method="POST",
            json={"telegram_id": 123456, "action": "create"},
        )
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_system_tenant_scope, None)

    assert recognized.status_code == 200
    assert recognized.json()["raw_text"] == "private raw OCR text"
    assert "local_file_url" not in recognized.json()
    assert action.status_code == 200
    assert action.json()["customer"]["id"] == 7
    assert action.json()["changed"] is True


async def test_internal_bot_requisites_file_enforces_size_before_service(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")
    monkeypatch.setattr(
        "routers.internal_bot_requisites.CustomerRequisitesRecognitionService.MAX_FILE_SIZE_BYTES",
        4,
    )
    recognize = AsyncMock()

    async def fake_session():
        yield object()

    monkeypatch.setattr(BotCustomerRequisitesApiService, "recognize_file_for_manager", recognize)
    app.dependency_overrides[get_session] = fake_session
    app.dependency_overrides[get_system_tenant_scope] = lambda: TEST_TENANT_SCOPE
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/internal/bot/v1/customers/requisites/recognize-file",
                headers={"Authorization": "Bearer expected-token"},
                data={"telegram_id": "123456"},
                files={"file": ("large.pdf", b"12345", "application/pdf")},
            )
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_system_tenant_scope, None)

    assert response.status_code == 413
    recognize.assert_not_called()


async def test_internal_bot_requisites_file_forwards_docx_to_service(monkeypatch):
    monkeypatch.setattr(settings, "BOT_API_TOKEN", "expected-token")
    recognition = {
        "id": 12,
        "revision": "0123456789abcdef",
        "status": "recognized",
        "source": "telegram",
        "extracted": {"name": "ООО Тест", "inn": "123456789"},
        "validation_flags": {},
        "duplicate_customer": None,
        "confirmed_customer_id": None,
        "confirmed_action": None,
        "created_at": "2026-07-17T12:00:00",
    }

    async def fake_recognize(_session, **kwargs):
        assert kwargs["filename"] == "requisites.docx"
        assert kwargs["mime_type"] == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        assert kwargs["content"] == b"docx-bytes"
        return recognition

    async def fake_session():
        yield object()

    monkeypatch.setattr(
        BotCustomerRequisitesApiService,
        "recognize_file_for_manager",
        fake_recognize,
    )
    app.dependency_overrides[get_session] = fake_session
    app.dependency_overrides[get_system_tenant_scope] = lambda: TEST_TENANT_SCOPE
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/internal/bot/v1/customers/requisites/recognize-file",
                headers={"Authorization": "Bearer expected-token"},
                data={"telegram_id": "123456"},
                files={
                    "file": (
                        "requisites.docx",
                        b"docx-bytes",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
            )
    finally:
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_system_tenant_scope, None)

    assert response.status_code == 200
    assert response.json()["extracted"]["inn"] == "123456789"
