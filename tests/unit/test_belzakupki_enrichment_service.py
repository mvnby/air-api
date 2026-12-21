from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zipfile import ZipFile

import httpx
import pytest

from models import Customer, CustomerBranch, LeadSource, Order, OrderStatus
from models.tenancy import TenantScope
from schemas_belzakupki_enrichment import ManagerOrderSourceAnalyze, ManagerOrderSourceApply, SourceCustomerDraft
from services.belzakupki_enrichment_service import (
    BelzakupkiEnrichmentService,
    SourceDocumentNotFound,
    _amount,
    _customer_unp_from_document,
    _objects_from_text,
    _original_file_type,
    _source_identity,
)
from services.belzakupki_import_service import BelzakupkiImportService
from services.belzakupki_source_equipment_service import BelzakupkiSourceEquipmentService
from services.belzakupki_source_analysis import TenderAnalysisReuse


@pytest.fixture(autouse=True)
def mock_registry(monkeypatch):
    monkeypatch.setattr("services.belzakupki_customer_service.fetch_registry_data", AsyncMock(return_value={}))


EXCERPT_455 = (
    "Описание предмета государственной закупки: Техническое обслуживание кондиционеров, "
    "расположенных по адресу: г. Витебск, ул. Суворова, д.42/13 (1-й этаж): "
    "TCL (внутренний блок TAC-12HRIA/VE, наружный блок TACO-12HIA/VE) – 2 шт. "
    "TCL (внутренний блок TAC-24HRIA/E1, наружный блок TACO-24HIA/E1) - 2 шт. "
    "TCL (внутренний блок TAC-18HRIA/E1, наружный блок TACO-18HIA/E1) - 1 шт. "
    "GENERAL CLIMATE (модель: GCEAF09HR/GU-EAF09HRN1) – 1 шт. "
    "Техническое обслуживание кондиционеров, расположенных по адресу: "
    "г.п. Шумилино, ул. Короткина, д.10 (1-й этаж): "
    "Horizont (модель 09H-03) – 1 шт. General (модель ASH12USCCW) – 1 шт. "
    "Итого общее количество кондиционеров подлежащих обслуживанию – 8 шт."
)


def _order() -> Order:
    return Order(
        id=455, tenant_id=1, storefront_id=1, lead_source=LeadSource.BELZAKUPKI,
        technical_meta={"belzakupki": {"source": "goszakupki_by", "external_tender_id": "3707082",
                                      "tender": {"source": "goszakupki_by", "external_id": "3707082"}}},
    )


def _detail(text: str | None = EXCERPT_455):
    return {
        "source": "goszakupki_by", "external_id": "3707082", "title": "Обслуживание кондиционеров",
        "source_url": "https://example.test/455", "estimated_value": "15 000 BYN",
        "customer": {"name": "ОАО Заказчик", "unp": "123456789", "contacts": {
            "phone": "Юрова Екатерина Вячеславовна, +375212210029", "email": "mail@example.test"}},
        "documents": [{"id": 31, "name": "Техническое задание", "source_url": "https://example.test/doc", "extracted_text": text}],
    }


def _gias_with_goszakupki_mirror():
    order = _order()
    order.id = 699
    url = "https://goszakupki.by/single-source/view/3876716"
    primary = {
        "source": "gias_by", "external_id": "gias-699", "source_url": "https://gias.by/gias/#/purchase/current/gias-699",
        "description": "Перенос кондиционера", "deadline_at": "2026-11-27T20:59:59Z", "documents": [],
    }
    original = {
        "source": "goszakupki_by", "external_id": "3876716", "source_url": url,
        "deadline_at": "2026-11-27T20:59:00Z",
        "documents": [{"id": "smeta", "name": "smeta.pdf", "source_url": "https://goszakupki.by/docs/smeta.pdf"}],
    }
    reference = BelzakupkiImportService._order_fingerprint(source="goszakupki_by", external_id="3876716")
    order.technical_meta = {"belzakupki": {
        "tender": {"source": "gias_by", "external_id": "gias-699"},
        "canonical_url": url, "source_references": {
            reference: {"source": "goszakupki_by", "external_id": "3876716", "url": url},
        },
    }}
    return order, primary, original, reference


