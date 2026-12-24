from datetime import date
from io import BytesIO

import pytest
from pypdf import PdfReader
from sqlmodel import select

from models import (
    DocumentTemplate,
    DocumentTemplateVersion,
    OrderDocument,
    OrderProposal,
)
from modules.documents.application import (
    DocumentContextSelection,
    ManagedDocumentService,
)
from modules.documents.application.draft_parameters import draft_revision
from modules.documents.application.draft_mutations import (
    ManagedDocumentDraftMutationService,
)
from modules.documents.application.draft_preview import (
    ManagedDocumentDraftPreviewService,
)
from modules.documents.application.native_template_discovery import (
    discover_native_placeholder_contract,
)
from modules.documents.application.template_versions import NativeTemplateVersionService
from scripts.prepare_tn2_stock_v2 import prepare
from tests.integration.test_managed_document_lifecycle import (
    _seed,
    FailingPdfConverter,
    FakePdfConverter,
)


@pytest.mark.asyncio
async def test_print_version_preserves_issued_artifacts_and_matches_preview(
    db, tmp_path
):
    scope, order, issuer, storage, artifacts = await _seed(
        db, tmp_path, document_type="tn2"
    )
    issuer.is_vat_payer = False
    template = await db.scalar(
        select(DocumentTemplate).where(DocumentTemplate.doc_type == "tn2")
    )
    old = await db.scalar(
        select(DocumentTemplateVersion).where(
            DocumentTemplateVersion.template_id == template.id
        )
    )
    proposal = await db.scalar(
        select(OrderProposal).where(OrderProposal.order_id == order.id)
    )
    basis = OrderDocument(
        tenant_id=scope.tenant_id,
        legal_entity_id=issuer.id,
        order_id=order.id,
        proposal_id=proposal.id,
        doc_type="contract",
        status="issued",
        number="Д-024",
        official_date=date(2026, 9, 1),
        internal_reference="tn2-basis",
    )
    db.add(basis)
    await db.commit()
    common = dict(tenant_scope=scope, template_storage=storage)
    selection = DocumentContextSelection(
        order_id=order.id,
        legal_entity_id=issuer.id,
        document_type="tn2",
        proposal_id=proposal.id,
        base_document_id=basis.id,
        issue_date=date(2026, 11, 6),
    )

    async def create():
        return await ManagedDocumentService.create_draft(
            db, **common, template_id=template.id, selection=selection
        )

    async def read(result):
        return {
            a.kind: await artifacts.read(ManagedDocumentService.stored_artifact(a))
            for a in result.artifacts
        }

    first = await create()
    issued = await ManagedDocumentService.issue(
        db,
        **common,
        artifact_storage=artifacts,
        document_id=first.id,
        pdf_converter=FakePdfConverter(),
    )
    original = await read(issued)
    pending = await create()
    path = tmp_path / "tn2.docx"
    prepare(path)
    content = path.read_bytes()
    options = dict(
        tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id
    )
    v2 = await NativeTemplateVersionService.upload_native_docx_version(
        db,
        **options,
        filename=path.name,
        content=content,
        placeholder_contract=discover_native_placeholder_contract(content),
        storage=storage,
    )
    await NativeTemplateVersionService.activate_version(db, **options, version_id=v2.id)
    await db.refresh(pending)
    assert pending.template_version_id == old.id
    await ManagedDocumentDraftMutationService.apply_template_version(
        db,
        **common,
        document_id=pending.id,
        version_id=v2.id,
        expected_revision=draft_revision(pending),
        reset_editable_copy=False,
    )
    assert pending.render_snapshot["meta"]["tn2_print_enabled"]
    draft = await create()
    assert draft.template_version_id == v2.id
    params = dict(
        **common,
        document_id=draft.id,
        artifact_storage=artifacts,
        pdf_converter=FailingPdfConverter(),
    )
    pdf, _ = await ManagedDocumentDraftPreviewService.render_pdf(db, **params)
    text = PdfReader(BytesIO(pdf)).pages[0].extract_text()
    assert "6 ноября 2026 г." in text and "01.09.2026" in text
    assert "Кондиционер" in text
    final = await ManagedDocumentService.issue(db, **params)
    files = await read(final)
    assert files["pdf"] == pdf and files["rendered_docx"].startswith(b"PK")
    await db.refresh(first)
    assert first.template_version_id == old.id
    assert await read(issued) == original
