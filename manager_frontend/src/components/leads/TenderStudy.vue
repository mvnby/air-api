<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { CheckCircle2, ChevronDown, ExternalLink, Files, RefreshCw } from 'lucide-vue-next';
import type { TenderStudyFile, TenderStudyState } from '../../client';
import { invalidDocuments, studyStatus, useTenderStudy } from '../../composables/useTenderStudy';
import type { InboxItem } from '../../services/lead-inbox';
import { downloadSourceOriginal } from '../../services/order-source-review';
import { getApiErrorMessage } from '../../utils/api-errors';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';
import TenderStudyDocuments from './TenderStudyDocuments.vue';
import TenderStudyFacts from './TenderStudyFacts.vue';

const props = defineProps<{
  orderId: number;
  tender?: InboxItem['tender'];
  expanded?: boolean;
  resume?: boolean;
  disabled?: boolean;
  initial?: TenderStudyState | null;
  documents?: TenderStudyFile[];
  selectedDocumentIds?: string[];
}>();
const emit = defineEmits<{ updated: [state: TenderStudyState]; toggle: [open: boolean]; denied: [] }>();
const { owner, state, action, error, denied, retry, busy, waiting, reset, restore, run, start } =
  useTenderStudy(() => props.orderId, snapshot => emit('updated', snapshot));
const open = ref(!!props.expanded || (owner.value && !!props.resume));
const downloading = ref('');
const downloadError = ref('');
const checked = ref(false);
const summary = computed(() => owner.value && !denied.value ? (state.value ? state.value.summary : props.tender?.study) : null);
const report = computed(() => state.value?.report);
const files = computed(() => {
  if (denied.value) return [];
  if (state.value?.documents?.length || state.value?.document_inventory_complete) return state.value.documents ?? [];
  return props.documents ?? [];
});
const unavailable = computed(() => report.value?.documents.flatMap(old => {
  const file = files.value.find(item => item.id === old.document_id);
  return !file || (file.sha256 && old.sha256 && file.sha256 !== old.sha256)
    || (!old.sha256 && summary.value?.status === 'changed') ? [old.document_id] : [];
}) ?? []);
const invalid = computed(() => invalidDocuments(files.value));
const hasInventory = computed(() => !!files.value.length || state.value?.document_inventory_complete);
const count = computed(() => hasInventory.value ? files.value.length : props.tender?.document_count);
const complete = computed(() => (hasInventory.value ? state.value : props.tender)?.document_inventory_complete === true);
const empty = computed(() => summary.value?.status === 'empty' || (count.value === 0 && complete.value));
const countLabel = computed(() => {
  if (empty.value) return 'Документов нет';
  if (invalid.value || count.value == null || (!count.value && !complete.value)) return 'Количество файлов неизвестно';
  return `Файлов на площадке · ${complete.value ? '' : 'не менее '}${count.value}`;
});
const source = computed(() => {
  const url = state.value?.source_url || props.tender?.url;
  return url && /^https?:\/\//i.test(url) ? url : '';
});
function dateLabel(time?: string | null) {
  return time && Number.isFinite(Date.parse(time)) ? new Date(time).toLocaleString('ru-RU', {
    timeZone: 'Europe/Minsk', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
  }) : '';
}
const checkedAt = computed(() => dateLabel(summary.value?.checked_at));
const toggleLabel = computed(() => {
  if (open.value) return 'Свернуть';
  switch (summary.value?.status) {
    case 'analyzing': case 'reading': return 'Посмотреть ход';
    case 'partial': return 'Проверить оставшиеся';
    case 'changed': return 'Посмотреть изменения';
    case 'failed': return 'Посмотреть причину';
    case 'completed': return 'Открыть разбор';
    case 'unknown': return summary.value.job_id ? 'Открыть разбор' : 'Проверить перечень';
    default: return empty.value || state.value || error.value ? 'Открыть перечень' : 'Изучить документы';
  }
});
const progress = computed(() => {
  if (waiting.value && summary.value) return studyStatus(summary.value);
  if (action.value === 'read' || action.value === 'first') return 'Открываем разбор…';
  if (action.value === 'check') return 'Сверяем оригиналы с площадкой…';
  if (action.value === 'start') return 'Запускаем проверку…';
  if (action.value === 'preview') return 'Получаем перечень оригиналов…';
  return '';
});

