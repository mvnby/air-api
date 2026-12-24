from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.documents.domain.transport_terms import FreightPayerUnp, TN2Sender, TN2VatRate, TransportOperation
from modules.documents.domain import (
    B2C_NATIVE_DOCUMENT_TYPES,
    BUSINESS_TERMS_DOCUMENT_TYPES,
    SUPPORTED_NATIVE_DOCUMENT_TYPES,
    STAGED_INSTALLATION_DOCUMENT_TYPES,
    WAYBILL_DOCUMENT_TYPES,
)
from .business_schemas import ActTermsPayload, BusinessDocumentTermsPayload
from modules.documents.domain.waybill_composition import WaybillComposition
from modules.documents.domain.repair_defect import RepairDefect
from .participant_statement_schemas import ParticipantStatementPayload
from services.envelope_branding_service import EnvelopeBranding
from modules.documents.domain.contract_amendment import ContractAmendmentTerms
from modules.documents.domain.tax_profile import IssuerTaxProfile
from modules.documents.domain.offer_term_profiles import IssuerOfferTermProfiles
from modules.documents.domain.offer_terms import OfferDetails, OfferTermsPatch, SavedOfferDetails, SavedOfferTerms


DocumentPartyRoleType = Literal[
    "seller_buyer",
    "executor_customer",
    "contractor_customer",
    "seller_payer",
    "executor_payer",
]


NATIVE_DOCUMENT_TYPE_PATTERN = (
    "^(" + "|".join(sorted(SUPPORTED_NATIVE_DOCUMENT_TYPES)) + ")$"
)


class DocumentLegalEntityRequisites(IssuerOfferTermProfiles):
    model_config = ConfigDict(extra="forbid")

    legal_address: str | None = Field(default=None, max_length=500)
    postal_address: str | None = Field(default=None, max_length=500)
    city: str | None = Field(default=None, max_length=160)
    bank_name: str | None = Field(default=None, max_length=300)
    iban: str | None = Field(default=None, max_length=64)
    bic: str | None = Field(default=None, max_length=32)
    signing_mode: str | None = Field(
        default=None,
        pattern="^(self|statutory_body|power_of_attorney)$",
    )
    signer_position: str | None = Field(default=None, max_length=160)
    signer_name: str | None = Field(default=None, max_length=200)
    acting_basis: str | None = Field(default=None, max_length=300)
    # Transitional aliases accepted from the first native-document release.
    director_title: str | None = Field(default=None, max_length=160)
    director_name: str | None = Field(default=None, max_length=200)
    acts_on_basis: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=254)
    offer_url: str | None = Field(default=None, max_length=1000)
    offer_version: str | None = Field(default=None, max_length=100)
    offer_published_on: str | None = Field(
        default=None,
        max_length=10,
        pattern=r"^\d{2}\.\d{2}\.\d{4}$",
    )
    default_goods_warranty_months: int = Field(default=36, ge=0, le=240)
    default_work_warranty_months: int | None = Field(default=None, ge=0, le=240)
    tax_profile: IssuerTaxProfile | None = None


class DocumentLegalEntityCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=80)
    legal_name: str | None = Field(default=None, max_length=500)
    unp: str | None = Field(default=None, max_length=32)
    entity_type: str = Field(
        default="organization",
        pattern="^(organization|individual_entrepreneur)$",
    )
    is_vat_payer: bool = False
    is_default: bool = False
    requisites: DocumentLegalEntityRequisites = Field(
        default_factory=DocumentLegalEntityRequisites
    )
    envelope_branding: EnvelopeBranding = Field(default_factory=EnvelopeBranding)


class DocumentLegalEntityUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    slug: str | None = Field(default=None, min_length=1, max_length=80)
    legal_name: str | None = Field(default=None, max_length=500)
    unp: str | None = Field(default=None, max_length=32)
    entity_type: str | None = Field(
        default=None,
        pattern="^(organization|individual_entrepreneur)$",
    )
    is_vat_payer: bool | None = None
    is_default: bool | None = None
    requisites: DocumentLegalEntityRequisites | None = None
    envelope_branding: EnvelopeBranding | None = None
    status: str | None = Field(default=None, pattern="^(active|disabled)$")


