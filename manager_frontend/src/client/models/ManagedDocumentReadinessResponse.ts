/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { DocumentCustomerMissingField } from './DocumentCustomerMissingField';
import type { ManagedDocumentReplacementConflict } from './ManagedDocumentReplacementConflict';
import type { SavedOfferTerms } from './SavedOfferTerms';
export type ManagedDocumentReadinessResponse = {
    checked: boolean;
    missing_fields?: Array<DocumentCustomerMissingField>;
    can_issue: boolean;
    replacement_conflict?: (ManagedDocumentReplacementConflict | null);
    issue_blocked_reason?: (string | null);
    template_id: (number | null);
    template_version_id: (number | null);
    offer_terms?: (SavedOfferTerms | null);
    proposal_version?: (string | null);
};

