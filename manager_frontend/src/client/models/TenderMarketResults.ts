/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { TenderImportHealth } from './TenderImportHealth';
import type { TenderMarketItem } from './TenderMarketItem';
import type { TenderSourceHealth } from './TenderSourceHealth';
export type TenderMarketResults = {
    items: Array<TenderMarketItem>;
    next_before_id?: (number | null);
    settings_version: number;
    profile_names: Array<string>;
    last_sync_at?: (string | null);
    syncing?: boolean;
    source_health?: Array<TenderSourceHealth>;
    import_health?: (TenderImportHealth | null);
    sync_failing?: boolean;
};

