/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ActTermsPayload } from './ActTermsPayload';
import type { BusinessDocumentTermsPayload_Output } from './BusinessDocumentTermsPayload_Output';
import type { ConsumerDocumentTermsPayload } from './ConsumerDocumentTermsPayload';
import type { ContractAmendmentTerms_Output } from './ContractAmendmentTerms_Output';
import type { ParticipantStatementPayload } from './ParticipantStatementPayload';
import type { RepairDefect } from './RepairDefect';
import type { SavedOfferDetails } from './SavedOfferDetails';
import type { SavedOfferTerms } from './SavedOfferTerms';
import type { ServiceOfferRefreshPreview } from './ServiceOfferRefreshPreview';
import type { TransportTermsPayload } from './TransportTermsPayload';
import type { WaybillCargoLine } from './WaybillCargoLine';
export type ManagedDocumentDraftParameters = {
    tn2_personal_name?: (string | null);
    amendment_terms?: (ContractAmendmentTerms_Output | null);
    issue_date: string;
    issue_city?: (string | null);
    business_terms?: (BusinessDocumentTermsPayload_Output | null);
    offer_terms?: (SavedOfferTerms | null);
    offer_details?: (SavedOfferDetails | null);
    offer_refresh?: (ServiceOfferRefreshPreview | null);
    consumer_terms?: (ConsumerDocumentTermsPayload | null);
    act_terms?: (ActTermsPayload | null);
    transport_terms?: (TransportTermsPayload | null);
    repair_defect?: (RepairDefect | null);
    participant_statement?: (ParticipantStatementPayload | null);
    waybill_cargo?: (Array<WaybillCargoLine> | null);
    revision: string;
    template_version_id: number;
    has_editable_copy: boolean;
    proposal_version?: (string | null);
    total_amount: string;
    order_conditions?: (string | null);
};

