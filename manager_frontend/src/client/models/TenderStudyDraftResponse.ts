/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ManagerOrderSourcePreview } from './ManagerOrderSourcePreview';
import type { TenderStudyState } from './TenderStudyState';
export type TenderStudyDraftResponse = {
    order_id: number;
    version: number;
    preview?: (ManagerOrderSourcePreview | null);
    values?: Record<string, any>;
    status: 'new' | 'ready' | 'analyzing' | 'uncertain' | 'failed';
    error?: (string | null);
    study?: (TenderStudyState | null);
};

