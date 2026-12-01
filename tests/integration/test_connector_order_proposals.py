"""Proposal editing through the real MCP registry and shared order commands."""

import asyncio
from datetime import datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import func, select

from core.command_actor import CommandActor
from models import (
    CommandAuditEvent, Customer, DocumentLegalEntity, GlobalConfig, InstallationEstimateRevision, Order,
    OrderDocument, OrderProductLink, OrderProposal, OrderServiceLink, Payment, Product, StaffUser,
    Storefront, Tenant, TenantOffer,
)
from models.tenancy import TenantScope
from services.connector_mcp_tools import TOOLS, execute_tool
from services.connector_order_proposals import ConnectorProposalConflict
from services.connector_sales_order import execute_sales_order_tool
from services.connector_sales_pricing import ConnectorSalesPricingService
from services.order_proposal_command_service import OrderProposalCommandService
from tests.integration.test_connector_sales_order import setup as sales_setup


async def tool(db, actor, tool_name, **args):
    return await execute_tool(db, actor, TOOLS[tool_name], args)


async def view(db, actor, order_id, proposal_id=None):
    return await tool(db, actor, "get_order_proposals", order_id=order_id, proposal_id=proposal_id)


def versioned(state, *, detail=False, key=None):
    args = {
        "order_id": state["order_id"],
        "expected_proposals_version": state["proposals_version"],
    }
    if detail:
        args["proposal_id"] = state["proposal"]["id"]
        args["expected_proposal_version"] = state["proposal"]["proposal_version"]
    if key is not None:
        args["idempotency_key"] = f"proposal-test-{key}"
    return args


async def seed(db, tenant_scope, *, workflow="sales_installation", status="negotiation", service_type=None):
    customer = Customer(tenant_id=1, name="Тестовый клиент", phone="")
    user = StaffUser(display_name="Коммерческий менеджер", username="proposal-editor", primary_role="manager")
    db.add_all([customer, user])
    await db.flush()
    order = Order(
        tenant_id=1, storefront_id=1, customer_id=customer.id, status=status,
        workflow_type=workflow, technical_meta={"service_type": service_type} if service_type else {},
        auto_execution_on_payment=True, auto_close_on_payment=True, proposal_sent_at=datetime(2026, 11, 20),
    )
    db.add(order)
    await db.flush()
    main = OrderProposal(order_id=order.id, name="Согласование", is_selected=True)
    other = OrderProposal(order_id=order.id, name="Запасной вариант", sort_order=10)
    db.add_all([main, other])
    await db.flush()
    db.add_all([
        OrderProductLink(order_id=order.id, proposal_id=main.id, title_snapshot="Аппарат", quantity=2, price=800),
        OrderServiceLink(order_id=order.id, proposal_id=other.id, title="Другая услуга", quantity=1, price=50),
        Payment(order_id=order.id, amount=300, type="prepayment"),
    ])
    await db.commit()
    return CommandActor(user.id, user.username, tenant_scope, "chatgpt"), order, main, other


