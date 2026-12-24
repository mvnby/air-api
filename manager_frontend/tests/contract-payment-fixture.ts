import type { ContractPaymentPreview } from '../src/client';

export const contractPreview = (patch: Partial<ContractPaymentPreview> = {}): ContractPaymentPreview => ({
  total: '666.00', remaining: '0.00', amounts: ['666.00'], proposal_version: 'a'.repeat(64), error: null,
  payer_name: 'ООО Климат', funding_label: '', summary: 'До поставки',
  lines: [
    { id: 'product:11', title: 'Блок', category: 'equipment', amount: '466.00' },
    { id: 'service:12', title: 'Монтаж', category: 'work', amount: '200.00' },
  ],
  profiles: {
    budget_postpay: { payment_mode: 'percent', funding_source: 'republican_budget',
      payment_schedule: [{ share_percent: '100', due_event: 'after_act', due_days: null }] },
    supply_installation: { payment_mode: 'category', payment_schedule: [
      { category: 'equipment', due_event: 'before_supply' },
      { category: 'work', due_event: 'after_act', due_days: 5, due_day_kind: 'working' },
    ] },
    prepay: { payment_mode: 'percent', payment_schedule: [{ share_percent: '100', due_event: 'before_work' }] },
    mixed: { payment_mode: 'percent', payment_schedule: [] },
  },
  ...patch,
});
