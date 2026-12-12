import { flushPromises, mount } from '@vue/test-utils';
import { RefreshCw } from 'lucide-vue-next';
import { effectScope } from 'vue';
import { afterEach, describe, expect, it, vi } from 'vitest';
import CustomerSearchSelect from '../src/components/customers/CustomerSearchSelect.vue';
import { useCustomerSearch } from '../src/composables/useCustomerSearch';

const getManagerCustomers = vi.hoisted(() => vi.fn());
vi.mock('../src/api', () => ({ api: { getManagerCustomers } }));

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe('useCustomerSearch', () => {
  it.each(['resolve', 'reject'])('ignores a stale %s after the same query is entered again', async outcome => {
    vi.useFakeTimers();
    const scope = effectScope();
    let query = 'Анна';
    const search = scope.run(() => useCustomerSearch({ query: () => query, minLength: 3, debounceMs: 400 }))!;
    let finishOld!: () => void;
    let finishCurrent!: () => void;
    getManagerCustomers
      .mockImplementationOnce(() => new Promise((resolve, reject) => {
        finishOld = () => outcome === 'resolve' ? resolve({ items: [{ id: 1 }] }) : reject(new Error('offline'));
      }))
      .mockImplementationOnce(() => new Promise(resolve => {
        finishCurrent = () => resolve({ items: [{ id: 2 }] });
      }));

    const old = search.searchNow();
    query = 'Иван';
    search.schedule();
    query = 'Анна';
    const current = search.searchNow();
    finishOld();
    await old;
    expect(search.results.value).toEqual([]);
    expect(search.loading.value).toBe(true);
    expect(search.failed.value).toBe(false);
    finishCurrent();
    await current;
    expect(search.results.value).toEqual([{ id: 2 }]);
    expect(search.loading.value).toBe(false);
    await vi.advanceTimersByTimeAsync(450);
    expect(getManagerCustomers).toHaveBeenCalledTimes(2);
    scope.stop();
  });
});

describe('CustomerSearchSelect', () => {
  it('cancels the scheduled lookup when the picker is removed', async () => {
    vi.useFakeTimers();
    const wrapper = mount(CustomerSearchSelect);
    await wrapper.get('[data-testid="customer-search"]').setValue('Анна');
    wrapper.unmount();
    await vi.advanceTimersByTimeAsync(450);
    expect(getManagerCustomers).not.toHaveBeenCalled();
  });

  it('selects and clears an optional customer', async () => {
    vi.useFakeTimers();
    getManagerCustomers.mockResolvedValue({ items: [{ id: 17, name: 'Анна Иванова', phone: '+375291112233' }] });
    const wrapper = mount(CustomerSearchSelect);

    await wrapper.get('[data-testid="customer-search"]').setValue('Анна');
    await vi.advanceTimersByTimeAsync(450);
    await flushPromises();
    await wrapper.get('[data-testid="select-customer-17"]').trigger('click');

    expect(wrapper.text()).toContain('Анна Иванова');
    expect(wrapper.get('[data-testid="clear-selected-customer"]').exists()).toBe(true);
    await wrapper.get('[data-testid="clear-selected-customer"]').trigger('click');
    expect(wrapper.get('[data-testid="customer-search"]').exists()).toBe(true);
    wrapper.unmount();
  });

  it('retries the current lookup after an error', async () => {
    vi.useFakeTimers();
    getManagerCustomers.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({ items: [{ id: 11, name: 'Анна' }] });
    const wrapper = mount(CustomerSearchSelect);
    await wrapper.get('[data-testid="customer-search"]').setValue(' Анна ');
    await vi.advanceTimersByTimeAsync(400);
    await wrapper.get('[role="alert"] button').trigger('click');
    await vi.advanceTimersByTimeAsync(400);
    expect(getManagerCustomers).toHaveBeenLastCalledWith(1, 10, 'Анна');
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    expect(wrapper.get('[data-testid="select-customer-11"]').text()).toContain('Анна');
    wrapper.unmount();
  });

  it('clears stale results immediately and ignores an older response during the debounce', async () => {
    vi.useFakeTimers();
    let rejectOlderSearch: ((error: Error) => void) | undefined;
    getManagerCustomers
      .mockResolvedValueOnce({ items: [{ id: 11, name: 'Старый клиент' }] })
      .mockImplementationOnce(() => new Promise((_, reject) => { rejectOlderSearch = reject; }));
    const wrapper = mount(CustomerSearchSelect);

    await wrapper.get('[data-testid="customer-search"]').setValue('Старый');
    await vi.advanceTimersByTimeAsync(450);
    await flushPromises();
    expect(wrapper.get('[data-testid="select-customer-11"]').exists()).toBe(true);

    await wrapper.get('[data-testid="customer-search"]').setValue('Новый');
    expect(wrapper.find('[data-testid="select-customer-11"]').exists()).toBe(false);

    await vi.advanceTimersByTimeAsync(450);
    await flushPromises();
    await wrapper.get('[data-testid="customer-search"]').setValue('Свежий');
    rejectOlderSearch?.(new Error('offline'));
    await flushPromises();

    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    expect(wrapper.find('[data-testid="select-customer-11"]').exists()).toBe(false);
    wrapper.unmount();
  });

  it('clears loading and ignores a failed request after selection is cleared', async () => {
    vi.useFakeTimers();
    let rejectSearch: ((error: Error) => void) | undefined;
    getManagerCustomers.mockImplementationOnce(() => new Promise((_, reject) => { rejectSearch = reject; }));
    const wrapper = mount(CustomerSearchSelect);

    await wrapper.get('[data-testid="customer-search"]').setValue('Анна');
    await vi.advanceTimersByTimeAsync(450);
    expect(wrapper.attributes('aria-busy')).toBe('true');
    expect(wrapper.findComponent(RefreshCw).exists()).toBe(true);
    await wrapper.get('[data-testid="customer-search"]').setValue('');
    await flushPromises();
    rejectSearch?.(new Error('offline'));
    await flushPromises();

    expect(wrapper.attributes('aria-busy')).toBe('false');
    expect(wrapper.findComponent(RefreshCw).exists()).toBe(false);
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
    wrapper.unmount();
  });
});