@pytest.mark.asyncio
@pytest.mark.parametrize(("workflow", "service_type"), [
    ("sales", None),
    ("sales_installation", "turnkey"),
    ("service_work", "install_only"),
    ("service_work", "pre_install"),
    ("service_work", "dismantling"),
    ("service_work", None),
    ("repair", "repair"),
    ("maintenance", "maintenance"),
])
async def test_negotiation_workflows_accept_explicit_service_lines(db, tenant_scope, workflow, service_type):
    actor, order, main, _ = await seed(db, tenant_scope, workflow=workflow, service_type=service_type)
    state = await view(db, actor, order.id, main.id)
    assert state["service_type"] == service_type
    assert state["workflow_type"] == workflow
    assert state["proposal"]["actions"]["edit_lines"]["allowed"] is True
    result = await tool(
        db, actor, "edit_order_proposal_lines", **versioned(state, detail=True, key="add"),
        changes=[{
            "action": "add_service", "title": "Монтаж оборудования клиента", "quantity": 1,
            "price": "120.50", "unit": "компл.",
        }],
    )
    assert Decimal(result["result"]["total_byn"]) == Decimal("1720.50")
    readback = await view(db, actor, order.id, main.id)
    assert len(readback["proposal"]["products"]) == 1
    assert readback["proposal"]["services"][0]["unit"] == "компл."


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "reason"), [
    ("new_lead", "переговоры"), ("execution", "в исполнении"), ("closed", "для просмотра"),
])
async def test_order_stages_block_writes_with_current_versions(db, tenant_scope, status, reason):
    actor, order, main, _ = await seed(db, tenant_scope, status=status)
    state = await view(db, actor, order.id, main.id)
    assert reason in state["create"]["reason"]
    assert all(not availability["allowed"] for availability in state["proposal"]["actions"].values())
    with pytest.raises(ConnectorProposalConflict, match=reason) as exc:
        await tool(db, actor, "create_order_proposal", **versioned(state, key="create"))
    assert exc.value.details["proposals_version"] == state["proposals_version"]
    assert await db.scalar(select(func.count()).select_from(CommandAuditEvent)) == 0


@pytest.mark.asyncio
async def test_edit_mixed_sale_preserves_other_prices_variants_and_frozen_discount(db, tmp_path):
    actor, data, product, _, _ = await sales_setup(db, tmp_path)
    db.add(GlobalConfig(key="install_discount", value="100"))
    await db.commit()
    option = await ConnectorSalesPricingService.price_option(
        db, actor, product_id=product.id, installation=data.installation,
    )
    data.expected_calculation_fingerprint = option.calculation_fingerprint
    saved = (await execute_sales_order_tool(db, actor, "save_sales_order", data))["result"]
    alternate = OrderProposal(order_id=saved.order_id, name="Альтернатива", sort_order=10)
    db.add(alternate)
    await db.flush()
    extra_product = OrderProductLink(
        order_id=saved.order_id, proposal_id=saved.proposal_id, title_snapshot="Материал",
        client_description="Его цена согласована ранее", quantity=3, price=57, cost=23,
    )
    other_product = OrderProductLink(
        order_id=saved.order_id, proposal_id=alternate.id, title_snapshot="Другой кондиционер",
        quantity=4, price=1000,
    )
    db.add_all([extra_product, other_product])
    await db.commit()
    extra_product_before = extra_product.model_dump()
    other_product_before = other_product.model_dump()
    before = await view(db, actor, saved.order_id, saved.proposal_id)
    products = before["proposal"]["products"]
    equipment = next(line for line in products if line["product_id"] == product.id)
    frozen = before["proposal"]["services"][0]
    revision = await db.get(InstallationEstimateRevision, frozen["installation_estimate_revision_id"])
    snapshot = revision.snapshot
    assert snapshot["result"]["discount"] == "100.00"

    changes = [
        {"action": "update_product", "line_id": equipment["id"], "price": 1403},
        {"action": "add_service", "title": "Монтаж оборудования клиента", "quantity": 1, "unit": "компл.",
         "description": "Собственный кондиционер клиента", "price": "150.50"},
    ]
    args = versioned(before, detail=True)
    preview = await tool(db, actor, "preview_order_proposal_lines", **args, changes=changes)
    assert preview["changes"][0]["price_source"] == "negotiated"
    assert Decimal(preview["previous_total_byn"]) == Decimal("2151.75")
    assert Decimal(preview["total_byn"]) == Decimal("2205.25")
    with pytest.raises(ConnectorProposalConflict) as exc:
        await tool(db, actor, "edit_order_proposal_lines", **args, changes=changes,
                   idempotency_key="needs-price-preview")
    assert exc.value.code == "preview_required"
    applied = await tool(
        db, actor, "edit_order_proposal_lines", **args, changes=changes,
        idempotency_key="mixed-proposal-change", expected_preview_fingerprint=preview["preview_fingerprint"],
    )
    assert Decimal(applied["result"]["total_byn"]) == Decimal("2205.25")
    assert applied["result"]["selected_proposal_id"] == saved.proposal_id
    after = await view(db, actor, saved.order_id, saved.proposal_id)
    assert after["proposal"]["services"][0] == frozen
    await db.refresh(revision)
    assert revision.snapshot == snapshot
    await db.refresh(extra_product)
    await db.refresh(other_product)
    assert extra_product.model_dump() == extra_product_before
    assert other_product.model_dump() == other_product_before

    with pytest.raises(ConnectorProposalConflict, match="подтверждённой сметой"):
        await tool(db, actor, "edit_order_proposal_lines", **versioned(after, detail=True, key="frozen"),
                   changes=[{"action": "delete_service", "line_id": frozen["id"]}])
    # This proposal needs its one sold unit to preserve the existing tariff claim.
    # The guard runs after applying both parts of the patch, which must roll back together.
    with pytest.raises(ConnectorProposalConflict, match="equipment exceeds"):
        await tool(db, actor, "edit_order_proposal_lines", **versioned(after, detail=True, key="atomic"),
                   changes=[{"action": "delete_product", "line_id": equipment["id"]}, changes[1]])
    assert await view(db, actor, saved.order_id, saved.proposal_id) == after


