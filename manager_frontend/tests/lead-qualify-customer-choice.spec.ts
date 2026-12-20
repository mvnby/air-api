import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../src/api';
import { ManagerLeadsService } from '../src/client/services/ManagerLeadsService';
import LeadQualifyModal from '../src/components/leads/LeadQualifyModal.vue';

const wrappers: VueWrapper[] = [];
const lead = {
  id: 55,
  status: 'new_lead',
  is_new: true,
  customer_id: null,
  customer_name: 'Иван',
  phone: '+375291234567',
  customer_type: 'individual',
  created_at: '2026-09-27T00:00:00Z',
  attachment_count: 0,
};
const candidate = {
  id: 42,
  name: 'Иван Петров',
  phone: '+375291234567',
  type: 'individual',
  inn: null,
  full_legal_name: null,
  email: null,
};

beforeEach(() => {
  vi.spyOn(api, 'getManagerOrderScenarios').mockResolvedValue({
    items: [{ label: 'Обслуживание', workflow_type: 'maintenance', service_type: 'maintenance', hint: '' }],
  });
  vi.spyOn(api, 'getManagerCustomers').mockResolvedValue({
    items: [candidate],
    meta: { page: 1, limit: 10, total: 1, pages: 1 },
  } as never);
  vi.spyOn(api, 'getManagerCustomerBranches').mockResolvedValue({ items: [] } as never);
  vi.spyOn(api, 'patchManagerOrder').mockResolvedValue({ id: lead.id } as never);
});

