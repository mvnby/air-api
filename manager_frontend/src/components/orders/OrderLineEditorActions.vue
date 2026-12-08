<script setup lang="ts">
import { Check, Trash2 } from 'lucide-vue-next';
import { computed, inject, onMounted, shallowRef } from 'vue';
import { orderLineKeyboardFooterKey } from '../../composables/useOrderKeyboardViewport';

const props = defineProps<{
  commitLabel: string;
  commitAriaLabel?: string;
  cancelAriaLabel?: string;
  removeLabel?: string;
  removeUsage?: string;
  inlineInset?: boolean;
  inFlow?: boolean;
}>();
defineEmits<{ commit: []; cancel: []; remove: [] }>();

const layout = inject(orderLineKeyboardFooterKey, null);
const actions = shallowRef<HTMLElement | null>(null);
const row = shallowRef<HTMLElement | null>(null);
onMounted(() => { row.value = actions.value?.parentElement ?? null; });
const footer = computed(() => !props.inFlow && row.value && layout?.activeForm.value?.parentElement === row.value
  ? layout.target.value : null);
</script>

<template>
  <Teleport :to="footer" :disabled="!footer">
    <div
      ref="actions"
      data-line-editor-actions
      class="z-30 flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 bg-white px-3 py-2 shadow-[0_-3px_10px_-6px_rgba(15,23,42,0.3)] dark:border-slate-700 dark:bg-slate-950"
      :class="{ 'sticky bottom-0': !inFlow && !layout?.activeForm.value, '-mx-3 -mb-3 mt-3': !footer && inlineInset }"
    >
      <button v-if="removeLabel" type="button" class="mr-auto inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-red-200 bg-red-50 text-red-600 hover:bg-red-100 focus-visible:ring-2 focus-visible:ring-red-500 dark:border-red-900 dark:bg-red-950/30 dark:text-red-400" :aria-label="removeLabel" :title="removeLabel" :data-order-usage="removeUsage" @click="$emit('remove')"><Trash2 class="h-5 w-5 shrink-0" aria-hidden="true" /></button>
      <button type="button" class="btn-mini-outline min-h-11 justify-center" :aria-label="cancelAriaLabel" @click="$emit('cancel')">Отмена</button>
      <button type="button" class="btn-mini min-h-11 justify-center" :aria-label="commitAriaLabel" @click="$emit('commit')"><Check class="h-5 w-5 shrink-0" aria-hidden="true" /><template v-if="footer && commitLabel === 'Добавить товар'"><span class="md:hidden">Добавить</span><span class="hidden md:inline">{{ commitLabel }}</span></template><template v-else>{{ commitLabel }}</template></button>
    </div>
  </Teleport>
</template>
