/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { ApprovedInstallation } from './ApprovedInstallation';
export type InstallationPublicationState = {
    version: number;
    dates: Array<string>;
    cases: Array<ApprovedInstallation>;
    today: string;
    busy: Array<string>;
    hidden_examples: Array<'haier-indoor' | 'suspended-ceiling-indoor' | 'kinghome-outdoor'>;
    enabled: boolean;
};

