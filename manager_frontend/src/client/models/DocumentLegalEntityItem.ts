/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { DocumentLegalEntityRequisitesItem } from './DocumentLegalEntityRequisitesItem';
import type { EnvelopeBranding } from './EnvelopeBranding';
export type DocumentLegalEntityItem = {
    id: number;
    tenant_id: number;
    slug: string;
    display_name: string;
    legal_name?: (string | null);
    unp?: (string | null);
    entity_type: string;
    is_vat_payer: boolean;
    is_default: boolean;
    requisites: DocumentLegalEntityRequisitesItem;
    tn2_personal_name?: (string | null);
    envelope_branding?: EnvelopeBranding;
    status: string;
    created_at: string;
    updated_at: string;
};

