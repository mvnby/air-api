import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import {
  ManagerOrdersService as orders, type TenderStudyFile, type TenderStudyState,
  type TenderStudySummary, type ManagerOrderEvidenceInput,
} from '../client';
import { managerSession } from '../services/manager-session';
import { managerStorefrontSelection } from '../services/manager-storefront-selection';
import { getApiErrorMessage } from '../utils/api-errors';

export function canStudy() {
  const auth = managerSession.auth.value;
  return Boolean(auth?.is_platform_owner && auth.is_system_tenant && !auth.demo_read_only);
}

export function studyStatus(summary: TenderStudySummary): string {
  return {
    reading: `Читаем ${summary.processed ?? 0} из ${summary.total ?? 0}`,
    analyzing: 'Готовим сводку',
    completed: 'Разбор сохранён',
    partial: 'Частичный разбор',
    failed: 'Проверка не завершена',
    changed: 'Публикация изменилась',
    empty: 'Документов нет',
    unknown: 'Актуальность не подтверждена',
  }[summary.status];
}

export function invalidDocuments(files: TenderStudyFile[]) {
  const ids = files.map(file => file.id);
  return new Set(ids).size !== ids.length || ids.some(id => !id.trim() || id.length > 300 || id === '.' || id === '..');
}

type Action = 'read' | 'first' | 'preview' | 'check' | 'start';
export function useTenderStudy(orderId: () => number, updated: (state: TenderStudyState) => void) {
  const owner = computed(canStudy);
  const state = shallowRef<TenderStudyState>();
  const action = ref<Action>();
  const error = ref('');
  const denied = ref(false);
  const waiting = computed(() => ['reading', 'analyzing'].includes(state.value?.job?.status ?? state.value?.summary?.status ?? ''));
  const busy = computed(() => !!action.value || waiting.value);
  const retry = ref<'read' | 'preview'>();
  let version = 0;
  let timer: ReturnType<typeof setTimeout>;
  let pending: { cancel(): void } | undefined;
  let uncertain: ManagerOrderEvidenceInput | undefined;

  function reset() {
    version++;
    clearTimeout(timer);
    pending?.cancel();
    pending = action.value = state.value = retry.value = uncertain = undefined;
    denied.value = false;
    error.value = '';
  }
  onBeforeUnmount(reset);
  watch([orderId, () => managerSession.auth.value?.tenant_id, () => managerSession.auth.value?.storefront_id,
    () => managerSession.auth.value?.staff_user_id, () => managerSession.auth.value?.username,
    managerStorefrontSelection.selectedSlug, owner], () => {
    reset();
    // The parent must reload its scoped list before any old summary can be shown again.
    denied.value = true;
  }, { flush: 'sync' });

  function accept(snapshot: TenderStudyState, notify = true) {
    if (snapshot.order_id !== orderId()) throw new Error('Проверьте номер заявки и обновите список.');
    if (snapshot.job && snapshot.job.job_id !== state.value?.job?.job_id) uncertain = undefined;
    state.value = snapshot;
    denied.value = false;
    clearTimeout(timer);
    if (notify && owner.value) updated(snapshot);
    if (waiting.value && owner.value) timer = setTimeout(() => void run('read'), 2_500);
  }

  function restore(snapshot: TenderStudyState) {
    if (owner.value && snapshot.order_id === orderId() && !denied.value) {
      reset();
      accept(snapshot, false);
    }
  }

  function start(ids: string[], force = false) {
    if (!ids.length || ids.length > 8 || busy.value || !owner.value || denied.value) return;
    return run('start', ids, force);
  }

  async function run(mode: Action, ids: string[] = [], force = false) {
    if (action.value || (mode !== 'read' && waiting.value) || (!owner.value && mode !== 'preview')) return;
    const token = version;
    const id = orderId();
    action.value = mode;
    error.value = '';
    retry.value = undefined;
    try {
      if (mode === 'read' || mode === 'first' || mode === 'check') {
        const request = mode === 'check' ? orders.checkManagerOrderTenderChanges(id) : orders.getManagerOrderTenderStudy(id);
        pending = request;
        const snapshot = await request;
        if (version !== token) return;
        accept(snapshot);
        // A stale list may say "new". A server-side result always wins, including a failed job.
        if (mode !== 'first' || snapshot.summary || snapshot.job || snapshot.report || snapshot.pending_ids?.length) return;
        if (snapshot.documents?.length) {
          if (invalidDocuments(snapshot.documents)) throw new Error('Не удалось однозначно определить файлы.');
          ids = snapshot.documents.slice(0, 8).map(doc => doc.id);
        } else {
          action.value = 'preview';
        }
      }
      if (action.value === 'preview') {
        let preview;
        if (owner.value) {
          const request = orders.prepareManagerOrderTenderDraft(id);
          pending = request;
          const draft = await request;
          if (version !== token) return;
          if (draft.study?.summary || draft.study?.job || draft.study?.report || draft.study?.pending_ids?.length) {
            accept(draft.study);
            return;
          }
          preview = draft.preview;
          if (!preview) throw new Error(draft.error || 'Не удалось получить перечень файлов.');
        } else {
          const request = orders.getManagerOrderSourcePreview(id);
          pending = request;
          preview = await request;
          if (version !== token) return;
        }
        const documents = (preview.documents ?? []).map(({ id, name }) => ({ id, name }));
        accept({
          order_id: preview.order_id, documents, document_inventory_complete: preview.document_inventory_complete,
          source_url: preview.source_url, changes: [],
        }, false);
        if (invalidDocuments(documents)) throw new Error('Не удалось однозначно определить файлы. Сверьте перечень на площадке.');
        if (mode !== 'first' || !owner.value || !documents.length) return;
        ids = documents.slice(0, 8).map(doc => doc.id);
      }

      action.value = 'start';
      if (!uncertain || !!uncertain.force !== force || JSON.stringify(uncertain.document_ids) !== JSON.stringify(ids)) {
        uncertain = { document_ids: ids, request_id: crypto.randomUUID(), ...(force ? { force } : {}) };
      }
      const request = orders.startManagerOrderSourceEvidenceJob(id, uncertain);
      pending = request;
      const job = await request;
      if (version !== token) return;
      uncertain = undefined;
      action.value = 'read';
      if (job.status === 'reading' || job.status === 'analyzing') {
        accept({ ...state.value, order_id: id, job, summary: { status: job.status, job_id: job.job_id, processed: job.processed, total: job.total } });
      } else {
        const refresh = orders.getManagerOrderTenderStudy(id);
        pending = refresh;
        const snapshot = await refresh;
        if (version === token) accept(snapshot);
      }
    } catch (reason) {
      if (version !== token) return;
      if ([401, 403, 404].includes((reason as { status?: number })?.status ?? 0)) {
        state.value = undefined;
        denied.value = true;
      }
      error.value = getApiErrorMessage(reason);
      retry.value = action.value === 'preview' && !denied.value ? 'preview' : 'read';
    } finally {
      if (version === token) pending = action.value = undefined;
    }
  }
  return { owner, state, action, error, denied, retry, busy, waiting, reset, restore, run, start };
}