@pytest.mark.asyncio
async def test_proposal_lifecycle_receipts_are_exact_without_payment_or_document_side_effects(db, tenant_scope):
    actor, order, main, other = await seed(db, tenant_scope)
    main.status = "sent"
    await db.commit()
    initial = await view(db, actor, order.id, main.id)
    assert initial["proposal"]["actions"]["duplicate"]["allowed"]
    assert not initial["proposal"]["actions"]["edit_lines"]["allowed"]
    assert initial["proposal"]["archive_selects_proposal_id"] == other.id
    calls = [
        ("duplicate_order_proposal", {**versioned(initial, detail=True, key="duplicate"), "name": "Копия"}),
    ]
    outcomes = [await tool(db, actor, calls[0][0], **calls[0][1])]
    duplicated = outcomes[0]["result"]
    assert duplicated["proposal_status"] == "draft" and Decimal(duplicated["total_byn"]) == 1600
    assert duplicated["selected_proposal_id"] == main.id

    calls.append(("create_order_proposal", {
        **versioned(duplicated, key="create-empty"), "name": "Ещё один вариант",
    }))
    outcomes.append(await tool(db, actor, calls[-1][0], **calls[-1][1]))
    assert Decimal(outcomes[-1]["result"]["total_byn"]) == 0

    calls.append(("rename_order_proposal", {
        **versioned(outcomes[-1]["result"], key="rename"), "proposal_id": other.id, "name": "Услуги",
    }))
    outcomes.append(await tool(db, actor, calls[-1][0], **calls[-1][1]))
    calls.append(("select_order_proposal", {
        **versioned(outcomes[-1]["result"], key="select"), "proposal_id": other.id,
    }))
    outcomes.append(await tool(db, actor, calls[-1][0], **calls[-1][1]))
    assert outcomes[-1]["result"]["selected_proposal_id"] == other.id
    await db.refresh(order)
    assert order.status == "negotiation" and not order.is_paid and order.balance_due == 0

    calls.append(("archive_order_proposal", {
        **versioned(outcomes[-1]["result"], key="archive"), "proposal_id": other.id,
    }))
    outcomes.append(await tool(db, actor, calls[-1][0], **calls[-1][1]))
    assert outcomes[-1]["result"]["selected_proposal_id"] == main.id
    for (name, args), outcome in zip(calls, outcomes, strict=True):
        replay = await tool(db, actor, name, **args)
        assert replay == {**outcome, "replayed": True}
    await db.refresh(order)
    assert order.status == "negotiation" and order.proposal_sent_at == datetime(2026, 11, 20)
    assert await db.scalar(select(func.count()).select_from(Payment)) == 1
    assert await db.scalar(select(func.count()).select_from(OrderDocument)) == 0
    assert await db.scalar(select(func.count()).select_from(OrderProposal)) == 4
    assert await db.scalar(select(func.count()).select_from(CommandAuditEvent)) == 5


