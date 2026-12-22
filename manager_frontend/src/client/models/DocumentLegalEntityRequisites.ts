/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ConfiguredOfferTermProfile } from './ConfiguredOfferTermProfile';
import type { IssuerTaxProfile } from './IssuerTaxProfile';
export type DocumentLegalEntityRequisites = {
    offer_term_profiles?: Array<ConfiguredOfferTermProfile>;
    legal_address?: (string | null);
    postal_address?: (string | null);
    city?: (string | null);
    bank_name?: (string | null);
    iban?: (string | null);
    bic?: (string | null);
    signing_mode?: (string | null);
    signer_position?: (string | null);
    signer_name?: (string | null);
    acting_basis?: (string | null);
    director_title?: (string | null);
    director_name?: (string | null);
    acts_on_basis?: (string | null);
    phone?: (string | null);
    email?: (string | null);
    offer_url?: (string | null);
    offer_version?: (string | null);
    offer_published_on?: (string | null);
    default_goods_warranty_months?: number;
    default_work_warranty_months?: (number | null);
    tax_profile?: (IssuerTaxProfile | null);
};

