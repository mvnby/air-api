/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
export type ExternalEditSessionItem = {
    id: string;
    status: string;
    edit_url?: (string | null);
    can_edit: boolean;
    base_checksum_sha256: string;
    remote_revision?: (string | null);
    modified_at?: (string | null);
    last_synced_at?: (string | null);
    confirmed_sync?: boolean;
    detail?: (string | null);
};

