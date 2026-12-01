<script setup lang="ts">
import type { Component } from 'vue';
import { Building2, Store, UserRound } from 'lucide-vue-next';

export type LeadCustomerType = 'individual' | 'individual_entrepreneur' | 'company';

defineProps<{
  modelValue: LeadCustomerType | '';
  showError: boolean;
}>();

const emit = defineEmits<{
  'update:modelValue': [value: LeadCustomerType];
}>();

const options: Array<{ value: LeadCustomerType; label: string; hint: string; icon: Component }> = [
  { value: 'individual', label: 'Физлицо', hint: 'частный клиент', icon: UserRound },
  { value: 'individual_entrepreneur', label: 'ИП', hint: 'работает от своего имени', icon: Store },
  { value: 'company', label: 'Юрлицо', hint: 'организация', icon: Building2 },
];
</script>

<template>
  <div class="grid grid-cols-1 gap-2 sm:grid-cols-3">
    <button
      v-for="option in options"
      :key="option.value"
      :aria-pressed="modelValue === option.value"
      type="button"
      class="flex items-center gap-3 rounded-xl border px-4 py-3 text-left transition-all"
      :class="modelValue === option.value
        ? 'border-brand-500 bg-brand-50 text-brand-800 shadow-sm dark:border-brand-400 dark:bg-brand-500/10 dark:text-brand-200'
        : showError
          ? 'border-red-300 bg-red-50 text-slate-700 dark:border-red-500/50 dark:bg-red-500/10 dark:text-slate-200'
          : 'border-slate-200 bg-white text-slate-700 hover:border-brand-300 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200'"
      @click="emit('update:modelValue', option.value)"
    >
      <component :is="option.icon" :size="20" class="shrink-0" aria-hidden="true" />
      <span class="min-w-0">
        <span class="block text-sm font-bold">{{ option.label }}</span>
        <span class="block text-xs opacity-70">{{ option.hint }}</span>
      </span>
    </button>
  </div>
</template>
