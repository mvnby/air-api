/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BusinessDocumentTermsPayload_Output } from './BusinessDocumentTermsPayload_Output';
import type { ContractPaymentLine } from './ContractPaymentLine';
export type ContractPaymentPreview = {
    total: string;
    remaining: string;
    amounts: Array<string>;
    lines: Array<ContractPaymentLine>;
    proposal_version: (string | null);
    error: (string | null);
    profiles: Record<string, BusinessDocumentTermsPayload_Output>;
    summary: string;
    payer_name: string;
    funding_label: string;
};

