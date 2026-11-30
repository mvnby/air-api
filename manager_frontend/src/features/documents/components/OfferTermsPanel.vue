<script setup lang="ts">
import type { OfferBlockEdit, OfferTermsPatch, SavedOfferTerms } from '../../../client';
import { offerBlocks, offerBlockKeys } from '../model/offer-terms';

const props = defineProps<{ saved?: SavedOfferTerms | null; loading?: boolean }>();
const edits = defineModel<OfferTermsPatch>({ required: true });
type Block = keyof typeof offerBlocks;
const currentMode = (key: Block) => edits.value[key]?.mode || props.saved?.[key].mode || 'default';
const currentText = (key: Block) => edits.value[key]?.text ?? props.saved?.[key].text ?? '';
const updateMode = (key: Block, mode: OfferBlockEdit['mode']) => {
  if (mode === currentMode(key)) return;
  edits.value = { ...edits.value, [key]: mode === 'custom' ? { mode, text: currentText(key) } : { mode } };
};
const updateText = (key: Block, text: string) => {
  edits.value = { ...edits.value, [key]: { mode: 'custom', text } };
};
</script>

<template>
  <fieldset class="my-4 space-y-3" data-testid="offer-terms-panel">
    <legend class="text-sm font-semibold">Условия коммерческого предложения</legend>
    <div v-for="key in offerBlockKeys" :key="key" class="rounded-lg border border-slate-200 p-3 dark:border-slate-700">
      <label class="flex flex-wrap items-center justify-between gap-2 text-sm">
        <span class="font-medium">{{ offerBlocks[key] }}</span>
        <select :value="currentMode(key)" :data-testid="`offer-mode-${key}`" class="rounded-md border border-slate-300 bg-transparent px-2 py-1 dark:border-slate-600"
          @change="updateMode(key, ($event.target as HTMLSelectElement).value as OfferBlockEdit['mode'])">
          <option value="default">По умолчанию</option>
          <option value="custom">Свой текст</option>
          <option value="hidden">Не включать</option>
        </select>
      </label>
      <textarea v-if="currentMode(key) === 'custom'" :value="currentText(key)" :aria-label="offerBlocks[key]" :data-testid="`offer-text-${key}`"
        class="mt-2 w-full rounded-lg border border-slate-300 bg-transparent p-2 text-sm dark:border-slate-600"
        placeholder="Полная формулировка с заголовком, если он нужен" rows="3" maxlength="8000"
        @input="updateText(key, ($event.target as HTMLTextAreaElement).value)" />
      <p v-else-if="currentMode(key) === 'default'" class="mt-2 whitespace-pre-wrap text-sm text-slate-600 dark:text-slate-300">
        {{ saved?.[key].default_text || (loading ? 'Загружаем условие…' : 'Типовой текст для этого блока отсутствует') }}
      </p>
    </div>
  </fieldset>
</template>
