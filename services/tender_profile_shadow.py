"""Measure company rules on the exact opportunities seen by the live importer.

A sample is one source match, not a unique procurement. Pages repeat every
sweep. Count a single first-to-terminal sweep at one settings version. Never
infer open status from an upstream rejection: eligibility mixes availability
and AI decisions, so these rows are reported separately.
"""

import asyncio
import logging
from collections import Counter
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from models.tenancy import TenantScope
from schemas_tender_search import TenderSearchProfile
from services.tender_module_service import TenderModuleService
from services.tender_profile_preview import match_publication_signals, publication_signals

logger = logging.getLogger(__name__)


def _company_state(tender: dict, profiles: list[TenderSearchProfile]) -> str:
    title = tender.get("title")
    signals = publication_signals(title[:1000] if isinstance(title, str) else "", tender, active_lots_only=True)
    state = "excluded"
    for profile in profiles:
        result, _ = match_publication_signals(signals, profile)
        if result.state == "match":
            return "match"
        if result.state == "review":
            state = "review"
    return state


def _compare(decisions: list[tuple[dict, bool]], profiles: list[TenderSearchProfile], now: datetime) -> Counter:
    counts = Counter()
    for item, accepted in decisions:
        tender = item["tender"]
        deadline = tender.get("deadline_at")
        if deadline and (tender.get("deadline_kind") or "submission") == "submission":
            # The importer has already validated this timestamp and its offset.
            if datetime.fromisoformat(deadline.strip().replace("Z", "+00:00")) < now:
                counts["expired"] += 1
                continue
        if not (tender.get("title") or tender.get("lots")):
            counts["no_content"] += 1
            continue
        if accepted:
            cohort = "accepted"
        elif item["eligible"]:
            cohort = "declined"
        elif item["relevance_status"] == "rejected":
            cohort = "rejected"
        else:
            cohort = "ineligible"
        state = _company_state(tender, profiles)
        counts[f"{cohort}_{state}"] += 1
    return counts


async def observe_page(
    session: AsyncSession, scope: TenantScope, decisions: list[tuple[dict, bool]], *,
    now: datetime, total: int, first: bool, terminal: bool,
) -> None:
    if scope.demo_read_only or not scope.is_system or not scope.is_canonical_storefront:
        return
    if total > 100:
        logger.warning("TENDER_PROFILE_SHADOW oversized rows=%d", total)
        return
    async with session.begin():
        settings = await TenderModuleService.get(session, scope.tenant_id)
    if not settings.entitled or not settings.enabled or not settings.profiles:
        logger.info("TENDER_PROFILE_SHADOW inactive rows=%d", total)
        return
    # Keep both the event loop and the DB connection free during classification.
    counts = await asyncio.to_thread(_compare, decisions, settings.profiles, now)
    async with session.begin():
        current = await TenderModuleService.get(session, scope.tenant_id)
    if current.version != settings.version or not current.enabled or not current.entitled:
        logger.info("TENDER_PROFILE_SHADOW settings_changed rows=%d", total)
        return
    logger.info(
        "TENDER_PROFILE_SHADOW first=%d terminal=%d version=%d profiles=%d rows=%d "
        "missing_identity=%d no_content=%d expired=%d "
        "accepted_match=%d accepted_review=%d accepted_excluded=%d "
        "declined_match=%d declined_review=%d declined_excluded=%d "
        "rejected_match=%d rejected_review=%d rejected_excluded=%d "
        "ineligible_match=%d ineligible_review=%d ineligible_excluded=%d",
        first, terminal, settings.version, len(settings.profiles), total,
        total - len(decisions), counts["no_content"], counts["expired"],
        counts["accepted_match"], counts["accepted_review"], counts["accepted_excluded"],
        counts["declined_match"], counts["declined_review"], counts["declined_excluded"],
        counts["rejected_match"], counts["rejected_review"], counts["rejected_excluded"],
        counts["ineligible_match"], counts["ineligible_review"], counts["ineligible_excluded"],
    )
