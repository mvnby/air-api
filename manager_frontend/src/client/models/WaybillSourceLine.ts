/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { WaybillComponent } from './WaybillComponent';
export type WaybillSourceLine = {
    order_product_line_id: number;
    components: (Array<WaybillComponent> | null);
    /**
     * True when these positions were saved for the order line. Catalog positions are suggestions for explicit selection.
     */
    components_from_order?: boolean;
    product_id: (number | null);
    title: string;
    country: string;
    quantity: number;
    unit_price: string;
};

