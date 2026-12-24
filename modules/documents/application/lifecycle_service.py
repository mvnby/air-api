from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import select

from models import (
    DocumentArtifact,
    Order,
    OrderDocument,
    OrderStatus,
)
from models.tenancy import TenantScope
from modules.documents.domain import (
    DocumentLifecycleError,
    DocumentLifecycleState,
    DocumentStatus,
    B2C_NATIVE_DOCUMENT_TYPES,
    new_internal_reference,
    transition_document,
)
from modules.documents.infrastructure.artifact_storage import (
    DocumentArtifactStorage,
    StoredDocumentArtifact,
)
from modules.documents.infrastructure.numbering_repository import (
    DocumentNumberingRepository,
)
from modules.documents.infrastructure.renderers import PdfConverter
from modules.documents.infrastructure.template_source_storage import (
    TemplateSourceStorage,
)

from .contract_act_numbers import allocate_contract_act_number
from .artifact_helpers import artifact_row, list_artifacts, stored_artifact
from .customer_readiness import (
    source_customer_readiness,
    require_issue_readiness,
    check_saved_document_readiness,
)
from .editable_draft import EditableDraftError
from .draft_source_context import validate_draft_source_context
from .installation_context import staged_template_is_supported
from .editable_draft_issue import load_editable_draft_for_issue
from .context_builder import DocumentContextBuilder, DocumentContextSelection
from .errors import (
    DocumentRevisionConflictError,
    ManagedDocumentConflictError,
    ManagedDocumentGenerationError,
    ManagedDocumentNotFoundError,
)
from .framework_contracts import (
    archive_framework_contract, prepare_framework_registration, register_issued_framework,
)
from .issuance_artifacts import render_and_store_issued_artifacts
from .issuance_identity import reserve_official_identity
from modules.documents.domain.placeholder_catalog import ORDER_TECHNICAL_ACT_TYPES
from .open_contract_basis import validate_saved_basis_for_issue
from .order_completion_coverage import COVERAGE_KEY, require_scope_in_template, validate_act_before_number_reservation
from .offer_snapshot import replacement_offer_snapshot, supports_offer_blocks
from .waybill_paper import check_waybill_tax_profile, prepare_stock_files
from .replacement_guard import lock_replacement_target, require_no_replacement_draft
from .template_selection import (
    load_document_template_version,
    resolve_template_use_case,
    select_active_native_template,
)


@dataclass(frozen=True, slots=True)
class IssuedDocumentResult:
    document: OrderDocument
    artifacts: tuple[DocumentArtifact, ...]


