<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { getApiErrorMessage } from '../../utils/api-errors';
import { orderSourceReviewApi, type SourceCard, type SourceCommandHook } from '../../services/order-source-review';

import { canStudy, studyStatus } from '../../composables/useTenderStudy';
import { managerSession } from '../../services/manager-session';
import { managerStorefrontSelection } from '../../services/manager-storefront-selection';

const props = defineProps<{ orderId: number; sourceEnrichment?: unknown; reviewOpen?: boolean; beforeReview?: SourceCommandHook }>();
const emit = defineEmits<{ review: []; toast: [result: { message: string; type: 'success' | 'error' }] }>();
const card = ref<SourceCard | null>(null);
const loading = ref(false);
const error = ref('');
const expanded = ref(false);
const downloadingId = ref<number | null>(null);
let loadVersion = 0;
const study = computed(() => canStudy() ? card.value?.study : null);
const reviewLabel = computed(() => {
  if (!study.value) return canStudy() ? 'Открыть черновик' : 'Проработать';
  if (['reading', 'analyzing'].includes(study.value.status)) return 'Посмотреть ход';
  if (study.value.status === 'changed') return 'Посмотреть изменения';
  return 'Открыть разбор';
});
const equipment = computed(() => card.value?.objects.flatMap((object) => object.equipment) || []);
const unitCount = computed(() => equipment.value.reduce((sum, item) => sum + (item.quantity || 0), 0));
const safeSourceUrl = computed(() => {
  try { const url = new URL(card.value?.source_url || ''); return ['http:', 'https:'].includes(url.protocol) ? url.href : null; }
  catch { return null; }
});
const safeSubmissionUrl = computed(() => {
  try { const url = new URL(card.value?.submission?.url || ''); return ['http:', 'https:'].includes(url.protocol) ? url.href : null; }
  catch { return null; }
});
const submissionLabel = computed(() => card.value?.submission?.method === 'email' ? 'Подача по email'
  : card.value?.submission?.method === 'platform' ? 'Подача через ЭТП' : 'Способ подачи требует уточнения');
const load = async () => {
  const orderId = props.orderId; const version = ++loadVersion;
  loading.value = true; error.value = '';
  try {
    const data = await orderSourceReviewApi.card(orderId);
    if (props.orderId === orderId && version === loadVersion) card.value = data;
  } catch (reason) {
    if (props.orderId === orderId && version === loadVersion) {
      card.value = null;
      error.value = getApiErrorMessage(reason);
    }
  } finally { if (props.orderId === orderId && version === loadVersion) loading.value = false; }
};
const review = async () => {
  const orderId = props.orderId; const version = loadVersion;
  try { if (await props.beforeReview?.() === false || props.orderId !== orderId || version !== loadVersion) return; emit('review'); }
  catch (reason) { if (props.orderId === orderId && version === loadVersion) error.value = getApiErrorMessage(reason); }
};
const download = async (file: SourceCard['originals'][number]) => {
  if (downloadingId.value) return;
  const orderId = props.orderId; const version = loadVersion; downloadingId.value = file.attachment_id;
  try {
    const access = await orderSourceReviewApi.originalAccess(file.attachment_id);
    if (props.orderId !== orderId || version !== loadVersion) return;
    const anchor = document.createElement('a'); anchor.href = access.url; anchor.download = file.name;
    anchor.rel = 'noopener noreferrer'; anchor.referrerPolicy = 'no-referrer';
    document.body.appendChild(anchor); anchor.click(); anchor.remove();
  } catch (reason) { if (props.orderId === orderId && version === loadVersion) error.value = getApiErrorMessage(reason); }
  finally { if (props.orderId === orderId) downloadingId.value = null; }
};
onBeforeUnmount(() => { loadVersion++; });
watch(() => props.orderId, () => { card.value = null; expanded.value = false; downloadingId.value = null; void load(); }, { immediate: true });
watch([() => props.sourceEnrichment, () => props.reviewOpen], ([, open]) => {
  if (!open) void load();
});
watch([canStudy, () => managerSession.auth.value?.tenant_id, () => managerSession.auth.value?.storefront_id,
  () => managerSession.auth.value?.staff_user_id, () => managerSession.auth.value?.username,
  managerStorefrontSelection.selectedSlug], () => {
  loadVersion++;
  card.value = null;
  expanded.value = loading.value = false;
  downloadingId.value = null;
  error.value = '';
}, { flush: 'sync' });
</script>

