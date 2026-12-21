import { computed, onBeforeUnmount, ref } from 'vue';
import { ManagerMailService, ManagerOrdersService, type CancelablePromise, type ManagerTenderEvidenceJob } from '../client';
import { getApiErrorMessage } from '../utils/api-errors';

type Target = number | { messageId: number; procedure: string };

export function useTenderEvidenceJob() {
  const job = ref<ManagerTenderEvidenceJob | null>(null);
  const waiting = ref(false);
  const error = ref('');
  const report = computed(() => job.value?.report);
  const progress = computed(() => job.value?.status === 'analyzing'
    ? 'Сверяем требования с прочитанным текстом…'
    : job.value ? `Проверяем оригиналы (${job.value.processed} из ${job.value.total})…` : 'Запускаем проверку…');

  let version = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let pending: CancelablePromise<ManagerTenderEvidenceJob> | undefined;

  function reset() {
    version++;
    clearTimeout(timer);
    pending?.cancel();
    pending = undefined;
    waiting.value = false;
    error.value = '';
    job.value = null;
  }

  async function check(target: Target, documentIds: string[]) {
    if (waiting.value || !documentIds.length || documentIds.length > 8) return;
    reset();
    waiting.value = true;
    const activeVersion = version;
    const deadline = Date.now() + 145_000;

    async function update(request: CancelablePromise<ManagerTenderEvidenceJob>) {
      pending = request;
      try {
        const snapshot = await request;
        if (activeVersion !== version) return;
        job.value = snapshot;
        if (snapshot.status === 'reading' || snapshot.status === 'analyzing') {
          if (Date.now() >= deadline) throw new Error('Ответ о проверке задерживается. Повторите запрос.');
          timer = setTimeout(() => {
            if (activeVersion === version) {
              void update(typeof target === 'number'
                ? ManagerOrdersService.getManagerOrderSourceEvidenceJob(target, snapshot.job_id)
                : ManagerMailService.getManagerMailTenderEvidenceJob(target.messageId, target.procedure, snapshot.job_id));
            }
          }, 2_500);
          return;
        }
        waiting.value = false;
        error.value = snapshot.error || '';
      } catch (reason) {
        if (activeVersion !== version) return;
        waiting.value = false;
        error.value = getApiErrorMessage(reason);
      } finally {
        if (pending === request) pending = undefined;
      }
    }

    const payload = { document_ids: documentIds };
    await update(typeof target === 'number'
      ? ManagerOrdersService.startManagerOrderSourceEvidenceJob(target, payload)
      : ManagerMailService.startManagerMailTenderEvidenceJob(target.messageId, target.procedure, payload));
  }

  onBeforeUnmount(reset);
  return { waiting, progress, report, error, check, reset };
}