@pytest.mark.asyncio
async def test_manager_review_downloads_analyzes_and_attaches_goszakupki_original(monkeypatch):
    order, primary, original, reference = _gias_with_goszakupki_mirror()
    order.status = OrderStatus.NEGOTIATION
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=primary))
    downloads = []

    async def fetch(source, external_id, document_id=None, *, max_bytes=None):
        assert (source, external_id) == ("goszakupki_by", "3876716")
        if document_id is None:
            return httpx.Response(200, json=original)
        assert document_id == "smeta"
        downloads.append(document_id)
        return httpx.Response(200, content=b"%PDF-1.7", headers={"content-type": "application/pdf"})

    monkeypatch.setattr(BelzakupkiEnrichmentService, "_fetch", fetch)
    work = "Демонтировать исправную сплит-систему и установить оба блока на новом месте."
    monkeypatch.setattr("services.belzakupki_enrichment_service.extract_missing_document_text", AsyncMock(return_value=(work, None)))
    ai = AsyncMock(return_value=(work, None, []))
    monkeypatch.setattr("services.belzakupki_enrichment_service.analyze_tender_text", ai)
    session = MagicMock()
    session.get = AsyncMock(return_value=None)
    session.execute = AsyncMock()
    session.execute.return_value = MagicMock()
    session.execute.return_value.scalars.return_value.all.return_value = []
    session.commit = AsyncMock()
    scope = TenantScope(tenant_id=1, storefront_id=1)

    preview = await BelzakupkiEnrichmentService.preview(session, order_id=699, scope=scope)
    assert (preview.source_code, preview.deadline_at) == ("gias_by", primary["deadline_at"])
    assert preview.documents_source_url == original["source_url"]
    assert [doc.download_url for doc in preview.documents] == ["/api/manager/orders/699/source-documents/smeta"]
    with pytest.raises(SourceDocumentNotFound):
        await BelzakupkiEnrichmentService.document(session, order_id=699, scope=scope, document_id="smeta")
    assert await BelzakupkiEnrichmentService.review_document(
        session, order_id=699, scope=scope, document_id="smeta",
    ) == (b"%PDF-1.7", "smeta.pdf", "application/pdf")
    draft = await BelzakupkiEnrichmentService.analyze(
        session, order_id=699, scope=scope, payload=ManagerOrderSourceAnalyze(document_ids=["smeta"]),
    )
    assert draft.analysis_source == "ai"
    assert draft.work_summary == work
    ai.assert_awaited_once_with(f"Документ smeta.pdf:\n{work}")
    session.commit.assert_not_awaited()

    save_original = AsyncMock(return_value={"id": 601})
    monkeypatch.setattr(
        "services.belzakupki_enrichment_service.ServiceAttachmentService.create_and_link_order_attachment", save_original,
    )
    result = await BelzakupkiEnrichmentService.apply(
        session, order_id=699, scope=scope, username="manager",
        payload=ManagerOrderSourceApply(customer_action="skip", document_ids=["smeta"], work_summary=work),
    )
    assert result.attachment_ids == [601]
    assert order.technical_meta["belzakupki"]["enrichment"]["source"] == "gias_by"
    source_meta = save_original.await_args.kwargs["source_meta"]
    assert (source_meta["source"], source_meta["external_id"], source_meta["belzakupki_document_id"]) == (
        "goszakupki_by", "3876716", "smeta",
    )
    assert downloads == ["smeta", "smeta", "smeta"]
    session.execute.return_value.scalars.return_value.all.return_value = [
        SimpleNamespace(id=601, original_filename="smeta.pdf", mime_type="application/pdf", source_meta=source_meta),
    ]
    manager_card = await BelzakupkiSourceEquipmentService.card(
        session, order_id=699, scope=scope, include_review_documents=True,
    )
    primary_card = await BelzakupkiSourceEquipmentService.card(session, order_id=699, scope=scope)
    original_card = await BelzakupkiSourceEquipmentService.card(session, order_id=699, scope=scope, source_reference=reference)
    assert [doc.attachment_id for doc in manager_card.originals] == [601]
    assert primary_card.originals == []
    assert [doc.attachment_id for doc in original_card.originals] == [601]

    primary.update(documents_source_url=original["source_url"], documents=original["documents"])
    replay = await BelzakupkiEnrichmentService.apply(
        session, order_id=699, scope=scope, username="manager",
        payload=ManagerOrderSourceApply(customer_action="skip", document_ids=["smeta"], work_summary=work),
    )
    assert replay.attachment_ids == [601]
    save_original.assert_awaited_once()


