/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ServiceOfferChange } from './ServiceOfferChange';
export type ServiceOfferRefreshPreview = {
    document_id: number;
    document_revision: string;
    proposal_version: string;
    refresh_version: string;
    changes: Array<ServiceOfferChange>;
};

