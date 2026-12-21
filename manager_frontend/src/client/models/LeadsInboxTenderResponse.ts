/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { TenderStudySummary } from './TenderStudySummary';
export type LeadsInboxTenderResponse = {
    study?: (TenderStudySummary | null);
    /**
     * Source originals at import. Null means unknown. Excludes local attachment counts.
     */
    document_count?: (number | null);
    /**
     * True for an exact source count. Otherwise a known count is a lower bound.
     */
    document_inventory_complete?: boolean;
    source?: (string | null);
    url?: (string | null);
    deadline_at?: (string | null);
    reason?: (string | null);
    profile_name?: (string | null);
};

