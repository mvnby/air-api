<script setup lang="ts">
import { Check, LayoutGrid, List } from 'lucide-vue-next';
import type { DashboardView } from '../../api';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';

defineProps<{ modelValue: DashboardView }>();
const emit = defineEmits<{ 'update:modelValue': [value: DashboardView] }>();

const views = [
  { value: 'kanban', label: 'Канбан', icon: LayoutGrid },
  { value: 'list', label: 'Таблица', icon: List },
] as const;
</script>

<template>
  <div role="group" aria-label="Вид заказов" class="inline-flex flex-wrap gap-2">
    <KitlaneActionButton
      v-for="view in views"
      :key="view.value"
      density="compact"
      :variant="modelValue === view.value ? 'primary' : 'neutral'"
      :title="view.label"
      :aria-label="view.label"
      :aria-pressed="modelValue === view.value"
      @click="emit('update:modelValue', view.value)"
    >
      <component :is="modelValue === view.value ? Check : view.icon" :size="16" aria-hidden="true" focusable="false" />
      {{ view.label }}
    </KitlaneActionButton>
  </div>
</template>
