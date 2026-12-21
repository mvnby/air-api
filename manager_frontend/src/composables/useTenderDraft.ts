import { computed, onBeforeUnmount, ref, shallowRef, watch, type ComputedRef } from 'vue';
import type { TenderStudyDraftResponse, TenderStudyState } from '../client';
import { orderSourceReviewApi, type OrderSourcePreview } from '../services/order-source-review';
import { isApprovedUnloadEvent, registerUnsavedNavigationGuard } from '../services/unsaved-navigation-guard';
import { getApiErrorMessage } from '../utils/api-errors';

export function useTenderDraft(
  values: ComputedRef<Record<string, unknown>>,
  restore: (preview: OrderSourcePreview, values: Record<string, unknown>) => void,
  revoke: () => void,
) {
  const version = ref<number>();
  const study = shallowRef<TenderStudyState>();
  const status = ref<TenderStudyDraftResponse['status']>('new');
  const analysisError = ref('');
  const checking = ref(false);
  const conflict = ref('');
  const saveError = ref('');
  const saving = ref(false);
  const saved = ref('');
  const current = computed(() => version.value == null ? '' : JSON.stringify(values.value));
  const dirty = computed(() => current.value !== saved.value);
  const analyzing = computed(() => checking.value || status.value === 'analyzing');
  const needsCheck = ref(false);
  let orderId = 0;
  let generation = 0;
  let scheduledSave: ReturnType<typeof setTimeout> | undefined;
  let poll: ReturnType<typeof setTimeout> | undefined;
  let activeWrite: Promise<boolean> | undefined;

  function reset() {
    generation++;
    clearTimeout(scheduledSave);
    clearTimeout(poll);
    activeWrite = undefined;
    version.value = study.value = undefined;
    saved.value = analysisError.value = saveError.value = '';
    conflict.value = '';
    checking.value = saving.value = needsCheck.value = false;
    status.value = 'new';
  }

  function handleError(reason: unknown) {
    const code = (reason as { status?: number })?.status;
    if (code === 401 || code === 403 || code === 404) {
      reset();
      revoke();
      return true;
    }
    if (code === 409) {
      conflict.value = (reason as { body?: { detail?: unknown } })?.body?.detail
        ? getApiErrorMessage(reason) : 'Черновик уже изменён. Откройте актуальную версию.';
      return true;
    }
    return false;
  }

  function accept(result: TenderStudyDraftResponse, initial = false) {
    if (result.order_id !== orderId || !result.preview) throw new Error('Черновик недоступен. Проверьте состояние ещё раз.');
    if (initial) study.value = result.study ?? undefined;
    restore(result.preview as OrderSourcePreview, result.values ?? {});
    status.value = result.status;
    version.value = result.version;
    saved.value = current.value;
    needsCheck.value = false;
    analysisError.value = result.error || (status.value === 'failed' ? 'Не удалось подготовить черновик по выбранным файлам.' : '');
    if (status.value === 'analyzing') poll = setTimeout(() => void check(), 2500);
  }

  async function load(id: number) {
    orderId = id;
    const token = generation;
    const result = await orderSourceReviewApi.draft(id);
    if (token !== generation) return;
    const prepared = !result.preview && result.status === 'new' ? await orderSourceReviewApi.prepare(id) : result;
    if (token === generation) accept(prepared, true);
  }

  async function persist(token: number) {
    saving.value = true;
    try {
      // Snapshot each write. Edits made while waiting are sent with the new version.
      while (dirty.value && version.value != null) {
        const snapshot = current.value;
        const result = await orderSourceReviewApi.save(orderId, version.value, JSON.parse(snapshot));
        if (token !== generation) return false;
        version.value = result.version;
        saved.value = snapshot;
      }
      return true;
    } catch (reason) {
      if (token === generation && !handleError(reason)) saveError.value = getApiErrorMessage(reason);
      return false;
    } finally {
      if (token === generation) {
        saving.value = false;
        activeWrite = undefined;
      }
    }
  }

  function flush() {
    clearTimeout(scheduledSave);
    if (activeWrite) return activeWrite;
    if (!dirty.value) return Promise.resolve(true);
    if (conflict.value || saveError.value) return Promise.resolve(false);
    activeWrite = persist(generation);
    return activeWrite;
  }

  function retrySave() {
    saveError.value = '';
    return flush();
  }

  watch(current, () => {
    clearTimeout(scheduledSave);
    if (dirty.value && !conflict.value && !saveError.value && !activeWrite) {
      scheduledSave = setTimeout(() => void flush(), 450);
    }
  });

  // A dropped POST response is ambiguous. Only a read may resume the request.
  async function check(ids?: string[], force = false) {
    if (checking.value || version.value == null || conflict.value) return;
    const token = generation;
    clearTimeout(poll);
    checking.value = true;
    analysisError.value = '';
    try {
      if (!await flush() || token !== generation) return;
      const result = ids
        ? await orderSourceReviewApi.analyze(orderId, version.value, ids, force)
        : await orderSourceReviewApi.draft(orderId);
      if (token === generation) accept(result);
    } catch (reason) {
      if (token === generation && !handleError(reason)) {
        analysisError.value = getApiErrorMessage(reason);
        needsCheck.value = true;
      }
    } finally {
      if (token === generation) checking.value = false;
    }
  }

  const beforeUnload = (event: BeforeUnloadEvent) => {
    if ((dirty.value || saving.value) && !isApprovedUnloadEvent(event)) {
      event.preventDefault();
      event.returnValue = '';
    }
  };
  window.addEventListener('beforeunload', beforeUnload);
  const unregister = registerUnsavedNavigationGuard(flush);
  onBeforeUnmount(() => {
    unregister();
    window.removeEventListener('beforeunload', beforeUnload);
    reset();
  });
  return { version, study, status, analysisError, analyzing, needsCheck, conflict, saveError, saving, dirty,
    load, reset, flush, retrySave, check, handleError };
}