@pytest.mark.asyncio
async def test_manager_reopening_the_same_documents_reuses_the_automatic_draft(monkeypatch):
    detail = _detail()
    detail["documents"].append({"id": "32", "name": "Приложение", "extracted_text": "Перечень работ"})
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=_order()))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=detail))
    provider = AsyncMock(return_value=("Обслуживание", None, []))
    monkeypatch.setattr("services.belzakupki_source_analysis.analyze_tender_text", provider)
    monkeypatch.setattr("services.belzakupki_enrichment_service.analyze_tender_text", provider)
    monkeypatch.setattr("services.belzakupki_enrichment_service.automatic_tender_analysis", TenderAnalysisReuse())
    session = MagicMock()
    session.execute = AsyncMock(return_value=MagicMock())
    session.execute.return_value.scalars.return_value.all.return_value = []
    scope = TenantScope(tenant_id=1, storefront_id=1)
    for ids in (["32", "31"], ["31", "32"]):
        preview = await BelzakupkiEnrichmentService.analyze(
            session, order_id=455, scope=scope,
            payload=ManagerOrderSourceAnalyze(document_ids=ids, reuse_result=True),
        )
        assert preview.work_summary == "Обслуживание"
        assert preview.analyzed_document_ids == ["31", "32"]
    assert provider.await_count == 1
    await BelzakupkiEnrichmentService.analyze(
        session, order_id=455, scope=scope, payload=ManagerOrderSourceAnalyze(document_ids=["31", "32"]),
    )
    assert provider.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["has_native", "link_only", "conflict", "unavailable", "wrong_procedure"])
async def test_manager_review_keeps_native_docs_or_skips_unavailable_mirror(monkeypatch, case):
    order, primary, original, reference = _gias_with_goszakupki_mirror()
    native_docs = [{"id": "native", "name": "ТЗ.pdf"}] if case == "has_native" else []
    primary["documents"] = native_docs
    refs = order.technical_meta["belzakupki"]["source_references"]
    if case == "link_only":
        refs.clear()
    elif case == "conflict":
        refs[reference]["claimed_canonical_url"] = "https://goszakupki.by/request/view/123"
    elif case == "wrong_procedure":
        original["source_url"] = "https://goszakupki.by/request/view/3876716"
    response = httpx.Response(200, json=original)
    fetch = AsyncMock(return_value=response)
    if case == "unavailable":
        fetch.side_effect = httpx.ReadTimeout("source timed out")
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=primary))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_fetch", fetch)
    preview = await BelzakupkiEnrichmentService.preview(
        MagicMock(), order_id=699, scope=TenantScope(tenant_id=1, storefront_id=1),
    )
    assert preview.documents_source_url is None
    assert [doc.id for doc in preview.documents] == [doc["id"] for doc in native_docs]
    if case in {"unavailable", "wrong_procedure"}:
        fetch.assert_awaited_once_with("goszakupki_by", "3876716")
        assert any("Госзакупок" in warning for warning in preview.warnings)
    else:
        fetch.assert_not_awaited()