afterEach(() => {
  for (const wrapper of wrappers.splice(0)) wrapper.unmount();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const click = (wrapper: VueWrapper, label: string) =>
  wrapper.findAll('button').find(button => button.text().includes(label))!.trigger('click');

describe('LeadQualifyModal customer choice', () => {
  it('removes previous candidates as soon as the phone changes', async () => {
    vi.useFakeTimers();
    const wrapper = mount(LeadQualifyModal, { props: { lead: lead as never } });
    wrappers.push(wrapper);
    await flushPromises();
    expect(wrapper.text()).toContain(candidate.name);
    await click(wrapper, 'Контакты и адрес');
    const phone = wrapper.findAll('label').find(label => label.text().trim() === 'Телефон')!.get('input');
    await phone.setValue('+375291112233');
    expect(wrapper.text()).not.toContain(candidate.name);
    expect(api.getManagerCustomers).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(500);
    expect(api.getManagerCustomers).toHaveBeenLastCalledWith(1, 10, '+375 (29) 111-22-33');
  });

  it('ignores a late company match during the next UNP debounce', async () => {
    vi.useFakeTimers();
    let resolveOld!: (result: Awaited<ReturnType<typeof api.getManagerCustomers>>) => void;
    vi.mocked(api.getManagerCustomers).mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
    const company = { ...lead, customer_type: 'company', customer_inn: '123456789' };
    const wrapper = mount(LeadQualifyModal, { props: { lead: company as never } });
    wrappers.push(wrapper);
    await click(wrapper, 'Реквизиты бизнеса');
    await wrapper.get('input[placeholder="9 цифр"]').setValue('987654321');
    resolveOld({ items: [{ ...candidate, name: 'Старая компания', inn: company.customer_inn, type: 'company' }] } as never);
    await flushPromises();
    expect(wrapper.text()).not.toContain('Старая компания');
    expect(api.getManagerCustomers).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(500);
    expect(api.getManagerCustomers).toHaveBeenLastCalledWith(1, 10, '987654321');
  });

  it('keeps the explicit choice when a type change supersedes a pending search', async () => {
    vi.useFakeTimers();
    const company = { ...lead, customer_type: 'company', customer_inn: '123456789' };
    const wrapper = mount(LeadQualifyModal, { props: { lead: company as never } });
    wrappers.push(wrapper);
    await click(wrapper, 'Реквизиты бизнеса');
    await wrapper.get('input[placeholder="9 цифр"]').setValue('987654321');
    await click(wrapper, 'Физлицо');
    await flushPromises();
    await click(wrapper, candidate.name);
    await vi.advanceTimersByTimeAsync(500);
    await click(wrapper, 'Обслуживание');
    await click(wrapper, 'В переговоры');
    await flushPromises();
    expect(api.patchManagerOrder).toHaveBeenCalledWith(lead.id, expect.objectContaining({ customer_id: candidate.id }));
    expect(api.getManagerCustomers).toHaveBeenCalledTimes(2);
  });

  it('does not start a pending customer search after closing the dialog', async () => {
    vi.useFakeTimers();
    const company = { ...lead, customer_type: 'company', customer_inn: '' };
    const wrapper = mount(LeadQualifyModal, { props: { lead: company as never } });
    wrappers.push(wrapper);
    await click(wrapper, 'Реквизиты бизнеса');
    await wrapper.get('input[placeholder="9 цифр"]').setValue('987654321');
    await wrapper.get('button[aria-label="Закрыть квалификацию"]').trigger('click');
    await vi.advanceTimersByTimeAsync(500);
    expect(api.getManagerCustomers).not.toHaveBeenCalled();
  });

  it('releases the branch picker if loading the chosen customer fails', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(api.getManagerCustomerBranches).mockRejectedValueOnce(new Error('offline'));
    const wrapper = mount(LeadQualifyModal, { props: { lead: lead as never } });
    wrappers.push(wrapper);
    await flushPromises();
    await click(wrapper, candidate.name);
    await click(wrapper, 'Филиал и объект');
    await flushPromises();
    expect(api.getManagerCustomerBranches).toHaveBeenCalledWith(candidate.id);
    expect(wrapper.get('select').attributes('disabled')).toBeUndefined();
    expect(wrapper.text()).not.toContain('Загрузка филиалов');
  });

  it('shows a fuzzy search result as a candidate and links only after explicit selection', async () => {
    const wrapper = mount(LeadQualifyModal, { props: { lead: lead as never } });
    wrappers.push(wrapper);
    await flushPromises();

    expect(wrapper.text()).toContain('Возможные клиенты');
    expect(wrapper.text()).toContain('Иван Петров');
    await wrapper.findAll('button').find((button) => button.text() === 'Обслуживание')!.trigger('click');
    await wrapper.findAll('button').find((button) => button.text().includes('В переговоры'))!.trigger('click');
    await flushPromises();
    expect(api.patchManagerOrder).toHaveBeenCalledWith(55, expect.not.objectContaining({ customer_id: 42 }));

    vi.mocked(api.patchManagerOrder).mockClear();
    await wrapper.findAll('button').find((button) => button.text().includes('Иван Петров'))!.trigger('click');
    await flushPromises();
    await wrapper.findAll('button').find((button) => button.text().includes('В переговоры'))!.trigger('click');
    await flushPromises();
    expect(api.patchManagerOrder).toHaveBeenCalledWith(55, expect.objectContaining({ customer_id: 42 }));
  });
  it('qualifies raw site leads through their dedicated contract and opens the resulting order', async () => {
    const qualify = vi.spyOn(ManagerLeadsService, 'qualifyManagerLead').mockResolvedValue({ order_id: 109, customer_id: 42, lead_id: 55 } as never);
    const wrapper = mount(LeadQualifyModal, { props: { lead: { ...lead, entity_kind: 'lead', status: 'new', intake_state: null, intake_version: 3 } as never } });
    wrappers.push(wrapper);
    await flushPromises();
    await wrapper.findAll('button').find(button => button.text().includes('Иван Петров'))!.trigger('click');
    await flushPromises();
    await wrapper.findAll('button').find(button => button.text() === 'Обслуживание')!.trigger('click');
    await wrapper.findAll('button').find(button => button.text().includes('В переговоры'))!.trigger('click');
    await flushPromises();
    expect(qualify).toHaveBeenCalledWith(55, expect.objectContaining({ customer_id: 42, expected_version: 3, workflow_type: 'maintenance', service_type: 'maintenance' }));
    expect(api.patchManagerOrder).not.toHaveBeenCalled();
    expect(wrapper.emitted('success')).toEqual([[109]]);
  });

});


it('preselects a saved generic incoming scenario without guessing another service', async () => {
  vi.mocked(api.getManagerOrderScenarios).mockResolvedValue({ items: [
    { label: 'Обслуживание', workflow_type: 'maintenance', service_type: 'maintenance', hint: '' },
    { label: 'Работы', workflow_type: 'service_work', service_type: null, hint: '' },
  ] });
  const wrapper = mount(LeadQualifyModal, { props: { lead: { ...lead, entity_kind: 'lead', intake_version: 4, workflow_type: 'service_work', service_type: null } as never } });
  wrappers.push(wrapper);
  await flushPromises();
  expect(wrapper.findAll('button').find(button => button.text() === 'Работы')?.attributes('aria-pressed')).toBe('true');
});


it('requires an explicit scenario when incoming parsing left it unknown', async () => {
  vi.mocked(api.getManagerOrderScenarios).mockResolvedValue({ items: [
    { label: 'Работы', workflow_type: 'service_work', service_type: null, hint: '' },
  ] });
  const wrapper = mount(LeadQualifyModal, { props: { lead: { ...lead, entity_kind: 'lead', intake_version: 1, workflow_type: null, service_type: null } as never } });
  wrappers.push(wrapper);
  await flushPromises();
  expect(wrapper.findAll('button').find(button => button.text() === 'Работы')?.attributes('aria-pressed')).toBe('false');
});