<template>
  <section class="rounded-xl border border-slate-200 p-3 text-sm dark:border-slate-700" aria-label="Заявка из источника">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <button type="button" class="min-w-0 text-left" :aria-expanded="expanded" @click="expanded = !expanded">
        <span class="block font-semibold">Заявка {{ card ? `№${card.external_id}` : '' }}</span>
        <span v-if="card" class="block text-xs text-slate-500 dark:text-slate-400"><template v-if="unitCount > 0">{{ unitCount }} шт. · </template>Вложено в заявку · {{ card.originals.length }} · {{ expanded ? 'Свернуть' : 'Подробности' }}</span>
        <span v-if="study" class="mt-1 block text-xs text-slate-600 dark:text-slate-300">{{ studyStatus(study) }}
          <span v-if="study.checked_at"> · {{ new Date(study.checked_at).toLocaleString('ru-RU', { timeZone: 'Europe/Minsk', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) }}</span>
          <span v-if="study.total && !['reading', 'analyzing'].includes(study.status)"> · Прочитано {{ study.processed }} из {{ study.total }}</span>
        </span>
      </button>
      <button type="button" class="text-xs font-semibold text-brand-700 dark:text-brand-300" @click="review">{{ reviewLabel }}</button>
    </div>
    <div v-if="card" class="mt-2 text-xs">
      <p class="font-semibold text-slate-700 dark:text-slate-200">{{ submissionLabel }}<span v-if="card.submission?.method === 'email' && card.submission.email"> · {{ card.submission.email }}</span><a v-else-if="card.submission?.method === 'platform' && safeSubmissionUrl" :href="safeSubmissionUrl" target="_blank" rel="noopener noreferrer" class="ml-1 text-brand-700 underline">Открыть ЭТП</a></p>
      <p v-if="card.submission?.source || card.submission?.evidence" class="mt-1 text-slate-500 dark:text-slate-400">{{ [card.submission.source, card.submission.evidence].filter(Boolean).join(' · ') }}</p>
    </div>
    <p v-if="loading" class="mt-2 text-xs text-slate-500 dark:text-slate-400">Загружаем заявку…</p>
    <p v-if="error" role="alert" class="mt-2 break-words text-xs text-red-700">{{ error }} <button type="button" class="underline" @click="load">Повторить</button></p>
    <div v-if="expanded && card" class="mt-3 space-y-3">
      <p v-if="card.title" class="text-xs text-slate-600 dark:text-slate-300">{{ card.title }}</p>
      <a v-if="safeSourceUrl" :href="safeSourceUrl" target="_blank" rel="noopener noreferrer" class="text-xs font-semibold text-brand-700 underline">Открыть закупку</a>
      <div v-if="card.work_summary || card.equipment_details" class="space-y-1 whitespace-pre-line break-words text-xs text-slate-600 dark:text-slate-300">
        <p v-if="card.work_summary">{{ card.work_summary }}</p>
        <p v-if="card.equipment_details">{{ card.equipment_details }}</p>
      </div>
      <table v-if="equipment.length" class="w-full text-left text-xs"><thead><tr><th class="pb-2 font-semibold">Модель</th><th class="pb-2 text-right font-semibold">Шт.</th></tr></thead><tbody><tr v-for="(item, index) in equipment" :key="index" class="border-t border-slate-100 align-top"><td class="py-2 pr-2 break-words">{{ [item.brand, item.model].filter(Boolean).join(' ') || 'Модель не указана' }}</td><td class="py-2 text-right">{{ item.quantity ?? '—' }}</td></tr></tbody></table>
      <div v-if="card.installation_facts?.length"><p class="text-xs font-semibold">Монтаж по заявке</p><p class="mt-1 text-xs text-slate-500 dark:text-slate-400">Сверить по объектам и оригиналам. Длины трасс здесь не меняют цену монтажа автоматически.</p><ul class="mt-2 space-y-1 text-xs text-slate-600 dark:text-slate-300"><li v-for="(fact, index) in card.installation_facts" :key="index"><span v-if="fact.is_excerpt">Фрагмент: </span>{{ fact.text }}</li></ul></div>
      <div><p class="mb-1 text-xs font-semibold">Вложено в заявку</p><button v-for="file in card.originals" :key="file.attachment_id" type="button" :disabled="Boolean(downloadingId)" class="mt-1 block w-full break-all text-left text-xs font-medium text-brand-700 underline" @click="download(file)">{{ downloadingId === file.attachment_id ? 'Скачиваем…' : file.name }}</button><p v-if="!card.originals.length" class="text-xs text-slate-500 dark:text-slate-400">Выберите оригиналы в проработке источника и сохраните заявку.</p></div>
    </div>
  </section>
</template>
