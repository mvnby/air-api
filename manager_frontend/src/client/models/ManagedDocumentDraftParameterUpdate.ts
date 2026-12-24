/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ActTermsPayload } from './ActTermsPayload';
import type { BusinessDocumentTermsPayload_Input } from './BusinessDocumentTermsPayload_Input';
import type { ConsumerDocumentTermsPayload } from './ConsumerDocumentTermsPayload';
import type { ContractAmendmentTerms_Input } from './ContractAmendmentTerms_Input';
import type { OfferDraftRefreshPayload } from './OfferDraftRefreshPayload';
import type { OfferTermsPatch } from './OfferTermsPatch';
import type { ParticipantStatementPayload } from './ParticipantStatementPayload';
import type { RepairDefect } from './RepairDefect';
import type { TransportTermsPayload } from './TransportTermsPayload';
import type { WaybillCargoMeasure } from './WaybillCargoMeasure';
export type ManagedDocumentDraftParameterUpdate = {
    expected_proposal_version?: (string | null);
    expected_revision: string;
    reset_editable_copy?: boolean;
    template_version_id?: (number | null);
    amendment_terms?: (ContractAmendmentTerms_Input | null);
    issue_date?: (string | null);
    issue_city?: (string | null);
    business_terms?: (BusinessDocumentTermsPayload_Input | null);
    offer_terms?: (OfferTermsPatch | null);
    offer_refresh?: (OfferDraftRefreshPayload | null);
    consumer_terms?: (ConsumerDocumentTermsPayload | null);
    act_terms?: (ActTermsPayload | null);
    transport_terms?: (TransportTermsPayload | null);
    repair_defect?: (RepairDefect | null);
    participant_statement?: (ParticipantStatementPayload | null);
    waybill_cargo?: (Array<WaybillCargoMeasure> | null);
};

