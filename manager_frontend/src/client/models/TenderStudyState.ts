/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ManagerTenderEvidenceJob } from './ManagerTenderEvidenceJob';
import type { ManagerTenderEvidenceReport } from './ManagerTenderEvidenceReport';
import type { TenderStudyFile } from './TenderStudyFile';
import type { TenderStudySummary } from './TenderStudySummary';
export type TenderStudyState = {
    order_id: number;
    report_at?: (string | null);
    summary?: (TenderStudySummary | null);
    job?: (ManagerTenderEvidenceJob | null);
    report?: (ManagerTenderEvidenceReport | null);
    documents?: Array<TenderStudyFile>;
    document_inventory_complete?: boolean;
    changes?: Array<string>;
    source_url?: (string | null);
    selected_ids?: Array<string>;
    pending_ids?: Array<string>;
};

