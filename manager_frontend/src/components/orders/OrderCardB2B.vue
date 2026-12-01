<script setup lang="ts">
import { handleOrderLinkClick, orderLinkUrl } from '../../services/order-navigation';
import OrderResponsibleBadge from './OrderResponsibleBadge.vue';
import type { OrderResponsibilityFields } from '../../services/order-responsibility';
import { computed, ref } from 'vue';
import { ArrowRight, ChevronDown, ChevronUp } from 'lucide-vue-next';
import type { ManagerOrderListItemResponse } from '../../client';
import { BOARD_CARD_ACCENT_CLASSES, BOARD_COLUMN_TONE_CLASSES, compactLegalName, formatDate, formatPhone, formatRelativeAge, getOrderBoardColumn, getOrderBoardLabel, getOrderExecutionLabel, getOrderExecutionStatus, getOrderNegotiationLabel, getOrderNegotiationStatus, isOverdue } from './order-utils';
import OrderCardActionsMenu from './OrderCardActionsMenu.vue';
import OrderTitleEditor from './OrderTitleEditor.vue';
import OrderMoney from './OrderMoney.vue';
import { useDemoReadOnly } from '../../services/manager-demo';

const props = defineProps<{
  order: ManagerOrderListItemResponse & OrderResponsibilityFields;
  expanded: boolean;
  draggableDisabled?: boolean;
  pending?: boolean;
}>();

const emit = defineEmits<{
  open: [orderId: number];
  waiting: [orderId: number];
  generate: [payload: { orderId: number; docType: string }];
  cancelOrder: [payload: { orderId: number }];
  quickStatus: [payload: { orderId: number; status: string }];
  closeDebt: [payload: { orderId: number }];
  dragEnd: [];
  dragStart: [payload: { orderId: number; oldStatus: string }];
  toggleExpanded: [orderId: number];
  renameOrder: [payload: { orderId: number; title: string | null }];
}>();

const isDragging = ref(false);
const demoReadOnly = useDemoReadOnly();

let pointerOnControl = false;
const recordDragOrigin = (event: PointerEvent) => {
  pointerOnControl = event.target instanceof Element && Boolean(event.target.closest('a, button, input, form'));
};
const onDragStart = (event: DragEvent) => {
  if (props.draggableDisabled || pointerOnControl || event.target !== event.currentTarget) { event.preventDefault(); return; }
  event.dataTransfer?.setData('text/plain', String(props.order.id));
  isDragging.value = true;
  emit('dragStart', { orderId: props.order.id, oldStatus: getOrderBoardColumn(props.order) });
};

const onDragEnd = () => {
  emit('dragEnd');
  window.setTimeout(() => {
    isDragging.value = false;
  }, 0);
};

const onCardClick = () => {
  if (isDragging.value) return;
  emit('toggleExpanded', props.order.id);
};

