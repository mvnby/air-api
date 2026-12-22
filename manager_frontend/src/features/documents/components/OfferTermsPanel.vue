<script setup lang="ts">
import { ref, watch, computed } from 'vue';
import { ManagerDocumentSystemService } from '../../../client';
import { getApiErrorMessage } from '../../../utils/api-errors';
import type { OfferBlockEdit, OfferTermProfile, OfferTermsPatch, SavedOfferTerms } from '../../../client';
import { offerBlocks, offerBlockKeys } from '../model/offer-terms';

const props = defineProps<{ saved?: SavedOfferTerms | null; loading?: boolean; issuerId?: number | null }>();
const edits = defineModel<OfferTermsPatch>({ required: true });
type Block = keyof typeof offerBlocks;
const profile = defineModel<string | null>('profile', { default: '' });
const profiles = ref<OfferTermProfile[]>([]);
const loadError = ref('');
const retry = ref(0);
watch([() => props.issuerId, retry], async ([issuerId], _, cleanup) => {
  let current = true;
  cleanup(() => { current = false; });
  profiles.value = [];
  profile.value = '';
  loadError.value = '';
  if (!issuerId) return;
  try {
    const result = await ManagerDocumentSystemService.getManagerOfferTermProfiles(issuerId);
    if (current) profiles.value = result.profiles;
  } catch (error) {
    if (current) loadError.value = getApiErrorMessage(error);
  }
}, { immediate: true });
const selected = computed(() => profiles.value.find(item => item.key === profile.value));
const isDirectProfile = (key: Block) => {
  const block = props.saved?.[key];
  return block?.mode === 'custom' && block.source === 'profile' && !block.inherited_document_id;
};
const hasDirectProfile = computed(() => offerBlockKeys.some(isDirectProfile));
const profileText = (key: Block) => {
  const block = props.saved?.[key];
  if (!block || block.inherited_document_id != null || (!isDirectProfile(key) && block.mode !== 'default')) return null;
  const baseSource = isDirectProfile(key) ? block.default_source : block.source;
  if (baseSource && baseSource !== 'scenario') return null;
  return selected.value?.blocks[key] || null;
};
const restoresDefault = (key: Block) => profile.value !== '' && isDirectProfile(key) && !profileText(key);
const sourceLabels: Record<string, string> = {
  operator: 'Введено вручную', scenario: 'Из сценария', saved_snapshot: 'Из сохранённого КП',
  saved_commercial_terms: 'Из согласованных условий', profile: 'Из набора условий',
};
const savedSource = (key: Block) => {
  const block = props.saved?.[key];
  if (block?.inherited_document_id) return `Из КП № ${block.inherited_document_id}`;
  if (block?.source === 'profile' && block.profile_label) return 'Набор: ' + block.profile_label;
  return sourceLabels[block?.source || ''] || '';
};
const source = (key: Block) => {
  const edit = edits.value[key];
  if (edit?.mode === 'hidden') return 'Скрыто вручную';
  if (edit?.mode === 'custom') return sourceLabels.operator;
  if (edit?.mode === 'default' || restoresDefault(key)) return sourceLabels[props.saved?.[key].default_source || ''] || '';
  if (profileText(key)) return 'Набор: ' + selected.value?.label;
  return savedSource(key);
};
const currentMode = (key: Block) => {
  if (edits.value[key]) return edits.value[key]!.mode;
  if (profileText(key)) return 'profile';
  if (restoresDefault(key)) return 'default';
  return props.saved?.[key].mode || 'default';
};
const currentText = (key: Block) => {
  const mode = currentMode(key);
  if (mode === 'hidden') return '';
  if (mode === 'default') return props.saved?.[key].default_text ?? '';
  if (mode === 'profile') return profileText(key) ?? '';
  return edits.value[key]?.text ?? props.saved?.[key].text ?? '';
};
const showPrevious = (key: Block) => {
  const block = props.saved?.[key];
  return block && (profile.value !== '' || edits.value[key]) && (
    (block.text || '') !== currentText(key) || savedSource(key) !== source(key)
    || (block.mode === 'hidden') !== (currentMode(key) === 'hidden')
  );
};
const updateMode = (key: Block, mode: OfferBlockEdit['mode'] | 'profile') => {
  if (mode === currentMode(key)) return;
  if (mode === 'profile') {
    const next = { ...edits.value };
    delete next[key];
    edits.value = next;
    return;
  }
  edits.value = { ...edits.value, [key]: mode === 'custom' ? { mode, text: currentText(key) } : { mode } };
};
const updateText = (key: Block, text: string) => {
  edits.value = { ...edits.value, [key]: { mode: 'custom', text } };
};
</script>

