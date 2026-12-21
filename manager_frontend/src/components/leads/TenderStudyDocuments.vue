<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { Download, FileCheck2, FileText } from 'lucide-vue-next';
import type { ManagerTenderEvidenceReport, TenderStudyFile } from '../../client';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';
import { fileStatus } from './tender-evidence';

const props = defineProps<{
  documents: TenderStudyFile[];
  report?: ManagerTenderEvidenceReport | null;
  unavailable: string[];
  selectedDocumentIds?: string[];
  pendingIds?: string[];
  owner: boolean;
  disabled: boolean;
  downloading: string;
  failed: boolean;
  changed: boolean;
}>();
const emit = defineEmits<{ download: [documentId: string]; start: [ids: string[], force: boolean] }>();
const entries = computed(() => props.documents.map(file => {
  const prior = props.report?.documents.find(doc => doc.document_id === file.id);
  const replaced = props.unavailable.includes(file.id);
  const result = replaced ? undefined : prior;
  const pending = props.pendingIds?.includes(file.id);
  return { ...file, result, replaced, pending, complete: !pending && result?.status === 'complete' && result.origin !== 'saved_original' };
}));
const missing = computed(() => props.report?.documents.filter(doc => !entries.value.some(item => item.id === doc.document_id)) ?? []);
const remaining = computed(() => entries.value.filter(file => !file.complete));
const retryAnalysis = computed(() => props.failed || (!!props.report && props.report.analysis_status !== 'completed' && !remaining.value.length));
const repeat = ref(false);
const selected = ref<string[]>([]);
const eligible = computed(() => repeat.value || retryAnalysis.value ? entries.value : remaining.value);
const canChoose = computed(() => props.owner && !!eligible.value.length);
const uncertain = computed(() => selected.value.some(id => props.pendingIds?.includes(id)));
const force = computed(() => repeat.value || retryAnalysis.value || uncertain.value
  || selected.value.some(id => entries.value.some(file => file.id === id && file.result)));
watch(eligible, () => {
  const ids = eligible.value.map(item => item.id);
  const safe = ids.filter(id => !props.pendingIds?.includes(id));
  const options = !retryAnalysis.value && safe.length ? safe : ids;
  const preferred = props.selectedDocumentIds?.filter(id => options.includes(id));
  selected.value = (preferred?.length ? preferred : options).slice(0, 8);
}, { immediate: true });

function submit() {
  if (!selected.value.length || selected.value.length > 8 || props.disabled) return;
  emit('start', [...selected.value], force.value);
  repeat.value = false;
}
</script>

<template>
  <div class="space-y-2">
    <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <h3 class="font-semibold">Оригиналы</h3>
      <span v-if="report && (!report.document_coverage_complete || changed)" class="kitlane-hint">Чтение оригиналов неполное</span>
    </div>
    <ul class="files">
      <li v-for="file in entries" :key="file.id">
        <input v-if="canChoose && eligible.includes(file)" v-model="selected" type="checkbox" :value="file.id"
          :aria-label="`Выбрать ${file.name}`" :disabled="disabled || (!selected.includes(file.id) && selected.length >= 8)" />
        <FileCheck2 v-else-if="file.complete" :size="16" class="text-emerald-700 dark:text-emerald-400" aria-hidden="true" />
        <FileText v-else :size="16" aria-hidden="true" />
        <div class="min-w-0">
          <button type="button" class="kitlane-link kitlane-link--compact" :disabled="!!downloading"
            @click="emit('download', file.id)">
            <span>{{ downloading === file.id ? 'Скачиваем…' : file.name }}</span><Download :size="16" class="shrink-0" aria-hidden="true" />
          </button>
          <p v-for="note in file.result?.diagnostics" :key="note" class="kitlane-hint">{{ note }}</p>
        </div>
        <span class="file-status" :class="{ 'text-amber-800 dark:text-amber-400': file.result && !file.complete }">
          {{ file.pending ? 'Результат неизвестен' : file.result ? fileStatus[file.result.status] || 'Требует проверки' : file.replaced ? 'Новая версия' : 'Не проверен' }}
          <template v-if="file.result?.origin === 'saved_original'"> · Сохранённая копия</template>
        </span>
      </li>
      <li v-for="file in missing" :key="file.document_id">
        <FileText :size="16" aria-hidden="true" />
        <span class="py-2">{{ file.filename }}</span>
        <span class="file-status">Прежний оригинал недоступен</span>
      </li>
    </ul>
    <template v-if="canChoose">
      <p v-if="uncertain" class="kitlane-hint" role="alert">Ответ на прошлый запрос не получен. Повторный анализ может быть оплачен ещё раз.</p>
      <p v-else-if="force || changed" class="kitlane-hint">Повторная проверка выбранных файлов может потребовать платного анализа ИИ.</p>
      <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
        <KitlaneActionButton density="compact" variant="primary" :disabled="disabled || !selected.length" @click="submit">
          {{ repeat || uncertain ? 'Запустить повторный анализ' : retryAnalysis ? 'Повторить анализ' : changed ? 'Изучить изменения' : report ? 'Проверить оставшиеся' : 'Изучить документы' }}
        </KitlaneActionButton>
        <span v-if="entries.length > 1" class="kitlane-hint">Выбрано {{ selected.length }} из {{ eligible.length }} · до 8 за раз</span>
      </div>
    </template>
    <button v-if="owner && report && !retryAnalysis && entries.some(file => file.complete)" type="button"
      class="kitlane-link kitlane-link--compact text-[13px]" :aria-pressed="repeat" :disabled="disabled" @click="repeat = !repeat">
      {{ repeat ? 'Отменить повторный анализ' : 'Выбрать файлы для повторного анализа' }}
    </button>
  </div>
</template>

<style scoped>
.files li { display: grid; grid-template-columns: 1.125rem minmax(0, 1fr) fit-content(40%); align-items: start; gap: 0 .625rem; }
.files li > :first-child { margin-block: calc((var(--kitlane-control-size-compact) - 1rem) / 2); width: 1rem; height: 1rem; }
.files input { accent-color: var(--kitlane-accent-text); cursor: pointer; }
.files button { max-width: 100%; text-align: left; white-space: normal; }
.files button span { min-width: 0; overflow-wrap: anywhere; }
.file-status { padding-block: .5rem; font-size: .8125rem; }
@container (max-width: 32rem) {
  .files li { grid-template-columns: 1.125rem minmax(0, 1fr); }
  .files li > :first-child { margin-block: 14px; }
  .file-status { grid-column: 2; padding-block: 0 .5rem; }
}
</style>
