import { useTimeoutFn } from '@vueuse/core';
import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue';
import {
  ManagerMailService, type BankExpenseCategory, type BankExpenseCategoryOption,
  type BankOperationListResponse, type BankOperationResponse,
} from '../client';
import { downloadCsv } from '../services/download-csv';
import { notify } from '../services/ui-feedback';
import { getApiErrorMessage } from '../utils/api-errors';

const limit = 50;
const emptyFilters = () => ({
  dateFrom: '', dateTo: '', direction: '' as BankOperationResponse['direction'] | '', currency: '', q: '',
  category: '' as BankExpenseCategory | 'uncategorized' | '',
});

export function useBankOperations(props: { active: boolean; revision: number }) {
  const filters = reactive(emptyFilters());
  const page = ref(1);
  const result = shallowRef<BankOperationListResponse | null>(null);
  const categories = shallowRef<BankExpenseCategoryOption[]>([]);
  const saving = reactive(new Map<string, BankExpenseCategory>());
  const categoryErrors = reactive(new Map<string, string>());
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
    filters.category || undefined,
  ] as const);

  let disposed = false;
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
      categories.value = response.expense_categories;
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

  function invalidate(keepRows = false) {
    version++;
    stop();
    listRequest?.cancel?.();
    exportRequest?.cancel?.();
    listRequest = undefined;
    exportRequest = undefined;
    if (!keepRows) result.value = null;
    loading.value = exporting.value = false;
    error.value = exportError.value = '';
  }

  function refresh(nextPage = page.value, delayed = false, keepRows = false) {
    invalidate(keepRows);
    page.value = nextPage;
    if (!props.active || rangeError.value || currencyError.value) return;
    loading.value = true;
    if (delayed) start();
    else void load();
  }

  async function toggleCategory(item: BankOperationResponse, code: BankExpenseCategory) {
    const key = item.key;
    if (item.direction !== 'expense' || item.status !== 'posted' || saving.has(key) || exporting.value) return;
    const category = item.expense_category === code ? null : code;
    saving.set(key, code);
    categoryErrors.delete(key);
    try {
      await ManagerMailService.setManagerBankExpenseCategory(key, {
        category, expected_category: item.expense_category,
      });
      if (result.value) {
        result.value = {
          ...result.value,
          items: result.value.items.map(row => row.key === key ? { ...row, expense_category: category } : row),
        };
      }
    } catch (cause) {
      if (!disposed) {
        const message = getApiErrorMessage(cause);
        categoryErrors.set(key, message);
        // A conflicting edit can remove the row (and its inline error) from the current filter.
        const reference = item.document_number ? 'Платёж № ' + item.document_number : 'Расход ' + key;
        notify(reference + ' · ' + message, 'error', 8000);
      }
    } finally {
      saving.delete(key);
      // Re-read the current selection even on a lost response or a conflict.
      // Preserve keyed rows and focus while totals and filtered pages catch up.
      if (!disposed && props.active) refresh(page.value, false, true);
    }
  }

  async function exportCsv() {
    if (!result.value?.total || exporting.value || saving.size || loading.value) return;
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
  watch(() => filters.direction, direction => {
    if (direction !== 'expense') filters.category = '';
  }, { flush: 'sync' });
  watch(() => filters.category, category => {
    if (category) filters.direction = 'expense';
  }, { flush: 'sync' });
  watch(filters, () => refresh(1, true), { flush: 'sync' });
  watch([() => props.active, () => props.revision], () => refresh(), { immediate: true, flush: 'sync' });
  onScopeDispose(() => { disposed = true; invalidate(); });

  return {
    filters, page, pages, result, loading, exporting, error, exportError, rangeError, currencyError,
    categories, saving, categoryErrors, toggleCategory, refresh, reset, exportCsv,
  };
}