def test_455_document_has_two_objects_and_eight_units():
    assert _source_identity(_order()) == ("goszakupki_by", "3707082")
    objects = _objects_from_text(EXCERPT_455)
    assert [item.address for item in objects] == [
        "г. Витебск, ул. Суворова, д.42/13 (1-й этаж)",
        "г.п. Шумилино, ул. Короткина, д.10 (1-й этаж)",
    ]
    assert [sum(unit.quantity or 0 for unit in obj.equipment) for obj in objects] == [6, 2]
    assert objects[0].equipment[0].model == "TAC-12HRIA/VE"


def test_455_word_table_text_and_malformed_parenthesis_still_yield_eight_units():
    table = (
        "|Описание предмета|Техническое обслуживание|\n"
        "|государственной закупки|кондиционеров, расположенных по|\n"
        "| |адресу: г. Витебск, ул. Суворова, д.42/13|\n"
        "| |(1-й этаж):|\n"
        "| |TCL (внутренний блок TAC-12HRIA/VE,|\n"
        "| |наружный блок TACO-12HIA/VE) – 2 шт.|\n"
        "| |TCL (внутренний блок TAC-24HRIA/E1, наружный блок TACO-24HIA/E1) - 2 шт.|\n"
        "| |TCL (внутренний блок TAC-18HRIA/E1, наружный блок TACO-18HIA/E1 - 1 шт.|\n"
        "| |GENERAL CLIMATE (модель: GCEAF09HR/ |\n"
        "| |GU-EAF09HRN1) – 1 шт.|\n"
        "| |Техническое обслуживание кондиционеров, расположенных по|\n"
        "| |адресу: г.п. Шумилино, ул. Короткина, д.10 (1-й этаж):|\n"
        "| |Horizont (модель 09H-03) – 1 шт.|\n"
        "| |General (модель ASH12USCCW) – 1 шт.|\n"
    )
    objects = _objects_from_text(table)
    assert len(objects) == 2
    assert [sum(unit.quantity or 0 for unit in obj.equipment) for obj in objects] == [6, 2]
    assert objects[0].equipment[3].model == "GCEAF09HR/GU-EAF09HRN1"


def test_import_refresh_preserves_reviewed_enrichment():
    reviewed = {"source": "goszakupki_by", "external_id": "3707082", "work_summary": "Подтверждено"}
    snapshot = {"match_id": 7, "profile": {}, "score": 1, "reason": None, "ai_analysis": None,
                "tender": {"source": "goszakupki_by", "external_id": "3707082"}}
    history = {"prefill-fingerprint": {"product_id": 5, "line_id": 50, "quantity": 9}}
    commands = {"command-1": {"added": [{"product_id": 5}]}}
    updated = BelzakupkiImportService._next_metadata(
        existing={"enrichment": reviewed, "equipment_prefill_history": history, "equipment_prefill_commands": commands}, snapshot=snapshot, snapshot_fingerprint="fingerprint",
    )
    assert updated["enrichment"] == reviewed
    assert updated["equipment_prefill_history"] == history
    assert updated["equipment_prefill_commands"] == commands


def test_source_file_magic_preserves_word_original_type_without_extension():
    ole = bytes.fromhex("d0cf11e0a1b11ae1") + b"original-word-bytes"
    assert _original_file_type(ole, "Техническое задание", "application/octet-stream") == (
        "Техническое задание.doc", "application/msword",
    )
    archive = BytesIO()
    with ZipFile(archive, "w") as zipped:
        zipped.writestr("word/document.xml", "<document/>")
    assert _original_file_type(archive.getvalue(), "spec", "application/octet-stream") == (
        "spec.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


def test_source_amount_is_bounded_to_numeric_value():
    assert _amount("15 000 BYN") == 15000.0
    assert _amount("price on request") is None


def test_document_unp_requires_customer_context():
    text = "Поставщик УНП 987654321. Заказчик ОАО Заказчик, УНП 123456789."
    assert _customer_unp_from_document(text, "ОАО Заказчик") == "123456789"
    assert _customer_unp_from_document("Поставщик УНП 987654321", "ОАО Заказчик") is None


@pytest.mark.asyncio
async def test_preview_uses_exact_tenant_unp_and_does_not_write(monkeypatch):
    order = _order()
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=_detail()))

    class Session:
        get = AsyncMock(return_value=None)
        execute = AsyncMock()
        commit = AsyncMock()

    session = Session()
    session.execute.return_value = MagicMock()
    session.execute.return_value.scalars.return_value.all.return_value = [SimpleNamespace(id=17)]
    preview = await BelzakupkiEnrichmentService.preview(
        session, order_id=455,
        scope=TenantScope(tenant_id=1, storefront_id=1),
    )
    assert preview.existing_customer_id == 17
    assert preview.customer.inn == "123456789"
    assert preview.customer.phone == "+375212210029"
    assert len(preview.objects) == 2
    assert preview.documents[0].download_url.endswith("/source-documents/31")
    assert preview.estimated_value == 15000.0
    assert not preview.document_inventory_complete
    session.commit.assert_not_awaited()
    statement = session.execute.await_args.args[0]
    sql = str(statement)
    assert "customer.tenant_id" in sql and "customer.inn" in sql


