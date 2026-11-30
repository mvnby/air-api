/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
export type OfferBlockEdit = {
    mode: 'default' | 'custom' | 'hidden';
    /**
     * Complete printed wording including any heading. Required and nonblank for custom; omit or pass null for default and hidden. Separate paragraphs with newlines.
     */
    text?: (string | null);
};

