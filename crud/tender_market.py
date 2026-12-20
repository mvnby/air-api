from datetime import datetime, timedelta

from sqlalchemy import and_, case, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from models import Customer, LeadSource, Order, TenderMarketCheckpoint, TenderMarketPublication
from models.leads_inbox import InboxTriageState
from models.tenancy import TenantScope
from services.tenant_entity_access_service import TenantEntityAccessService


def _source_priority(publication):
    return case(
        (publication.source.in_(("goszakupki_by", "butb_by")), 0),
        (publication.source == "icetrade_by", 1),
        else_=2,
    )


def _in_window(publication, now: datetime, archive: bool):
    if archive:
        return and_(publication.deadline_at <= now, publication.deadline_at > now - timedelta(days=30))
    return and_(publication.active.is_(True), or_(publication.deadline_at.is_(None), publication.deadline_at > now))


def _with_current_gias_mirror(query, now: datetime, *, archive: bool = False):
    publication = TenderMarketPublication
    reference = aliased(publication)
    mirror = aliased(publication)
    mirror_id = (
        select(reference.id)
        .where(
            publication.source != "gias_by",
            publication.lot_snapshot["lot_inventory_complete"].as_boolean().is_not(True),
            reference.source == "gias_by",
            reference.canonical_url == publication.canonical_url,
            _in_window(reference, now, archive),
            reference.seen_generation == publication.seen_generation,
            reference.provider_updated_at >= publication.provider_updated_at,
            reference.lot_snapshot["lot_inventory_complete"].as_boolean().is_(True),
        )
        .order_by(reference.provider_updated_at.desc(), reference.id.desc())
        .limit(1)
        .correlate(publication)
        .scalar_subquery()
    )
    return query.outerjoin(mirror, mirror.id == mirror_id).add_columns(mirror)


class TenderMarketDAO:
    @staticmethod
    async def get(session: AsyncSession, publication_id: int) -> TenderMarketPublication | None:
        return await session.get(TenderMarketPublication, publication_id, populate_existing=True)

    @staticmethod
    async def for_matching(
        session: AsyncSession, publication_id: int, now: datetime,
    ) -> tuple[TenderMarketPublication, TenderMarketPublication | None] | None:
        query = select(TenderMarketPublication).where(TenderMarketPublication.id == publication_id)
        result = await session.execute(_with_current_gias_mirror(query, now).execution_options(populate_existing=True))
        return result.tuples().one_or_none()

    @staticmethod
    async def checkpoint(session: AsyncSession, *, lock: bool = False) -> TenderMarketCheckpoint:
        stmt = select(TenderMarketCheckpoint).where(TenderMarketCheckpoint.id == 1).execution_options(populate_existing=True)
        checkpoint = await session.scalar(stmt.with_for_update() if lock else stmt)
        if checkpoint is None:
            raise RuntimeError("Tender market checkpoint is unavailable")
        return checkpoint

    @staticmethod
    async def publications(session: AsyncSession, identities: list[tuple[str, str]]) -> list[TenderMarketPublication]:
        if not identities:
            return []
        rows = await session.scalars(select(TenderMarketPublication).where(
            tuple_(TenderMarketPublication.source, TenderMarketPublication.external_id).in_(identities),
        ))
        return list(rows)

    @staticmethod
    async def deactivate_unseen(session: AsyncSession, generation: int) -> None:
        await session.execute(update(TenderMarketPublication).where(
            TenderMarketPublication.active.is_(True), TenderMarketPublication.seen_generation < generation,
        ).values(active=False))

    @staticmethod
    async def crm_references(session: AsyncSession, scope: TenantScope, fingerprints: set[str], inbox_clause):
        provider = Order.technical_meta["belzakupki"]
        tender = provider["tender"]
        query = (select(
            Order.id, Order.source_fingerprint, inbox_clause.label("in_inbox"),
            provider["canonical_url"].as_string().label("canonical_url"),
            provider["canonical_conflicts"].label("canonical_conflicts"),
            provider["identity_conflicts"].label("identity_conflicts"),
            tender["source"].as_string().label("native_source"),
            tender["url"].as_string().label("native_url"),
            tender["canonical_url"].as_string().label("native_canonical_url"),
        ).select_from(Order).outerjoin(Customer, Customer.id == Order.customer_id)
            .outerjoin(InboxTriageState, and_(InboxTriageState.entity_kind == "order",
                InboxTriageState.entity_id == Order.id, InboxTriageState.tenant_id == scope.tenant_id,
                InboxTriageState.storefront_id == scope.storefront_id))
            .where(TenantEntityAccessService.order_clause(scope),
                   TenantEntityAccessService.order_customer_clause(scope),
                   Order.lead_source == LeadSource.BELZAKUPKI, Order.source_fingerprint.in_(fingerprints)))
        return (await session.execute(query)).all()

    @staticmethod
    async def candidates(
        session: AsyncSession, *, before_id: int | None, now: datetime, limit: int, archive: bool = False,
    ) -> list[tuple[TenderMarketPublication, TenderMarketPublication | None]]:
        publication = TenderMarketPublication
        alternative = aliased(publication)
        priority = _source_priority(publication)
        alternative_priority = _source_priority(alternative)
        better = and_(
            _in_window(alternative, now, archive),
            or_(alternative_priority < priority, and_(
                alternative_priority == priority, alternative.id > publication.id,
            )),
        )
        if archive:
            # A mirror may already carry an extension to the submission deadline.
            better = or_(better, _in_window(alternative, now, False))
        preferred = select(alternative.id).where(
            alternative.canonical_url == publication.canonical_url, better,
        ).correlate(publication)
        conditions = (
            _in_window(publication, now, archive),
            ~preferred.exists(),
        )
        query = select(publication).where(*conditions)
        if before_id is not None:
            query = query.where(publication.id < before_id)
        query = _with_current_gias_mirror(query.order_by(publication.id.desc()).limit(limit), now, archive=archive)
        return list((await session.execute(query)).tuples())
