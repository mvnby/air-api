"""Change or discard an unnumbered draft while preserving issued history."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, time

from sqlmodel import select

from schemas_business_document_terms import BusinessDocumentTermsPayload

from models import (
    DocumentArtifact,
    DocumentExternalEditSession,
    DocumentTemplate,
    DocumentTemplateVersion,
    MaintenanceActPreparation,
)
from modules.documents.domain import (
    ActTerms,
    B2C_NATIVE_DOCUMENT_TYPES,
    BUSINESS_TERMS_DOCUMENT_TYPES,
    BusinessDocumentTerms,
    ConsumerDocumentTerms,
    PaymentScheduleItem,
    TransportTerms,
)
from modules.documents.domain.repair_defect import RepairDefect
from modules.documents.domain.participant_statement import ParticipantStatement
from modules.documents.domain.offer_terms import OfferTermsPatch
from .business_context import build_business_document_context, adopt_edited_repair_warranty
from .consumer_context import build_consumer_document_context
from .waybill_cargo import apply_cargo_measures, cargo_lines
from .draft_parameters import (
    TERM_GROUPS,
    draft_revision,
    json_terms,
    read_draft_parameters,
    saved_total,
)
from .errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from .external_edit_support import external_edit_lease_is_live
from .installation_context import staged_template_is_supported
from .offer_snapshot import require_offer_blocks, save_offer_terms, supports_offer_blocks
from .tn2_sender import apply_tn2_sender, configure_tn2, snapshot_personal_name
from .transport_context import build_transport_document_context


def domain_terms(name, data):
    if data is None:
        return None
    if name == "amendment_terms":
        from modules.documents.domain.contract_amendment import ContractAmendmentTerms
        return ContractAmendmentTerms.model_validate(data)
    data = dict(data)
    for key in (
        "delivery_deadline",
        "performance_deadline",
        "valid_until",
        "acceptance_deadline",
    ):
        if data.get(key):
            data[key] = date.fromisoformat(str(data[key]))
    if name == "business_terms":
        validated = BusinessDocumentTermsPayload.model_validate(data)
        data = validated.model_dump()
        data["payment_schedule"] = tuple(PaymentScheduleItem(**item) for item in data["payment_schedule"])
    return {
        "business_terms": BusinessDocumentTerms,
        "consumer_terms": ConsumerDocumentTerms,
        "act_terms": ActTerms,
        "transport_terms": TransportTerms,
        "participant_statement": ParticipantStatement,
        "repair_defect": RepairDefect,
    }[name](**data)


class ManagedDocumentDraftMutationService:
    @staticmethod
    async def _load(session, *, tenant_scope, document_id, lock=False):
        from .lifecycle_service import ManagedDocumentService

        document = await ManagedDocumentService._get_scoped_document(
            session, tenant_scope=tenant_scope, document_id=document_id, for_update=lock
        )
        if document is None:
            raise ManagedDocumentNotFoundError("Документ не найден")
        if lock:
            await session.refresh(document)
        if (
            document.status != "draft"
            or document.official_number
            or document.issued_at
            or document.official_date
        ):
            raise ManagedDocumentConflictError(
                "Изменять и удалять можно только черновик до присвоения официального номера"
            )
        if (
            not document.internal_reference
            or not document.template_version_id
            or not document.render_snapshot
        ):
            raise ManagedDocumentConflictError(
                "Документ не относится к управляемым черновикам"
            )
        if lock:
            await ManagedDocumentService._get_mutable_scoped_order(
                session,
                tenant_scope=tenant_scope,
                order_id=document.order_id,
                require_mutable=True,
            )
        artifacts = list(
            (
                await session.execute(
                    select(DocumentArtifact).where(
                        DocumentArtifact.tenant_id == tenant_scope.tenant_id,
                        DocumentArtifact.order_document_id == document_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        if any(item.kind != "source_docx" for item in artifacts):
            raise ManagedDocumentConflictError(
                "У документа уже есть файлы выпуска; сохраните его в истории"
            )
        return document, artifacts

    @staticmethod
    async def _discard_editable_copies(session, artifacts):
        if not artifacts:
            return
        sessions = list(
            (
                await session.execute(
                    select(DocumentExternalEditSession)
                    .where(
                        DocumentExternalEditSession.document_artifact_id.in_(
                            [item.id for item in artifacts]
                        )
                    )
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        if any(external_edit_lease_is_live(item) for item in sessions):
            raise ManagedDocumentConflictError(
                "Дождитесь завершения синхронизации черновика"
            )
        for item in sessions:
            await session.delete(item)
        await session.flush()
        for item in artifacts:
            await session.delete(item)
        await session.flush()

    @classmethod
    async def get(cls, session, *, tenant_scope, document_id):
        document, artifacts = await cls._load(
            session, tenant_scope=tenant_scope, document_id=document_id
        )
        return {
            **read_draft_parameters(document),
            "tn2_personal_name": snapshot_personal_name(document.render_snapshot) if document.doc_type == "tn2" else None,
            "waybill_cargo": cargo_lines(document.render_snapshot) if document.doc_type == "ttn1" else None,
            "revision": draft_revision(document, artifacts),
            "template_version_id": document.template_version_id,
            "has_editable_copy": bool(artifacts),
            "proposal_version": document.render_snapshot.get("meta", {}).get("contract_proposal_version"),
            "total_amount": str(saved_total(document.render_snapshot)),
            "order_conditions": document.render_snapshot.get("values", {}).get(
                "contract.additional_conditions"
            ),
        }

    @classmethod
    async def update(
        cls,
        session,
        *,
        tenant_scope,
        document_id,
        changes,
        expected_revision,
        reset_editable_copy=False,
        commit=True,
    ):
        from .lifecycle_service import ManagedDocumentService

        document, artifacts = await cls._load(
            session, tenant_scope=tenant_scope, document_id=document_id, lock=True
        )
        if draft_revision(document, artifacts) != expected_revision:
            raise ManagedDocumentConflictError(
                "Параметры уже изменены в другой вкладке. Откройте их заново"
            )
        scopes = {
            "business_terms": document.doc_type in BUSINESS_TERMS_DOCUMENT_TYPES,
            "offer_terms": document.doc_type == "offer",
            "consumer_terms": document.doc_type in B2C_NATIVE_DOCUMENT_TYPES,
            "act_terms": document.doc_type == "act",
            "transport_terms": document.doc_type in {"tn2", "ttn1"},
            "waybill_cargo": document.doc_type == "ttn1",
            "repair_defect": document.doc_type == "repair_defect_act",
            "participant_statement": document.doc_type == "participant_statement",
            "amendment_terms": document.doc_type == "contract_amendment",
        }
        if any(name in changes and not allowed for name, allowed in scopes.items()):
            raise ValueError("Эти параметры не соответствуют типу документа")
        current = read_draft_parameters(document)
        changes = dict(changes)
        expected_version = changes.pop("expected_proposal_version", None)
        if expected_version and (document.doc_type != "contract" or "business_terms" not in changes):
            raise ManagedDocumentConflictError("Обновление состава доступно вместе с условиями договора")
        if document.doc_type == "contract" and "business_terms" in changes:
            previous = current.get("business_terms") or {}
            merged = {**previous, **changes["business_terms"]}
            edited = domain_terms("business_terms", merged)
            original = domain_terms("business_terms", previous)
            # Decimal scale and newly optional fields must not detach a working copy.
            changes["business_terms"] = previous if edited == original else json_terms(edited)
        offer_edit = None
        if "offer_terms" in changes:
            if current.get("offer_terms") is None:
                raise ManagedDocumentConflictError("Сначала примените к черновику версию шаблона с блоками КП")
            offer_edit = OfferTermsPatch.model_validate(changes["offer_terms"])
        if current.get("offer_terms") is not None and "business_terms" in changes:
            raise ManagedDocumentConflictError("Измените условия КП через блоки offer_terms")
        consumer_fields = set(changes.get("consumer_terms") or {})
        if isinstance(changes.get("consumer_terms"), dict):
            changes = {**changes, "consumer_terms": {
                **(current.get("consumer_terms") or {}), **changes["consumer_terms"],
            }}
        if isinstance(changes.get("transport_terms"), dict):
            # Older clients send only the vehicle fields. Keep newer route facts unless explicitly changed.
            previous = current.get("transport_terms") or {}
            incoming = changes["transport_terms"]
            merged = {**previous, **incoming}
            if previous.get("tn2_sender"):
                merged["tn2_sender"] = {**previous["tn2_sender"], **(incoming.get("tn2_sender") or {})}
            if ("freight_payer" in incoming and incoming["freight_payer"] != previous.get("freight_payer")
                    and "freight_payer_unp" not in incoming):
                merged["freight_payer_unp"] = None
            changes = {**changes, "transport_terms": merged}
        changed = {
            key: value for key, value in changes.items() if value != current.get(key)
        }
        snapshot = deepcopy(document.render_snapshot)
        if expected_version:
            from .contract_payments import refresh_contract_lines
            await refresh_contract_lines(session, tenant_scope, document, snapshot, expected_version,
                                         changes["business_terms"].get("payment_mode", "percent"))
            if snapshot != document.render_snapshot:
                changed["business_terms"] = changes["business_terms"]
        if offer_edit is not None:
            profile = None
            if offer_edit.profile_key:
                from .offer_term_profiles import issuer_offer_term_catalog, selected_profile
                catalog = await issuer_offer_term_catalog(session, tenant_scope, document.legal_entity_id)
                profile = selected_profile(catalog, offer_edit.profile_key)
            save_offer_terms(snapshot, patch=offer_edit, profile=profile)
            if snapshot == document.render_snapshot:
                changed.pop("offer_terms", None)
        if "waybill_cargo" in changed:
            apply_cargo_measures(snapshot, changed["waybill_cargo"])
            if snapshot == document.render_snapshot:
                del changed["waybill_cargo"]
        if not changed:
            return document
        rebuild = bool(set(changed) - {"issue_date"})
        if rebuild and artifacts and not reset_editable_copy:
            raise ManagedDocumentConflictError(
                "Изменение этих параметров требует пересборки рабочей копии. Подтвердите замену ручных правок"
            )
        values, meta = snapshot["values"], snapshot.setdefault("meta", {})
        parameters = {**current, **changed}
        if "consumer_terms" in changed:
            before = (current.get("consumer_terms") or {}).get("equipment_id")
            selected = (parameters.get("consumer_terms") or {}).get("equipment_id")
            if selected is not None and selected != before:
                from .consumer_equipment import resolve_linked_equipment
                from services.tenant_entity_access_service import TenantEntityAccessService
                order = await TenantEntityAccessService.get_order(session, document.order_id, tenant_scope=tenant_scope)
                resolved = await resolve_linked_equipment(session, tenant_scope=tenant_scope, order=order,
                    terms=domain_terms("consumer_terms", parameters["consumer_terms"]))
                resolved = replace(resolved, **{name: parameters["consumer_terms"][name] for name in
                    ("equipment_brand", "equipment_model", "equipment_serial") if name in consumer_fields})
                parameters["consumer_terms"] = json_terms(resolved)
        new_date = date.fromisoformat(parameters["issue_date"])
        values["document.issued_on"] = new_date.strftime("%d.%m.%Y")
        values["document.issue_city"] = str(parameters.get("issue_city") or "").strip()
        meta["issue_city"] = values["document.issue_city"]
        terms = {name: domain_terms(name, parameters.get(name)) for name in TERM_GROUPS}
        if set(changed) & {"business_terms", "act_terms"}:
            if parameters.get("business_terms", {}).get("contract_scenario") != (
                current.get("business_terms") or {}
            ).get("contract_scenario"):
                raise ManagedDocumentConflictError(
                    "Для другого сценария договора создайте черновик с подходящим шаблоном"
                )
            business = terms["business_terms"]
            if (document.doc_type == "contract" and document.proposal_id and business
                    and business.payment_mode != "percent" and not meta.get("contract_proposal_version")):
                raise ManagedDocumentConflictError("Обновите состав и цены предложения для нового графика оплаты")
            if (document.doc_type == "contract" and business and business.contract_scenario == "repair"
                    and meta.get("repair_warranty_standard") != 1
                    and adopt_edited_repair_warranty(current.get("business_terms") or {}, business)):
                meta["repair_warranty_standard"] = 1
            context = build_business_document_context(
                document_type=document.doc_type,
                terms=terms["business_terms"],
                act_terms=terms["act_terms"],
                order_additional_conditions=values.get(
                    "contract.additional_conditions"
                ),
                total_amount=saved_total(snapshot),
                lines=meta.get("payment_lines", []),
            )
            if document.doc_type == "contract":
                meta.pop("customer_readiness", None)
            values.update(context.values)
            snapshot["conditions"].update(context.conditions)
            snapshot["table_rows"].update(context.table_rows)
        if "consumer_terms" in changed:
            from .template_selection import load_document_template_version

            _, version = await load_document_template_version(
                session, tenant_scope=tenant_scope, document=document
            )
            if terms[
                "consumer_terms"
            ].installation_two_stages and not staged_template_is_supported(
                version.placeholder_schema or {}
            ):
                raise ManagedDocumentConflictError(
                    "Выбранная версия шаблона не поддерживает монтаж в два этапа"
                )
            context = build_consumer_document_context(
                document_type=document.doc_type,
                terms=terms["consumer_terms"],
                seller_requisites={
                    "offer_url": values.get("offer.url"),
                    "offer_version": values.get("offer.version"),
                    "offer_published_on": values.get("offer.published_on"),
                },
                total_amount=saved_total(snapshot),
            )
            values.update(context.values)
            snapshot["conditions"].update(context.conditions)
        if "transport_terms" in changed:
            values.update(
                build_transport_document_context(terms["transport_terms"], document_type=document.doc_type).values
            )
            if document.doc_type == "tn2":
                apply_tn2_sender(snapshot, json_terms(terms["transport_terms"]))
        if "repair_defect" in changed:
            terms["repair_defect"].update_snapshot(snapshot)
        if "amendment_terms" in changed:
            from .contract_amendments import apply_terms
            apply_terms(snapshot, terms["amendment_terms"])
        if "participant_statement" in changed:
            values.update(terms["participant_statement"].values())
        meta["draft_parameters"] = {
            name: json_terms(terms[name]) for name in TERM_GROUPS
        }
        if rebuild:
            await cls._discard_editable_copies(session, artifacts)
            document.google_edit_url = None
            document.google_file_id = None
        document.date = datetime.combine(new_date, time.min)
        document.render_snapshot = snapshot
        session.add(document)
        if commit:
            await ManagedDocumentService._commit(session, "Не удалось сохранить параметры черновика")
            await session.refresh(document)
        else:
            await session.flush()
        return document

    @classmethod
    async def apply_template_version(
        cls,
        session,
        *,
        tenant_scope,
        document_id,
        version_id,
        expected_revision,
        reset_editable_copy,
        template_storage,
    ):
        from .customer_readiness import snapshot_customer_readiness
        from .editable_draft import render_editable_draft
        from .tn2_stock import is_stock_v2, stock_files
        from .lifecycle_service import ManagedDocumentService

        document, artifacts = await cls._load(
            session, tenant_scope=tenant_scope, document_id=document_id, lock=True
        )
        if draft_revision(document, artifacts) != expected_revision:
            raise ManagedDocumentConflictError(
                "Черновик изменился. Откройте редактор шаблона заново"
            )
        target = (
            await session.execute(
                select(DocumentTemplate, DocumentTemplateVersion)
                .join(
                    DocumentTemplateVersion,
                    DocumentTemplateVersion.template_id == DocumentTemplate.id,
                )
                .where(
                    DocumentTemplate.id == document.document_template_id,
                    DocumentTemplate.tenant_id == tenant_scope.tenant_id,
                    DocumentTemplate.legal_entity_id == document.legal_entity_id,
                    DocumentTemplate.doc_type == document.doc_type,
                    DocumentTemplate.is_active.is_(True),
                    DocumentTemplateVersion.id == version_id,
                    DocumentTemplateVersion.renderer == "docx",
                    DocumentTemplateVersion.status == "active",
                )
                .with_for_update(read=True)
            )
        ).first()
        if target is None:
            raise ManagedDocumentConflictError(
                "Выберите активную версию шаблона этого черновика"
            )
        if document.template_version_id == version_id:
            return document
        template, version = target
        if artifacts and not reset_editable_copy:
            raise ManagedDocumentConflictError(
                "Подтвердите замену рабочей копии с ручными правками"
            )
        snapshot = deepcopy(document.render_snapshot)
        if document.doc_type == "tn2":
            configure_tn2(snapshot, version)
        if document.doc_type == "offer":
            if snapshot.get("meta", {}).get("offer_terms") is not None:
                require_offer_blocks(version)
            elif supports_offer_blocks(version):
                save_offer_terms(snapshot, legacy=True)
        if snapshot.get("conditions", {}).get(
            "installation.two_stages"
        ) and not staged_template_is_supported(version.placeholder_schema or {}):
            raise ManagedDocumentConflictError(
                "Версия шаблона не поддерживает монтаж в два этапа"
            )
        source = await template_storage.read_persisted(
            tenant_id=tenant_scope.tenant_id,
            template_id=template.id,
            version=version.version,
            storage_key=version.source_storage_key,
            filename=version.source_filename or "template.docx",
            checksum_sha256=version.checksum_sha256,
        )
        readiness = await asyncio.to_thread(
            snapshot_customer_readiness,
            snapshot,
            source=source,
            document_type=document.doc_type,
        )
        if readiness["checked"]:
            snapshot.setdefault("meta", {})["customer_readiness"] = readiness
        # Verify rendering against the frozen facts before detaching a working copy.
        if is_stock_v2(document.doc_type, version.placeholder_schema):
            await asyncio.to_thread(stock_files, snapshot, pdf_only=True)
        else:
            await asyncio.to_thread(
                render_editable_draft,
                template=template,
                version=version,
                source=source,
                snapshot=snapshot,
            )
        await cls._discard_editable_copies(session, artifacts)
        document.google_edit_url = None
        document.google_file_id = None
        document.template_version_id = version.id
        document.render_snapshot = snapshot
        session.add(document)
        await ManagedDocumentService._commit(
            session, "Не удалось применить версию шаблона"
        )
        await session.refresh(document)
        return document

    @classmethod
    async def delete(cls, session, *, tenant_scope, document_id):
        from .lifecycle_service import ManagedDocumentService

        document, artifacts = await cls._load(
            session, tenant_scope=tenant_scope, document_id=document_id, lock=True
        )
        if await session.scalar(
            select(MaintenanceActPreparation.id).where(
                MaintenanceActPreparation.document_id == document_id
            )
        ):
            raise ManagedDocumentConflictError(
                "Черновик сохраняет связь с замечаниями ТО. Подготовьте новую версию явным действием"
            )
        await cls._discard_editable_copies(session, artifacts)
        await session.delete(document)
        await ManagedDocumentService._commit(
            session, "Не удалось удалить черновик документа"
        )
