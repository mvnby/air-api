<script setup lang="ts">
import { Hammer, ListChecks, Package, Paperclip, Repeat2, Settings2, Wrench } from 'lucide-vue-next';
import { CONTRACT_SCENARIOS, type ContractScenario } from '../model/business-document-terms';

const icon = (value: ContractScenario) => ({
  supply: Package, supply_installation: Hammer, installation: Wrench,
  services: Settings2, maintenance: ListChecks, repair: Wrench,
  framework: Repeat2,
}[value]);

defineProps<{ modelValue: ContractScenario | null }>();
const emit = defineEmits<{ 'update:modelValue': [value: ContractScenario]; attachContract: [] }>();
</script>

<template>
  <section class="contract-section" data-testid="contract-scenario-chooser">
    <div>
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h4 class="contract-heading">Сценарий договора</h4>
        <button type="button" class="inline-flex items-center gap-1 text-xs font-semibold text-indigo-700 hover:underline dark:text-indigo-300" data-testid="attach-customer-contract" @click="emit('attachContract')">
          <Paperclip class="inline-block shrink-0" :size="16" aria-hidden="true" />Прикрепить договор
        </button>
      </div>
      <p class="contract-help">Определяет условия и подходящий шаблон. Можно поменять для этого договора.</p>
    </div>
    <div class="mt-3 flex gap-2 overflow-x-auto pb-1">
      <button
        v-for="scenario in CONTRACT_SCENARIOS"
        :key="scenario.value"
        type="button"
        class="scenario-card"
        :class="modelValue === scenario.value ? 'scenario-card-active' : 'scenario-card-idle'"
        :aria-pressed="modelValue === scenario.value"
        :data-testid="`contract-scenario-${scenario.value}`"
        @click="emit('update:modelValue', scenario.value)"
      >
        <component :is="icon(scenario.value)" class="inline-block shrink-0" :size="21" aria-hidden="true" />
        <span class="block text-xs font-bold leading-tight">{{ scenario.label }}</span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.contract-section { @apply mt-4 rounded-xl border border-indigo-200 bg-indigo-50/50 p-4 dark:border-indigo-900/70 dark:bg-indigo-950/20; }
.contract-heading { @apply text-sm font-bold text-indigo-950 dark:text-indigo-100; }
.contract-help { @apply mt-1 text-xs leading-5 text-indigo-900/75 dark:text-indigo-200/75; }
.scenario-card { @apply flex min-h-20 min-w-28 max-w-32 flex-col items-center justify-center gap-1 rounded-xl border px-2 py-2 text-center transition; }
.scenario-card-active { @apply border-indigo-600 bg-indigo-600 text-white shadow-sm; }
.scenario-card-idle { @apply border-indigo-200 bg-white text-indigo-950 hover:border-indigo-400 dark:border-indigo-900 dark:bg-slate-900 dark:text-indigo-100; }
</style>
