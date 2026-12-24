from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any, Iterable, Mapping, Sequence

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import select

from models import (
    CustomerBranch,
    CustomerContract,
    DocumentLegalEntity,
    DocumentTemplate,
    DocumentTemplateVersion,
    Order,
    OrderDocument,
    OrderProductLink,
    OrderServiceLink,
)
from models.tenancy import TenantScope
from services.customer_party import is_business_customer_type
from modules.documents.domain.customer_facts import invoice_buyer_conditions
from modules.documents.domain.party import (
    SELF,
    customer_document_entity_type,
    entity_type_label,
    normalize_signing_mode,
    party_conditions,
)
from modules.documents.domain import (
    ActTerms,
    B2C_NATIVE_DOCUMENT_TYPES,
    BusinessDocumentTerms,
    ConsumerDocumentTerms,
    SUPPORTED_NATIVE_DOCUMENT_TYPES,
    TransportTerms,
    WAYBILL_DOCUMENT_TYPES,
)
from modules.documents.domain.placeholder_catalog import ORDER_TECHNICAL_ACT_TYPES
from modules.documents.domain.repair_defect import RepairDefect
from modules.documents.domain.participant_statement import ParticipantStatement
from .business_context import (
    BusinessDocumentContextError,
    build_business_document_context,
    adopt_edited_repair_warranty,
    with_default_goods_warranty,
    with_repair_contract_warranty,
)

from .consumer_context import (
    ConsumerDocumentContextError,
    build_consumer_document_context,
)
from modules.documents.domain.consumer_terms import CUSTOMER_EQUIPMENT_WORK_ACTS
from .commercial_rows import line_rows
from .errors import ManagedDocumentConflictError
from .open_contract_basis import resolve_native_basis
from .party_roles import resolve_party_roles
from modules.documents.infrastructure.template_source_storage import TemplateSourceStorage
from modules.documents.domain.roles import PARTY_ROLE_DOCUMENT_TYPES, party_role_values
from .consumer_equipment import resolve_consumer_equipment_defaults
from modules.documents.domain.tn2_sender import personal_name
from modules.documents.domain.waybill_composition import WaybillComposition
from .logistics_rows import build_logistics_rows, waybill_composition_source
from .tn2_sender import configure_tn2
from .transport_context import build_transport_document_context
from .value_formatters import amount_in_words, money, number_in_words, quantity
from .draft_parameters import json_terms, read_draft_parameters
from .order_technical_act_snapshot import OrderTechnicalActScope, extend_technical_act_snapshot
from .order_completion_coverage import COVERAGE_KEY, CompletionActScope, require_scope_in_template, selected_coverage
from modules.documents.domain.contract_amendment import ContractAmendmentTerms
from modules.documents.domain.offer_terms import OfferDetails, OfferTermsPatch
from .offer_snapshot import (
    freeze_offer_details, offer_customer_version, require_offer_blocks, save_offer_terms, supports_offer_blocks,
)


class DocumentContextError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class DocumentContextSelection:
    order_id: int
    document_type: str
    legal_entity_id: int
    issue_date: date
    issue_city: str | None = None
    proposal_id: int | None = None
    base_document_id: int | None = None
    base_customer_contract_id: int | None = None
    scope_customer_branch_id: int | None = None
    scope_title: str | None = None
    scope_address: str | None = None
    scope_service_line_ids: tuple[int, ...] = ()
    scope_service_line_quantities: Mapping[int, int] | None = None
    scope_product_line_ids: tuple[int, ...] | None = None
    scope_product_line_quantities: Mapping[int, int] | None = None
    completion_act_scope: CompletionActScope | None = None
    business_role: str | None = None
    document_role_type: str | None = None
    consumer_terms: ConsumerDocumentTerms | None = None
    # Transport records omitted fields so a replacement can merge a partial correction.
    consumer_terms_fields: frozenset[str] | None = None
    business_terms: BusinessDocumentTerms | None = None
    offer_terms: OfferTermsPatch | None = None
    offer_details: OfferDetails | None = None
    act_terms: ActTerms | None = None
    transport_terms: TransportTerms | None = None
    waybill_composition: WaybillComposition | None = None
    maintenance_preparation_id: int | None = None
    participant_statement: ParticipantStatement | None = None
    repair_defect: RepairDefect | None = None
    technical_act_scope: OrderTechnicalActScope | None = None
    amendment_terms: ContractAmendmentTerms | None = None
    amendment_basis_revision: str | None = None
    receipt_note: str | None = None
    warranty_equipment_id: int | None = None


