import { useTimeoutFn } from '@vueuse/core';
import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue';
import { ManagerMailService, type BankOperationListResponse, type BankOperationResponse } from '../client';
import { downloadCsv } from '../services/download-csv';
import { getApiErrorMessage } from '../utils/api-errors';

const limit = 50;
const emptyFilters = () => ({
  dateFrom: '', dateTo: '', direction: '' as BankOperationResponse['direction'] | '', currency: '', q: '',
});

export function useBankOperations(props: { active: boolean; revision: number }) {
  const filters = reactive(emptyFilters());
  const page = ref(1);
  const result = shallowRef<BankOperationListResponse | null>(null);
  const loading = ref(false);
  const exporting = ref(false);
  const error = ref('');
  const exportError = ref('');
  const pages = computed(() => Math.max(1, Math.ceil((result.value?.total ?? 0) / limit)));
  const rangeError = computed(() => filters.dateFrom && filters.dateTo && filters.dateFrom > filters.dateTo
    ? 'Дата окончания должна быть не раньше начала периода.' : '');
  const currencyError = computed(() => filters.currency.trim() && !/^[a-z]{3}$/i.test(filters.currency.trim())
    ? 'Введите три латинские буквы, например BYN.' : '');
  const parameters = computed(() => [
    filters.dateFrom || undefined, filters.dateTo || undefined, filters.direction || undefined,
    filters.currency.trim().toUpperCase() || undefined, filters.q.trim() || undefined,
  ] as const);

  let version = 0;
  let listRequest: ReturnType<typeof ManagerMailService.listManagerBankOperations> | undefined;
  let exportRequest: ReturnType<typeof ManagerMailService.exportManagerBankOperations> | undefined;

  async function load() {
    const request = version;
    try {
      listRequest = ManagerMailService.listManagerBankOperations(page.value, limit, ...parameters.value);
      const response = await listRequest;
      if (request !== version) return;
      const last = Math.max(1, Math.ceil(response.total / limit));
      if (page.value > last) {
        refresh(last);
        return;
      }
      result.value = response;
    } catch (cause) {
      if (request === version) error.value = getApiErrorMessage(cause);
    } finally {
      if (request === version) {
        loading.value = false;
        listRequest = undefined;
      }
    }
  }

  const { start, stop } = useTimeoutFn(load, 300, { immediate: false });

  function invalidate() {
    version++;
    stop();
    listRequest?.cancel?.();
    exportRequest?.cancel?.();
    listRequest = undefined;
    exportRequest = undefined;
    result.value = null;
    loading.value = exporting.value = false;
    error.value = exportError.value = '';
  }

  function refresh(nextPage = page.value, delayed = false) {
    invalidate();
    page.value = nextPage;
    if (!props.active || rangeError.value || currencyError.value) return;
    loading.value = true;
    if (delayed) start();
    else void load();
  }

  async function exportCsv() {
    if (!result.value?.total || exporting.value) return;
    const request = version;
    exporting.value = true;
    exportError.value = '';
    try {
      exportRequest = ManagerMailService.exportManagerBankOperations(...parameters.value);
      const csv = await exportRequest;
      if (request !== version) return;
      if (typeof csv !== 'string' || !csv.trim()) throw new Error('Выгрузка не содержит данных.');
      downloadCsv(csv, 'bank-operations.csv');
    } catch (cause) {
      if (request === version) exportError.value = getApiErrorMessage(cause);
    } finally {
      if (request === version) {
        exporting.value = false;
        exportRequest = undefined;
      }
    }
  }

  function reset() {
    Object.assign(filters, emptyFilters());
    refresh(1);
  }

  // Drop both rows and totals on input, including the time before the next request.
  watch(filters, () => refresh(1, true), { flush: 'sync' });
  watch([() => props.active, () => props.revision], () => refresh(), { immediate: true, flush: 'sync' });
  onScopeDispose(invalidate);

  return {
    filters, page, pages, result, loading, exporting, error, exportError, rangeError, currencyError,
    refresh, reset, exportCsv,
  };
}
