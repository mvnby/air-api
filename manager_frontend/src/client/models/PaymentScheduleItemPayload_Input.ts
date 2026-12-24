/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
export type PaymentScheduleItemPayload_Input = {
    amount?: (number | string | null);
    category?: ('equipment' | 'materials' | 'work' | null);
    line_ids?: Array<string>;
    share_percent?: (number | string | null);
    due_event: string;
    due_days?: (number | null);
    due_day_kind?: string;
    note?: (string | null);
};