class DocumentLegalEntityRequisitesItem(IssuerOfferTermProfiles):
    """Response shape keeps legacy free-form requisites while typing tax_profile."""

    model_config = ConfigDict(extra="allow")

    tax_profile: IssuerTaxProfile | None = None


class DocumentLegalEntityItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    slug: str
    display_name: str
    legal_name: str | None = None
    unp: str | None = None
    entity_type: str
    is_vat_payer: bool
    is_default: bool
    requisites: DocumentLegalEntityRequisitesItem
    tn2_personal_name: str | None = None
    envelope_branding: EnvelopeBranding = Field(default_factory=EnvelopeBranding)
    status: str
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def derive_tn2_personal_name(self):
        from modules.documents.domain.tn2_sender import personal_name

        details = self.requisites.model_dump()
        self.tn2_personal_name = personal_name(
            self.entity_type, self.legal_name, self.display_name,
            details.get("signer_name") or details.get("director_name"), details.get("signing_mode"),
        )
        return self


class DocumentLegalEntityListResponse(BaseModel):
    items: list[DocumentLegalEntityItem]


class DocumentNumberPolicyItem(BaseModel):
    legal_entity_id: int
    document_type: str
    series: str
    period_mode: str
    minimum_width: int
    persisted: bool


class DocumentNumberPolicyListResponse(BaseModel):
    items: list[DocumentNumberPolicyItem]


class DocumentNumberPolicyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    series: str = Field(default="", max_length=64)
    period_mode: str = Field(pattern="^(calendar_year|continuous|per_basis)$")
    minimum_width: int = Field(default=3, ge=1, le=12)


class NativeDocumentTemplateCreatePayload(BaseModel):
    document_role_type: DocumentPartyRoleType | None = None

    model_config = ConfigDict(extra="forbid")

    legal_entity_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=200)
    doc_type: str = Field(pattern=NATIVE_DOCUMENT_TYPE_PATTERN)
    description: str | None = Field(default=None, max_length=1000)
    contract_scenario: str | None = Field(
        default=None,
        pattern="^(services|repair|maintenance|supply_installation|installation|framework|supply)$",
    )
    business_role: str | None = Field(
        default=None,
        pattern="^(payment_request|offer)$",
    )

    @model_validator(mode="after")
    def validate_template_use_case(self) -> "NativeDocumentTemplateCreatePayload":
        if self.contract_scenario is not None and self.doc_type != "contract":
            raise ValueError("Сценарий можно закрепить только за шаблоном договора")
        if self.business_role is not None and self.doc_type != "invoice":
            raise ValueError("Роль счета можно закрепить только за шаблоном счета")
        return self


class NativeDocumentTemplateItem(BaseModel):
    document_role_type: DocumentPartyRoleType | None = None

    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    legal_entity_id: int
    name: str
    doc_type: str
    description: str | None = None
    contract_scenario: str | None = None
    business_role: str | None = None
    is_default: bool
    is_active: bool
    sort_order: int
    created_at: datetime


class NativeDocumentTemplateUpdatePayload(BaseModel):
    document_role_type: DocumentPartyRoleType | None = None

    model_config = ConfigDict(extra="forbid")

    legal_entity_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    contract_scenario: str | None = Field(
        default=None,
        pattern="^(services|repair|maintenance|supply_installation|installation|framework|supply)$",
    )
    business_role: str | None = Field(
        default=None,
        pattern="^(payment_request|offer)$",
    )


class NativeDocumentTemplateListResponse(BaseModel):
    items: list[NativeDocumentTemplateItem]


class NativeTemplateTableBlockPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern="^[a-z][a-z0-9_]*$")
    row_fields: list[str] = Field(min_length=1, max_length=100)


class NativeTemplatePlaceholderSchemaPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[str] = Field(default_factory=list, max_length=500)
    conditions: list[str] = Field(default_factory=list, max_length=100)
    tables: list[NativeTemplateTableBlockPayload] = Field(
        default_factory=list, max_length=20
    )


class NativeTemplateVersionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    template_id: int
    version: int
    status: str
    renderer: str
    source_filename: str | None = None
    checksum_sha256: str
    placeholder_schema: dict
    change_note: str | None = None
    activated_at: datetime | None = None
    created_at: datetime


class NativeTemplateVersionListResponse(BaseModel):
    items: list[NativeTemplateVersionItem]


class DocumentFacsimilePlacementPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_number: int = Field(ge=1, le=100)
    signature_x_mm: float = Field(ge=0, le=1000)
    signature_y_mm: float = Field(ge=0, le=1000)
    signature_width_mm: float = Field(gt=0, le=500)
    seal_x_mm: float = Field(ge=0, le=1000)
    seal_y_mm: float = Field(ge=0, le=1000)
    seal_width_mm: float = Field(gt=0, le=500)


class DocumentFacsimilePlacementItem(DocumentFacsimilePlacementPayload):
    template_version_id: int


class NativePlaceholderDescriptorItem(BaseModel):
    name: str
    label: str
    group: str
    syntax: str


class NativePlaceholderTableItem(BaseModel):
    name: str
    anchor_syntax: str
    row_fields: list[NativePlaceholderDescriptorItem]


class NativePlaceholderConditionItem(BaseModel):
    name: str
    label: str
    group: str
    start_syntax: str
    end_syntax: str


class NativePlaceholderCatalogResponse(BaseModel):
    document_type: str
    fields: list[NativePlaceholderDescriptorItem]
    conditions: list[NativePlaceholderConditionItem]
    tables: list[NativePlaceholderTableItem]


