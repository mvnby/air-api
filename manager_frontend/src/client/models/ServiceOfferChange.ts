/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { SavedOfferDetails } from './SavedOfferDetails';
import type { ServiceOfferLine } from './ServiceOfferLine';
export type ServiceOfferChange = {
    field: string;
    before: (string | Array<ServiceOfferLine> | SavedOfferDetails | null);
    after: (string | Array<ServiceOfferLine> | SavedOfferDetails | null);
};

