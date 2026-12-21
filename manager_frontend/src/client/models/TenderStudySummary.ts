/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
export type TenderStudySummary = {
    status: 'reading' | 'analyzing' | 'completed' | 'partial' | 'failed' | 'changed' | 'empty' | 'unknown';
    checked_at?: (string | null);
    processed?: number;
    total?: number;
    headline?: (string | null);
    job_id?: (string | null);
};

