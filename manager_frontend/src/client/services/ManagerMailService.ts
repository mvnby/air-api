/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { BankArchiveImportResponse } from '../models/BankArchiveImportResponse';
import type { BankExpenseCategory } from '../models/BankExpenseCategory';
import type { BankExpenseCategoryChange } from '../models/BankExpenseCategoryChange';
import type { BankOperationListResponse } from '../models/BankOperationListResponse';
import type { BankReceiptAllocationDetailResponse } from '../models/BankReceiptAllocationDetailResponse';
import type { BankReceiptAllocationsReplacePayload } from '../models/BankReceiptAllocationsReplacePayload';
import type { BankReceiptAttachPayload } from '../models/BankReceiptAttachPayload';
import type { BankReceiptGroupAttachPayload } from '../models/BankReceiptGroupAttachPayload';
import type { BankReceiptImportResponse } from '../models/BankReceiptImportResponse';
import type { BankReceiptListResponse } from '../models/BankReceiptListResponse';
import type { BankReceiptResponse } from '../models/BankReceiptResponse';
import type { BankReceiptStatusPayload } from '../models/BankReceiptStatusPayload';
import type { BankStatementImportResponse } from '../models/BankStatementImportResponse';
import type { Body_import_manager_bank_statement } from '../models/Body_import_manager_bank_statement';
import type { EmailLeadImportJobResponse } from '../models/EmailLeadImportJobResponse';
import type { IncomingMailSyncPayload } from '../models/IncomingMailSyncPayload';
import type { IncomingMailSyncResponse } from '../models/IncomingMailSyncResponse';
import type { MailMessageResponse } from '../models/MailMessageResponse';
import type { MailOrderDraftPayload } from '../models/MailOrderDraftPayload';
import type { MailTenderPreview } from '../models/MailTenderPreview';
import type { ManagerTenderEvidenceInput } from '../models/ManagerTenderEvidenceInput';
import type { ManagerTenderEvidenceJob } from '../models/ManagerTenderEvidenceJob';
import type { OrderEmailComposePayload } from '../models/OrderEmailComposePayload';
import type { OrderEmailComposeResponse } from '../models/OrderEmailComposeResponse';
import type { OrderEmailSendPayload } from '../models/OrderEmailSendPayload';
import type { OutgoingEmailDetailResponse } from '../models/OutgoingEmailDetailResponse';
import type { OutgoingEmailListResponse } from '../models/OutgoingEmailListResponse';
import type { OutgoingEmailResponse } from '../models/OutgoingEmailResponse';
import type { OutgoingEmailSendPayload } from '../models/OutgoingEmailSendPayload';
import type { CancelablePromise } from '../core/CancelablePromise';
import { OpenAPI } from '../core/OpenAPI';
import { request as __request } from '../core/request';
export class ManagerMailService {
    /**
     * List Manager Bank Operations
     * List system bank email movements for the platform owner in the system company.
     * Dates include both local bank days. Search matches counterparty, tax ID, account,
     * document number or purpose. Totals cover the whole selection by account and currency.
     * The category filter selects posted expenses only, including untagged debits
     * with category=uncategorized. Category totals cover all pages, separately per currency.
     * Voids and parse errors remain visible without a category filter but have no financial effect. No CSV-only
     * receipts. Safe to repeat. A reversed range returns 400, invalid filters return 422.
     * @param page
     * @param limit
     * @param dateFrom
     * @param dateTo
     * @param direction
     * @param currency
     * @param q
     * @param category
     * @returns BankOperationListResponse Successful Response
     * @throws ApiError
     */
    public static listManagerBankOperations(
        page: number = 1,
        limit: number = 50,
        dateFrom?: (string | null),
        dateTo?: (string | null),
        direction?: ('income' | 'expense' | null),
        currency?: (string | null),
        q?: (string | null),
        category?: (BankExpenseCategory | string | null),
    ): CancelablePromise<BankOperationListResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/bank-operations',
            query: {
                'page': page,
                'limit': limit,
                'date_from': dateFrom,
                'date_to': dateTo,
                'direction': direction,
                'currency': currency,
                'q': q,
                'category': category,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Export Manager Bank Operations
     * Export the full filtered journal to UTF-8 CSV with a BOM and semicolon separators.
     * Platform owner in the system company only. Same local date, direction, currency,
     * text and expense category filters as the journal. The final column is the expense
     * category label. Voids and errors have no turnover. No writes or
     * email delivery. Safe to repeat. Reversed range returns 400, invalid filters 422.
     * @param dateFrom
     * @param dateTo
     * @param direction
     * @param currency
     * @param q
     * @param category
     * @returns string Successful Response
     * @throws ApiError
     */
    public static exportManagerBankOperations(
        dateFrom?: (string | null),
        dateTo?: (string | null),
        direction?: ('income' | 'expense' | null),
        currency?: (string | null),
        q?: (string | null),
        category?: (BankExpenseCategory | string | null),
    ): CancelablePromise<string> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/bank-operations/export',
            query: {
                'date_from': dateFrom,
                'date_to': dateTo,
                'direction': direction,
                'currency': currency,
                'q': q,
                'category': category,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Set Manager Bank Expense Category
     * Set one manual category on a posted bank debit for the platform owner in the system company.
     * Supply the list item's key, current expected_category and desired category (null clears it).
     * Repeating the same target is safe. No payment, mail, balance or order updates.
     * Unknown or ineligible debit returns 404, stale selection 409, invalid key or category 422.
     * @param operationKey
     * @param requestBody
     * @returns void
     * @throws ApiError
     */
    public static setManagerBankExpenseCategory(
        operationKey: string,
        requestBody: BankExpenseCategoryChange,
    ): CancelablePromise<void> {
        return __request(OpenAPI, {
            method: 'PUT',
            url: '/api/manager/mail/bank-operations/{operation_key}/expense-category',
            path: {
                'operation_key': operationKey,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Import Manager Bank Archive
     * Preview or index supported notifications already saved in the system mailbox.
     * Requires platform owner in the system company. Defaults to a read-only preview.
     * With dry_run=false only missing journal entries are inserted atomically. Repeated
     * runs are deduplicated. No IMAP, order payments, reassignment, mail updates or alerts.
     * Failed parses are included in created and failed. Invalid flags return 422.
     * @param dryRun
     * @returns BankArchiveImportResponse Successful Response
     * @throws ApiError
     */
    public static importManagerBankArchive(
        dryRun: boolean = true,
    ): CancelablePromise<BankArchiveImportResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/bank-operations/import-archive',
            query: {
                'dry_run': dryRun,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Mail Tender Preview
     * Read the selected invitation from an accessible negative inbox message ID.
     *
     * Requires the system company owner. Use a procedure returned by message detail.
     * No order, draft or analysis is created. An unindexed number needs a URL (404). Conflicting evidence returns 409.
     * @param messageId
     * @param procedure
     * @returns MailTenderPreview Successful Response
     * @throws ApiError
     */
    public static getManagerMailTenderPreview(
        messageId: number,
        procedure: string,
    ): CancelablePromise<MailTenderPreview> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/messages/{message_id}/invitations/{procedure}',
            path: {
                'message_id': messageId,
                'procedure': procedure,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Start Mail Tender Evidence Job
     * Explicitly verify up to eight invitation files and analyze their text using DeepSeek.
     *
     * Requires the system company owner and mailbox access. Identical active requests
     * share a job. No message is sent. Neither the message nor an order is changed.
     * @param messageId
     * @param procedure
     * @param requestBody
     * @returns ManagerTenderEvidenceJob Successful Response
     * @throws ApiError
     */
    public static startManagerMailTenderEvidenceJob(
        messageId: number,
        procedure: string,
        requestBody: ManagerTenderEvidenceInput,
    ): CancelablePromise<ManagerTenderEvidenceJob> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/messages/{message_id}/invitations/{procedure}/evidence-jobs',
            path: {
                'message_id': messageId,
                'procedure': procedure,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Get Mail Tender Evidence Job
     * Poll a verification in the same mailbox, storefront, message and invitation.
     *
     * Requires the system company owner. Missing or expired jobs return 404.
     * Check document coverage and analysis status before relying on cited findings.
     * @param messageId
     * @param procedure
     * @param jobId
     * @returns ManagerTenderEvidenceJob Successful Response
     * @throws ApiError
     */
    public static getManagerMailTenderEvidenceJob(
        messageId: number,
        procedure: string,
        jobId: string,
    ): CancelablePromise<ManagerTenderEvidenceJob> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/messages/{message_id}/invitations/{procedure}/evidence-jobs/{job_id}',
            path: {
                'message_id': messageId,
                'procedure': procedure,
                'job_id': jobId,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Download Mail Tender Document
     * Download a private original verified against this invitation's current file list.
     *
     * Requires system company owner and inbox access. Accepts only an ID returned
     * by the selected source. Does not store the file in mail or CRM.
     * @param messageId
     * @param procedure
     * @param documentId
     * @returns any Successful Response
     * @throws ApiError
     */
    public static downloadManagerMailTenderDocument(
        messageId: number,
        procedure: string,
        documentId: string,
    ): CancelablePromise<any> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/messages/{message_id}/invitations/{procedure}/documents/{document_id}',
            path: {
                'message_id': messageId,
                'procedure': procedure,
                'document_id': documentId,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Create Order Mail Draft
     * Save an incomplete draft with immutable private document bytes from an accessible
     * system-company order. Requires live Manager access and Idempotency-Key; checks the
     * current order, issuer and selected document access before receipt replay. At most 10
     * files, 10 MiB each and 20 MiB total. Does not send or mark documents sent. The returned
     * mail ID/version and Manager link lead to full preview and exact-version approval.
     * @param orderId
     * @param idempotencyKey
     * @param requestBody
     * @returns MailMessageResponse Successful Response
     * @throws ApiError
     */
    public static createManagerOrderMailDraft(
        orderId: number,
        idempotencyKey: string,
        requestBody: MailOrderDraftPayload,
    ): CancelablePromise<MailMessageResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/orders/{order_id}/draft',
            path: {
                'order_id': orderId,
            },
            headers: {
                'Idempotency-Key': idempotencyKey,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Import Manager Bank Receipts
     * Synchronously import up to 100 bank-notification messages from the configured IMAP
     * source. Journal credit and debit notifications. Only new credits can create order
     * payments. Expense and journal counters are separate from receipt IDs and counts. New receipt notifications are attempted separately; notification failure does
     * not undo import. Configured processed-folder handling can move successfully imported
     * messages out of the source mailbox; invalid configuration/input returns 400. No caller
     * replay receipt is supplied; inspect import counters/current receipts after uncertain
     * results. Requires system-tenant Manager access. These are platform mail/receipt records,
     * not a current-storefront-only journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param limit
     * @returns BankReceiptImportResponse Successful Response
     * @throws ApiError
     */
    public static importManagerBankReceipts(
        limit: number = 50,
    ): CancelablePromise<BankReceiptImportResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/bank-receipts/import',
            query: {
                'limit': limit,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Import Manager Email Leads
     * Start the shared process-local email-lead import in the background for the resolved
     * system tenant/storefront. Requires system-tenant Manager access. Returns job state
     * rather than completed counts; poll import/status. dry_run evaluates decisions without
     * creating leads; lookback_days is 1–30 when supplied. A running import returns
     * already_running rather than another concurrent task in this process; setup failure
     * returns 400. This is not a durable or actor-specific job receipt.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param dryRun
     * @param lookbackDays
     * @returns EmailLeadImportJobResponse Successful Response
     * @throws ApiError
     */
    public static importManagerEmailLeads(
        dryRun: boolean = false,
        lookbackDays?: (number | null),
    ): CancelablePromise<EmailLeadImportJobResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/leads/import',
            query: {
                'dry_run': dryRun,
                'lookback_days': lookbackDays,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Get Manager Email Lead Import Status
     * Read the latest shared process-local manual/scheduled email-lead import snapshot.
     * Requires system-tenant Manager access. idle/running/completed/failed and optional
     * result/error describe the worker seen by this process; restart or another process can
     * show a different snapshot. This read does not start or repeat an import.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @returns EmailLeadImportJobResponse Successful Response
     * @throws ApiError
     */
    public static getManagerEmailLeadImportStatus(): CancelablePromise<EmailLeadImportJobResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/leads/import/status',
        });
    }
    /**
     * Import Manager Bank Statement
     * Import a supported bank CSV statement into platform receipts, match existing credits
     * using reconciliation keys and mark duplicate/missing-in-period candidates for review.
     * New matches can create order payments. Parsing/provider/service failures return 400.
     * Reads the uploaded file without a route-specific size cap; no caller idempotency receipt
     * is supplied, and repeat imports can update reconciliation flags. Requires system-tenant
     * Manager access. These are platform mail/receipt records, not a current-storefront-only
     * journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param formData
     * @returns BankStatementImportResponse Successful Response
     * @throws ApiError
     */
    public static importManagerBankStatement(
        formData: Body_import_manager_bank_statement,
    ): CancelablePromise<BankStatementImportResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/bank-receipts/import-statement',
            formData: formData,
            mediaType: 'multipart/form-data',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * List Manager Bank Receipts
     * Page platform bank receipts with optional status/payer/order filters and
     * allocated/unallocated totals, newest first. limit is at most 100. Reading does not
     * allocate funds or mark a receipt resolved. Requires system-tenant Manager access. These
     * are platform mail/receipt records, not a current-storefront-only journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param page
     * @param limit
     * @param status
     * @param payerUnp
     * @param orderId
     * @returns BankReceiptListResponse Successful Response
     * @throws ApiError
     */
    public static listManagerBankReceipts(
        page: number = 1,
        limit: number = 50,
        status?: (string | null),
        payerUnp?: (string | null),
        orderId?: (number | null),
    ): CancelablePromise<BankReceiptListResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/bank-receipts',
            query: {
                'page': page,
                'limit': limit,
                'status': status,
                'payer_unp': payerUnp,
                'order_id': orderId,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Attach Manager Bank Receipt
     * Allocate an unattached platform receipt to one selected open order up to its outstanding
     * debt, create a payment and refresh finances; excess remains unallocated. This explicit
     * manual action allows payer-UNP mismatch and records that override. Missing/already
     * attached/invalid receipt or closed/missing/unpaid-balance-free order returns 400.
     * Repeated attach is rejected, not receipt replay. Requires system-tenant Manager access.
     * These are platform mail/receipt records, not a current-storefront-only journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param receiptId
     * @param requestBody
     * @returns BankReceiptResponse Successful Response
     * @throws ApiError
     */
    public static attachManagerBankReceipt(
        receiptId: number,
        requestBody: BankReceiptAttachPayload,
    ): CancelablePromise<BankReceiptResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/bank-receipts/{receipt_id}/attach',
            path: {
                'receipt_id': receiptId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Attach Manager Bank Receipt Group
     * Allocate an unattached platform receipt across at least two open orders with outstanding
     * balances and the same payer UNP. Uses supplied IDs or the saved group suggestion; total
     * group debt must match receipt amount within service money tolerance. Creates linked
     * payments and refreshes all finances. Missing/invalid/already attached/mismatched context
     * returns 400; repeated attach is not replayed. Requires system-tenant Manager access.
     * These are platform mail/receipt records, not a current-storefront-only journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param receiptId
     * @param requestBody
     * @returns BankReceiptResponse Successful Response
     * @throws ApiError
     */
    public static attachManagerBankReceiptGroup(
        receiptId: number,
        requestBody: BankReceiptGroupAttachPayload,
    ): CancelablePromise<BankReceiptResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/bank-receipts/{receipt_id}/attach-group',
            path: {
                'receipt_id': receiptId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Get Manager Bank Receipt Allocation
     * Read a platform receipt’s current allocations and candidate-order balances for review.
     * Existing linked closed orders can appear; other candidates must be open and match payer
     * UNP. Missing receipt or service failure returns 400. Does not replace payments or
     * reserve allocation amounts. Requires system-tenant Manager access. These are platform
     * mail/receipt records, not a current-storefront-only journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param receiptId
     * @returns BankReceiptAllocationDetailResponse Successful Response
     * @throws ApiError
     */
    public static getManagerBankReceiptAllocation(
        receiptId: number,
    ): CancelablePromise<BankReceiptAllocationDetailResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/bank-receipts/{receipt_id}/allocation',
            path: {
                'receipt_id': receiptId,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Replace Manager Bank Receipt Allocations
     * Replace all platform payments allocated from this receipt with the supplied set and
     * refresh every affected order. Requires distinct orders, positive amounts, matching payer
     * UNP and amounts within receipt/debt; newly added closed orders are refused, existing
     * linked closed orders remain eligible. Empty set clears allocations and returns
     * requires_review. Identical normalized allocation/type state is a no-op; no caller key or
     * expected_version precondition is supplied. Missing/invalid/ineligible context returns
     * 400. Requires system-tenant Manager access. These are platform mail/receipt records, not
     * a current-storefront-only journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param receiptId
     * @param requestBody
     * @returns BankReceiptResponse Successful Response
     * @throws ApiError
     */
    public static replaceManagerBankReceiptAllocations(
        receiptId: number,
        requestBody: BankReceiptAllocationsReplacePayload,
    ): CancelablePromise<BankReceiptResponse> {
        return __request(OpenAPI, {
            method: 'PUT',
            url: '/api/manager/mail/bank-receipts/{receipt_id}/allocations',
            path: {
                'receipt_id': receiptId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Patch Manager Bank Receipt Status
     * Set a supported review/resolution status and manual reason on a platform receipt.
     * matched/partially_allocated must be produced by allocation commands (400 otherwise).
     * Moving to void/requires_review/closed_orders/non_order_income removes linked payments
     * and refreshes all affected orders; this is not just a label edit.
     * Missing/unsupported/service failure returns 400. No replay receipt or version
     * precondition is supplied. Requires system-tenant Manager access. These are platform
     * mail/receipt records, not a current-storefront-only journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param receiptId
     * @param requestBody
     * @returns BankReceiptResponse Successful Response
     * @throws ApiError
     */
    public static patchManagerBankReceiptStatus(
        receiptId: number,
        requestBody: BankReceiptStatusPayload,
    ): CancelablePromise<BankReceiptResponse> {
        return __request(OpenAPI, {
            method: 'PATCH',
            url: '/api/manager/mail/bank-receipts/{receipt_id}/status',
            path: {
                'receipt_id': receiptId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Delete Manager Bank Receipt
     * Delete a platform receipt only when it has no matched_payment_id. A receipt linked to
     * payment must instead be marked erroneous through status handling. Missing receipt or
     * refusal returns 400, including repeat after deletion. This does not delete the original
     * mailbox message. A voided email receipt stays excluded in the journal and on
     * subsequent mail polls. Requires system-tenant Manager access. These are platform mail/receipt
     * records, not a current-storefront-only journal.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param receiptId
     * @returns any Successful Response
     * @throws ApiError
     */
    public static deleteManagerBankReceipt(
        receiptId: number,
    ): CancelablePromise<Record<string, any>> {
        return __request(OpenAPI, {
            method: 'DELETE',
            url: '/api/manager/mail/bank-receipts/{receipt_id}',
            path: {
                'receipt_id': receiptId,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * List Manager Outgoing Emails
     * Page the platform outgoing-email journal with status/order/customer/recipient/text/date
     * filters and limit at most 100. Includes attempts and delivery/error metadata;
     * unsupported status or service failure returns 400. Reading does not send or retry
     * messages. Requires system-tenant Manager access. Mail is limited to the current
     * company and accessible order/customer context; unrelated companies are excluded.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param page
     * @param limit
     * @param status
     * @param orderId
     * @param customerId
     * @param recipient
     * @param q
     * @param dateFrom
     * @param dateTo
     * @returns OutgoingEmailListResponse Successful Response
     * @throws ApiError
     */
    public static listManagerOutgoingEmails(
        page: number = 1,
        limit: number = 50,
        status?: (string | null),
        orderId?: (number | null),
        customerId?: (number | null),
        recipient?: (string | null),
        q?: (string | null),
        dateFrom?: (string | null),
        dateTo?: (string | null),
    ): CancelablePromise<OutgoingEmailListResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/outgoing-emails',
            query: {
                'page': page,
                'limit': limit,
                'status': status,
                'order_id': orderId,
                'customer_id': customerId,
                'recipient': recipient,
                'q': q,
                'date_from': dateFrom,
                'date_to': dateTo,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Get Manager Outgoing Email
     * Read a platform outgoing-email record including stored content/attachment metadata and
     * its retry attempts. Missing record or any detail-loading failure is mapped to 404 by
     * this route. Reading is not a delivery confirmation from the recipient’s mailbox and does
     * not retry. Requires system-tenant Manager access and accessible company/order/customer
     * context. Sent means SMTP acceptance, not recipient delivery.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param emailId
     * @returns OutgoingEmailDetailResponse Successful Response
     * @throws ApiError
     */
    public static getManagerOutgoingEmail(
        emailId: number,
    ): CancelablePromise<OutgoingEmailDetailResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/outgoing-emails/{email_id}',
            path: {
                'email_id': emailId,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * List Manager Order Outgoing Emails
     * Read the first page of platform outgoing-email history filtered by order ID, with limit
     * at most 100. The linked order must be accessible in the current company/storefront.
     * Service failure returns 400; an accessible order without records returns an empty
     * list. Requires system-tenant Manager access.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param orderId
     * @param limit
     * @returns OutgoingEmailListResponse Successful Response
     * @throws ApiError
     */
    public static listManagerOrderOutgoingEmails(
        orderId: number,
        limit: number = 20,
    ): CancelablePromise<OutgoingEmailListResponse> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/orders/{order_id}/outgoing-emails',
            path: {
                'order_id': orderId,
            },
            query: {
                'limit': limit,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Retry Manager Outgoing Email
     * For new saved-version mail, create a linked draft with identical private files for
     * explicit review in Manager; this action does not send it. Old metadata-only attachments
     * cannot be reconstructed and return a recorded failure. The legacy text-only path keeps
     * an accepted/in-progress/unknown attempt fence; an uncertain SMTP result is unknown and
     * never silently retried. Only failed originals and accessible company/order/customer
     * context are accepted. Inspect status/error even on HTTP success.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param emailId
     * @returns OutgoingEmailResponse Successful Response
     * @throws ApiError
     */
    public static retryManagerOutgoingEmail(
        emailId: number,
    ): CancelablePromise<OutgoingEmailResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/outgoing-emails/{email_id}/retry',
            path: {
                'email_id': emailId,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Send Manager Test Email
     * Send a real message through the configured system SMTP and record the attempt in the
     * platform journal. This is not a dry run despite the test route name. Invalid
     * configuration/content or SMTP failure returns 400; a failed recorded attempt may already
     * exist. Uses the shared saved draft/snapshot engine; supply Idempotency-Key for safe
     * request replay and inspect history on an uncertain result. Requires system-tenant
     * Manager access. The name does not authorize an unrequested live mail test.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param requestBody
     * @param idempotencyKey
     * @returns OutgoingEmailResponse Successful Response
     * @throws ApiError
     */
    public static sendManagerTestEmail(
        requestBody: OutgoingEmailSendPayload,
        idempotencyKey?: (string | null),
    ): CancelablePromise<OutgoingEmailResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/email/send-test',
            headers: {
                'Idempotency-Key': idempotencyKey,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Compose Manager Order Email
     * Preview suggested recipient/subject/body/attachments for an order accessible in the
     * current system tenant/storefront. Requires system-tenant Manager access through the mail
     * router. Does not send email or change proposal/document lifecycle; invalid
     * order/document/template context returns 400.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param orderId
     * @param requestBody
     * @returns OrderEmailComposeResponse Successful Response
     * @throws ApiError
     */
    public static composeManagerOrderEmail(
        orderId: number,
        requestBody: OrderEmailComposePayload,
    ): CancelablePromise<OrderEmailComposeResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/orders/{order_id}/compose',
            path: {
                'order_id': orderId,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Send Manager Order Email
     * Send email with selected documents from an order accessible in the current system
     * tenant/storefront and record outgoing history. Requires system-tenant Manager access. At
     * most 10 documents, 10 MB per PDF and 20 MB total; native documents must be issued.
     * Success can mark native documents/proposals sent and advance negotiation substatus for
     * offer/invoice/contract. This compatibility action uses the shared saved snapshot and
     * send fence; Idempotency-Key is optional, and unchanged retries must preserve it.
     * Without a key, another explicit request may create a new draft. HTML is converted to
     * reviewable plain text and private file bytes are frozen. Invalid context/content or
     * SMTP failure returns 400; an uncertain SMTP result remains in history as unknown and
     * must be checked before any new send. Manager UI uses the separate draft/preview flow.
     *
     * Access requires an authenticated Manager session/JWT and live membership; see [Manager
     * access](https://github.com/mvnby/air-api/blob/main/docs/api/authentication.md#manager).
     * @param orderId
     * @param requestBody
     * @param idempotencyKey
     * @returns OutgoingEmailResponse Successful Response
     * @throws ApiError
     */
    public static sendManagerOrderEmail(
        orderId: number,
        requestBody: OrderEmailSendPayload,
        idempotencyKey?: (string | null),
    ): CancelablePromise<OutgoingEmailResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/orders/{order_id}/email',
            path: {
                'order_id': orderId,
            },
            headers: {
                'Idempotency-Key': idempotencyKey,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Sync Mailbox
     * Load a bounded page using the configured IMAP account; never creates CRM requests.
     * @param idempotencyKey
     * @param requestBody
     * @returns IncomingMailSyncResponse Successful Response
     * @throws ApiError
     */
    public static syncManagerMailbox(
        idempotencyKey: string,
        requestBody: IncomingMailSyncPayload,
    ): CancelablePromise<IncomingMailSyncResponse> {
        return __request(OpenAPI, {
            method: 'POST',
            url: '/api/manager/mail/sync',
            headers: {
                'Idempotency-Key': idempotencyKey,
            },
            body: requestBody,
            mediaType: 'application/json',
            errors: {
                422: `Validation Error`,
            },
        });
    }
    /**
     * Download Incoming Attachment
     * Download only a private attachment of an incoming message accessible to this company.
     * @param emailId
     * @param attachmentId
     * @returns any Successful Response
     * @throws ApiError
     */
    public static downloadManagerIncomingMailAttachment(
        emailId: number,
        attachmentId: number,
    ): CancelablePromise<any> {
        return __request(OpenAPI, {
            method: 'GET',
            url: '/api/manager/mail/messages/{email_id}/attachments/{attachment_id}',
            path: {
                'email_id': emailId,
                'attachment_id': attachmentId,
            },
            errors: {
                422: `Validation Error`,
            },
        });
    }
}