let revision = 0;
function close() {
  revision++;
  downloadError.value = downloading.value = '';
  checked.value = open.value = false;
}
watch([() => props.orderId, () => props.tender?.source, () => props.tender?.url,
  () => props.tender?.document_count, () => props.tender?.document_inventory_complete], () => {
  close();
  reset();
}, { flush: 'sync' });
watch(denied, value => {
  if (!value) return;
  if (error.value) emit('denied');
  else close();
});
onBeforeUnmount(close);

watch(() => props.initial, initial => {
  if (initial) restore(initial);
  else if (open.value && owner.value) void run('read');
}, { immediate: true });

function toggle() {
  open.value = !open.value;
  emit('toggle', open.value);
  if (!open.value || busy.value) return;
  checked.value = false;
  if (owner.value) void run(summary.value || state.value || error.value || empty.value || denied.value ? 'read' : 'first');
  else if (!state.value) void run('preview');
}

async function checkChanges() {
  checked.value = false;
  await run('check');
  checked.value = !!report.value && !error.value && !['changed', 'unknown', 'failed'].includes(summary.value?.status || '');
}
async function download(id: string, hash?: string | null) {
  const file = files.value.find(item => item.id === id);
  if (!file || downloading.value || invalid.value) return;
  const previous = report.value?.documents.find(doc => doc.document_id === id);
  const expected = hash || file.sha256 || (!unavailable.value.includes(id) && previous?.sha256);
  const version = revision;
  downloading.value = id;
  downloadError.value = '';
  const current = () => revision === version && !denied.value;
  try {
    if (expected) await downloadSourceOriginal(props.orderId, id, file.name, current, expected);
    else await downloadSourceOriginal(props.orderId, id, file.name, current);
  } catch (reason) {
    if (!current()) return;
    if ([401, 403].includes((reason as { status?: number })?.status ?? 0)) {
      reset();
      denied.value = true;
      error.value = 'Доступ к разбору закрыт.';
    } else downloadError.value = getApiErrorMessage(reason);
  } finally {
    if (revision === version) downloading.value = '';
  }
}
</script>