class ManagedDocumentDraftPayload(BaseModel):
    allow_incomplete_customer: bool = Field(
        default=False,
        description="Для совместимости. Неизвестные реквизиты можно вписать от руки без дополнительного подтверждения.",
    )
    document_role_type: DocumentPartyRoleType | None = None

    model_config = ConfigDict(extra="forbid")

    legal_entity_id: int = Field(gt=0)
    document_type: str = Field(pattern=NATIVE_DOCUMENT_TYPE_PATTERN)
    issue_date: date
    issue_city: str | None = Field(default=None, max_length=160)
    template_id: int | None = Field(default=None, gt=0)
    proposal_id: int | None = Field(default=None, gt=0)
    base_document_id: int | None = Field(default=None, gt=0)
    base_customer_contract_id: int | None = Field(default=None, gt=0)
    scope_customer_branch_id: int | None = Field(default=None, gt=0)
    scope_title: str | None = Field(default=None, max_length=500)
    scope_address: str | None = Field(default=None, max_length=1000)
    scope_service_line_ids: list[int] = Field(default_factory=list, max_length=500)
    scope_service_line_quantities: dict[int, int] = Field(default_factory=dict)
    scope_product_line_ids: list[int] = Field(default_factory=list, max_length=500, description=(
        "Order product line IDs from the selected proposal. For a customer-owned equipment installation or "
        "maintenance/repair act with product lines, explicitly pass [] for work only or the supplied materials' IDs."
    ))
    business_role: str | None = Field(default=None, pattern="^(payment_request|offer)$")
    replaces_document_id: int | None = Field(default=None, gt=0)
    expected_document_revision: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    expected_proposal_version: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    consumer_term_overrides: list[str] = Field(default_factory=list, max_length=40, description=(
        "For a consumer replacement, explicitly name corrected consumer_terms fields. "
        "All other facts come from the source snapshot; a default/empty form never replaces them."
    ))
    amendment_terms: ContractAmendmentTerms | None = None
    amendment_basis_revision: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    consumer_terms: "ConsumerDocumentTermsPayload | None" = None
    business_terms: BusinessDocumentTermsPayload | None = None
    offer_terms: OfferTermsPatch | None = None
    offer_details: OfferDetails | None = None
    act_terms: ActTermsPayload | None = None
    transport_terms: "TransportTermsPayload | None" = None
    repair_defect: RepairDefect | None = None
    waybill_composition: WaybillComposition | None = None
    receipt_note: str | None = Field(default=None, max_length=1500)
    warranty_equipment_id: int | None = Field(default=None, gt=0)
    participant_statement: ParticipantStatementPayload | None = None

    @model_validator(mode="after")
    def validate_terms_scope(self) -> "ManagedDocumentDraftPayload":
        if self.document_type != "offer" and (self.offer_terms is not None or self.offer_details is not None):
            raise ValueError("Блоки условий и сведения об оборудовании доступны только для КП")
        if self.replaces_document_id is not None and self.offer_details is not None:
            raise ValueError("Исправленная редакция наследует оборудование исходного КП")
        if self.consumer_term_overrides:
            if self.replaces_document_id is None or self.consumer_terms is None:
                raise ValueError("Consumer overrides require a replacement and consumer terms")
            if set(self.consumer_term_overrides) - set(ConsumerDocumentTermsPayload.model_fields):
                raise ValueError("Unknown consumer term override")
        if self.document_type == "contract_amendment":
            if not self.replaces_document_id and (not self.base_document_id or not self.amendment_terms or not self.amendment_basis_revision):
                raise ValueError("Выберите договор, его актуальную версию и дополнительные работы")
        elif self.amendment_terms is not None or self.amendment_basis_revision is not None:
            raise ValueError("Параметры допсоглашения доступны только для допсоглашения")
        if (self.document_type == "repair_defect_act") != (self.repair_defect is not None):
            raise ValueError("Заключение требуется только для дефектного акта ремонта")
        if self.receipt_note is not None and self.document_type != "retail_receipt":
            raise ValueError("Примечание к чеку доступно только для товарного чека")
        if (self.document_type == "warranty_certificate") != (self.warranty_equipment_id is not None):
            raise ValueError("Для гарантийного талона выберите оборудование")
        if (self.document_type == "participant_statement") != (self.participant_statement is not None):
            raise ValueError("Реквизиты заявления участника обязательны только для заявления")
        if (
            self.consumer_terms is not None
            and self.document_type not in B2C_NATIVE_DOCUMENT_TYPES
        ):
            raise ValueError(
                "Параметры документа физлицу доступны только для B2C заказ-актов"
            )
        if (
            self.consumer_terms is not None
            and self.consumer_terms.installation_two_stages
            and self.document_type not in STAGED_INSTALLATION_DOCUMENT_TYPES
        ):
            raise ValueError("Монтаж в два этапа доступен для поставки с монтажом и монтажа оборудования заказчика")
        if (
            self.business_terms is not None
            and self.document_type in B2C_NATIVE_DOCUMENT_TYPES
        ):
            raise ValueError("Параметры B2B нельзя передать для B2C заказ-акта")
        if (
            self.business_terms is not None
            and self.document_type not in BUSINESS_TERMS_DOCUMENT_TYPES
        ):
            raise ValueError(
                "Параметры B2B доступны только для договора, счета, предложения или акта"
            )
        if self.document_type == "contract" and self.business_terms is None:
            raise ValueError("Для договора выберите сценарий и условия")
        if self.business_terms is not None and self.document_type == "contract":
            if self.business_terms.contract_scenario is None:
                raise ValueError("Для договора выберите сценарий")
            if not self.business_terms.payment_schedule:
                raise ValueError("Для договора укажите график оплаты")
        elif (
            self.business_terms is not None
            and self.business_terms.contract_scenario is not None
        ):
            raise ValueError("Сценарий договора можно указать только для договора")
        if self.act_terms is not None and self.document_type != "act":
            raise ValueError("Параметры акта доступны только для акта")
        if self.document_type == "act" and self.act_terms is None:
            raise ValueError(
                "Для акта явно укажите наличие или отсутствие замечаний"
            )
        if (
            self.transport_terms is not None
            and self.document_type not in WAYBILL_DOCUMENT_TYPES
        ):
            raise ValueError(
                "Транспортные реквизиты доступны только для ТН-2 и ТТН-1"
            )
        return self


