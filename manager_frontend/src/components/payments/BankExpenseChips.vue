<script setup lang="ts">
import { Check, LoaderCircle } from 'lucide-vue-next';
import type { BankExpenseCategory, BankExpenseCategoryOption } from '../../client';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';

defineProps<{
  options: BankExpenseCategoryOption[];
  selected: BankExpenseCategory | null;
  saving?: BankExpenseCategory;
  disabled: boolean;
  error?: string;
  label: string;
}>();
defineEmits<{ toggle: [code: BankExpenseCategory] }>();

// Keep one Tab stop per debit. Arrow keys move focus without changing a category.
function moveFocus(event: KeyboardEvent) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  const buttons = Array.from((event.currentTarget as HTMLElement).querySelectorAll('button'));
  const current = buttons.indexOf(event.target as HTMLButtonElement);
  if (current < 0) return;
  event.preventDefault();
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
    : (current + (event.key === 'ArrowLeft' ? -1 : 1) + buttons.length) % buttons.length;
  buttons[next]?.focus();
}
</script>

<template>
  <div role="toolbar" :aria-label="label" :aria-busy="!!saving" class="flex flex-wrap gap-1.5" @keydown="moveFocus">
    <KitlaneActionButton
      v-for="(option, index) in options" :key="option.code"
      class="category-chip" density="compact"
      :variant="selected === option.code ? 'primary' : 'neutral'"
      :aria-pressed="selected === option.code"
      :tabindex="(selected ? selected === option.code : index === 0) ? 0 : -1"
      :disabled="disabled" :aria-disabled="disabled || !!saving"
      @click="!disabled && !saving && $emit('toggle', option.code)"
    >
      <LoaderCircle v-if="saving === option.code" class="chip-mark animate-spin" :size="16" aria-hidden="true" />
      <Check v-else-if="selected === option.code" class="chip-mark" :size="16" :stroke-width="3" aria-hidden="true" />
      {{ option.label }}
    </KitlaneActionButton>
  </div>
  <p v-if="saving" role="status" class="sr-only">Сохраняем категорию…</p>
  <p v-if="error" role="alert" class="kitlane-hint mt-1" data-state="error">{{ error }}</p>
</template>

<style scoped>
.category-chip.kitlane-button { position: relative; border-radius: 999px; }
.category-chip[aria-pressed="false"] { border-color: var(--kitlane-border); }
.category-chip[aria-disabled="true"] { cursor: wait; }
/* The mark must not move any of the other tap targets when a choice changes. */
.chip-mark {
  position: absolute;
  top: -4px;
  right: -2px;
  border: 2px solid var(--kitlane-surface);
  border-radius: 50%;
  background: var(--kitlane-accent);
  color: white;
}
</style>