<template>
  <section class="study" aria-label="Оригиналы закупки">
    <p v-if="!open && summary?.headline" class="mb-2 font-medium">{{ summary.headline }}</p>
    <div class="study-header">
      <div class="study-status">
        <p v-if="summary && summary.status !== 'empty'" class="status-line" :data-status="summary.status" role="status">
          <CheckCircle2 v-if="summary.status === 'completed'" :size="16" aria-hidden="true" />
          <strong>{{ studyStatus(summary) }}</strong>
          <time v-if="checkedAt" :datetime="summary.checked_at ?? undefined">Проверено {{ checkedAt }}</time>
          <span v-if="summary.total && !['reading', 'analyzing'].includes(summary.status)">Прочитано {{ summary.processed }} из {{ summary.total }}</span>
        </p>
        <p v-if="!expanded || hasInventory" class="kitlane-hint inline-flex items-center gap-2">
          <Files v-if="!summary" :size="16" aria-hidden="true" />{{ countLabel }}
        </p>
      </div>
      <a v-if="source && (empty || open)" class="kitlane-link kitlane-link--compact" :href="source" target="_blank" rel="noopener noreferrer">
        Открыть закупку <ExternalLink :size="16" aria-hidden="true" />
      </a>
      <KitlaneActionButton v-if="!expanded && (!empty || !source || (!!summary && summary.status !== 'empty') || open)" density="compact"
        :aria-expanded="open" :aria-controls="`study-${orderId}`" @click="toggle">
        {{ toggleLabel }} <ChevronDown :size="16" aria-hidden="true" :class="{ 'rotate-180': open }" />
      </KitlaneActionButton>
    </div>

    <div :id="expanded ? undefined : `study-${orderId}`" :hidden="!open" :class="{ 'study-body': open }">
      <template v-if="open">
        <p v-if="progress && !error" class="kitlane-hint" role="status">
          {{ waiting ? 'Можно уйти со страницы. Результат сохранится автоматически.' : progress }}
        </p>
        <p v-if="error || downloadError || state?.job?.error" class="kitlane-hint" data-state="error" role="alert">
          {{ error || downloadError || state?.job?.error }}
        </p>
        <KitlaneActionButton v-if="retry && (owner || retry === 'preview')" density="compact" :disabled="!!action"
          @click="run(retry)">{{ retry === 'read' ? 'Проверить состояние' : 'Обновить перечень' }}</KitlaneActionButton>
        <ul v-if="state?.changes?.length" class="notice">
          <li v-for="change in state.changes" :key="change">{{ change }}</li>
        </ul>
        <p v-if="report && (error || state?.pending_ids?.length || ['changed', 'unknown', 'failed'].includes(summary?.status || ''))" class="notice">
          Ниже последний сохранённый разбор<template v-if="state?.report_at"> от {{ dateLabel(state.report_at) }}</template>. Перед подачей сверьте условия с площадкой.
        </p>
        <p v-else-if="checked && !state?.changes?.length && !busy" role="status" class="kitlane-hint">Изменений не найдено.</p>

        <TenderStudyFacts v-if="report" :report="report" :unavailable="unavailable" :disabled="!!downloading || invalid" @download="download" />
        <TenderStudyDocuments v-if="(files.length || report) && !invalid" :documents="files" :report="report"
          :owner="owner" :pending-ids="state?.pending_ids" :selected-document-ids="state?.selected_ids?.length ? state.selected_ids : selectedDocumentIds" :disabled="!!disabled || busy || !!error"
          :failed="state?.job?.status === 'failed' || summary?.status === 'failed'" :changed="summary?.status === 'changed'" :unavailable="unavailable"
          :downloading="downloading" @download="download" @start="(ids, force) => { checked = false; start(ids, force); }" />
        <p v-else-if="state && !error && !busy" class="kitlane-hint">
          {{ empty ? 'На площадке нет приложенных файлов.' : 'Перечень файлов не подтверждён. Повторите запрос позже.' }}
        </p>
        <p v-if="!owner && files.length" class="kitlane-hint">Разбор доступен владельцу платформы в системной компании.</p>
        <div v-if="!busy && !denied && !retry && ((owner && (report || summary)) || !files.length || !complete || invalid)" class="study-actions">
          <template v-if="owner && (report || summary)">
            <KitlaneActionButton density="compact" :disabled="disabled" @click="checkChanges">
              <RefreshCw :size="16" aria-hidden="true" /> Проверить изменения
            </KitlaneActionButton>
            <span class="kitlane-hint">Сверим файлы с площадкой без вызова ИИ.</span>
          </template>
          <KitlaneActionButton v-else density="compact" :disabled="disabled"
            @click="owner && state ? checkChanges() : run('preview')">Обновить перечень</KitlaneActionButton>
        </div>
      </template>
    </div>
  </section>
</template>

<style scoped>
.study { margin-block: .875rem; min-width: 0; overflow-wrap: anywhere; font-size: .875rem; color: var(--kitlane-text); container-type: inline-size; }
.study-header, .study-actions, .status-line { display: flex; flex-wrap: wrap; align-items: center; gap: .375rem .875rem; }
.study-status { display: grid; gap: .25rem; margin-inline-end: auto; }
.status-line { font-size: .8125rem; gap: .25rem .625rem; }
.status-line time, .status-line span { color: var(--kitlane-muted); }
.status-line[data-status=completed] { color: var(--kitlane-control-success); }
.status-line[data-status=reading], .status-line[data-status=analyzing] { color: var(--kitlane-accent-text); }
.study-body { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1rem; margin-top: .75rem; border: 1px solid var(--kitlane-border); border-radius: var(--kitlane-card-radius); background: var(--kitlane-bg); padding: 1rem; }
.study-body > button { justify-self: start; }
.notice { border-inline-start: 2px solid var(--kitlane-control-focus); padding-inline-start: .75rem; }
.study :deep(.kitlane-link) { display: inline-flex; gap: .4rem; align-items: center; }
.study :deep(:is(summary, input):focus-visible) { outline: 2px solid var(--kitlane-control-focus); outline-offset: 2px; }
.study :deep(.kitlane-button) { max-width: 100%; white-space: normal; }
@container (max-width: 32rem) {
  .study-body { padding: .75rem; }
  .study :deep(:is(summary, button, a)) { min-height: 44px; }
}
</style>
