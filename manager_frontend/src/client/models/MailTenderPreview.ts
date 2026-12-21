/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { MailTenderDocument } from './MailTenderDocument';
export type MailTenderPreview = {
    procedure: string;
    external_id: string;
    source_url: string;
    title?: (string | null);
    deadline_at?: (string | null);
    documents: Array<MailTenderDocument>;
    document_inventory_complete: boolean;
};