@pytest.mark.asyncio
async def test_equipment_and_service_edits_work_without_mixing_compositions(db, tenant_scope):
    actor, order, main, other = await seed(db, tenant_scope)
    product = Product(title="Оборудование", slug="same-product-different-lines", is_published=True, price=800)
    db.add(product)
    await db.commit()
    before = await view(db, actor, order.id, main.id)
    original_id = before["proposal"]["products"][0]["id"]
    await tool(db, actor, "edit_order_proposal_lines", **versioned(before, detail=True, key="gear-lines"), changes=[
        {"action": "delete_product", "line_id": original_id},
        {"action": "add_product", "product_id": product.id, "quantity": 2, "price": 601},
        {"action": "add_product", "product_id": product.id, "quantity": 1, "price": 602},
    ])
    after = await view(db, actor, order.id, main.id)
    equipment = after["proposal"]["products"]
    assert len({line["id"] for line in equipment}) == 2
    assert {Decimal(line["price_byn"]) for line in equipment} == {601, 602}
    assert sum(line["quantity"] for line in equipment) == 3
    assert not after["proposal"]["services"]
    services = await view(db, actor, order.id, other.id)
    line = services["proposal"]["services"][0]
    removed = await tool(
        db, actor, "edit_order_proposal_lines", **versioned(services, detail=True, key="only-services"), changes=[
            {"action": "delete_service", "line_id": line["id"]},
            {"action": "add_service", "title": "Смета диагностики", "price": 75, "unit": "час", "quantity": 2},
        ],
    )
    services = await view(db, actor, order.id, other.id)
    line = services["proposal"]["services"][0]
    updated = await tool(
        db, actor, "edit_order_proposal_lines", **versioned(services, detail=True, key="service-text"), changes=[
            {"action": "update_service", "line_id": line["id"], "description": "Проверка давления"},
        ],
    )
    assert Decimal(removed["result"]["total_byn"]) == Decimal(updated["result"]["total_byn"]) == 150
    services = await view(db, actor, order.id, other.id)
    line = services["proposal"]["services"][0]
    assert line["description"] == "Проверка давления" and line["unit"] == "час"
    assert not services["proposal"]["products"]
    assert (await view(db, actor, order.id, main.id))["proposal"] == after["proposal"]


@pytest.mark.asyncio
async def test_first_explicit_proposal_adopts_old_unassigned_lines(db, tenant_scope):
    actor, _, _, _ = await seed(db, tenant_scope)
    order = Order(tenant_id=1, storefront_id=1, status="negotiation", workflow_type="repair")
    db.add(order)
    await db.flush()
    legacy = OrderServiceLink(order_id=order.id, title="Согласованный ремонт", quantity=1, price=81)
    db.add(legacy)
    await db.commit()
    initial = await view(db, actor, order.id)
    assert initial["proposals"] == [] and legacy.proposal_id is None
    result = await tool(db, actor, "create_order_proposal", **versioned(initial, key="first-legacy"))
    assert result["result"]["selected_proposal_id"] == result["result"]["proposal_id"]
    after = await view(db, actor, order.id, result["result"]["proposal_id"])
    assert after["proposal"]["services"][0]["id"] == legacy.id
    assert Decimal(after["proposal"]["total_byn"]) == 81


