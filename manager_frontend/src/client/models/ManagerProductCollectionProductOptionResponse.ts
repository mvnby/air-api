/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ProductSearchFeatures } from './ProductSearchFeatures';
export type ManagerProductCollectionProductOptionResponse = {
    availability_status?: (string | null);
    vitebsk_qty?: (number | null);
    minsk_qty?: (number | null);
    min_cost_byn?: (number | null);
    recommended_price_byn?: (number | null);
    search_features?: (ProductSearchFeatures | null);
    id: number;
    title: string;
    slug: string;
    product_kind: 'unknown' | 'complete_split_system' | 'indoor_unit' | 'outdoor_unit' | 'panel' | 'accessory' | 'consumable' | 'other';
    is_published: boolean;
    price: number;
    main_image?: (string | null);
};

