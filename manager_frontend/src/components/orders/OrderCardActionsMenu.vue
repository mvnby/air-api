<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { Banknote, Check, CircleCheck, MessagesSquare, MoreVertical, Wrench, XCircle } from 'lucide-vue-next';
import OrderMoney from './OrderMoney.vue';
import type { ManagerOrderListItemResponse } from '../../client';
import {
  EXECUTION_STATUS_OPTIONS,
  NEGOTIATION_STATUS_OPTIONS,
  getOrderBoardColumn,
  getOrderExecutionStatus,
  getOrderNegotiationStatus,
} from './order-utils';

const props = defineProps<{
  order: ManagerOrderListItemResponse;
  allowCloseDebt?: boolean;
  disabled?: boolean;
}>();

const emit = defineEmits<{
  cancelOrder: [payload: { orderId: number }];
  quickStatus: [payload: { orderId: number; status: string }];
  closeDebt: [payload: { orderId: number }];
}>();

const menuOpen = ref(false);
const trigger = ref<HTMLButtonElement | null>(null);
const menuRoot = ref<HTMLElement | null>(null);
const balanceDue = computed(() => Number(props.order.balance_due || 0));
const activeBoardColumn = computed(() => getOrderBoardColumn(props.order));
const savedStage = computed(() => activeBoardColumn.value === 'execution'
  ? props.order.execution_status
  : props.order.negotiation_status);
const currentStage = computed(() => activeBoardColumn.value === 'execution'
  ? getOrderExecutionStatus(props.order)
  : getOrderNegotiationStatus(props.order));
const stageTitle = computed(() => {
  if (activeBoardColumn.value === 'execution') return 'Работы';
  if (activeBoardColumn.value === 'negotiation') return 'Переговоры';
  return '';
});
const stageOptions = computed(() => {
  if (activeBoardColumn.value === 'execution') return EXECUTION_STATUS_OPTIONS;
  if (activeBoardColumn.value === 'negotiation') return NEGOTIATION_STATUS_OPTIONS;
  return [];
});
const boardActions = computed(() => [
  activeBoardColumn.value !== 'negotiation'
    ? { value: 'negotiation', label: 'Вернуть в переговоры', icon: MessagesSquare }
    : null,
  activeBoardColumn.value !== 'execution'
    ? { value: 'execution', label: 'Перенести в работы', icon: Wrench }
    : null,
  activeBoardColumn.value !== 'closed_won'
    ? { value: 'closed_won', label: 'Завершить успешно', icon: CircleCheck }
    : null,
].filter(action => action !== null));

const selectStatus = (status: string) => {
  if (props.disabled) return;
  menuOpen.value = false;
  emit('quickStatus', { orderId: props.order.id, status });
};

const selectStageStatus = (status: string) => {
  if (savedStage.value === status) return;
  if (activeBoardColumn.value === 'execution') {
    selectStatus(`execution:${status}`);
    return;
  }
  selectStatus(status);
};

const cancelOrder = () => {
  if (props.disabled) return;
  menuOpen.value = false;
  emit('cancelOrder', { orderId: props.order.id });
};

const closeDebt = () => {
  if (props.disabled) return;
  menuOpen.value = false;
  emit('closeDebt', { orderId: props.order.id });
};

const toggleMenu = () => {
  menuOpen.value = !menuOpen.value;
  if (menuOpen.value) trigger.value?.focus({ preventScroll: true });
};

const closeOnOutsideClick = (event: MouseEvent) => {
  const target = event.target instanceof Node ? event.target : null;
  if (target && menuRoot.value?.contains(target)) return;
  menuOpen.value = false;
};

const closeOnEscape = (event: KeyboardEvent) => {
  if (!menuOpen.value) return;
  event.stopPropagation();
  menuOpen.value = false;
  trigger.value?.focus({ preventScroll: true });
};

