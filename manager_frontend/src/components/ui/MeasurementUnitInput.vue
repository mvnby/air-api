<script setup lang="ts">
import { autoUpdate, flip, hide, offset, shift, size, useFloating } from '@floating-ui/vue';
import { ChevronDown } from 'lucide-vue-next';
import { computed, nextTick, ref, useId, watch } from 'vue';
import { matchingMeasurementUnits } from './measurement-units';

defineOptions({ inheritAttrs: false });
const props = defineProps<{ modelValue?: string | null; disabled?: boolean }>();
const emit = defineEmits<{ 'update:modelValue': [value: string] }>();
const field = ref<HTMLInputElement | null>(null);
const list = ref<HTMLElement | null>(null);
const listId = `measurement-units-${useId()}`;
const query = ref<string | null>(null);
const active = ref(-1);
const options = computed(() => matchingMeasurementUnits(query.value ?? ''));
const expanded = computed(() => !props.disabled && query.value !== null && options.value.length > 0);

const value = computed({
  get: () => props.modelValue ?? '',
  set(text: string) {
    emit('update:modelValue', text);
    query.value = text;
    active.value = -1;
  },
});
const { floatingStyles, middlewareData } = useFloating(field, list, {
  placement: 'bottom-start',
  strategy: 'fixed',
  whileElementsMounted: autoUpdate,
  middleware: [
    offset(4), flip({ padding: 8 }), shift({ padding: 8 }),
    size({ padding: 8, apply({ availableHeight, elements }) {
      elements.floating.style.maxHeight = `${Math.min(224, Math.max(0, availableHeight))}px`;
    } }), hide(),
  ],
});

function browse() {
  if (!props.disabled && !expanded.value) {
    query.value = '';
    active.value = -1;
  }
}
function onFocus() {
  browse();
  if (options.value.some(unit => unit.value === value.value)) field.value?.select();
}
function close() {
  query.value = null;
  active.value = -1;
}
function choose(unit: string) {
  emit('update:modelValue', unit);
  close();
}
function onKeydown(event: KeyboardEvent) {
  if (event.isComposing || props.disabled) return;
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    browse();
    event.preventDefault();
    const last = options.value.length - 1;
    active.value = event.key === 'ArrowDown' ? Math.min(last, active.value + 1)
      : active.value < 0 ? last : Math.max(0, active.value - 1);
    void nextTick(() => list.value?.children[active.value]?.scrollIntoView?.({ block: 'nearest' }));
  } else if (expanded.value && event.key === 'Enter' && active.value >= 0) {
    event.preventDefault();
    choose(options.value[active.value]!.value);
  } else if (expanded.value && event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    close();
  }
}
watch(() => props.disabled, disabled => { if (disabled) close(); });
</script>

<template>
  <span class="relative block min-w-0">
    <input ref="field" v-model="value" v-bind="$attrs" type="text" role="combobox" autocomplete="off"
      aria-autocomplete="list" :aria-expanded="expanded" :aria-controls="expanded ? listId : undefined"
      :aria-activedescendant="expanded && active >= 0 ? `${listId}-${active}` : undefined"
      :disabled="disabled" class="w-full !pe-7" @focus="onFocus" @click="browse" @blur="close" @keydown="onKeydown" />
    <ChevronDown aria-hidden="true" class="pointer-events-none absolute right-2 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
    <Teleport to="body">
      <ul v-if="expanded" :id="listId" ref="list" role="listbox" aria-label="Единицы измерения" :style="floatingStyles" :class="{ invisible: middlewareData.hide?.referenceHidden }"
        class="z-[220] w-56 max-w-[calc(100vw-1rem)] overflow-y-auto overscroll-contain rounded-lg border border-slate-200 bg-white p-1 text-slate-800 shadow-lg dark:border-slate-600 dark:bg-slate-900 dark:text-slate-100">
        <li v-for="(unit, index) in options" :id="`${listId}-${index}`" :key="unit.value" role="option"
          :aria-selected="active === index" class="flex min-h-11 cursor-pointer touch-manipulation items-center justify-between gap-3 rounded px-2 text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
          :class="{ 'bg-brand-50 dark:bg-slate-800': active === index }" @mousedown.prevent @click="choose(unit.value)">
          <span>{{ unit.label }}</span><span class="text-xs text-slate-500 dark:text-slate-400">{{ unit.value }}</span>
        </li>
      </ul>
    </Teleport>
  </span>
</template>