@pytest.mark.asyncio
async def test_catalog_price_fingerprint_rejects_drift_then_preserves_other_lines(db, tenant_scope):
    actor, order, main, _ = await seed(db, tenant_scope)
    product = Product(title="Каталожный товар", slug="proposal-catalog-choice", is_published=True, price=1100)
    db.add(product)
    await db.flush()
    link = OrderProductLink(order_id=order.id, proposal_id=main.id, product_id=product.id, quantity=1, price=950)
    db.add(link)
    await db.commit()
    before = await view(db, actor, order.id, main.id)
    changes = [{"action": "update_product", "line_id": link.id, "use_catalog_price": True}]
    args = versioned(before, detail=True)
    draft = await tool(db, actor, "preview_order_proposal_lines", **args, changes=changes)
    assert draft["changes"][0]["price_source"] == "shared_product"
    assert Decimal(draft["changes"][0]["after"]["price_byn"]) == 1100
    product.price = 1200
    await db.commit()
    with pytest.raises(ConnectorProposalConflict) as exc:
        await tool(db, actor, "edit_order_proposal_lines", **args, changes=changes,
                   expected_preview_fingerprint=draft["preview_fingerprint"], idempotency_key="repricing-old-preview")
    assert exc.value.code == "preview_required"
    current = await tool(db, actor, "preview_order_proposal_lines", **args, changes=changes)
    receipt = await tool(db, actor, "edit_order_proposal_lines", **args, changes=changes,
                         idempotency_key="repricing-visible-catalog", expected_preview_fingerprint=current["preview_fingerprint"])
    assert Decimal(receipt["result"]["total_byn"]) == 2800


@pytest.mark.asyncio
async def test_foreign_orders_variants_lines_and_catalog_are_rejected(db, tenant_scope):
    actor, order, main, other = await seed(db, tenant_scope)
    tenant = Tenant(slug="proposal-isolated", display_name="Другая компания")
    db.add(tenant)
    await db.flush()
    site = Storefront(tenant_id=tenant.id, slug="isolated", display_name="Другая витрина", status="active")
    db.add(site)
    await db.flush()
    outside = Order(tenant_id=tenant.id, storefront_id=site.id, status="negotiation")
    db.add(outside)
    await db.flush()
    outsider_variant = OrderProposal(order_id=outside.id, name="Private", is_selected=True)
    master_product = Product(title="Только основной каталог", slug="proposal-catalog-private", is_published=True, price=800)
    db.add_all([outsider_variant, master_product])
    await db.commit()
    for order_id, proposal_id in ((outside.id, None), (order.id, outsider_variant.id)):
        with pytest.raises(HTTPException) as exc:
            await view(db, actor, order_id, proposal_id)
        assert exc.value.status_code == 404
    state = await view(db, actor, order.id, main.id)
    other_line = await db.scalar(select(OrderServiceLink.id).where(OrderServiceLink.proposal_id == other.id))
    with pytest.raises(HTTPException) as exc:
        await tool(db, actor, "edit_order_proposal_lines", **versioned(state, detail=True, key="foreign-line"),
                   changes=[{"action": "delete_service", "line_id": other_line}])
    assert exc.value.status_code == 404
    outside_actor = CommandActor(actor.staff_user_id, actor.username, TenantScope(tenant.id, site.id), "chatgpt")
    outside_state = await view(db, outside_actor, outside.id, outsider_variant.id)
    add_catalog = {
        **versioned(outside_state, detail=True),
        "changes": [{"action": "add_product", "product_id": master_product.id, "quantity": 1, "use_catalog_price": True}],
    }
    with pytest.raises(HTTPException) as exc:
        await tool(db, outside_actor, "preview_order_proposal_lines", **add_catalog)
    assert exc.value.status_code == 404
    db.add(TenantOffer(
        storefront_id=site.id, tenant_id=tenant.id, product_id=master_product.id, price=1300,
        is_published=True, created_by_username=actor.username, updated_by_username=actor.username,
    ))
    await db.commit()
    preview = await tool(db, outside_actor, "preview_order_proposal_lines", **add_catalog)
    assert preview["changes"][0]["price_source"] == "tenant_offer"
    assert Decimal(preview["total_byn"]) == 1300