@pytest.mark.asyncio
@pytest.mark.parametrize("linked_inn,display_name", [
    (None, "ОАО Заказчик"), ("123456789", "ОАО Заказчик"), (None, "Заказчик"),
])
async def test_preview_prefers_matching_linked_customer_over_another_unp_card(monkeypatch, linked_inn, display_name):
    order = _order()
    order.customer_id = 501
    linked = Customer(id=501, tenant_id=1, name=display_name, full_legal_name="ОАО Заказчик", inn=linked_inn)
    matches = [SimpleNamespace(id=83)] + ([linked] if linked_inn else [])
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=_detail()))
    monkeypatch.setattr("services.belzakupki_enrichment_service.TenantEntityAccessService.get_customer", AsyncMock(return_value=linked))
    session = MagicMock()
    session.execute = AsyncMock(return_value=MagicMock())
    session.execute.return_value.scalars.return_value.all.return_value = matches
    session.commit = AsyncMock()
    preview = await BelzakupkiEnrichmentService.preview(session, order_id=455, scope=TenantScope(tenant_id=1, storefront_id=1))
    assert preview.existing_customer_id == 501
    assert any("№83" in warning for warning in preview.warnings)
    assert not any("выберите нужного вручную" in warning for warning in preview.warnings)
    assert order.customer_id == 501 and linked.inn == linked_inn
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_analyze_reads_missing_doc_text_and_returns_ai_draft(monkeypatch):
    order = _order()
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=_detail(None)))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "review_document", AsyncMock(return_value=(b"doc", "task.doc", "application/msword")))
    monkeypatch.setattr(
        "services.belzakupki_enrichment_service.extract_missing_document_text",
        AsyncMock(return_value=(EXCERPT_455, None)),
    )
    objects = _objects_from_text(EXCERPT_455)
    ai = AsyncMock(return_value=("Обслуживание восьми кондиционеров", "6 + 2", objects))
    monkeypatch.setattr("services.belzakupki_enrichment_service.analyze_tender_text", ai)

    class Session:
        get = AsyncMock(return_value=None)
        execute = AsyncMock()
        commit = AsyncMock()

    session = Session()
    session.execute.return_value = MagicMock()
    session.execute.return_value.scalars.return_value.all.return_value = []
    preview = await BelzakupkiEnrichmentService.analyze(
        session, order_id=455, scope=TenantScope(tenant_id=1, storefront_id=1),
        payload=ManagerOrderSourceAnalyze(document_ids=["31"]),
    )
    assert preview.analysis_source == "ai"
    assert preview.suggested_scenario.service_type == "maintenance"
    assert preview.analyzed_document_ids == ["31"]
    assert len(preview.objects) == 2
    assert preview.work_summary == "Обслуживание восьми кондиционеров"
    assert preview.field_sources["work_summary"] == "ИИ по выбранным документам"
    assert preview.field_sources["objects.1.address"] == "ИИ по выбранным документам"
    assert preview.field_sources["customer.email"] == "Карточка закупки"
    ai.assert_awaited_once()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_analysis_keeps_registry_verified_branch_name_and_address(monkeypatch):
    detail = json.loads((Path(__file__).parents[1] / "fixtures/tender_customer/466.json").read_text())
    async def registry(unp):
        return {"row": {"vunp": unp, "vnaimp": detail["customer"]["name"] if unp == "300582165" else "Канонический филиал",
                        "vpadres": "Адрес заказчика" if unp == "300582165" else "Адрес филиала"}}
    monkeypatch.setattr("services.belzakupki_customer_service.fetch_registry_data", registry)
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=_order()))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=detail))
    monkeypatch.setattr("services.belzakupki_enrichment_service.analyze_tender_text", AsyncMock(return_value=(None, None, [])))
    session = MagicMock()
    session.execute = AsyncMock()
    session.execute.return_value = MagicMock()
    session.execute.return_value.scalars.return_value.all.return_value = []
    preview = await BelzakupkiEnrichmentService.analyze(
        session, order_id=466, scope=TenantScope(tenant_id=1, storefront_id=1),
        payload=ManagerOrderSourceAnalyze(document_ids=[str(detail["documents"][0]["id"])]),
    )
    assert preview.related_customers[0].name == "Канонический филиал"
    assert preview.related_customers[0].legal_address == "Адрес филиала"
    assert preview.related_customers[0].iban == "BY43BLBB30120300230565001001"
    assert preview.field_sources["customer.name"] == "Проверено по УНП в реестре"