class ManagedDocumentService:
    """Application lifecycle for native immutable CRM documents.

    Manager reserves the number before rendering so a draft retains its number
    after a failed render. Composed commands can manage the transactions for
    these stages themselves, persisting an audit and receipt for each.
    """

    @classmethod
    async def list_for_order(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        order_id: int,
    ) -> list[OrderDocument]:
        if (
            await cls._get_mutable_scoped_order(
                session,
                tenant_scope=tenant_scope,
                order_id=order_id,
                require_mutable=False,
            )
            is None
        ):
            raise ManagedDocumentNotFoundError("Заказ не найден")
        rows = (
            (
                await session.execute(
                    select(OrderDocument)
                    .where(OrderDocument.order_id == order_id)
                    .order_by(OrderDocument.created_at.desc(), OrderDocument.id.desc())
                )
            )
            .scalars()
            .all()
        )
        # Legacy rows are visible only through the already-proven scoped order.
        return [row for row in rows if row.tenant_id in {None, tenant_scope.tenant_id}]

    @classmethod
    async def get_document(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
    ) -> OrderDocument:
        document = await cls._get_scoped_document(
            session,
            tenant_scope=tenant_scope,
            document_id=document_id,
            for_update=False,
        )
        if document is None:
            raise ManagedDocumentNotFoundError("Документ не найден")
        return document

    @classmethod
    async def list_artifacts(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
    ) -> list[DocumentArtifact]:
        await cls.get_document(
            session,
            tenant_scope=tenant_scope,
            document_id=document_id,
        )
        return await cls._artifacts(session, tenant_scope.tenant_id, document_id)

    @staticmethod
    async def get_artifact(
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        artifact_id: str,
    ) -> DocumentArtifact:
        artifact = (
            await session.execute(
                select(DocumentArtifact)
                .join(
                    OrderDocument,
                    OrderDocument.id == DocumentArtifact.order_document_id,
                )
                .join(Order, Order.id == OrderDocument.order_id)
                .where(
                    DocumentArtifact.id == artifact_id,
                    DocumentArtifact.tenant_id == tenant_scope.tenant_id,
                    OrderDocument.tenant_id == tenant_scope.tenant_id,
                    Order.tenant_id == tenant_scope.tenant_id,
                    Order.storefront_id == tenant_scope.storefront_id,
                )
            )
        ).scalar_one_or_none()
        if artifact is None:
            raise ManagedDocumentNotFoundError("Файл документа не найден")
        return artifact

    @staticmethod
    def stored_artifact(artifact: DocumentArtifact) -> StoredDocumentArtifact:
        return stored_artifact(artifact)

    @classmethod
    async def create_draft(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        selection: DocumentContextSelection,
        template_id: int | None = None,
        replaces_document_id: int | None = None,
        expected_document_revision: str | None = None,
        expected_proposal_version: str | None = None,
        template_storage: TemplateSourceStorage | None = None,
        commit: bool = True,
    ) -> OrderDocument:
        if selection.document_type in {"offer", "contract"} or replaces_document_id is not None:
            # Use the same order-first locks as issue, void and draft disposition.
            await session.execute(select(Order.id).where(
                Order.id == selection.order_id, Order.tenant_id == tenant_scope.tenant_id,
                Order.storefront_id == tenant_scope.storefront_id,
            ).with_for_update())
        order = await cls._get_mutable_scoped_order(
            session,
            tenant_scope=tenant_scope,
            order_id=selection.order_id,
            require_mutable=True,
        )
        if order is None:
            raise ManagedDocumentNotFoundError("Заказ не найден")
        if selection.document_type == "contract_amendment" and template_id is None:
            from .contract_amendment_template import ensure_amendment_template
            await ensure_amendment_template(session, scope=tenant_scope,
                legal_entity_id=selection.legal_entity_id, storage=template_storage)
        if selection.document_type == "repair_defect_act":
            if order.workflow_type != "repair" or order.customer_id is None or selection.repair_defect is None:
                raise ManagedDocumentConflictError("Для дефектного акта нужен заказ на ремонт с клиентом и заключением")
            if template_id is None:
                from .repair_defect_template import ensure_repair_defect_template
                await ensure_repair_defect_template(session, scope=tenant_scope,
                    legal_entity_id=selection.legal_entity_id, storage=template_storage)
        if selection.document_type in {"retail_receipt", "warranty_certificate"} and template_id is None:
            from .sale_document_templates import ensure_sale_template
            await ensure_sale_template(session, scope=tenant_scope, selection=selection, storage=template_storage)
        if selection.document_type == "participant_statement" and template_id is None:
            from .participant_statement_template import ensure_initial_participant_template
            await ensure_initial_participant_template(session, scope=tenant_scope,
                legal_entity_id=selection.legal_entity_id, storage=template_storage)
        contract_scenario, business_role = resolve_template_use_case(selection)
        template, version = await select_active_native_template(
            session,
            tenant_scope=tenant_scope,
            legal_entity_id=selection.legal_entity_id,
            document_type=selection.document_type,
            template_id=template_id,
            contract_scenario=contract_scenario,
            business_role=business_role,
        )
        if (
            selection.consumer_terms is not None
            and selection.consumer_terms.installation_two_stages
            and not staged_template_is_supported(version.placeholder_schema or {})
        ):
            raise ManagedDocumentConflictError(
                "Обновите шаблон заказ-акта: выбранная версия не поддерживает монтаж в два этапа"
            )
        replacement_source = None
        if replaces_document_id is not None:
            replacement_source = await lock_replacement_target(
                session,
                tenant_scope=tenant_scope,
                order_id=selection.order_id,
                document_type=selection.document_type,
                target_document_id=replaces_document_id,
            )
            if expected_document_revision is not None:
                from .draft_parameters import draft_revision
                artifacts = await cls._artifacts(session, tenant_scope.tenant_id, replacement_source.id)
                if draft_revision(replacement_source, artifacts) != expected_document_revision:
                    raise ManagedDocumentConflictError("Исходный документ изменился. Откройте текущую редакцию")

        if replacement_source is not None and selection.document_type in B2C_NATIVE_DOCUMENT_TYPES:
            from .consumer_replacement import consumer_replacement_snapshot
            snapshot = await consumer_replacement_snapshot(session, tenant_scope=tenant_scope,
                source=replacement_source, selection=selection, version=version)
        elif replacement_source is not None and selection.document_type == "offer" and (
            expected_document_revision is not None or selection.offer_terms is not None or supports_offer_blocks(version)
            or (replacement_source.render_snapshot or {}).get("meta", {}).get("offer_terms") is not None
        ):
            if expected_document_revision is None:
                raise ManagedDocumentConflictError("Укажите версию исходного КП")
            snapshot = await replacement_offer_snapshot(session, tenant_scope, replacement_source, selection, version)
        elif selection.document_type == "contract_amendment" and replaces_document_id is not None:
            from .contract_amendments import build_snapshot
            snapshot = await build_snapshot(session, scope=tenant_scope, selection=selection, replacing=replacement_source)
        else:
            snapshot = await DocumentContextBuilder.build(
                session, replacement_source=replacement_source,
                tenant_scope=tenant_scope,
                selection=selection,
                template=template,
                template_version=version,
                template_storage=template_storage,
            )
        if (selection.document_type == "contract" and selection.business_terms.payment_mode != "percent"
                and snapshot["meta"].get("proposal_id") and not expected_proposal_version):
            raise ManagedDocumentConflictError("Проверьте суммы в предпросмотре и передайте версию предложения")
        if expected_proposal_version is not None:
            from services.order_proposal_version import proposal_version
            proposal_id = snapshot["meta"].get("proposal_id")
            if selection.document_type == "contract":
                from .payment_schedule import payment_version
                current = payment_version(snapshot["meta"].get("contract_proposal_version"),
                                          selection.business_terms.payment_mode, snapshot["meta"]["payment_lines"])
            else:
                current = await proposal_version(session, selection.order_id, proposal_id) if proposal_id else None
            if current != expected_proposal_version:
                raise ManagedDocumentConflictError("Предложение изменилось. Откройте текущий состав и цены")
        readiness = await source_customer_readiness(
            snapshot,
            template=template,
            version=version,
            template_storage=template_storage,
            document_type=selection.document_type,
            check_party_roles=True,
        )
        if readiness["checked"]:
            snapshot["meta"]["customer_readiness"] = readiness
        internal_reference = new_internal_reference()
        issue_datetime = datetime.combine(selection.issue_date, time.min)
        document = OrderDocument(
            tenant_id=tenant_scope.tenant_id,
            legal_entity_id=selection.legal_entity_id,
            order_id=selection.order_id,
            proposal_id=snapshot["meta"].get("proposal_id"),
            base_document_id=snapshot["meta"].get("base_document_id"),
            base_customer_contract_id=snapshot["meta"].get("base_customer_contract_id"),
            document_template_id=template.id,
            template_version_id=version.id,
            scope_customer_branch_id=selection.scope_customer_branch_id,
            scope_title=selection.scope_title,
            scope_address=selection.scope_address,
            scope_meta={
                "service_line_ids": list(selection.scope_service_line_ids),
                "service_line_quantities": dict(
                    selection.scope_service_line_quantities or {}
                ),
                "product_line_ids": list(selection.scope_product_line_ids or ()),
                **(selection.technical_act_scope.identifiers() if selection.technical_act_scope else {}),
                **({"site_ids": selection.completion_act_scope.site_ids} if selection.completion_act_scope else {}),
            },
            doc_type=str(selection.document_type).strip().lower(),
            business_role=snapshot["meta"].get("business_role"),
            status=DocumentStatus.DRAFT.value,
            internal_reference=internal_reference,
            snapshot_version=int(snapshot["schema_version"]),
            render_snapshot=snapshot,
            replaces_document_id=replaces_document_id,
            number=internal_reference,
            date=issue_datetime,
            google_file_id=None,
            google_edit_url=None,
        )
        session.add(document)
        if replacement_source is not None and selection.document_type in B2C_NATIVE_DOCUMENT_TYPES:
            document.scope_customer_branch_id = replacement_source.scope_customer_branch_id
            document.scope_title = replacement_source.scope_title
            document.scope_address = replacement_source.scope_address
            document.scope_meta = dict(replacement_source.scope_meta or {})
        elif replacement_source is not None and selection.document_type == "offer":
            document.scope_customer_branch_id = replacement_source.scope_customer_branch_id
            document.scope_title = replacement_source.scope_title
            document.scope_address = replacement_source.scope_address
            document.scope_meta = dict(replacement_source.scope_meta or {})
        if commit:
            await cls._commit(session, "Не удалось создать черновик документа")
            await session.refresh(document)
        else:
            await session.flush()
        return document

    @classmethod
    async def delete_draft(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
    ) -> None:
        from .draft_mutations import ManagedDocumentDraftMutationService

        await ManagedDocumentDraftMutationService.delete(
            session, tenant_scope=tenant_scope, document_id=document_id
        )

    @classmethod
    async def validate_issue_customer_readiness(
        cls, session, *, tenant_scope, document_id, template_storage,
        participant_statement_confirmed=False,
    ):
        document = await cls.get_document(
            session, tenant_scope=tenant_scope, document_id=document_id
        )
        if document.status == DocumentStatus.DISCARDED:
            raise ManagedDocumentConflictError("Черновик завершён")
        if (document.doc_type == "participant_statement" and document.status == "draft"
                and not participant_statement_confirmed):
            raise ManagedDocumentConflictError("Перед выпуском подтвердите текст заявления, факты и требования конкретной закупки")
        return require_issue_readiness(await check_saved_document_readiness(
            session,
            tenant_scope=tenant_scope,
            document=document,
            template_storage=template_storage,
        ))

    @classmethod
    async def issue(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
        template_storage: TemplateSourceStorage,
        artifact_storage: DocumentArtifactStorage,
        pdf_converter: PdfConverter,
        verified_remote_revision: str | None = None,
        participant_statement_confirmed: bool = False,
        participant_statement_confirmed_by: str | None = None,
        confirmed_previous_act_number: int | None = None,
        confirmed_previous_act_by: str | None = None,
        expected_previous_act_id: int | None = None,
        commit: bool = True,
        reserve_only: bool = False,
    ) -> IssuedDocumentResult:
        """Reserve a number and publish immutable files, or stop after reservation."""
        document = await cls._get_scoped_document(
            session,
            tenant_scope=tenant_scope,
            document_id=document_id,
            for_update=True,
        )
        if document is None:
            raise ManagedDocumentNotFoundError("Документ не найден")
        if document.status in {
            DocumentStatus.ISSUED.value,
            DocumentStatus.SENT.value,
            DocumentStatus.SIGNED.value,
        }:
            return IssuedDocumentResult(
                document=document,
                artifacts=tuple(
                    await cls._artifacts(session, tenant_scope.tenant_id, document_id)
                ),
            )
        if document.status != DocumentStatus.DRAFT.value:
            raise ManagedDocumentConflictError(
                "Документ нельзя выпустить в текущем статусе"
            )
        if not commit and not reserve_only and not document.official_number:
            raise ManagedDocumentConflictError("Сначала зарезервируйте официальный номер документа")
        if not document.internal_reference or not document.legal_entity_id:
            raise ManagedDocumentConflictError(
                "Черновик не относится к управляемому документному контуру"
            )
        if not document.render_snapshot or not document.template_version_id:
            raise ManagedDocumentConflictError(
                "У черновика отсутствует снимок или версия шаблона"
            )
        await validate_draft_source_context(session, document)
        # Keep specific amendment basis conflicts ahead of the generic readiness gate.
        from .contract_amendments import validate_for_issue
        await validate_for_issue(session, scope=tenant_scope, document=document)
        readiness = require_issue_readiness(await check_saved_document_readiness(
            session,
            tenant_scope=tenant_scope,
            document=document,
            template_storage=template_storage,
            check_offer_source=False,
        ))
        # Validate the frozen customer and term before reserving an official number.
        await prepare_framework_registration(session, document, tenant_scope)
        if document.doc_type == "participant_statement" and not participant_statement_confirmed:
            raise ManagedDocumentConflictError("Перед выпуском подтвердите текст заявления, факты и требования конкретной закупки")
        await validate_saved_basis_for_issue(session, document=document, scope=tenant_scope)
        replacement_source_id = document.replaces_document_id
        if replacement_source_id is not None:
            await lock_replacement_target(
                session,
                tenant_scope=tenant_scope,
                order_id=document.order_id,
                document_type=document.doc_type,
                target_document_id=replacement_source_id,
                replacement_document_id=document.id,
            )

        template, version = await load_document_template_version(
            session,
            tenant_scope=tenant_scope,
            document=document,
        )
        await validate_act_before_number_reservation(session, document)
        if (document.render_snapshot.get("meta") or {}).get(COVERAGE_KEY):
            require_scope_in_template(version.placeholder_schema)
        check_waybill_tax_profile(document.render_snapshot, version.placeholder_schema, document.doc_type)
        editable_source: bytes | None = None
        required_placeholder_counts: dict[str, int] | None = None
        source_artifact = next(
            (
                item
                for item in await cls._artifacts(
                    session, tenant_scope.tenant_id, document_id
                )
                if item.kind == "source_docx"
            ),
            None,
        )
        if source_artifact is not None:
            try:
                issue_source = await load_editable_draft_for_issue(
                    session,
                    tenant_id=tenant_scope.tenant_id,
                    document_id=document_id,
                    source_artifact=source_artifact,
                    placeholder_schema=version.placeholder_schema or {},
                    artifact_storage=artifact_storage,
                    verified_remote_revision=verified_remote_revision,
                )
                editable_source = issue_source.content
                required_placeholder_counts = (
                    issue_source.required_placeholder_counts
                )
            except (EditableDraftError, FileNotFoundError, TypeError, ValueError) as exc:
                raise ManagedDocumentConflictError(
                    "Отредактированный черновик повреждён или потерял служебные поля выпуска"
                ) from exc
        issued_on = document.official_date or document.date.date()
        prepared_files = await prepare_stock_files(
            document=document, template=template, version=version, issued_on=issued_on,
            editable_source=editable_source, required_placeholder_counts=required_placeholder_counts,
            template_storage=template_storage, pdf_converter=pdf_converter,
        )
        if (document.doc_type == "act" and document.base_customer_contract_id
                and document.contract_act_number is None and document.official_number is None):
            document.contract_act_number = await allocate_contract_act_number(
                session, contract_id=document.base_customer_contract_id,
                issuing_document=document,
                confirmed_by=confirmed_previous_act_by,
                storefront_id=tenant_scope.storefront_id,
                confirmed_previous_act_number=confirmed_previous_act_number,
                expected_previous_act_id=expected_previous_act_id,
            )
        had_reservation = document.official_number is not None
        official_full_number = await reserve_official_identity(
            session, document=document, tenant_scope=tenant_scope, issued_on=issued_on,
        )
        snapshot, values = document.render_snapshot, document.render_snapshot["values"]
        if readiness["checked"] and not had_reservation:
            snapshot.setdefault("meta", {})["customer_readiness"] = readiness
        session.add(document)
        if commit:
            await cls._commit(session, "Не удалось зарезервировать номер документа")
        else:
            await session.flush()
        if reserve_only:
            return IssuedDocumentResult(document=document, artifacts=())

        try:
            stored_docx, stored_pdf = await render_and_store_issued_artifacts(
                tenant_id=tenant_scope.tenant_id,
                document_id=document_id,
                document_type=document.doc_type,
                official_full_number=official_full_number,
                contract_act_number=document.contract_act_number,
                template=template,
                version=version,
                snapshot=snapshot,
                official_values=values,
                editable_source=editable_source,
                required_placeholder_counts=required_placeholder_counts,
                template_storage=template_storage,
                artifact_storage=artifact_storage,
                pdf_converter=pdf_converter,
                prepared_files=prepared_files,
            )
        except Exception as exc:
            raise ManagedDocumentGenerationError(
                "Документ сохранил номер, но генерация DOCX/PDF не завершилась; повторите выпуск"
            ) from exc

        if commit:
            document = await cls._get_scoped_document(
                session,
                tenant_scope=tenant_scope,
                document_id=document_id,
                for_update=True,
            )
            if document is None:
                raise ManagedDocumentNotFoundError("Документ не найден")
            if document.status != DocumentStatus.DRAFT.value:
                if document.status in {
                    DocumentStatus.ISSUED.value,
                    DocumentStatus.SENT.value,
                    DocumentStatus.SIGNED.value,
                }:
                    return IssuedDocumentResult(
                        document=document,
                        artifacts=tuple(
                            await cls._artifacts(
                                session, tenant_scope.tenant_id, document_id
                            )
                        ),
                    )
                raise ManagedDocumentConflictError(
                    "Статус документа изменился во время генерации"
                )
            if document.replaces_document_id != replacement_source_id:
                raise ManagedDocumentConflictError(
                    "Связь с исходным документом изменена. Проверьте черновик и повторите выпуск"
                )
            await validate_draft_source_context(session, document)

        await validate_for_issue(session, scope=tenant_scope, document=document)
        if document.doc_type == "participant_statement":
            from copy import deepcopy
            confirmed_snapshot = deepcopy(document.render_snapshot)
            confirmed_snapshot["meta"]["participant_statement_confirmation"] = {
                "confirmed": True, "confirmed_at": datetime.now(timezone.utc).isoformat(),
                "confirmed_by": participant_statement_confirmed_by,
                "issued_docx_checksum": stored_docx.checksum_sha256,
                "source_docx_checksum": source_artifact.checksum_sha256 if source_artifact else None,
            }
            document.render_snapshot = confirmed_snapshot
        existing = await cls._artifacts(session, tenant_scope.tenant_id, document_id)
        existing_kinds = {item.kind for item in existing}
        if "rendered_docx" not in existing_kinds:
            session.add(artifact_row(stored_docx))
        if "pdf" not in existing_kinds:
            session.add(artifact_row(stored_pdf))
        await register_issued_framework(session, document, tenant_scope)
        state = transition_document(
            cls._lifecycle_state(document),
            DocumentStatus.ISSUED,
        )
        cls._apply_lifecycle(document, state)
        await DocumentNumberingRepository.mark_assigned(
            session,
            tenant_id=tenant_scope.tenant_id,
            document_id=document_id,
        )
        if replacement_source_id is not None:
            original = await lock_replacement_target(
                session,
                tenant_scope=tenant_scope,
                order_id=document.order_id,
                document_type=document.doc_type,
                target_document_id=replacement_source_id,
                replacement_document_id=document_id,
            )
            try:
                replacement_state = transition_document(
                    cls._lifecycle_state(original),
                    DocumentStatus.REPLACED,
                    replacement_document_id=document_id,
                )
            except DocumentLifecycleError as exc:
                raise ManagedDocumentConflictError(
                    "Заменяемый документ изменил статус во время выпуска"
                ) from exc
            cls._apply_lifecycle(original, replacement_state)
            await archive_framework_contract(session, original)
            session.add(original)
        session.add(document)
        if commit:
            await cls._commit(session, "Не удалось завершить выпуск документа")
            await session.refresh(document)
        else:
            await session.flush()
        return IssuedDocumentResult(
            document=document,
            artifacts=tuple(
                await cls._artifacts(session, tenant_scope.tenant_id, document_id)
            ),
        )

    @classmethod
    async def void(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
        reason: str,
        expected_revision: str | None = None,
        commit: bool = True,
    ) -> OrderDocument:
        document = await cls._get_scoped_document(
            session,
            tenant_scope=tenant_scope,
            document_id=document_id,
            for_update=True,
        )
        if document is None:
            raise ManagedDocumentNotFoundError("Документ не найден")
        if expected_revision is not None:
            from .draft_parameters import draft_revision

            if document.status == DocumentStatus.VOID and document.void_reason == reason.strip():
                return document
            artifacts = await cls._artifacts(session, tenant_scope.tenant_id, document_id)
            current_revision = draft_revision(document, artifacts)
            if expected_revision != current_revision:
                raise DocumentRevisionConflictError(
                    document_id=document_id, revision=current_revision, status=document.status,
                )
        await require_no_replacement_draft(session, tenant_scope=tenant_scope, source=document)
        if document.doc_type == "contract_amendment":
            from .contract_amendments import load_basis
            await load_basis(session, scope=tenant_scope, order_id=document.order_id,
                             basis_id=document.base_document_id, lock=True, require_active=False)
        state = transition_document(
            cls._lifecycle_state(document),
            DocumentStatus.VOID,
            void_reason=reason,
        )
        cls._apply_lifecycle(document, state)
        await archive_framework_contract(session, document)
        await DocumentNumberingRepository.mark_void(
            session,
            tenant_id=tenant_scope.tenant_id,
            document_id=document_id,
        )
        session.add(document)
        if commit:
            await cls._commit(session, "Не удалось аннулировать документ")
            await session.refresh(document)
        else:
            await session.flush()
        return document

    @staticmethod
    async def _get_mutable_scoped_order(
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        order_id: int,
        require_mutable: bool,
    ) -> Order | None:
        order = (
            await session.execute(
                select(Order).where(
                    Order.id == order_id,
                    Order.tenant_id == tenant_scope.tenant_id,
                    Order.storefront_id == tenant_scope.storefront_id,
                )
            )
        ).scalar_one_or_none()
        if order is not None and require_mutable and order.status == OrderStatus.CLOSED:
            raise ManagedDocumentConflictError(
                "Заказ завершён: документы доступны только для просмотра и повторной отправки"
            )
        return order

    @staticmethod
    async def _get_scoped_document(
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        document_id: int,
        for_update: bool,
    ) -> OrderDocument | None:
        if for_update:
            # Order commands lock the order before its documents. Use the same
            # lock order for Manager edits and both stages of Manager issuance.
            await session.execute(select(Order.id).join(OrderDocument, OrderDocument.order_id == Order.id).where(
                OrderDocument.id == document_id,
                OrderDocument.tenant_id == tenant_scope.tenant_id,
                Order.tenant_id == tenant_scope.tenant_id, Order.storefront_id == tenant_scope.storefront_id,
            ).with_for_update(of=Order))
        statement = (
            select(OrderDocument)
            .join(Order, Order.id == OrderDocument.order_id)
            .where(
                OrderDocument.id == document_id,
                OrderDocument.tenant_id == tenant_scope.tenant_id,
                Order.tenant_id == tenant_scope.tenant_id,
                Order.storefront_id == tenant_scope.storefront_id,
            )
            .options(selectinload(OrderDocument.document_template))
        )
        if for_update:
            statement = statement.with_for_update(of=OrderDocument).execution_options(populate_existing=True)
        document = (await session.execute(statement)).scalar_one_or_none()
        if document is not None and for_update and (
            document.doc_type in ({"maintenance_defect_act", "participant_statement", "repair_defect_act"} | ORDER_TECHNICAL_ACT_TYPES) or
            (document.doc_type == "act" and (document.render_snapshot or {}).get("meta", {}).get(COVERAGE_KEY)) or
            (document.status == "draft" and document.doc_type in {"retail_receipt", "warranty_certificate"})
        ):
            await ManagedDocumentService._get_mutable_scoped_order(session, tenant_scope=tenant_scope, order_id=document.order_id, require_mutable=True)
        return document

    @staticmethod
    async def _artifacts(
        session: AsyncSession,
        tenant_id: int,
        document_id: int,
    ) -> list[DocumentArtifact]:
        return await list_artifacts(session, tenant_id, document_id)

    @staticmethod
    def _lifecycle_state(document: OrderDocument) -> DocumentLifecycleState:
        try:
            status = DocumentStatus(str(document.status))
        except ValueError as exc:
            raise ManagedDocumentConflictError(
                "Документ не относится к управляемому жизненному циклу"
            ) from exc
        return DocumentLifecycleState(
            status=status,
            issued_at=document.issued_at,
            sent_at=document.sent_at,
            signed_at=document.signed_at,
            voided_at=document.voided_at,
            void_reason=document.void_reason,
        )

    @staticmethod
    def _apply_lifecycle(
        document: OrderDocument, state: DocumentLifecycleState
    ) -> None:
        document.status = state.status.value
        document.issued_at = state.issued_at
        document.sent_at = state.sent_at
        document.signed_at = state.signed_at
        document.voided_at = state.voided_at
        document.void_reason = state.void_reason

    @staticmethod
    async def _commit(session: AsyncSession, message: str) -> None:
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise ManagedDocumentConflictError(message) from exc
