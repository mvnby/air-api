/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ProductSearchFeatures } from './ProductSearchFeatures';
export type ManagerOrderProductOptionResponse = {
    id: number;
    title: string;
    price: number;
    product_kind: string;
    main_image?: (string | null);
    search_features?: (ProductSearchFeatures | null);
    is_inverter: boolean;
    power_cooling?: (number | null);
    specs?: (Record<string, any> | null);
    min_cost_byn?: (number | null);
    recommended_price_byn?: (number | null);
    availability_status?: (string | null);
    minsk_qty?: (number | null);
    vitebsk_qty?: (number | null);
};