@pytest.mark.asyncio
async def test_signed_basis_protects_agreed_variant_and_routes_to_amendment(db, tenant_scope):
    actor, order, main, other = await seed(db, tenant_scope)
    issuer = DocumentLegalEntity(tenant_id=1, slug="signed-issuer", display_name="Продавец", legal_name="ООО Продавец")
    db.add(issuer)
    await db.flush()
    signed = OrderDocument(
        order_id=order.id, tenant_id=1, proposal_id=main.id, doc_type="contract",
        legal_entity_id=issuer.id, status="signed", number="Д-7", internal_reference="signed-amendment-test-contract",
        render_snapshot={"values": {"totals.amount": "1600.00", "totals.currency": "BYN"}},
    )
    db.add(signed)
    await db.commit()
    state = await view(db, actor, order.id, main.id)
    assert "допсоглашение" in state["proposal"]["actions"]["edit_lines"]["reason"]
    with pytest.raises(ConnectorProposalConflict) as exc:
        await tool(db, actor, "select_order_proposal", **versioned(state, key="signed"), proposal_id=other.id)
    assert exc.value.details["next_step"] == "list_contract_amendment_bases"
    bases = await tool(db, actor, "list_contract_amendment_bases", order_id=order.id)
    assert [item["document_id"] for item in bases["items"]] == [signed.id]
    alternate = await view(db, actor, order.id, other.id)
    assert alternate["proposal"]["actions"]["edit_lines"]["allowed"]
    await db.refresh(signed)
    assert signed.status == "signed"


@pytest.mark.asyncio
async def test_concurrent_manager_selection_invalidates_expected_proposals_version(db_engine, tenant_scope):
    async with AsyncSession(db_engine, expire_on_commit=False) as setup:
        actor, order, main, other = await seed(setup, tenant_scope)
        before = await view(setup, actor, order.id, main.id)
    async with AsyncSession(db_engine, expire_on_commit=False) as manager, AsyncSession(
        db_engine, expire_on_commit=False,
    ) as connector:
        async with manager.begin():
            await OrderProposalCommandService.select_order_proposal(
                manager, order.id, other.id, tenant_scope=tenant_scope,
            )
            pending = asyncio.create_task(tool(
                connector, actor, "edit_order_proposal_lines",
                **versioned(before, detail=True, key="manager-race"), changes=[{
                    "action": "add_service", "title": "Дополнительная работа", "unit": "шт.", "quantity": 1, "price": 30,
                }],
            ))
            await asyncio.sleep(0)
        with pytest.raises(ConnectorProposalConflict) as exc:
            await asyncio.wait_for(pending, timeout=5)
        assert exc.value.code == "version_conflict"
        assert exc.value.details["selected_proposal_id"] == other.id
        assert exc.value.details["proposal_version"] == before["proposal"]["proposal_version"]


@pytest.mark.asyncio
async def test_duplicate_replays_after_commit_acknowledgement_is_lost(db_engine, tenant_scope, monkeypatch):
    async with AsyncSession(db_engine, expire_on_commit=False) as first:
        actor, order, main, _ = await seed(first, tenant_scope)
        before = await view(first, actor, order.id, main.id)
        args = versioned(before, detail=True, key="lost-ack")
        original_commit = first.commit

        async def committed_but_timed_out():
            await original_commit()
            raise TimeoutError("commit response was lost")

        monkeypatch.setattr(first, "commit", committed_but_timed_out)
        with pytest.raises(TimeoutError):
            await tool(first, actor, "duplicate_order_proposal", **args)
    async with AsyncSession(db_engine, expire_on_commit=False) as retry:
        replay = await tool(retry, actor, "duplicate_order_proposal", **args)
        assert replay["replayed"]
        assert replay["result"]["proposal_id"] != main.id
        assert await retry.scalar(select(func.count()).select_from(OrderProposal)) == 3
        assert await retry.scalar(select(func.count()).select_from(CommandAuditEvent)) == 1
