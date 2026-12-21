"""Network and analysis steps run without holding order or evidence locks."""

import asyncio
from collections.abc import Awaitable, Callable
import hashlib

from core.database import async_session_maker
from models import Order
from models.tenancy import TenantScope, utc_now
from services.belzakupki_enrichment_service import BelzakupkiEnrichmentService
from services.tender_document_reader import MAX_ORIGINAL_BYTES, load_tender_document
from services.tender_original_evidence import TenderOriginalEvidence
from services.tender_qualification import qualify_tender_documents
from services.tender_source_reference import TenderReviewSource, source_for_manager_review
from services.tender_study_snapshot import Inventory, StudyResult, analysis_key, combine

READ_SECONDS = 80
ANALYZE_SECONDS = 40


class StudyError(Exception):
    """Fixed, safe explanation for the manager."""


async def _verify(
    review: TenderReviewSource, inventory: Inventory, prior: Inventory, skip: set[str],
) -> None:
    """Never use a saved copy to assert that a live publication is unchanged."""
    current = inventory.files
    for previous in prior.documents:
        if previous.sha256 and previous.id in current and previous.id not in skip:
            content, _, _ = await BelzakupkiEnrichmentService._download_document(
                review.detail, review.document_identity, previous.id, max_bytes=MAX_ORIGINAL_BYTES,
            )
            current[previous.id].sha256 = hashlib.sha256(content).hexdigest()


async def check_changes(order: Order, baseline: Inventory) -> Inventory:
    async with asyncio.timeout(READ_SECONDS):
        review = await source_for_manager_review(order)
        inventory = Inventory.resolve(review)
        await _verify(review, inventory, baseline, set())
        return inventory


async def study(
    order: Order, scope: TenantScope, selection: list[str], previous: StudyResult | None,
    progress: Callable[[int, bool], Awaitable[None]], *, force: bool,
) -> StudyResult:
    deadline = asyncio.get_running_loop().time() + READ_SECONDS
    async with asyncio.timeout_at(deadline):
        review = await source_for_manager_review(order)
        inventory = Inventory.resolve(review)
        current = inventory.files
        if not set(selection).issubset(current):
            raise StudyError("Перечень оригиналов изменился. Проверьте изменения и выберите файлы заново.")
        if previous:
            # Hash-only verification for the earlier batches. Never OCR or pay
            # again to fill in documents omitted by an eight-file selection.
            await _verify(review, inventory, previous.inventory, set(selection))
            if not inventory.complete and previous.inventory.files.keys() - current.keys():
                raise StudyError("Перечень неполный. Не удалось сверить предыдущие оригиналы.")

    evidence = TenderOriginalEvidence(len(selection))
    old = {file.document_id: file for file in previous.report.documents} if previous else {}
    for i, key in enumerate(selection, 1):
        try:
            async with asyncio.timeout_at(deadline), async_session_maker() as session:
                original = await load_tender_document(session, scope, order_id=order.id, document_id=key, review=review)
        except TimeoutError:
            evidence.add_timeout(key, current[key].name)
        else:
            current[key].sha256 = original.sha256
            if not (
                not force and original.origin == "source" and previous and key in previous.reusable(inventory)
                and previous.versions[key] == analysis_key()
                and (key in previous.analyzed_ids or key in previous.local_ids)
            ):
                evidence.add(original, current[key].name)
        await progress(i, False)

    if previous:
        replaced = set(selection) & old.keys()
        if any(
            file.document_id in replaced and old[file.document_id].status == "complete"
            and (file.status != "complete" or file.origin != "source")
            for file in evidence.documents
        ):
            raise StudyError("Обновить оригинал не удалось. Сохранён предыдущий разбор.")
    analysis = None
    if evidence.fragments:
        await progress(len(selection), True)
        analysis = await qualify_tender_documents(
            evidence.fragments, complete=(
                evidence.all_documents_complete and inventory.complete
                and len(evidence.documents) == len(inventory.documents)
            ),
            provider="deepseek", provider_timeout_seconds=ANALYZE_SECONDS,
        )
        if previous and analysis.extraction_status == "local_evidence_only" and any(
            key in old and key not in previous.local_ids and old[key].status == "complete"
            for key in {part.document_id for part in evidence.fragments}
        ):
            raise StudyError("ИИ не вернул новую сводку. Сохранён предыдущий разбор.")
    return combine(previous, inventory, evidence, analysis, selection, utc_now())
