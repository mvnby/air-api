import logging
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import AsyncMock

from sqlmodel import select

from models import BelzakupkiImportCheckpoint, IntegrationOutboxEvent, Order, TenantTenderModule
from schemas_tender_search import TenderModuleSettings, TenderSearchProfile
from services import tender_profile_shadow as shadow
from services.belzakupki_import_service import BelzakupkiImportService

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
PROFILE = TenderSearchProfile(
    name="Private criteria", included_directions=["air_conditioning"],
    excluded_directions=["ventilation"], mode="strict",
)


def opportunity(number, title="Поставка кондиционеров", *, status="confirmed", eligible=True):
    return {
        "id": number, "profile": {"id": 1, "name": "Private provider profile"},
        "eligible": eligible, "relevance_status": status, "updated_at": NOW.isoformat(),
        "tender": {
            "source": "goszakupki_by", "external_id": str(number), "title": title,
            "lots": [{"number": "1", "name": title}], "lot_inventory_complete": True,
        },
    }


async def enable(db, *profiles):
    db.add(TenantTenderModule(
        tenant_id=1, enabled=True, entitled=True, version=7,
        profiles=[profile.model_dump(mode="json") for profile in profiles],
    ))
    await db.commit()


async def ingest(db, scope, rows, cursor=None, next_cursor=None):
    return await BelzakupkiImportService.import_page(
        db, tenant_scope=scope, now=NOW, cursor_before=cursor,
        page={"items": rows, "has_more": next_cursor is not None, "next_cursor": next_cursor},
    )


def observations(caplog):
    return [record.getMessage() for record in caplog.records if "TENDER_PROFILE_SHADOW" in record.getMessage()]


async def test_live_decisions_compared_after_commit_without_changing_import(db, tenant_scope, caplog):
    caplog.set_level(logging.INFO)
    await enable(db, PROFILE)
    rows = [
        opportunity(1), opportunity(2, "Монтаж вентиляции"), opportunity(3, "Private title"),
        opportunity(4, status="rules_only"), opportunity(5, status="rejected", eligible=False),
        opportunity(6, eligible=False), opportunity(7, eligible=False), opportunity(8, eligible=False),
    ]
    rows[0]["tender"].update(deadline_kind="delivery", deadline_at="2026-01-01T00:00:00Z")
    rows[5]["tender"]["deadline_at"] = "2026-01-01T00:00:00Z"
    rows[6]["tender"]["external_id"] = ""
    rows[7]["tender"].update(title="", lots=[])
    result = await ingest(db, tenant_scope, rows, next_cursor="private-cursor")
    assert result.created == result.accepted == 3
    assert len((await db.scalars(select(Order))).all()) == 3
    assert len((await db.scalars(select(IntegrationOutboxEvent))).all()) == 3
    assert observations(caplog) == [
        "TENDER_PROFILE_SHADOW first=1 terminal=0 version=7 profiles=1 rows=8 "
        "missing_identity=1 no_content=1 expired=1 "
        "accepted_match=1 accepted_review=1 accepted_excluded=1 "
        "declined_match=1 declined_review=0 declined_excluded=0 "
        "rejected_match=1 rejected_review=0 rejected_excluded=0 "
        "ineligible_match=0 ineligible_review=0 ineligible_excluded=0"
    ]
    await db.rollback()
    assert (await ingest(db, tenant_scope, rows)).stale
    assert len(observations(caplog)) == 1


async def test_comparison_error_does_not_retry_committed_page(db, tenant_scope, caplog, monkeypatch):
    caplog.set_level(logging.INFO)
    await enable(db, PROFILE)

    def fail(*args):
        raise RuntimeError("private tender data")

    monkeypatch.setattr(shadow, "_compare", fail)
    assert (await ingest(db, tenant_scope, [opportunity(1)], next_cursor="saved")).created == 1
    assert (await db.scalar(select(BelzakupkiImportCheckpoint.cursor))) == "saved"
    assert observations(caplog) == ["TENDER_PROFILE_SHADOW failed rows=1"]
    assert "private tender data" not in caplog.text


async def test_only_enabled_canonical_scope_and_stable_settings(db, tenant_scope, caplog, monkeypatch):
    caplog.set_level(logging.INFO)
    settings = TenderModuleSettings(enabled=True, entitled=True, version=4, profiles=[PROFILE])
    get = AsyncMock(side_effect=[
        settings.model_copy(update={"enabled": False}), settings.model_copy(update={"entitled": False}),
        settings.model_copy(update={"profiles": []}), settings, settings.model_copy(update={"version": 5}),
    ])
    monkeypatch.setattr(shadow.TenderModuleService, "get", get)

    async def observe(scope):
        await shadow.observe_page(db, scope, [(opportunity(1), True)], now=NOW, total=1, first=True, terminal=True)

    for override in ({"demo_read_only": True}, {"is_system": False}, {"is_canonical_storefront": False}):
        await observe(replace(tenant_scope, **override))
    get.assert_not_called()
    for _ in range(4):
        await observe(tenant_scope)
    assert all(call.args[1] == tenant_scope.tenant_id for call in get.await_args_list)
    assert observations(caplog) == ["TENDER_PROFILE_SHADOW inactive rows=1"] * 3 + [
        "TENDER_PROFILE_SHADOW settings_changed rows=1"
    ]


def test_company_union_keeps_lot_boundaries_and_skips_cancelled_lots():
    row = opportunity(1, "Монтаж вентиляции")
    ventilation = TenderSearchProfile(name="Ventilation", included_directions=["ventilation"])
    assert shadow._company_state(row["tender"], [PROFILE, ventilation]) == "match"
    row["tender"]["lots"][0]["status"] = "Отменён"
    assert shadow._company_state(row["tender"], [PROFILE, ventilation]) == "excluded"
    row["tender"]["lots"] = [
        {"number": "1", "name": "Поставка кондиционеров"},
        {"number": "2", "name": "Монтаж кондиционеров"},
    ]
    combined = PROFILE.model_copy(update={"activity_combinations": [["supply", "installation"]]})
    assert shadow._company_state(row["tender"], [combined]) == "review"


async def test_three_page_feed_replay_reports_samples_not_new_orders(db, tenant_scope, caplog):
    caplog.set_level(logging.INFO)
    await enable(db, PROFILE)
    rows = [opportunity(i, eligible=i <= 8) for i in range(1, 202)]
    for row in rows[8:139]:
        row["tender"]["deadline_at"] = "2026-12-01T00:00:00Z"
    for row in rows[139:173]:
        row.update(eligible=True, relevance_status="rules_only")
    for row in rows[173:189]:
        row.update(relevance_status="rejected")
    for run in range(2):
        results = [
            await ingest(db, tenant_scope, rows[:100], next_cursor="second"),
            await ingest(db, tenant_scope, rows[100:200], "second", "third"),
            await ingest(db, tenant_scope, rows[200:], "third"),
        ]
        assert sum(r.created for r in results) == (0 if run else 8)
        logs = observations(caplog)[-3:]
        assert len(logs) == 3
        assert "first=1 terminal=0" in logs[0] and "accepted_match=8" in logs[0]
        assert "first=0 terminal=0" in logs[1] and "expired=39" in logs[1]
        assert "declined_match=34" in logs[1] and "rejected_match=16" in logs[1]
        assert "first=0 terminal=1" in logs[2] and "ineligible_match=1" in logs[2]
    assert len((await db.scalars(select(IntegrationOutboxEvent))).all()) == 8
