/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
export type TenderSourceHealth = {
    source: 'goszakupki_by' | 'gias_by' | 'icetrade_by' | 'butb_by';
    state: 'ok' | 'blocked' | 'failed' | 'unknown' | 'stale';
    last_success_at?: (string | null);
};

