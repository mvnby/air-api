<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import { Check, Pencil, X } from 'lucide-vue-next';
import { handleOrderLinkClick, orderLinkUrl } from '../../services/order-navigation';

const props = defineProps<{
  orderId: number;
  disabled?: boolean;
  title?: string | null;
  fallbackTitle: string;
  textClass?: string;
  inputClass?: string;
  multiline?: boolean;
}>();

const emit = defineEmits<{
  open: [orderId: number];
  rename: [payload: { orderId: number; title: string | null }];
}>();

const editing = ref(false);
const draft = ref('');
const input = ref<HTMLInputElement | null>(null);
const renameButton = ref<HTMLButtonElement | null>(null);
const titleLink = ref<HTMLAnchorElement | null>(null);
const displayTitle = computed(() => props.title?.trim() || props.fallbackTitle);

const startEditing = async () => {
  if (props.disabled) return;
  draft.value = displayTitle.value;
  editing.value = true;
  await nextTick();
  input.value?.select();
  input.value?.focus();
};

const finishEditing = async (restoreFocus = true) => {
  editing.value = false;
  if (!restoreFocus) return;
  await nextTick();
  (renameButton.value || titleLink.value)?.focus({ preventScroll: true });
};

const saveTitle = (restoreFocus = true) => {
  if (!editing.value || props.disabled) return;
  const trimmed = draft.value.trim();
  if (trimmed !== displayTitle.value && (trimmed || props.title?.trim())) {
    emit('rename', { orderId: props.orderId, title: trimmed || null });
  }
  void finishEditing(restoreFocus);
};

const onFocusOut = async (event: FocusEvent) => {
  const form = event.currentTarget as HTMLFormElement;
  if (event.relatedTarget instanceof Node) {
    if (!form.contains(event.relatedTarget)) saveTitle(false);
    return;
  }
  // With no destination, wait for the browser to finish moving focus.
  await nextTick();
  if (form.isConnected && !form.contains(document.activeElement)) saveTitle(false);
};
</script>

<template>
  <div class="min-w-0" @click.stop @dragstart.prevent.stop>
    <form v-if="editing" class="flex min-w-0 items-center gap-1" @submit.prevent="saveTitle()" @focusout="onFocusOut" @keydown.esc.stop.prevent="finishEditing()">
      <input
        ref="input"
        v-model="draft"
        :disabled="disabled"
        :aria-label="`Название заказа №${orderId}`"
        class="min-w-0 flex-1 rounded-lg border border-brand-200 bg-white px-2 py-1 text-sm font-semibold text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/20 dark:border-slate-600 dark:bg-slate-800 dark:text-white"
        :class="inputClass"
        :placeholder="fallbackTitle"
      />
      <button :disabled="disabled" type="submit" @mousedown.prevent class="grid size-8 shrink-0 place-items-center rounded-lg text-brand-700 hover:bg-brand-50 dark:text-brand-300 dark:hover:bg-brand-500/10" aria-label="Сохранить название" title="Сохранить название">
        <Check aria-hidden="true" class="size-4" />
      </button>
      <button type="button" class="grid size-8 shrink-0 place-items-center rounded-lg text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-700" aria-label="Отменить переименование" title="Отменить переименование" @mousedown.prevent @click="finishEditing()">
        <X aria-hidden="true" class="size-4" />
      </button>
    </form>
    <div v-else class="flex min-w-0 items-start gap-1">
      <a
        ref="titleLink"
        :href="orderLinkUrl(orderId)"
        :title="displayTitle"
        :class="[multiline ? 'line-clamp-2' : 'truncate', textClass]"
        class="min-w-0 break-words rounded font-semibold text-brand-800 underline decoration-brand-300 underline-offset-2 hover:decoration-current dark:text-brand-200 dark:decoration-brand-500"
        @click="handleOrderLinkClick($event, () => emit('open', orderId))"
      >{{ displayTitle }}</a>
      <button
        v-if="!disabled"
        ref="renameButton"
        type="button"
        :aria-label="`Переименовать заказ №${orderId}`"
        title="Переименовать заказ"
        class="grid size-8 shrink-0 place-items-center rounded-lg text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-700"
        @click="startEditing"
      ><Pencil aria-hidden="true" class="size-3.5" /></button>
    </div>
  </div>
</template>
