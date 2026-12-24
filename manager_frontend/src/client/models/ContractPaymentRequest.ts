/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BusinessDocumentTermsPayload_Input } from './BusinessDocumentTermsPayload_Input';
export type ContractPaymentRequest = {
    proposal_id?: (number | null);
    document_id?: (number | null);
    refresh_proposal?: boolean;
    business_terms?: BusinessDocumentTermsPayload_Input;
    scope_service_line_ids?: Array<number>;
    scope_service_line_quantities?: Record<string, number>;
    scope_product_line_ids?: (Array<number> | null);
};

