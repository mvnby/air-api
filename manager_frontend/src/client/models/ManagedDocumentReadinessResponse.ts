/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { DocumentCustomerMissingField } from './DocumentCustomerMissingField';
import type { SavedOfferTerms } from './SavedOfferTerms';
export type ManagedDocumentReadinessResponse = {
    checked: boolean;
    missing_fields?: Array<DocumentCustomerMissingField>;
    can_issue: boolean;
    template_id: (number | null);
    template_version_id: (number | null);
    offer_terms?: (SavedOfferTerms | null);
    proposal_version?: (string | null);
};