@pytest.mark.asyncio
async def test_replay_preserves_reviewed_work_and_objects_when_omitted(monkeypatch):
    order = _order()
    order.status = OrderStatus.NEGOTIATION
    reviewed_objects = _objects_from_text(EXCERPT_455)
    order.technical_meta["belzakupki"]["enrichment"] = {
        "source": "goszakupki_by", "external_id": "3707082",
        "work_summary": "Уточнённый менеджером объём работ",
        "equipment_details": "Восемь блоков по двум объектам",
        "objects": [obj.model_dump() for obj in reviewed_objects],
        "customer_branch_ids": [],
    }
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=_detail()))

    class Session:
        get = AsyncMock(return_value=None)
        execute = AsyncMock()
        commit = AsyncMock()

    session = Session()
    session.execute.return_value = MagicMock()
    session.execute.return_value.scalars.return_value.all.return_value = []
    scope = TenantScope(tenant_id=1, storefront_id=1)
    preview = await BelzakupkiEnrichmentService.preview(session, order_id=455, scope=scope)
    assert preview.analysis_source == "reviewed"
    assert preview.current_scenario.service_type == "turnkey"
    assert preview.suggested_scenario.service_type == "maintenance"
    assert preview.work_summary == "Уточнённый менеджером объём работ"
    assert [sum(unit.quantity or 0 for unit in obj.equipment) for obj in preview.objects] == [6, 2]
    assert preview.field_sources["objects.0.address"] == "Ранее подтверждено менеджером"

    payload = ManagerOrderSourceApply(customer_action="skip", document_ids=[])
    monkeypatch.setattr("services.belzakupki_equipment_prefill.BelzakupkiEquipmentPrefillService.candidates", AsyncMock(return_value=[]))
    for _ in range(2):
        result = await BelzakupkiEnrichmentService.apply(
            session, order_id=455, scope=scope, payload=payload, username="manager",
        )
        assert result.customer_id is None
        assert result.attachment_ids == []
        assert order.technical_meta["belzakupki"]["enrichment"]["work_summary"] == "Уточнённый менеджером объём работ"
        assert len(order.technical_meta["belzakupki"]["enrichment"]["objects"]) == 2
        assert order.status == OrderStatus.NEGOTIATION
    assert session.commit.await_count == 2


