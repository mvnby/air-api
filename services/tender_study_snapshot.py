"""Private, link-free inventory and citations for one verified publication."""

from datetime import datetime
import hashlib
import json

from pydantic import BaseModel, Field

from core.config import settings
from models import Order
from schemas_manager_tender_evidence import ManagerTenderEvidenceReport, TenderStudyFile
from schemas_tender_qualification import TenderQualificationResult
from services.belzakupki_canonical_identity import canonical_procurement_url
from services.belzakupki_enrichment_service import BelzakupkiEnrichmentService, _source_identity
from services.tender_document_inventory import complete_document_inventory
from services.tender_original_evidence import TenderOriginalEvidence
from services.tender_source_reference import TenderReviewSource


def _digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def source_key(order: Order) -> str:
    provider = order.technical_meta["belzakupki"]
    return _digest(*_source_identity(order), canonical_procurement_url(provider.get("canonical_url")))


def analysis_key() -> str:
    # Bump the relevant revision when changing extraction or qualification rules.
    return f"reader:2/qualification:1/deepseek:{settings.DEEPSEEK_MODEL}"


class Inventory(BaseModel):
    publication: str | None = None
    source_url: str | None = None
    documents: list[TenderStudyFile] = Field(default_factory=list)
    complete: bool = False

    @property
    def files(self) -> dict[str, TenderStudyFile]:
        return {file.id: file for file in self.documents}

    @classmethod
    def resolve(cls, review: TenderReviewSource) -> "Inventory":
        if review.warning:
            raise RuntimeError("Cannot verify source")
        url = canonical_procurement_url(review.documents_source_url or review.detail.get("source_url"))
        documents = []
        seen = set()
        for row in BelzakupkiEnrichmentService._documents(review.detail):
            key = str(row["id"])
            if not key.strip() or len(key) > 300 or key in seen:
                raise RuntimeError("Unusable document identity")
            seen.add(key)
            documents.append(TenderStudyFile(id=key, name=str(row.get("name") or "Оригинал")[:500]))
        return cls(
            publication=_digest(*review.document_identity, url), source_url=url, documents=documents,
            complete=complete_document_inventory(review.detail),
        )

    def compare(self, old: "Inventory") -> list[str]:
        before, now = old.files, self.files
        changes = []
        if old.publication and self.publication != old.publication:
            changes.append("Изменился источник оригиналов. Проверьте публикацию.")
        for key, file in now.items():
            previous = before.get(key)
            if previous is None:
                changes.append(f"Добавлен файл «{file.name}».")
            elif previous.sha256 and file.sha256 and previous.sha256 != file.sha256:
                changes.append(f"Заменён файл «{file.name}».")
            elif previous.name != file.name:
                changes.append(f"Переименован файл «{previous.name}» в «{file.name}».")
        if self.complete:
            changes.extend(f"Удалён файл «{file.name}»." for key, file in before.items() if key not in now)
        return changes


class StudyResult(BaseModel):
    """Report plus its own immutable manifest, independent of later checks."""

    inventory: Inventory
    report: ManagerTenderEvidenceReport
    checked_at: datetime
    selection: list[str]
    # Per-file receipts preserve analysis identity across batches.
    versions: dict[str, str]
    local_ids: list[str]
    analyzed_ids: list[str]

    @property
    def status(self) -> str:
        if self.report.document_coverage_complete and self.report.analysis_status == "completed":
            return "completed"
        return "partial"

    @property
    def headline(self) -> str | None:
        for kind in ("work_scope", "equipment_count", "maintenance_frequency", "execution_address"):
            for fact in self.report.findings:
                if fact.kind == kind and fact.value.strip():
                    return " ".join(fact.value.split())[:240]
        return None

    def reusable(self, inventory: Inventory) -> set[str]:
        """Only reuse citations whose source bytes are confirmed for this snapshot."""
        if inventory.publication != self.inventory.publication:
            return set()
        current = inventory.files
        return {
            file.document_id for file in self.report.documents
            if file.sha256 and file.document_id in current and file.sha256 == current[file.document_id].sha256
            and file.origin == "source" and file.status not in {"timeout", "unavailable", "unreadable"}
        }


def combine(
    previous: StudyResult | None, inventory: Inventory, evidence: TenderOriginalEvidence,
    analysis: TenderQualificationResult | None, selection: list[str], checked_at: datetime,
) -> StudyResult:
    documents = {file.document_id: file for file in evidence.documents}
    facts = []
    local_ids = []
    analyzed_ids = []
    versions = {key: analysis_key() for key in documents}
    if previous:
        keep = previous.reusable(inventory) - documents.keys()
        documents.update({file.document_id: file for file in previous.report.documents if file.document_id in keep})
        facts.extend(fact for fact in previous.report.findings if fact.evidence and fact.evidence.document_id in keep)
        versions.update({key: previous.versions[key] for key in keep})
        local_ids.extend(key for key in previous.local_ids if key in keep)
        analyzed_ids.extend(key for key in previous.analyzed_ids if key in keep)
    if analysis:
        facts.extend(fact for fact in analysis.facts if fact.evidence)
        analyzed = sorted({part.document_id for part in evidence.fragments})
        if analysis.extraction_status == "local_evidence_only":
            local_ids.extend(analyzed)
        elif analysis.extraction_status == "completed":
            analyzed_ids.extend(analyzed)
    files = [documents[key] for key in inventory.files if key in documents]
    complete = inventory.complete and len(files) == len(inventory.documents) and all(
        file.status == "complete" and file.origin == "source" for file in files
    )
    status = "completed"
    if local_ids:
        status = "local_evidence_only"
    elif not analyzed_ids:
        status = "not_requested"
    return StudyResult(
        inventory=inventory, checked_at=checked_at, selection=selection,
        versions=versions, local_ids=local_ids, analyzed_ids=analyzed_ids,
        report=ManagerTenderEvidenceReport(
            documents=files, findings=facts, unselected_count=len(inventory.documents) - len(files),
            document_coverage_complete=complete, analysis_status=status,
        ),
    )
