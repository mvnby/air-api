<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { ManagerOrdersService, type CancelablePromise, type ManagerOrderSourcePreview } from '../../client';
import { useTenderEvidenceJob } from '../../composables/useTenderEvidenceJob';
import type { InboxItem } from '../../services/lead-inbox';
import { managerSession } from '../../services/manager-session';
import { downloadSourceOriginal } from '../../services/order-source-review';
import { getApiErrorMessage } from '../../utils/api-errors';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';
import TenderEvidenceReport from './TenderEvidenceReport.vue';

const props = defineProps<{ orderId: number; tender?: InboxItem['tender'] }>();
const canAnalyze = computed(() => {
  const auth = managerSession.auth.value;
  return Boolean(auth?.is_platform_owner && auth.is_system_tenant && !auth.demo_read_only);
});
const open = ref(false);
const loading = ref(false);
const preview = shallowRef<ManagerOrderSourcePreview>();
const downloading = ref('');
const message = ref('');
const { check, reset, waiting, progress, report, error } = useTenderEvidenceJob();
const files = computed(() => preview.value?.documents ?? []);
const invalidInventory = computed(() => {
  const ids = files.value.map(file => file.id);
  return new Set(ids).size !== ids.length || ids.some(id => !id.trim() || id.length > 300 || id === '.' || id === '..');
});
const countLabel = computed(() => {
  const count = preview.value ? files.value.length : props.tender?.document_count;
  const complete = (preview.value ?? props.tender)?.document_inventory_complete === true;
  if (invalidInventory.value || count == null || (!count && !complete)) return 'Количество файлов неизвестно';
  return `Файлов на площадке · ${complete ? '' : 'не менее '}${count}`;
});
const canRetry = computed(() => {
  if (loading.value || waiting.value) return false;
  if (message.value || error.value) return true;
  if (!preview.value) return false;
  return !files.value.length || !preview.value.document_inventory_complete
    || (canAnalyze.value && (!report.value?.document_coverage_complete || report.value.analysis_status !== 'completed'));
});
const otherFiles = computed(() => {
  const shown = new Set(report.value?.documents.map(file => file.document_id));
  return files.value.filter(file => !shown.has(file.id));
});

let revision = 0;
let pending: CancelablePromise<ManagerOrderSourcePreview> | undefined;
function clear() {
  revision++;
  pending?.cancel();
  pending = undefined;
  reset();
  message.value = downloading.value = '';
  preview.value = undefined;
  loading.value = open.value = false;
}
watch([
  () => props.orderId,
  () => props.tender?.source,
  () => props.tender?.url,
  () => props.tender?.document_count,
  () => props.tender?.document_inventory_complete,
  canAnalyze,
  () => managerSession.auth.value?.tenant_id,
  () => managerSession.auth.value?.storefront_id,
], clear, { flush: 'sync' });
onBeforeUnmount(clear);

function toggleStudy() {
  if (preview.value || loading.value || message.value) open.value = !open.value;
  else void study();
}

async function study() {
  if (loading.value || waiting.value || downloading.value) return;
  clear();
  const version = revision;
  open.value = loading.value = true;
  try {
    pending = ManagerOrdersService.getManagerOrderSourcePreview(props.orderId);
    const result = await pending;
    if (version !== revision) return;
    if (result.order_id !== props.orderId) throw new Error('Проверьте номер заявки и обновите список.');
    preview.value = result;
    if (invalidInventory.value) throw new Error('Не удалось однозначно определить файлы. Сверьте перечень на площадке.');
    if (files.value.length && canAnalyze.value) {
      void check(props.orderId, files.value.slice(0, 8).map(file => file.id));
    }
  } catch (reason) {
    if (version === revision) message.value = getApiErrorMessage(reason);
  } finally {
    if (version === revision) {
      loading.value = false;
      pending = undefined;
    }
  }
}

async function download(id: string) {
  const file = files.value.find(item => item.id === id);
  if (!file || downloading.value) return;
  const version = revision;
  downloading.value = id;
  message.value = '';
  try {
    await downloadSourceOriginal(props.orderId, id, file.name, () => revision === version);
  } catch (reason) {
    if (revision === version) message.value = getApiErrorMessage(reason);
  } finally {
    if (revision === version) downloading.value = '';
  }
}
</script>

<template>
  <section class="my-3 text-sm" aria-label="Оригиналы закупки">
    <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
      <span class="kitlane-hint">{{ countLabel }}</span>
      <KitlaneActionButton density="compact" :aria-expanded="open" :aria-controls="`study-${orderId}`"
        @click="toggleStudy">
        {{ open ? 'Свернуть' : 'Изучить документы' }}
      </KitlaneActionButton>
    </div>
    <div v-show="open" :id="`study-${orderId}`" class="mt-2 break-words rounded-lg border border-slate-200 p-3 dark:border-slate-700">
      <p v-if="loading || waiting" class="kitlane-hint" role="status">{{ loading ? 'Получаем перечень оригиналов…' : progress }}</p>
      <p v-if="message || error" class="kitlane-hint" data-state="error" role="alert">{{ message || error }}</p>
      <template v-if="preview">
        <p v-if="!files.length" class="kitlane-hint">
          {{ preview.document_inventory_complete ? 'На площадке нет приложенных файлов.' : 'Перечень файлов не подтверждён. Повторите запрос позже.' }}
        </p>
        <template v-else-if="!invalidInventory">
          <p v-if="!canAnalyze" class="kitlane-hint">Разбор доступен владельцу платформы в системной компании.</p>
          <p v-else-if="files.length > 8" class="kitlane-hint">В проверку включены первые восемь файлов. Остальные можно скачать отдельно.</p>
          <TenderEvidenceReport v-if="report" :report="report" can-download summarize :downloading="!!downloading" @download="download" />
          <p v-if="report && otherFiles.length" class="mt-3 font-semibold">Другие оригиналы</p>
          <ul class="mt-2 space-y-2 text-xs">
            <li v-for="file in otherFiles" :key="file.id">
              <button type="button" class="kitlane-link break-all underline" :disabled="!!downloading" @click="download(file.id)">
                {{ downloading === file.id ? 'Скачиваем…' : file.name }}
              </button>
            </li>
          </ul>
        </template>
      </template>
      <KitlaneActionButton v-if="canRetry"
        class="mt-2" density="compact" :disabled="!!downloading" @click="study">Повторить проверку</KitlaneActionButton>
    </div>
  </section>
</template>
