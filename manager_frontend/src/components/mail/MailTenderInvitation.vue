<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { ManagerMailService, type CancelablePromise, type MailTenderPreview } from '../../client';
import { useTenderEvidenceJob } from '../../composables/useTenderEvidenceJob';
import { downloadInvitationOriginal, invitationNumber, type MailInvitation } from '../../services/mail-workspace-api';
import { managerSession } from '../../services/manager-session';
import { getApiErrorMessage } from '../../utils/api-errors';
import TenderEvidenceReport from '../leads/TenderEvidenceReport.vue';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';

const props = defineProps<{ messageId: number; invitation: MailInvitation; canReply: boolean }>();
defineEmits<{ reply: [] }>();
const canStudy = computed(() => {
  const auth = managerSession.auth.value;
  return Boolean(auth?.is_platform_owner && auth.is_system_tenant && !auth.demo_read_only);
});
const preview = shallowRef<MailTenderPreview>();
const loading = ref(false);
const downloading = ref('');
const message = ref('');
const { check, reset, waiting, progress, report, error } = useTenderEvidenceJob();
const otherFiles = computed(() => {
  const shown = new Set(report.value?.documents.map(file => file.document_id));
  return preview.value?.documents.filter(file => !shown.has(file.id)) ?? [];
});
function verifiedUrl(value?: string | null) {
  const match = value?.match(/^https:\/\/goszakupki\.by\/[a-z-]+\/view\/([1-9][0-9]*)$/);
  return match && match[1] === props.invitation.external_id ? value! : undefined;
}
const sourceUrl = computed(() => verifiedUrl(preview.value?.source_url ?? props.invitation.url));
const deadline = computed(() => preview.value?.deadline_at
  ? new Date(preview.value.deadline_at).toLocaleString('ru-BY', { timeZone: 'Europe/Minsk', dateStyle: 'short', timeStyle: 'short' })
  : null);

let revision = 0;
let pending: CancelablePromise<MailTenderPreview> | undefined;
function clear() {
  revision++;
  pending?.cancel();
  pending = undefined;
  reset();
  preview.value = undefined;
  downloading.value = message.value = '';
  loading.value = false;
}
watch([
  () => props.messageId, () => props.invitation.procedure, () => props.invitation.url, canStudy,
  () => managerSession.auth.value?.tenant_id, () => managerSession.auth.value?.storefront_id,
], clear, { flush: 'sync' });
onBeforeUnmount(clear);

async function study() {
  if (loading.value || waiting.value || downloading.value || !canStudy.value) return;
  clear();
  const version = revision;
  const { messageId, invitation: { procedure, external_id, url } } = props;
  loading.value = true;
  try {
    pending = ManagerMailService.getManagerMailTenderPreview(messageId, procedure);
    const result = await pending;
    if (version !== revision) return;
    if (result.procedure !== procedure || result.external_id !== external_id || !verifiedUrl(result.source_url)
        || (url && url !== result.source_url)) {
      throw new Error('Публикация не совпадает с приглашением. Проверьте ссылку в письме.');
    }
    const ids = result.documents.map(file => file.id);
    if (new Set(ids).size !== ids.length || ids.some(id => !/^[a-zA-Z0-9_-]{1,300}$/.test(id))) {
      throw new Error('Не удалось однозначно определить файлы. Сверьте перечень на площадке.');
    }
    preview.value = result;
    if (ids.length) void check({ messageId, procedure }, ids.slice(0, 8));
  } catch (reason) {
    if (version === revision) {
      message.value = !url && typeof reason === 'object' && reason && 'status' in reason && reason.status === 404
        ? 'По номеру закупка не найдена. Запросите у отправителя точную ссылку на Госзакупках.'
        : getApiErrorMessage(reason);
    }
  } finally {
    if (version === revision) {
      loading.value = false;
      pending = undefined;
    }
  }
}

async function download(id: string) {
  const file = preview.value?.documents.find(item => item.id === id);
  if (!file || downloading.value || !canStudy.value) return;
  const version = revision;
  downloading.value = id;
  message.value = '';
  try {
    await downloadInvitationOriginal(props.messageId, props.invitation.procedure, id, () => version === revision);
  } catch (reason) {
    if (version === revision) message.value = getApiErrorMessage(reason);
  } finally {
    if (version === revision) downloading.value = '';
  }
}
</script>

<template>
  <section class="min-w-0 space-y-3 break-words rounded-xl border border-slate-200 p-3 text-sm dark:border-slate-700"
    :aria-label="`Закупка ${invitationNumber(invitation)}`">
    <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <h3 class="font-semibold">Закупка {{ invitationNumber(invitation) }}</h3>
      <a v-if="sourceUrl" :href="sourceUrl" target="_blank" rel="noopener noreferrer" class="kitlane-link min-w-0 break-all">{{ sourceUrl }}</a>
      <span v-else class="kitlane-hint">Госзакупки</span>
    </div>
    <p v-if="preview?.title">{{ preview.title }}</p>
    <p v-if="deadline" class="kitlane-hint">Срок подачи · {{ deadline }} по Минску</p>
    <p v-if="loading || waiting" class="kitlane-hint" role="status">{{ loading ? 'Получаем перечень оригиналов…' : progress }}</p>
    <p v-if="message || error" class="kitlane-hint" data-state="error" role="alert">{{ message || error }}</p>
    <template v-if="preview">
      <p v-if="!preview.documents.length" class="kitlane-hint">
        {{ preview.document_inventory_complete ? 'На площадке нет приложенных файлов.' : 'Перечень файлов не подтверждён. Повторите запрос позже.' }}
      </p>
      <p v-else-if="preview.documents.length > 8" class="kitlane-hint">В проверку включены первые восемь файлов. Остальные можно скачать отдельно.</p>
      <TenderEvidenceReport v-if="report" :report="report" can-download summarize :downloading="!!downloading" @download="download" />
      <ul v-if="otherFiles.length" class="space-y-2 text-xs">
        <li v-for="file in otherFiles" :key="file.id">
          <button type="button" class="kitlane-link break-all underline" :disabled="!!downloading" @click="download(file.id)">
            {{ downloading === file.id ? 'Скачиваем…' : file.name }}
          </button>
        </li>
      </ul>
    </template>
    <div class="flex flex-wrap items-center gap-2">
      <KitlaneActionButton v-if="canStudy" density="compact" :disabled="loading || waiting || !!downloading" @click="study">
        {{ preview || message ? 'Повторить проверку' : 'Изучить документы' }}
      </KitlaneActionButton>
      <KitlaneActionButton density="compact" :disabled="!canReply" @click="$emit('reply')">Ответить по закупке</KitlaneActionButton>
    </div>
  </section>
</template>
