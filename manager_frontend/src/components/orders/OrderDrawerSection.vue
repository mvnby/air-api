<script setup lang="ts">
import { ChevronDown, ChevronUp, type LucideIcon } from 'lucide-vue-next';
defineProps<{
  title: string;
  summary?: string;
  expanded: boolean;
  flat?: boolean;
  icon?: LucideIcon;
  tone?: 'default' | 'blue' | 'amber' | 'emerald';
  hasError?: boolean;
}>();

const emit = defineEmits<{
  'update:expanded': [value: boolean];
}>();

const toneClasses = {
  default: 'border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-900',
  blue: 'border-blue-100 bg-blue-50/30 dark:border-blue-500/30 dark:bg-blue-500/10',
  amber: 'border-amber-100 bg-amber-50/30 dark:border-amber-500/30 dark:bg-amber-500/10',
  emerald: 'border-emerald-100 bg-emerald-50/40 dark:border-emerald-500/30 dark:bg-emerald-500/10',
};
</script>

<template>
  <section :aria-label="flat ? title : undefined" :class="[flat ? 'min-w-0' : ['mt-4 rounded-2xl border p-0 shadow-sm', toneClasses[tone || 'default']], hasError ? 'ring-2 ring-red-400/50' : '']">
    <button
      v-if="!flat"
      type="button"
      class="flex w-full items-center justify-between gap-3 rounded-2xl px-4 py-3 text-left"
      :aria-expanded="expanded"
      @click="emit('update:expanded', !expanded)"
    >
      <div class="min-w-0">
        <h3 class="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-slate-100">
          <component :is="icon" v-if="icon" class="inline-block text-brand-600 dark:text-brand-300 shrink-0" aria-hidden="true" :size="18" />
          {{ title }}
        </h3>
        <p v-if="summary" class="mt-0.5 truncate text-xs text-slate-500 dark:text-slate-400">{{ summary }}</p>
      </div>
      <component :is="expanded ? ChevronUp : ChevronDown" class="inline-block text-slate-500 dark:text-slate-400 shrink-0" aria-hidden="true" :size="20" />
    </button>

    <div v-show="flat || expanded" :class="flat ? 'min-w-0' : 'border-t border-white/70 px-4 pb-4 pt-3 dark:border-slate-700'">
      <slot />
    </div>
  </section>
</template>
