/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BankExpenseCategory } from './BankExpenseCategory';
export type BankOperationResponse = {
    key: string;
    direction: 'income' | 'expense';
    expense_category: (BankExpenseCategory | null);
    occurred_at: string;
    account: (string | null);
    amount: (string | null);
    currency: (string | null);
    counterparty: (string | null);
    counterparty_unp: (string | null);
    counterparty_account: (string | null);
    document_number: (string | null);
    purpose: (string | null);
    balance_after: (string | null);
    status: 'posted' | 'parse_failed' | 'void';
    receipt_id: (number | null);
    matched_order_id: (number | null);
    parse_error: (string | null);
};