const closeOnFocusLeave = (event: FocusEvent) => {
  if (event.relatedTarget instanceof Node && !menuRoot.value?.contains(event.relatedTarget)) menuOpen.value = false;
};

watch(menuOpen, (open, _, cleanup) => {
  if (!open) return;
  document.addEventListener('click', closeOnOutsideClick, true);
  cleanup(() => document.removeEventListener('click', closeOnOutsideClick, true));
});

watch(() => props.disabled, disabled => { if (disabled) menuOpen.value = false; });
</script>

<template>
  <div ref="menuRoot" class="relative" @keydown.esc="closeOnEscape" @focusout="closeOnFocusLeave" @dragstart.prevent.stop>
    <button
      type="button"
      :disabled="disabled"
      ref="trigger"
      class="grid size-9 place-items-center rounded-lg text-slate-500 transition hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-slate-700 dark:hover:text-white"
      aria-label="Действия с заказом"
      :title="`Действия с заказом №${order.id}`"
      :aria-expanded="menuOpen"
      @click.stop="toggleMenu"
    >
      <MoreVertical aria-hidden="true" class="h-4 w-4" />
    </button>

    <div
      v-if="menuOpen"
      role="group"
      :aria-label="`Действия с заказом №${order.id}`"
      class="absolute -right-8 top-full z-30 mt-1 max-h-[70dvh] w-64 max-w-[calc(100vw-4rem)] overflow-y-auto rounded-xl border border-gray-200 bg-white p-1.5 text-xs shadow-xl dark:border-slate-700 dark:bg-slate-800"
      @click.stop
    >
      <template v-if="boardActions.length">
        <div class="px-2 pb-1 pt-1 text-[10px] font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">Этап заказа</div>
        <button
          v-for="action in boardActions"
          :key="action.value"
          type="button"
          :disabled="disabled"
          class="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left font-semibold text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-700"
          @click="selectStatus(action.value)"
        >
          <component :is="action.icon" aria-hidden="true" class="size-4 shrink-0" />
          {{ action.label }}
        </button>
      </template>
      <template v-if="stageOptions.length">
        <div v-if="boardActions.length" class="my-1 border-t border-slate-100 dark:border-slate-700" />
        <div class="px-2 pb-1 pt-1 text-[10px] font-bold uppercase tracking-wide text-slate-500 dark:text-slate-400">Подэтап · {{ stageTitle }}</div>
      </template>
      <button
        v-for="option in stageOptions"
        :key="option.value"
        type="button"
        :aria-current="currentStage === option.value ? 'step' : undefined"
        :disabled="disabled || savedStage === option.value"
        class="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-2 text-left font-semibold text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-700"
        :class="currentStage === option.value ? 'bg-slate-50 dark:bg-slate-700' : ''"
        @click="selectStageStatus(option.value)"
      >
        <span>{{ option.label }}</span>
        <Check v-if="currentStage === option.value" aria-hidden="true" class="size-4 text-brand-600 dark:text-brand-300" />
      </button>

      <template v-if="allowCloseDebt && balanceDue > 0">
        <div class="my-1 border-t border-slate-100 dark:border-slate-700" />
        <button
          type="button"
          :disabled="disabled"
          class="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left font-semibold text-emerald-700 hover:bg-emerald-50 dark:text-emerald-300 dark:hover:bg-emerald-500/10"
          @click="closeDebt"
        >
          <Banknote aria-hidden="true" class="size-4 shrink-0" />
          <span class="relative min-w-0">Закрыть долг <OrderMoney :value="order.balance_due" /></span>
        </button>
      </template>

      <div class="my-1 border-t border-slate-100 dark:border-slate-700" />
      <button
        type="button"
        :disabled="disabled"
        class="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left font-semibold text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-500/10"
        @click="cancelOrder"
      >
        <XCircle aria-hidden="true" class="h-4 w-4" />
        Пометить отказом
      </button>
    </div>
  </div>
</template>
