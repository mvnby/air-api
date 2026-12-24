from datetime import date
from modules.documents.domain.contract_amendment import ContractAmendmentTerms

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.documents.application.waybill_cargo import WaybillCargoLine, WaybillCargoMeasure
from .schemas import ConsumerDocumentTermsPayload, TransportTermsPayload
from .business_schemas import ActTermsPayload, BusinessDocumentTermsPayload
from modules.documents.domain.repair_defect import RepairDefect
from modules.documents.domain.offer_terms import OfferTermsPatch, SavedOfferDetails, SavedOfferTerms
from .participant_statement_schemas import ParticipantStatementPayload
from schemas_connector_service_order_offer import REVISION, ServiceOfferRefreshPreview


class OfferDraftRefreshPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_version: str = Field(pattern=REVISION)
    refresh_version: str = Field(pattern=REVISION)
    refresh_default_terms: bool = False


class ManagedDocumentDraftParameters(BaseModel):
    tn2_personal_name: str | None = None
    amendment_terms: ContractAmendmentTerms | None = None
    issue_date: date
    issue_city: str | None = None
    business_terms: BusinessDocumentTermsPayload | None = None
    offer_terms: SavedOfferTerms | None = None
    offer_details: SavedOfferDetails | None = None
    offer_refresh: ServiceOfferRefreshPreview | None = None
    consumer_terms: ConsumerDocumentTermsPayload | None = None
    act_terms: ActTermsPayload | None = None
    transport_terms: TransportTermsPayload | None = None
    repair_defect: RepairDefect | None = None
    participant_statement: ParticipantStatementPayload | None = None
    waybill_cargo: list[WaybillCargoLine] | None = None
    revision: str
    template_version_id: int
    has_editable_copy: bool
    proposal_version: str | None = None
    total_amount: str
    order_conditions: str | None = None


class ManagedDocumentDraftParameterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_proposal_version: str | None = Field(default=None, pattern=REVISION)
    expected_revision: str = Field(pattern="^[a-f0-9]{64}$")
    reset_editable_copy: bool = False
    template_version_id: int | None = Field(default=None, gt=0)
    amendment_terms: ContractAmendmentTerms | None = None
    issue_date: date | None = None
    issue_city: str | None = Field(default=None, max_length=160)
    business_terms: BusinessDocumentTermsPayload | None = None
    offer_terms: OfferTermsPatch | None = None
    offer_refresh: OfferDraftRefreshPayload | None = None
    consumer_terms: ConsumerDocumentTermsPayload | None = None
    act_terms: ActTermsPayload | None = None
    transport_terms: TransportTermsPayload | None = None
    repair_defect: RepairDefect | None = None
    participant_statement: ParticipantStatementPayload | None = None

    waybill_cargo: list[WaybillCargoMeasure] | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        if self.offer_refresh is not None and self.model_fields_set - {"offer_refresh", "expected_revision", "reset_editable_copy"}:
            raise ValueError("Сохраните изменения условий отдельно от обновления данных заказа")
        if self.template_version_id is not None and self.model_fields_set - {
            "template_version_id",
            "expected_revision",
            "reset_editable_copy",
        }:
            raise ValueError(
                "Примените версию шаблона отдельно от изменения параметров"
            )
        for name in self.model_fields_set - {
            "expected_revision",
            "reset_editable_copy",
            "issue_city",
        }:
            if getattr(self, name) is None:
                raise ValueError("Параметры черновика нельзя очистить целиком")
        return self