@pytest.mark.asyncio
async def test_apply_links_customer_two_branches_and_original_once(monkeypatch):
    order = _order()
    order.status = OrderStatus.NEW_LEAD
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=_detail()))
    monkeypatch.setattr(
        "services.belzakupki_customer_service.CustomerCreationService._find_duplicate",
        AsyncMock(return_value=None),
    )
    document = AsyncMock(return_value=(b"original-word-bytes", "task.doc", "application/msword"))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_download_document", document)
    storage = AsyncMock(return_value={"id": 601})
    monkeypatch.setattr(
        "services.belzakupki_enrichment_service.ServiceAttachmentService.create_and_link_order_attachment",
        storage,
    )
    ensure_proposal = AsyncMock()
    bump_revision = AsyncMock()
    monkeypatch.setattr(
        "services.belzakupki_enrichment_service.OrderService.ensure_default_proposal", ensure_proposal,
    )
    monkeypatch.setattr(
        "services.belzakupki_enrichment_service.bump_order_workflow_revision", bump_revision,
    )
    created: list[object] = []

    class Session:
        get = AsyncMock(return_value=None)
        execute = AsyncMock()
        scalar = AsyncMock()
        flush = AsyncMock()
        refresh = AsyncMock()
        commit = AsyncMock()

        def add(self, item):
            if isinstance(item, Customer):
                item.id = 501
            elif isinstance(item, CustomerBranch):
                item.id = 700 + len([obj for obj in created if isinstance(obj, CustomerBranch)]) + 1
            created.append(item)

    session = Session()
    empty = MagicMock()
    empty.scalars.return_value.all.return_value = []
    existing = MagicMock()
    existing.scalars.return_value.all.return_value = [SimpleNamespace(
        id=601, source_meta={"belzakupki_document_id": "31", "external_id": "3707082"},
    )]
    session.execute.side_effect = [MagicMock(), empty, existing]
    session.scalar.side_effect = [None, None, None]
    scope = TenantScope(tenant_id=1, storefront_id=1)
    objects = _objects_from_text(EXCERPT_455)
    first = await BelzakupkiEnrichmentService.apply(
        session, order_id=455, scope=scope,
        payload=ManagerOrderSourceApply(
            customer_action="create",
            customer=SourceCustomerDraft(name="ОАО Заказчик", inn="123456789", type="company"),
            workflow_type="maintenance", service_type="maintenance",
            objects=objects, document_ids=["31"], work_summary="Обслужить 8 блоков",
            analysis_source="ai", analyzed_document_ids=["31"],
        ),
        username="manager",
    )
    assert first.customer_id == 501
    assert first.attachment_ids == [601]
    assert order.status == OrderStatus.NEGOTIATION
    assert order.workflow_type == "maintenance"
    assert order.technical_meta["service_type"] == "maintenance"
    assert "scenario" in first.applied_fields
    branches = [obj for obj in created if isinstance(obj, CustomerBranch)]
    assert len(branches) == 2
    assert branches[0].delivery_address != branches[1].delivery_address
    assert order.customer_branch_id is None
    assert order.technical_meta["belzakupki"]["enrichment"]["analysis_source"] == "ai"
    assert storage.await_args.kwargs["commit"] is False
    assert storage.await_args.kwargs["source_meta"]["belzakupki_document_id"] == "31"

    monkeypatch.setattr(
        "services.belzakupki_enrichment_service.TenantEntityAccessService.get_customer",
        AsyncMock(return_value=next(obj for obj in created if isinstance(obj, Customer))),
    )
    session.scalar.side_effect = branches
    second = await BelzakupkiEnrichmentService.apply(
        session, order_id=455, scope=scope,
        payload=ManagerOrderSourceApply(customer_action="existing", customer_id=501, document_ids=["31"]),
        username="manager",
    )
    assert second.attachment_ids == [601]
    assert len([obj for obj in created if isinstance(obj, CustomerBranch)]) == 2
    assert storage.await_count == 1
    assert document.await_count == 1
    assert order.workflow_type == "maintenance"
    ensure_proposal.assert_awaited_once_with(session, order)
    bump_revision.assert_awaited_once_with(session, order)


