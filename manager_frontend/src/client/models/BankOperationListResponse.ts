/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BankOperationRecipient } from './BankOperationRecipient';
import type { BankOperationResponse } from './BankOperationResponse';
import type { BankOperationTotals } from './BankOperationTotals';
export type BankOperationListResponse = {
    items: Array<BankOperationResponse>;
    total: number;
    page: number;
    limit: number;
    totals: Array<BankOperationTotals>;
    top_recipients: Array<BankOperationRecipient>;
    excluded_count: number;
};

