<script setup lang="ts">
import { BriefcaseBusiness, FileText, Mail, ReceiptText, Wrench } from 'lucide-vue-next';
import type { OrderWorkflowType } from './order-workspace';

export type OrderWorkspaceSection = 'proposal' | 'documents' | 'correspondence' | 'work' | 'payments';

const props = defineProps<{
  active: OrderWorkspaceSection;
  workflow: OrderWorkflowType;
}>();

const emit = defineEmits<{
  select: [section: OrderWorkspaceSection];
}>();

const items = [
  { id: 'proposal' as const, label: 'Предложение', icon: BriefcaseBusiness },
  { id: 'documents' as const, label: 'Документы', icon: FileText },
  { id: 'correspondence' as const, label: 'Переписка', icon: Mail },
  { id: 'work' as const, label: 'Работы', icon: Wrench },
  { id: 'payments' as const, label: 'Оплаты', icon: ReceiptText },
];
</script>

<template>
  <nav class="flex min-w-0 items-center gap-0.5 rounded-xl border border-slate-200 bg-slate-50 p-1 md:flex-wrap dark:border-slate-700 dark:bg-slate-900" aria-label="Рабочая область заказа" data-order-usage="workspace-navigation">
    <button
      v-for="item in items"
      :key="item.id"
      type="button"
      class="inline-flex min-h-11 min-w-0 flex-1 items-center justify-center gap-1 rounded-lg px-1 text-xs font-semibold transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-brand-500 md:flex-none md:px-3 md:text-sm"
      :class="active === item.id ? 'max-md:flex-none bg-white text-brand-700 shadow-sm dark:bg-slate-800 dark:text-brand-200' : 'text-slate-600 hover:bg-white/80 hover:text-slate-950 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white'"
      :aria-current="active === item.id ? 'page' : undefined"
      :aria-label="item.id === 'work' && workflow === 'repair' ? 'Ремонт' : item.label"
      :data-order-usage="`workspace-${item.id}`"
      @click="emit('select', item.id)"
    >
      <component :is="item.icon" :size="15" class="shrink-0" aria-hidden="true" />
      <span :class="{ 'max-md:sr-only': active !== item.id }" class="whitespace-nowrap" data-workspace-label>{{ item.id === 'work' && workflow === 'repair' ? 'Ремонт' : item.label }}</span>
    </button>
  </nav>
</template>