@pytest.mark.asyncio
async def test_new_lead_cannot_keep_default_sales_scenario_silently(monkeypatch):
    order = _order()
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=_detail()))
    session = AsyncMock()
    session.get.return_value = None

    with pytest.raises(ValueError, match="Choose an order scenario"):
        await BelzakupkiEnrichmentService.apply(
            session, order_id=455, scope=TenantScope(tenant_id=1, storefront_id=1),
            payload=ManagerOrderSourceApply(
                customer_action="create",
                customer=SourceCustomerDraft(name="ОАО Заказчик", type="company"),
            ),
            username="manager",
        )
    assert order.workflow_type == "sales_installation"
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_rejects_existing_tenant_customer_by_phone_without_unp(monkeypatch):
    order = _order()
    source = _detail()
    source["customer"]["unp"] = None
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=source))
    duplicate = Customer(id=77, tenant_id=1, name="ОАО Заказчик", phone="+375212210029")
    checker = AsyncMock(return_value=(duplicate, ("phone",)))
    monkeypatch.setattr(
        "services.belzakupki_customer_service.CustomerCreationService._find_duplicate",
        checker,
    )

    class Session:
        get = AsyncMock(return_value=None)
        execute = AsyncMock()
        commit = AsyncMock()

    session = Session()
    with pytest.raises(ValueError, match="уже существует"):
        await BelzakupkiEnrichmentService.apply(
            session, order_id=455, scope=TenantScope(tenant_id=1, storefront_id=1),
            payload=ManagerOrderSourceApply(
                customer_action="create",
                workflow_type="maintenance", service_type="maintenance",
                customer=SourceCustomerDraft(name="ОАО Заказчик", phone="+375212210029", type="company"),
            ),
            username="manager",
        )
    assert checker.await_args.kwargs["tenant_scope"].tenant_id == 1
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_gias_delegated_inventory_stays_on_scoped_route(monkeypatch):
    from services.tender_source_reference import source_for_manager_review

    order, primary, original, _ = _gias_with_goszakupki_mirror()
    order.technical_meta["belzakupki"]["source_references"] = {}
    primary.update(documents_source_url=original["source_url"], documents=original["documents"])
    fetch = AsyncMock(return_value=httpx.Response(200, json=primary))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_fetch", fetch)
    review = await source_for_manager_review(order)
    assert review.documents_source_url == original["source_url"]
    assert review.document_identity == ("gias_by", "gias-699")
    fetch.assert_awaited_once_with(*review.document_identity)
    for url in ("https://goszakupki.by/auction/view/3876716", "https://example.test/"):
        fetch.return_value = httpx.Response(200, json={**primary, "documents_source_url": url})
        with pytest.raises(ValueError, match="Unverified"):
            await BelzakupkiEnrichmentService._detail(order)
    fetch.return_value = httpx.Response(200, json={**primary, "source_url": original["source_url"]})
    with pytest.raises(ValueError, match="Unverified"):
        await BelzakupkiEnrichmentService._detail(order)


@pytest.mark.asyncio
@pytest.mark.parametrize("source_complete,ids,expected", [
    (True, [], True), (False, [], False), (True, ["one", "one"], False),
    (True, ["one", "two"], True), (True, [None], False),
])
async def test_manual_preview_reports_inventory_even_for_legacy_orders(monkeypatch, source_complete, ids, expected):
    order = _order()
    order.status = OrderStatus.NEW_LEAD
    detail = {"document_inventory_complete": source_complete, "documents": [{"id": key} for key in ids]}
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_order", AsyncMock(return_value=order))
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_detail", AsyncMock(return_value=detail))
    download = AsyncMock()
    ai = AsyncMock()
    monkeypatch.setattr(BelzakupkiEnrichmentService, "_download_document", download)
    monkeypatch.setattr("services.belzakupki_enrichment_service.analyze_tender_text", ai)
    session = AsyncMock()
    result = await BelzakupkiEnrichmentService.preview(session, order_id=455, scope=TenantScope(1, 1))
    assert result.document_inventory_complete is expected
    assert order.status == OrderStatus.NEW_LEAD
    session.commit.assert_not_awaited()
    download.assert_not_awaited()
    ai.assert_not_awaited()