class DocumentContextBuilder:
    """Build a JSON-safe immutable source snapshot without mutating ORM state."""

    SNAPSHOT_VERSION = 5
    NATIVE_TYPES = SUPPORTED_NATIVE_DOCUMENT_TYPES
    CLOSING_TYPES = frozenset({"act", "tn2", "ttn1"})

    @classmethod
    async def waybill_source(cls, session, *, order_id: int, tenant_scope: TenantScope, proposal_id: int | None):
        from .errors import ManagedDocumentNotFoundError

        order = await cls._load_order(session, order_id=order_id, tenant_scope=tenant_scope)
        if order is None:
            raise ManagedDocumentNotFoundError("Заказ не найден")
        _, products, _ = cls._select_proposal_lines(order, proposal_id)
        try:
            return waybill_composition_source(products)
        except ValueError as exc:
            raise DocumentContextError("Проверьте названия, количество и цены товаров выбранного предложения") from exc

    @classmethod
    async def build(
        cls,
        session: AsyncSession,
        *,
        tenant_scope: TenantScope,
        selection: DocumentContextSelection,
        template: DocumentTemplate | None = None,
        template_version: DocumentTemplateVersion | None = None,
        template_storage: TemplateSourceStorage | None = None,
        replacement_source=None,
    ) -> dict[str, Any]:
        document_type = str(selection.document_type or "").strip().lower()
        if selection.completion_act_scope is not None and document_type != "act":
            raise DocumentContextError("Перечень объектов доступен для акта оказанных услуг")
        if selection.waybill_composition is not None and document_type not in WAYBILL_DOCUMENT_TYPES:
            raise DocumentContextError("Состав накладной доступен только для ТН-2 и ТТН-1")
        if document_type not in cls.NATIVE_TYPES:
            raise DocumentContextError(
                "Тип документа пока не поддерживается нативным генератором"
            )
        if (
            selection.consumer_terms is not None
            and document_type not in B2C_NATIVE_DOCUMENT_TYPES
        ):
            raise DocumentContextError(
                "Параметры документа физлицу нельзя передать для этого типа документа"
            )
        if (
            selection.business_terms is not None
            and document_type in B2C_NATIVE_DOCUMENT_TYPES
        ):
            raise DocumentContextError(
                "Параметры B2B нельзя передать для B2C заказ-акта"
            )
        if (
            selection.transport_terms is not None
            and document_type not in WAYBILL_DOCUMENT_TYPES
        ):
            raise DocumentContextError(
                "Транспортные реквизиты доступны только для ТН-2 и ТТН-1"
            )
        if (document_type in ORDER_TECHNICAL_ACT_TYPES) != (selection.technical_act_scope is not None):
            raise DocumentContextError("Подготовьте технический акт из сохранённых осмотров одного объекта")
        if document_type == "maintenance_defect_act" and selection.maintenance_preparation_id is None:
            raise DocumentContextError("Подготовьте дефектный акт через выбранные замечания ТО")
        if (document_type == "repair_defect_act") != (selection.repair_defect is not None):
            raise DocumentContextError("Заключение требуется только для дефектного акта ремонта")
        if selection.receipt_note is not None and (document_type != "retail_receipt" or len(selection.receipt_note) > 1500):
            raise DocumentContextError("Недопустимое примечание к товарному чеку")
        if (document_type == "warranty_certificate") != (selection.warranty_equipment_id is not None):
            raise DocumentContextError("Для гарантийного талона выберите оборудование")
        if (document_type == "participant_statement") != (selection.participant_statement is not None):
            raise DocumentContextError("Реквизиты заявления участника обязательны только для заявления")
        business_role = cls._business_role(document_type, selection.business_role)
        order = await cls._load_order(
            session,
            order_id=selection.order_id,
            tenant_scope=tenant_scope,
        )
        if order is None:
            raise DocumentContextError("Заказ не найден")
        if document_type == "contract_amendment":
            from .contract_amendments import build_snapshot
            return await build_snapshot(session, scope=tenant_scope, selection=selection)
        if selection.amendment_terms is not None or selection.amendment_basis_revision is not None:
            raise DocumentContextError("Параметры допсоглашения доступны только для допсоглашения")
        if document_type == "repair_defect_act" and (order.workflow_type != "repair" or order.customer_id is None):
            raise DocumentContextError("Для дефектного акта нужен заказ на ремонт с выбранным клиентом")
        if (document_type == "contract" and selection.business_terms
                and selection.business_terms.contract_scenario == "framework"):
            if order.customer is None or not is_business_customer_type(order.customer.type):
                raise DocumentContextError("Для рамочного договора выберите организацию или ИП")
            if selection.business_terms.valid_until and selection.business_terms.valid_until < selection.issue_date:
                raise DocumentContextError("Срок рамочного договора заканчивается до даты выпуска")
        legal_entity = await session.get(DocumentLegalEntity, selection.legal_entity_id)
        if (
            legal_entity is None
            or legal_entity.tenant_id != tenant_scope.tenant_id
            or legal_entity.status != "active"
        ):
            raise DocumentContextError("Активное юридическое лицо не найдено")

        proposal_id, product_links, service_links = cls._select_proposal_lines(
            order,
            selection.proposal_id,
            for_contract=document_type == "contract",
        )
        if document_type == "contract" and replacement_source is not None:
            original = (replacement_source.render_snapshot or {}).get("meta") or {}
            if (replacement_source.legal_entity_id != selection.legal_entity_id
                    or replacement_source.proposal_id != proposal_id
                    or original.get("customer_id", order.customer_id) != order.customer_id):
                raise ManagedDocumentConflictError(
                    "Для редакции договора сохраните заказчика, предложение и юридическое лицо исходного документа"
                )
        product_links, service_lines = cls._apply_line_scope(
            product_links,
            service_links,
            document_type=document_type,
            service_ids=selection.scope_service_line_ids,
            service_quantities=selection.scope_service_line_quantities or {},
            product_ids=selection.scope_product_line_ids,
        )
        if selection.technical_act_scope is not None:
            product_links, service_lines = [], []
        completion_coverage = None
        if selection.completion_act_scope is not None:
            if template_version is not None:
                require_scope_in_template(template_version.placeholder_schema)
            completion_coverage = selected_coverage(
                selection.completion_act_scope, product_links, service_lines, selection.scope_product_line_quantities or {},
            )
        try:
            base_document, base_contract = await resolve_native_basis(
                session, order=order, document_type=document_type,
                issuer_id=selection.legal_entity_id, issue_date=selection.issue_date,
                base_document_id=selection.base_document_id,
                base_customer_contract_id=selection.base_customer_contract_id,
            )
        except ManagedDocumentConflictError as exc:
            raise DocumentContextError(str(exc)) from exc
        if (
            document_type in (cls.CLOSING_TYPES | ORDER_TECHNICAL_ACT_TYPES)
            and base_document is None
            and base_contract is None
        ):
            raise DocumentContextError(
                "Для закрывающего документа нужен договор или акцептованный счет-оферта"
            )

        if (completion_coverage and base_document and base_document.proposal_id is not None
                and base_document.proposal_id != proposal_id):
            raise DocumentContextError("Документ-основание подготовлен по другому предложению")

        role_type = role_source = None
        if document_type in PARTY_ROLE_DOCUMENT_TYPES:
            try:
                role_type, role_source = await resolve_party_roles(
                    session, selection=selection, order=order,
                    base_document=base_document, base_contract=base_contract,
                    template=template, version=template_version,
                    template_storage=template_storage,
                )
            except ValueError as exc:
                raise DocumentContextError(str(exc)) from exc
        elif selection.document_role_type is not None:
            raise DocumentContextError("Названия сторон доступны для договора, счета, КП и акта")

        from services.installation_estimate_projection import frozen_installation_descriptions

        installation_descriptions = await frozen_installation_descriptions(
            session, [item for item, _ in service_lines],
        )
        if document_type in {"tn2", "ttn1"}:
            try:
                rows = build_logistics_rows(product_links, selection.waybill_composition)
            except ValueError as exc:
                raise DocumentContextError(str(exc)) from exc
        else:
            rows = line_rows(
                product_links, service_lines, installation_descriptions,
                product_quantities=selection.scope_product_line_quantities,
            )
        contract_lines = []
        if document_type == "contract":
            from .payment_schedule import payment_lines
            contract_lines = payment_lines(product_links, service_lines, rows)
            # Sum the displayed net rows, including rounding at the line boundary.
            for row in rows:
                row["line.amount_raw"] = row["line.amount"]
        vat_label = "с НДС" if legal_entity.is_vat_payer else "без НДС"
        for row in rows:
            row["line.vat_label"] = vat_label
        total = sum(
            (Decimal(row["line.amount_raw"]) for row in rows),
            Decimal("0"),
        )
        total_quantity = sum(
            (
                Decimal(row.get("line.quantity_raw", row["line.quantity"]))
                for row in rows
            ),
            Decimal("0"),
        )
        total_weight = sum(
            (Decimal(row.get("line.mass_raw", "0")) for row in rows),
            Decimal("0"),
        )
        issue_date = selection.issue_date
        seller_requisites = {
            str(key or "").strip().lower(): _requisite_text(value)
            for key, value in (legal_entity.requisites or {}).items()
            if str(key or "").strip() and key != "offer_term_profiles"
        }
        consumer_terms = selection.consumer_terms
        if consumer_terms is not None and consumer_terms.equipment_id is not None:
            from .consumer_equipment import resolve_linked_equipment
            consumer_terms = await resolve_linked_equipment(
                session, tenant_scope=tenant_scope, order=order, terms=consumer_terms,
            )
        if document_type == "b2c_supply_installation_act":
            consumer_terms = await resolve_consumer_equipment_defaults(
                session, product_links=product_links, terms=consumer_terms,
                issue_date=selection.issue_date,
            )
        try:
            consumer_context = build_consumer_document_context(
                document_type=document_type,
                terms=consumer_terms,
                seller_requisites=seller_requisites,
                total_amount=total,
            )
        except ConsumerDocumentContextError as exc:
            raise DocumentContextError(str(exc)) from exc
        business_terms = with_repair_contract_warranty(
            selection.business_terms, document_type=document_type, source=replacement_source,
        )
        if document_type == "offer" and supports_offer_blocks(template_version) and business_terms is None:
            from services.order_commercial_terms_service import commercial_terms_response
            from .draft_mutations import domain_terms

            reviewed = commercial_terms_response(order)
            if reviewed.confirmed and reviewed.proposed is not None:
                business_terms = replace(domain_terms("business_terms", reviewed.proposed.model_dump(mode="json")),
                    contract_scenario=None)
        resolved_business_terms = with_default_goods_warranty(
            business_terms,
            configured_months=seller_requisites.get(
                "default_goods_warranty_months"
            ),
        )
        try:
            business_context = build_business_document_context(
                document_type=document_type,
                terms=resolved_business_terms,
                lines=contract_lines,
                act_terms=selection.act_terms,
                order_additional_conditions=order.additional_conditions,
                total_amount=total,
            )
        except BusinessDocumentContextError as exc:
            raise DocumentContextError(str(exc)) from exc
        try:
            transport_context = build_transport_document_context(selection.transport_terms, document_type=document_type)
        except ValueError as exc:
            raise DocumentContextError(str(exc)) from exc
        seller_entity_type = legal_entity.entity_type
        seller_signing_mode = normalize_signing_mode(
            seller_entity_type,
            seller_requisites.get("signing_mode"),
        )
        customer = order.customer
        customer_entity_type = customer_document_entity_type(
            getattr(customer, "type", None),
            name=getattr(customer, "name", None),
            full_legal_name=getattr(customer, "full_legal_name", None),
            inn=getattr(customer, "inn", None),
            legal_address=getattr(customer, "legal_address", None),
            bank_name=getattr(customer, "bank_name", None),
            iban=getattr(customer, "iban", None),
            bic=getattr(customer, "bic", None),
        )
        customer_signing_mode = normalize_signing_mode(
            customer_entity_type,
            getattr(customer, "signing_mode", None),
        )
        issue_city = str(selection.issue_city or "").strip() or seller_requisites.get(
            "city", ""
        )
        branch = order.customer_branch
        address = order.delivery_address or getattr(branch, "delivery_address", "")
        if selection.scope_customer_branch_id is not None:
            branch = await session.get(CustomerBranch, selection.scope_customer_branch_id)
            if branch is None or branch.customer_id != order.customer_id:
                raise DocumentContextError("Объект не найден у клиента заказа")
            address = branch.delivery_address
        scope_title = (
            str(selection.scope_title or "").strip()
            or str(getattr(branch, "name", "") or "").strip()
        )
        scope_address = (
            str(selection.scope_address or "").strip()
            or str(address or "").strip()
        )
        basis_type, basis_number, basis_date = cls._basis_values(
            base_document,
            base_contract,
        )
        proposal = next(
            (item for item in order.proposals if item.id == proposal_id),
            None,
        )

        values: dict[str, str] = {
            "document.internal_reference": "",
            "document.official_series": "",
            "document.official_number": "",
            "document.official_full_number": "",
            "document.issued_on": issue_date.strftime("%d.%m.%Y"),
            "document.issue_city": issue_city,
            "document.type": document_type,
            "document.business_role": business_role or "",
            "document.act_sequence_number": "",
            **transport_context.values,
            "basis.type": basis_type,
            "basis.number": basis_number,
            "basis.date": basis_date,
            "seller.display_name": legal_entity.display_name,
            "seller.legal_name": legal_entity.legal_name or legal_entity.display_name,
            "seller.unp": legal_entity.unp or "",
            "seller.city": seller_requisites.get("city", ""),
            "seller.entity_type": seller_entity_type,
            "seller.entity_type_label": entity_type_label(seller_entity_type),
            "seller.signing_mode": seller_signing_mode,
            "seller.is_vat_payer": "Да" if legal_entity.is_vat_payer else "Нет",
            "customer.display_name": str(getattr(customer, "name", "") or ""),
            "customer.full_name": str(
                getattr(customer, "full_legal_name", "")
                or getattr(customer, "name", "")
                or ""
            ),
            "customer.phone": str(getattr(customer, "phone", "") or ""),
            "customer.email": str(getattr(customer, "email", "") or ""),
            "customer.unp": str(getattr(customer, "inn", "") or ""),
            "customer.city": str(getattr(customer, "city", "") or ""),
            "customer.entity_type": customer_entity_type,
            "customer.entity_type_label": entity_type_label(customer_entity_type),
            "customer.signing_mode": customer_signing_mode,
            "customer.legal_address": str(
                getattr(customer, "legal_address", "")
                or getattr(customer, "actual_address", "")
                or ""
            ),
            "customer.bank_name": str(getattr(customer, "bank_name", "") or ""),
            "customer.iban": str(getattr(customer, "iban", "") or ""),
            "customer.bic": str(getattr(customer, "bic", "") or ""),
            "customer.signer_position": str(
                getattr(customer, "signer_position", "") or ""
            ),
            "customer.signer_name": str(getattr(customer, "signer_name", "") or ""),
            "customer.acting_basis": str(getattr(customer, "acting_basis", "") or ""),
            "order.id": str(order.id),
            "order.title": str(order.title or ""),
            "order.object_title": scope_title,
            "order.object_address": scope_address,
            "proposal.name": str(getattr(proposal, "name", "") or ""),
            **consumer_context.values,
            **business_context.values,
            "totals.amount": money(total),
            "totals.amount_in_words": amount_in_words(total),
            "totals.currency": "BYN",
            "totals.vat_label": vat_label,
            "totals.quantity": quantity(total_quantity),
            "totals.quantity_in_words": number_in_words(total_quantity),
            "totals.weight": quantity(total_weight),
            "totals.weight_in_words": number_in_words(total_weight),
        }
        for normalized_key, value in seller_requisites.items():
            if normalized_key and normalized_key.replace("_", "").isalnum():
                values[f"seller.{normalized_key}"] = str(value or "")
        values["seller.signer_position"] = (
            seller_requisites.get("signer_position")
            or seller_requisites.get("director_title")
            or ""
        )
        values["seller.signer_name"] = (
            seller_requisites.get("signer_name")
            or seller_requisites.get("director_name")
            or ""
        )
        values["seller.acting_basis"] = (
            seller_requisites.get("acting_basis")
            or seller_requisites.get("acts_on_basis")
            or ""
        )
        # Keep the first-release aliases stable for already uploaded templates.
        values["seller.director_title"] = values["seller.signer_position"]
        values["seller.director_name"] = values["seller.signer_name"]
        values["seller.acts_on_basis"] = values["seller.acting_basis"]

        if seller_signing_mode == SELF:
            values["seller.signer_position"] = ""
            values["seller.acting_basis"] = ""
            values["seller.director_title"] = ""
            values["seller.acts_on_basis"] = ""
        if customer_signing_mode == SELF:
            values["customer.signer_position"] = ""
            values["customer.acting_basis"] = ""

        if role_type is not None:
            values["document.role_type"] = role_type
            values.update(party_role_values(role_type))

        conditions = {
            "document.invoice_is_payment_request": (
                document_type == "invoice" and business_role == "payment_request"
            ),
            "document.invoice_is_offer": (
                document_type == "invoice" and business_role == "offer"
            ),
            "seller.is_vat_payer": bool(legal_entity.is_vat_payer),
            "seller.is_not_vat_payer": not bool(legal_entity.is_vat_payer),
            "order.has_object_address": bool(scope_address),
            **party_conditions(
                "seller",
                entity_type=seller_entity_type,
                signing_mode=seller_signing_mode,
            ),
            **consumer_context.conditions,
            **business_context.conditions,
            **party_conditions(
                "customer",
                entity_type=customer_entity_type,
                signing_mode=customer_signing_mode,
            ),
        }

        if document_type == "invoice":
            conditions.update(invoice_buyer_conditions(
                business_role=business_role,
                entity_type=customer_entity_type,
                # The general address placeholder can fall back to the actual address.
                # The optional legal address line must come from its own card field.
                legal_address=getattr(customer, "legal_address", None),
                bank_name=values["customer.bank_name"],
                iban=values["customer.iban"],
                bic=values["customer.bic"],
            ))

        public_rows = [
            {key: value for key, value in row.items() if not key.endswith("_raw")}
            for row in rows
        ]
        snapshot = {
            "schema_version": cls.SNAPSHOT_VERSION,
            "meta": {
                "tenant_id": tenant_scope.tenant_id,
                "order_id": int(order.id),
                "customer_id": order.customer_id,
                "legal_entity_id": int(legal_entity.id),
                "document_type": document_type,
                "proposal_id": proposal_id,
                "base_document_id": int(base_document.id) if base_document else None,
                "base_customer_contract_id": int(base_contract.id)
                if base_contract
                else None,
                "business_role": business_role,
                "document_role_type": role_type,
                "document_role_source": role_source,
                "issue_city": issue_city,
                "draft_parameters": {
                    "business_terms": json_terms(resolved_business_terms),
                    "consumer_terms": json_terms(consumer_terms),
                    "act_terms": json_terms(selection.act_terms),
                    "transport_terms": json_terms(selection.transport_terms),
                    "participant_statement": json_terms(selection.participant_statement),
                },
            },
            "values": values,
            "conditions": conditions,
            "table_rows": {"lines": public_rows, **business_context.table_rows},
        }

        if document_type == "contract":
            snapshot["meta"]["payment_lines"] = contract_lines
            if proposal_id is not None:
                from services.order_proposal_version import proposal_version
                snapshot["meta"]["contract_proposal_version"] = await proposal_version(session, order.id, proposal_id)
        if completion_coverage is not None:
            snapshot["meta"][COVERAGE_KEY] = completion_coverage
        if document_type == "offer":
            if selection.offer_terms is not None or selection.offer_details is not None:
                require_offer_blocks(template_version)
            if proposal_id is not None:
                from services.order_proposal_version import proposal_version
                snapshot["meta"]["offer_proposal_version"] = await proposal_version(session, order.id, proposal_id)
                snapshot["meta"]["offer_customer_version"] = offer_customer_version(customer)
            if supports_offer_blocks(template_version):
                if selection.offer_details is not None:
                    snapshot["meta"]["offer_details"] = await freeze_offer_details(
                        session, tenant_scope=tenant_scope, order=order, details=selection.offer_details,
                    )
                profile = None
                if selection.offer_terms and selection.offer_terms.profile_key:
                    from modules.documents.domain.offer_term_profiles import offer_term_catalog
                    from .offer_term_profiles import selected_profile
                    profile = selected_profile(offer_term_catalog(legal_entity.requisites), selection.offer_terms.profile_key)
                reused = None
                if selection.offer_terms and selection.offer_terms.inherit_document_id:
                    from .offer_term_profiles import cancelled_offer_blocks
                    reused = await cancelled_offer_blocks(session, tenant_scope, selection, template_version, snapshot)
                save_offer_terms(snapshot, patch=selection.offer_terms, profile=profile, reused_blocks=reused,
                    scenario_defaults=resolved_business_terms is None)

        if document_type == "tn2":
            # seller.legal_name can contain a display label. Freeze the actual identity separately.
            snapshot["meta"]["tn2_personal_name"] = personal_name(
                seller_entity_type, legal_entity.legal_name, legal_entity.display_name,
                values["seller.signer_name"], seller_signing_mode,
            )
            try:
                configure_tn2(snapshot, template_version)
            except ValueError as exc:
                raise DocumentContextError(str(exc)) from exc
        if document_type in WAYBILL_DOCUMENT_TYPES:
            # A product count is not a package count. Unmeasured cargo has no weight total.
            values.update(dict.fromkeys(("totals.seats", "totals.seats_in_words",
                                         "totals.weight", "totals.weight_in_words"), ""))
        if (document_type == "contract" and resolved_business_terms and resolved_business_terms.contract_scenario == "repair"
                and (replacement_source is None
                     or (replacement_source.render_snapshot or {}).get("meta", {}).get("repair_warranty_standard") == 1
                     or adopt_edited_repair_warranty(read_draft_parameters(replacement_source)["business_terms"] or {},
                                               resolved_business_terms))):
            snapshot["meta"]["repair_warranty_standard"] = 1
        if selection.waybill_composition is not None:
            snapshot["meta"]["waybill_composition"] = selection.waybill_composition.model_dump(mode="json")
        if selection.repair_defect is not None:
            # An order quote or sold part is not an expert's repair estimate.
            snapshot["table_rows"] = {}
            snapshot["values"] = {
                key: value for key, value in values.items()
                if key.startswith(("document.", "seller.", "customer.", "order."))
            }
            snapshot["conditions"] = {
                key: value for key, value in conditions.items() if key.startswith(("seller.", "customer.", "order."))
            }
            snapshot["meta"]["draft_parameters"] = {"repair_defect": json_terms(selection.repair_defect)}
            selection.repair_defect.update_snapshot(snapshot)
        if document_type in {"retail_receipt", "warranty_certificate"}:
            from .sale_documents import fill_sale_snapshot
            try:
                await fill_sale_snapshot(session, selection=selection, order=order, product_links=product_links, snapshot=snapshot)
            except ValueError as exc:
                raise DocumentContextError(str(exc)) from exc
        if document_type == "participant_statement":
            try:
                snapshot["values"].update(selection.participant_statement.values())
            except ValueError as exc:
                raise DocumentContextError(str(exc)) from exc
            snapshot["table_rows"] = {}
        if selection.technical_act_scope is not None:
            return extend_technical_act_snapshot(snapshot, selection.technical_act_scope)
        if document_type == "maintenance_defect_act":
            from .maintenance_act_snapshot import extend_maintenance_snapshot
            return await extend_maintenance_snapshot(session, selection=selection, scope=tenant_scope, snapshot=snapshot)
        return snapshot

    @staticmethod
    async def _load_order(
        session: AsyncSession,
        *,
        order_id: int,
        tenant_scope: TenantScope,
    ) -> Order | None:
        result = await session.execute(
            select(Order)
            .where(
                Order.id == order_id,
                Order.tenant_id == tenant_scope.tenant_id,
                Order.storefront_id == tenant_scope.storefront_id,
            )
            .options(
                selectinload(Order.customer),
                selectinload(Order.customer_branch),
                selectinload(Order.customer_contract),
                selectinload(Order.proposals),
                selectinload(Order.product_links).selectinload(
                    OrderProductLink.product
                ),
                selectinload(Order.service_links).selectinload(
                    OrderServiceLink.service
                ),
            )
        )
        return result.unique().scalar_one_or_none()

    @classmethod
    def _select_proposal_lines(
        cls,
        order: Order,
        requested_proposal_id: int | None,
        *, for_contract: bool = False,
    ) -> tuple[int | None, list[OrderProductLink], list[OrderServiceLink]]:
        active = [item for item in order.proposals if not item.is_archived]
        proposal = None
        if requested_proposal_id is not None:
            proposal = next(
                (item for item in active if item.id == requested_proposal_id),
                None,
            )
            if proposal is None:
                raise DocumentContextError("Предложение заказа не найдено")
        elif active:
            proposal = next((item for item in active if item.is_selected), None)
            proposal = proposal or min(
                active, key=lambda item: (item.sort_order, item.id or 0)
            )
        if proposal is None or proposal.id is None:
            return None, list(order.product_links), list(order.service_links)
        if for_contract and proposal.status == "rejected":
            raise ManagedDocumentConflictError("Для договора выберите действующее предложение вместо отклонённого")
        proposal_id = int(proposal.id)
        return (
            proposal_id,
            [item for item in order.product_links if item.proposal_id == proposal_id],
            [item for item in order.service_links if item.proposal_id == proposal_id],
        )

    @classmethod
    def _apply_line_scope(
        cls,
        product_links: Sequence[OrderProductLink],
        service_links: Sequence[OrderServiceLink],
        *,
        document_type: str,
        service_ids: Iterable[int],
        service_quantities: Mapping[int, int],
        product_ids: Iterable[int] | None,
    ) -> tuple[list[OrderProductLink], list[tuple[OrderServiceLink, int]]]:
        requested_service_ids = {int(value) for value in service_ids}
        if document_type in CUSTOMER_EQUIPMENT_WORK_ACTS:
            if not any(int(item.quantity or 0) > 0 for item in service_links):
                raise DocumentContextError("Добавьте работы в выбранное предложение")
            if product_links and product_ids is None:
                raise DocumentContextError("Укажите состав акта: только работы или работы с выбранными материалами")
        requested_product_ids = {int(value) for value in product_ids or ()}
        if (document_type == "act" or document_type in CUSTOMER_EQUIPMENT_WORK_ACTS) and not requested_product_ids:
            selected_products: list[OrderProductLink] = []
        else:
            selected_products = list(product_links)
        selected_services: list[tuple[OrderServiceLink, int]] = [
            (item, int(item.quantity or 0)) for item in service_links
        ]
        if requested_service_ids:
            by_id = {
                int(item.id): item for item in service_links if item.id is not None
            }
            missing = requested_service_ids - by_id.keys()
            if missing:
                raise DocumentContextError("Выбрана услуга не из текущего предложения")
            selected_services = []
            for item_id in sorted(requested_service_ids):
                item = by_id[item_id]
                quantity = int(service_quantities.get(item_id, item.quantity or 0))
                if quantity <= 0 or quantity > int(item.quantity or 0):
                    raise DocumentContextError(
                        "Некорректное количество услуги в документе"
                    )
                selected_services.append((item, quantity))
        if requested_product_ids:
            by_id = {
                int(item.id): item for item in product_links if item.id is not None
            }
            missing = requested_product_ids - by_id.keys()
            if missing:
                raise DocumentContextError("Выбран товар не из текущего предложения")
            selected_products = [
                by_id[item_id] for item_id in sorted(requested_product_ids)
            ]
        return selected_products, selected_services

    @staticmethod
    def _basis_values(
        document: OrderDocument | None,
        contract: CustomerContract | None,
    ) -> tuple[str, str, str]:
        if contract is not None:
            return (
                "Договор",
                contract.number,
                contract.valid_from.strftime("%d.%m.%Y") if contract.valid_from else "",
            )
        if document is None:
            return "", "", ""
        labels = {"contract": "Договор", "invoice": "Счет-оферта", "offer": "Оферта"}
        if document.official_number:
            number = ((document.render_snapshot or {}).get("values") or {}).get(
                "document.official_full_number"
            ) or f"{document.official_series or ''}{document.official_number}"
        else:
            number = document.number
        raw_date = document.official_date or document.date
        return (
            labels.get(document.doc_type, document.doc_type),
            number,
            raw_date.strftime("%d.%m.%Y"),
        )

    @staticmethod
    def _business_role(document_type: str, raw: str | None) -> str | None:
        if document_type != "invoice":
            return None
        normalized = str(raw or "payment_request").strip().lower()
        if normalized not in {"payment_request", "offer"}:
            raise DocumentContextError(
                "Для счета выберите режим оплаты или счета-оферты"
            )
        return normalized


def _requisite_text(value: object | None) -> str:
    if value is None or value is False:
        return ""
    return str(value).strip()
