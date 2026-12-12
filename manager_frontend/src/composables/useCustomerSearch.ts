import { useTimeoutFn } from '@vueuse/core';
import { onScopeDispose, ref } from 'vue';
import { api } from '../api';
import type { ManagerCatalogCustomerItemResponse } from '../client';

type CustomerSearchOptions = {
  query: () => string;
  minLength: number;
  debounceMs: number;
  onError?: (error: unknown) => void;
};

export function useCustomerSearch({ query, minLength, debounceMs, onError }: CustomerSearchOptions) {
  const results = ref<ManagerCatalogCustomerItemResponse[]>([]);
  const loading = ref(false);
  const failed = ref(false);
  let revision = 0;

  async function load() {
    const value = query();
    if (value.length < minLength) return;
    const request = revision;
    const current = () => request === revision && query() === value;
    loading.value = true;
    failed.value = false;
    try {
      const response = await api.getManagerCustomers(1, 10, value);
      if (current()) results.value = response.items || [];
    } catch (error) {
      if (!current()) return;
      failed.value = true;
      onError?.(error);
    } finally {
      if (request === revision) loading.value = false;
    }
  }

  const { start, stop } = useTimeoutFn(load, debounceMs, { immediate: false });

  // Invalidate on the input event, before a response can land during the debounce.
  function reset() {
    revision += 1;
    stop();
    results.value = [];
    loading.value = false;
    failed.value = false;
  }

  function schedule() {
    reset();
    start();
  }

  function searchNow() {
    reset();
    return load();
  }

  onScopeDispose(reset);
  return { results, loading, failed, schedule, searchNow, reset, retry: start };
}
