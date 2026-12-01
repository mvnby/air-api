/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { DocumentCustomerMissingField } from './DocumentCustomerMissingField';
import type { ManagedDocumentReplacementConflict } from './ManagedDocumentReplacementConflict';
export type DocumentCustomerReadiness = {
    checked: boolean;
    missing_fields?: Array<DocumentCustomerMissingField>;
    can_issue: boolean;
    replacement_conflict?: (ManagedDocumentReplacementConflict | null);
    issue_blocked_reason?: (string | null);
};

