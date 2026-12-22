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
     * Select a current issuer profile, pass null to remove directly applied profile wording, or omit to keep it. Manual, hidden and inherited wording is preserved.
     */
    profile_key?: (string | null);
    payment?: (OfferBlockEdit | null);
    performance?: (OfferBlockEdit | null);
    delivery?: (OfferBlockEdit | null);
    special?: (OfferBlockEdit | null);
    introduction?: (OfferBlockEdit | null);
};

