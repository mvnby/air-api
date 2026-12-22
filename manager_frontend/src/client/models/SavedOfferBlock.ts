/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
export type SavedOfferBlock = {
    mode: 'default' | 'custom' | 'hidden';
    text: (string | null);
    default_text: (string | null);
    profile_key?: (string | null);
    profile_label?: (string | null);
    inherited_document_id?: (number | null);
    source: ('scenario' | 'saved_commercial_terms' | 'saved_snapshot' | 'operator' | 'profile' | null);
    default_source: ('scenario' | 'saved_commercial_terms' | 'saved_snapshot' | null);
};

