/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { OfferBlockEdit } from './OfferBlockEdit';
/**
 * Omitted blocks survive PATCH. Use mode=default or mode=hidden explicitly.
 */
export type OfferTermsPatch = {
    payment?: (OfferBlockEdit | null);
    performance?: (OfferBlockEdit | null);
    delivery?: (OfferBlockEdit | null);
    special?: (OfferBlockEdit | null);
    introduction?: (OfferBlockEdit | null);
};