const customerName = computed(() => compactLegalName(props.order.customer?.full_legal_name || props.order.customer?.name || `Заказ #${props.order.id}`));
const hasCustomTitle = computed(() => Boolean(props.order.title?.trim()));
const objectLine = computed(() => {
  const parts: string[] = [];
  if (hasCustomTitle.value) parts.push(customerName.value);
  if (props.order.delivery_address) parts.push(props.order.delivery_address);
  return parts.join(' · ');
});
const compactLabels = computed(() => props.order.manager_labels?.slice(0, 2) ?? []);
const hiddenLabelsCount = computed(() => Math.max((props.order.manager_labels?.length ?? 0) - compactLabels.value.length, 0));
const boardColumn = computed(() => getOrderBoardColumn(props.order));
const badgeColumn = computed(() => {
  if (props.order.status === 'negotiation') return getOrderNegotiationStatus(props.order);
  if (props.order.status === 'execution') return getOrderExecutionStatus(props.order);
  return boardColumn.value;
});
const boardLabel = computed(() => {
  if (props.order.status === 'negotiation') return getOrderNegotiationLabel(props.order);
  if (props.order.status === 'execution') return getOrderExecutionLabel(props.order);
  return getOrderBoardLabel(props.order);
});
const fallbackBoardTone = {
  column: 'border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800',
  badge: 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200',
  text: 'text-slate-700 dark:text-slate-200',
};
const boardTone = computed(() => BOARD_COLUMN_TONE_CLASSES[badgeColumn.value] ?? fallbackBoardTone);
const boardBadgeClass = computed(() => boardTone.value.badge);
const boardTextClass = computed(() => boardTone.value.text);
const cardAccentClass = computed(() => BOARD_CARD_ACCENT_CLASSES[badgeColumn.value] || BOARD_CARD_ACCENT_CLASSES.negotiation);
const statusAge = computed(() => {
  const sourceDate = props.order.status === 'negotiation'
    ? props.order.negotiation_status_changed_at || props.order.status_changed_at || props.order.updated_at || props.order.created_at
    : props.order.status === 'execution'
      ? props.order.execution_status_changed_at || props.order.status_changed_at || props.order.updated_at || props.order.created_at
    : props.order.status_changed_at || props.order.updated_at || props.order.created_at;
  return formatRelativeAge(sourceDate);
});
const dateSummary = computed(() => {
  if (isOverdue(props.order)) return { label: 'Касание', value: 'просрочено', className: 'text-red-600 dark:text-red-300' };
  if (props.order.next_followup_date) return { label: 'Касание', value: formatDate(props.order.next_followup_date), className: 'text-gray-600 dark:text-slate-300' };
  if (props.order.measurement_date) return { label: 'Замер', value: formatDate(props.order.measurement_date), className: 'text-gray-600 dark:text-slate-300' };
  if (props.order.installation_date) return { label: 'Работы', value: formatDate(props.order.installation_date), className: 'text-gray-600 dark:text-slate-300' };
  return null;
});
const statusFlags = computed(() => [
  props.order.needs_attention ? { label: 'Внимание', className: 'bg-red-100 text-red-700 dark:bg-red-500/15 dark:text-red-300' } : null,
  props.order.awaiting_measurement ? { label: 'Замер', className: 'bg-blue-100 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300' } : null,
  props.order.auto_execution_on_payment ? { label: 'Авто после оплаты', className: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300' } : null,
  props.order.auto_close_on_payment ? { label: 'Авто закрытие', className: 'bg-green-100 text-green-700 dark:bg-green-500/15 dark:text-green-300' } : null,
  props.order.execution_without_payment ? { label: 'Без оплаты', className: 'bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300' } : null,
].filter(Boolean) as { label: string; className: string }[]);
const hasComment = computed(() => Boolean(props.order.comment?.trim()));
const paymentSummary = computed(() => {
  const balance = Number(props.order.balance_due || 0);
  if (balance > 0) {
    return { label: 'Остаток:', amount: balance, className: 'text-amber-800 dark:text-amber-300' };
  }
  if (props.order.total_amount > 0) {
    return { label: 'Оплачено', amount: null, className: 'text-emerald-700 dark:text-emerald-300' };
  }
  return { label: 'Без суммы', amount: null, className: 'text-gray-500 dark:text-slate-400' };
});
</script>

<template>
  <article
    class="group cursor-pointer rounded-2xl border p-3 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md"
    :class="[
      expanded ? 'border-brand-300 bg-white ring-2 ring-brand-500/20 dark:border-brand-500 dark:bg-slate-800' : cardAccentClass,
      isOverdue(order) ? 'ring-2 ring-red-500/60' : '',
    ]"
    :draggable="!draggableDisabled"
    :aria-busy="pending"
    @click="onCardClick"
    @pointerdown.capture="recordDragOrigin"
    @dragstart="onDragStart"
    @dragend="onDragEnd"
  >
    <header class="space-y-1.5">
      <div class="flex min-w-0 items-center justify-between gap-2">
        <a :href="orderLinkUrl(order.id)" :aria-label="`Открыть заказ №${order.id}`" class="-ml-1 shrink-0 rounded-r-full bg-white/80 px-2 py-0.5 text-[10px] font-bold text-slate-500 hover:underline dark:bg-slate-900/40 dark:text-slate-400" @click="handleOrderLinkClick($event, () => emit('open', order.id))">№{{ order.id }}</a>
        <span class="-mr-1 max-w-[70%] truncate rounded-l-full px-2 py-0.5 text-[10px] font-semibold" :class="boardBadgeClass">{{ boardLabel }}</span>
      </div>
      <div class="flex min-w-0 items-start gap-1">
        <div class="min-w-0 flex-1">
          <OrderTitleEditor :disabled="draggableDisabled"
            class="min-w-0"
            :order-id="order.id"
            :title="order.title"
            :fallback-title="customerName"
            text-class="text-[15px] leading-5"
            multiline
            @open="emit('open', $event)"
            @rename="(payload) => emit('renameOrder', payload)"
          />
          <p v-if="objectLine" class="mt-1 line-clamp-2 text-xs leading-4 text-gray-500 dark:text-slate-400">{{ objectLine }}</p>
        </div>
        <div class="relative flex shrink-0 items-center gap-0.5">
          <OrderCardActionsMenu :disabled="draggableDisabled"
            :order="order"
            @cancel-order="(payload) => emit('cancelOrder', payload)"
            @quick-status="(payload) => emit('quickStatus', payload)"
          />
          <button
            type="button"
            class="grid size-9 place-items-center rounded-lg text-slate-500 transition hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-slate-700 dark:hover:text-white"
            :aria-expanded="expanded"
            :title="expanded ? 'Свернуть подробности' : 'Показать подробности на доске'"
            :aria-label="expanded ? 'Свернуть заказ' : 'Раскрыть заказ'"
            @click.stop="emit('toggleExpanded', order.id)"
          >
            <ChevronUp v-if="expanded" aria-hidden="true" class="h-4 w-4" />
            <ChevronDown v-else aria-hidden="true" class="h-4 w-4" />
          </button>
        </div>
      </div>
      <OrderResponsibleBadge class="mt-1" :person="order.responsible_person" interactive @open="emit('open', order.id)" />
    </header>

    <div v-if="compactLabels.length || hiddenLabelsCount" class="mt-2 flex flex-wrap gap-1">
      <span
        v-for="label in compactLabels"
        :key="label"
        class="rounded-full border border-brand-200 bg-brand-50 px-2 py-0.5 text-[10px] font-semibold text-brand-800 dark:border-brand-500/30 dark:bg-brand-500/10 dark:text-brand-200"
      >
        {{ label }}
      </span>
      <span v-if="hiddenLabelsCount" class="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] font-semibold text-gray-600 dark:bg-slate-700 dark:text-slate-300">+{{ hiddenLabelsCount }}</span>
    </div>

    <div class="mt-2 flex flex-wrap items-center gap-1.5">
      <span
        v-for="flag in statusFlags"
        :key="flag.label"
        class="rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide"
        :class="flag.className"
      >
        {{ flag.label }}
      </span>
      <span class="text-[11px] font-medium" :class="boardTextClass">В статусе: {{ statusAge }}</span>
      <span v-if="dateSummary" class="text-[11px] font-medium" :class="dateSummary.className">{{ dateSummary.label }}: {{ dateSummary.value }}</span>
      <span class="text-[11px] font-semibold" :class="paymentSummary.className">{{ paymentSummary.label }} <OrderMoney v-if="paymentSummary.amount !== null" :value="paymentSummary.amount" /></span>
    </div>

    <Transition name="fade">
      <section v-if="expanded" class="mt-3 border-t border-gray-100 pt-3 dark:border-slate-700">
        <div class="space-y-2 text-xs text-gray-600 dark:text-slate-300">
          <p v-if="order.delivery_address"><span class="font-semibold text-gray-800 dark:text-white">Объект:</span> {{ order.delivery_address }}</p>
          <p v-if="order.customer?.phone"><span class="font-semibold text-gray-800 dark:text-white">Телефон:</span> {{ formatPhone(order.customer.phone) }}</p>
          <p v-if="order.customer?.inn"><span class="font-semibold text-gray-800 dark:text-white">УНП:</span> {{ order.customer.inn }}</p>
          <p v-if="hasComment" class="max-h-20 overflow-hidden"><span class="font-semibold text-gray-800 dark:text-white">Комментарий:</span> {{ order.comment }}</p>
        </div>

        <div class="mt-3 grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
          <p class="rounded-xl bg-gray-50 px-2 py-1.5 text-gray-700 dark:bg-slate-900/40 dark:text-slate-300">Сумма: <span class="font-semibold"><OrderMoney :value="order.total_amount" /></span></p>
          <p v-if="!demoReadOnly" class="rounded-xl bg-gray-50 px-2 py-1.5 text-gray-700 dark:bg-slate-900/40 dark:text-slate-300">Маржа: <span class="font-semibold"><OrderMoney :value="order.margin" /></span></p>
          <p v-if="order.next_followup_date" class="rounded-xl bg-gray-50 px-2 py-1.5 text-gray-700 dark:bg-slate-900/40 dark:text-slate-300">Касание: <span class="font-semibold">{{ formatDate(order.next_followup_date) }}</span></p>
          <p v-if="order.measurement_date" class="rounded-xl bg-gray-50 px-2 py-1.5 text-gray-700 dark:bg-slate-900/40 dark:text-slate-300">Замер: <span class="font-semibold">{{ formatDate(order.measurement_date) }}</span></p>
          <p v-if="order.installation_date" class="rounded-xl bg-gray-50 px-2 py-1.5 text-gray-700 dark:bg-slate-900/40 dark:text-slate-300">Работы: <span class="font-semibold">{{ formatDate(order.installation_date) }}</span></p>
        </div>

        <div v-if="order.manager_labels?.length" class="mt-3 flex flex-wrap gap-1">
          <span
            v-for="label in order.manager_labels"
            :key="label"
            class="rounded-full border border-brand-200 bg-brand-50 px-2 py-0.5 text-[10px] font-semibold text-brand-800 dark:border-brand-500/30 dark:bg-brand-500/10 dark:text-brand-200"
          >
            {{ label }}
          </span>
        </div>

        <footer class="mt-3 flex flex-wrap gap-2">
          <a :href="orderLinkUrl(order.id)" class="btn-mini-outline inline-flex items-center gap-1" @click="handleOrderLinkClick($event, () => emit('open', order.id))">
            <ArrowRight aria-hidden="true" class="h-3.5 w-3.5" />
            Открыть заказ
          </a>
        </footer>
      </section>
    </Transition>
    <button v-if="order.status !== 'closed' && !demoReadOnly" type="button" class="mt-2 min-h-9 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-brand-700 disabled:opacity-50 dark:border-slate-600 dark:text-brand-300" :disabled="draggableDisabled" @click.stop="emit('waiting', order.id)"><span v-if="pending" class="mr-1 inline-block animate-spin" aria-hidden="true">◌</span>{{ order.is_on_hold ? 'Вернуть в работу' : 'В ожидание' }}<span v-if="pending" class="sr-only" role="status"> · Сохранение…</span></button>
  </article>
</template>