<template>
  <fieldset class="my-4 space-y-3" data-testid="offer-terms-panel">
    <legend class="text-sm font-semibold">Условия коммерческого предложения</legend>
    <label v-if="issuerId && (profiles.length || hasDirectProfile)" class="grid min-w-0 gap-1 text-sm font-medium">
      Набор условий
      <select v-model="profile" aria-label="Набор условий" class="native-input w-full min-w-0" data-testid="offer-term-profile">
        <option value="">Оставить как есть</option>
        <option v-if="hasDirectProfile" :value="null">Снять текущий набор</option>
        <option v-for="item in profiles" :key="item.key" :value="item.key">{{ item.label }}</option>
      </select>
    </label>
    <div v-if="loadError" class="text-sm" role="status">
      Не удалось загрузить наборы. {{ loadError }}
      <button type="button" class="underline" @click="retry++">Повторить загрузку</button>
    </div>
    <div v-for="key in offerBlockKeys" :key="key" class="rounded-lg border border-slate-200 p-3 dark:border-slate-700">
      <label class="flex flex-wrap items-center justify-between gap-2 text-sm">
        <span class="font-medium">{{ offerBlocks[key] }}</span>
        <select :value="currentMode(key)" :data-testid="`offer-mode-${key}`" class="rounded-md border border-slate-300 bg-transparent px-2 py-1 dark:border-slate-600"
          @change="updateMode(key, ($event.target as HTMLSelectElement).value as OfferBlockEdit['mode'] | 'profile')">
          <option v-if="profileText(key)" value="profile">Из набора</option>
          <option value="default">По умолчанию</option>
          <option value="custom">Свой текст</option>
          <option value="hidden">Не включать</option>
        </select>
      </label>
      <details v-if="showPrevious(key)" class="my-2 rounded-md bg-slate-50 p-2 text-xs dark:bg-slate-800" :data-testid="`offer-before-${key}`">
        <summary class="cursor-pointer">До изменения<span v-if="savedSource(key)"> · {{ savedSource(key) }}</span></summary>
        <p class="mt-1 whitespace-pre-wrap break-words">{{ saved?.[key].mode === 'hidden' ? 'Не включено' : saved?.[key].text || 'Текст отсутствует' }}</p>
      </details>
      <p v-if="issuerId && source(key)" class="mb-1 mt-2 text-xs text-slate-600 dark:text-slate-300">{{ source(key) }}</p>
      <textarea v-if="currentMode(key) === 'custom'" :value="currentText(key)" :aria-label="offerBlocks[key]" :data-testid="`offer-text-${key}`"
        class="mt-2 w-full rounded-lg border border-slate-300 bg-transparent p-2 text-sm dark:border-slate-600"
        placeholder="Полная формулировка с заголовком, если он нужен" rows="3" maxlength="8000"
        @input="updateText(key, ($event.target as HTMLTextAreaElement).value)" />
      <p v-else-if="currentMode(key) !== 'hidden'" class="mt-2 whitespace-pre-wrap text-sm text-slate-600 dark:text-slate-300">
        {{ currentText(key) || (loading ? 'Загружаем условие…' : 'Типовой текст для этого блока отсутствует') }}
      </p>
    </div>
  </fieldset>
</template>