class TransportTermsPayload(BaseModel):
    """Optional transport facts for printable TN-2/TTN-1 forms."""

    model_config = ConfigDict(extra="forbid")

    car_model: str | None = Field(default=None, max_length=200)
    car_number: str | None = Field(default=None, max_length=64)
    driver_name: str | None = Field(default=None, max_length=300)
    carrier: str | None = Field(default=None, max_length=500)
    trip_sheet_number: str | None = Field(default=None, max_length=100)
    freight_payer: str | None = Field(default=None, max_length=500)
    freight_payer_unp: FreightPayerUnp | None = None
    loading_point: str | None = Field(default=None, max_length=500)
    unloading_point: str | None = Field(default=None, max_length=500)
    loading: TransportOperation | None = None
    unloading: TransportOperation | None = None
    tn2_sender: TN2Sender | None = None
    tn2_vat_rate: TN2VatRate | None = None


class ConsumerDocumentTermsPayload(BaseModel):
    """B2C-only facts frozen on draft creation, never read from mutable CRM state."""

    model_config = ConfigDict(extra="forbid")

    equipment_id: int | None = Field(default=None, gt=0, description="Physical equipment linked to this order; identity is frozen in the document snapshot.")
    equipment_brand: str | None = Field(default=None, max_length=200)
    equipment_model: str | None = Field(default=None, max_length=300)
    equipment_serial: str | None = Field(default=None, max_length=300)
    goods_warranty_months: int | None = Field(default=None, ge=0, le=240)
    goods_warranty_terms: str | None = Field(default=None, max_length=4_000)
    work_warranty_months: int | None = Field(default=None, ge=0, le=240)
    work_warranty_terms: str | None = Field(default=None, max_length=4_000)
    installation_two_stages: bool = False
    installation_outdoor_unit_in_first_stage: bool = True
    installation_first_stage_amount: str | None = Field(
        default=None, max_length=20, pattern=r"^\d{1,12}(?:\.\d{1,2})?$"
    )
    installation_remaining_amount: str | None = Field(
        default=None, max_length=20, pattern=r"^\d{1,12}(?:\.\d{1,2})?$"
    )
    installation_unit_count: int = Field(default=1, ge=1, le=1000)
    installation_first_stage_works: str | None = Field(default=None, min_length=1, max_length=4000)
    installation_second_stage_works: str | None = Field(default=None, min_length=1, max_length=4000)
    installation_second_stage_due: str | None = Field(default=None, min_length=1, max_length=2000)
    route_length_meters: str | None = Field(default=None, max_length=64)
    route_liquid_pipe_diameter_mm: str | None = Field(default=None, max_length=64)
    route_gas_pipe_diameter_mm: str | None = Field(default=None, max_length=64)
    route_drainage: str | None = Field(default=None, max_length=500)
    route_power_supply: str | None = Field(default=None, max_length=500)
    route_notes: str | None = Field(default=None, max_length=4_000)
    route_photo_fixation_performed: bool = False
    route_pressure_test_performed: bool = False
    route_ends_capped: bool = False


DocumentRevision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
DocumentActionKey = Annotated[str, Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")]


class ManagedDocumentRevisionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_document_revision: DocumentRevision
    idempotency_key: DocumentActionKey


class ManagedDocumentVoidPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=1000)
    expected_document_revision: DocumentRevision | None = None
    idempotency_key: DocumentActionKey | None = None

    @model_validator(mode="after")
    def require_versioned_action_pair(self):
        if (self.expected_document_revision is None) != (self.idempotency_key is None):
            raise ValueError("Provide both expected_document_revision and idempotency_key")
        return self


class ManagedDocumentArtifactItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_document_id: int
    kind: str
    content_type: str
    filename: str
    checksum_sha256: str
    size_bytes: int
    created_at: datetime


class ManagedDocumentArtifactListResponse(BaseModel):
    items: list[ManagedDocumentArtifactItem]


class ManagedDocumentArtifactAccessResponse(BaseModel):
    url: str
    expires_in: int


class DocumentCustomerMissingField(BaseModel):
    field: str
    label: str
    critical: bool


class ManagedDocumentReplacementConflict(BaseModel):
    source_document_id: int
    message: str
    can_detach: bool


class DocumentCustomerReadiness(BaseModel):
    checked: bool
    missing_fields: list[DocumentCustomerMissingField] = Field(default_factory=list)
    can_issue: bool
    replacement_conflict: ManagedDocumentReplacementConflict | None = Field(
        default=None, exclude_if=lambda conflict: conflict is None,
    )
    issue_blocked_reason: str | None = Field(
        default=None, exclude_if=lambda reason: reason is None,
    )


class ManagedDocumentReadinessResponse(DocumentCustomerReadiness):
    # Null only for a first-use built-in form that has not been installed yet.
    template_id: int | None
    template_version_id: int | None
    offer_terms: SavedOfferTerms | None = None
    proposal_version: str | None = None


class ManagedDocumentItem(BaseModel):
    business_terms: BusinessDocumentTermsPayload | None = None
    tn2_sender: TN2Sender | None = None
    tn2_vat_rate: TN2VatRate | None = None
    tn2_print_enabled: bool = False
    consumer_terms: ConsumerDocumentTermsPayload | None = None
    offer_terms: SavedOfferTerms | None = None
    offer_details: SavedOfferDetails | None = None
    offer_customer_id: int | None = None
    snapshot_total_amount: str | None = None
    amendment_terms: ContractAmendmentTerms | None = None
    amendment_original_amount: str | None = None
    amendment_new_total: str | None = None
    amendment_change_amount: str | None = None
    basis_number: str | None = None
    basis_date: str | None = None

    scope_product_line_ids: list[int] | None = None
    scope_site_ids: list[int] = Field(default_factory=list)
    scope_equipment_ids: list[int] = Field(default_factory=list)
    revision: str | None = None
    waybill_composition: WaybillComposition | None = None
    repair_defect: RepairDefect | None = None
    receipt_note: str | None = None
    warranty_equipment_id: int | None = None
    participant_statement: ParticipantStatementPayload | None = None
    customer_readiness: DocumentCustomerReadiness | None = None
    maintenance_source_order_id: int | None = None
    document_role_type: DocumentPartyRoleType | None = None
    id: int
    order_id: int
    legal_entity_id: int | None = None
    proposal_id: int | None = None
    doc_type: str
    business_role: str | None = None
    status: str
    provider: str
    internal_reference: str | None = None
    official_series: str | None = None
    official_period_key: str | None = None
    official_number: str | None = None
    official_full_number: str | None = None
    contract_act_number: int | None = None
    official_date: date | None = None
    issue_city: str | None = None
    display_number: str
    date: datetime
    document_template_id: int | None = None
    template_version_id: int | None = None
    base_document_id: int | None = None
    base_customer_contract_id: int | None = None
    replaces_document_id: int | None = None
    replacement_draft_id: int | None = None
    replacement_conflict: ManagedDocumentReplacementConflict | None = None
    issued_at: datetime | None = None
    sent_at: datetime | None = None
    signed_at: datetime | None = None
    voided_at: datetime | None = None
    void_reason: str | None = None
    google_edit_url: str | None = None
    created_at: datetime
    artifacts: list[ManagedDocumentArtifactItem] = Field(default_factory=list)


class ManagedDocumentListResponse(BaseModel):
    items: list[ManagedDocumentItem]


class DocumentPdfRuntimeStatus(BaseModel):
    available: bool
    provider: str
    detail: str
