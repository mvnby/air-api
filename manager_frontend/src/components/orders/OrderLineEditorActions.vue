<script setup lang="ts">
import { Check, Plus, Trash2 } from 'lucide-vue-next';
import { computed, inject, onMounted, shallowRef } from 'vue';
import { orderLineKeyboardFooterKey } from '../../composables/useOrderKeyboardViewport';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';

const props = defineProps<{
  commitLabel: string;
  commitAriaLabel?: string;
  cancelAriaLabel?: string;
  removeLabel?: string;
  removeUsage?: string;
  inlineInset?: boolean;
  inFlow?: boolean;
  add?: boolean;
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
      <KitlaneActionButton v-if="removeLabel" type="button" density="compact" variant="danger" class="mr-auto h-11 w-11 shrink-0 p-0" :aria-label="removeLabel" :title="removeLabel" :data-order-usage="removeUsage" @click="$emit('remove')"><Trash2 class="h-5 w-5 shrink-0" aria-hidden="true" /></KitlaneActionButton>
      <KitlaneActionButton type="button" density="compact" class="min-h-11" :aria-label="cancelAriaLabel" @click="$emit('cancel')">Отмена</KitlaneActionButton>
      <KitlaneActionButton type="button" density="compact" variant="primary" class="min-h-11" :aria-label="commitAriaLabel" @click="$emit('commit')"><component :is="add ? Plus : Check" class="h-4 w-4 shrink-0" aria-hidden="true" /><template v-if="footer && commitLabel === 'Добавить товар'"><span class="md:hidden">Добавить</span><span class="hidden md:inline">{{ commitLabel }}</span></template><template v-else>{{ commitLabel }}</template></KitlaneActionButton>
    </div>
  </Teleport>
</template>
