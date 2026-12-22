/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { OfferBlockEdit } from './OfferBlockEdit';
/**
 * Omitted blocks survive PATCH. Use mode=default or mode=hidden explicitly.
 */
export type OfferTermsPatch = {
    /**
     * For a new standalone offer: explicitly selected compatible void offer supplying manual or hidden blocks
     */
    inherit_document_id?: (number | null);
    /**
     * Explicit selection from the current issuer offer term catalog
     */
    profile_key?: (string | null);
    payment?: (OfferBlockEdit | null);
    performance?: (OfferBlockEdit | null);
    delivery?: (OfferBlockEdit | null);
    special?: (OfferBlockEdit | null);
    introduction?: (OfferBlockEdit | null);
};

