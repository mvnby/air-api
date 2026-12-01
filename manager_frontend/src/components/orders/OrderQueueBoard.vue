<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import type { ManagerOrderBoardPage } from '../../client';
import type { Segment } from '../../api';
import { ChevronDown, Folder } from 'lucide-vue-next';
import { handleOrderLinkClick, orderLinkUrl, type OrderBoardState } from '../../services/order-navigation';
import { useOrderColumnSwipe } from '../../composables/useOrderColumnSwipe';
import { useOrderBoardDrag, useSharedOrderBoardDrag } from '../../composables/useOrderBoardDrag';
import OrderDropTargets from './OrderDropTargets.vue';
import { waitingDescription } from '../../services/order-waiting';
import { orderQueueLabel } from '../../services/order-board';
import { formatDate, formatMoney, formatOrderCount, getOrderSegment } from './order-utils';
import OrdersListTable from './OrdersListTable.vue';
import { promptDialog } from '../../services/ui-feedback';
import OrderCardB2B from './OrderCardB2B.vue';
import OrderCardB2C from './OrderCardB2C.vue';

const props = defineProps<{
  phases: Record<string, string>; pages: Record<string, ManagerOrderBoardPage>; columns: string[];
  busy: Record<string, boolean>; errors: Record<string, string>;
  disabled?: boolean; stale?: boolean;
  listMode?: boolean; sort?: string; selectedOrderIds?: number[]; customerAliases?: Record<number, string>;
  segment: Segment; movingOrderIds: number[]; compact: boolean; showQueue: boolean;
}>();
const emit = defineEmits<{
  'update:segment': [segment: Segment];
  'update:sort': [sort: string]; toggleSelect: [payload: { orderId: number; selected: boolean }];
  toggleSelectMany: [payload: { orderIds: number[]; selected: boolean }];
  renameCustomer: [payload: { customerId: number; alias: string | null }];
  waiting: [orderId: number]; interact: [];
  open: [id: number]; generate: [payload: { orderId: number; docType: string }];
  move: [payload: { orderId: number; oldStatus: string; newStatus: string }];
  cancelOrder: [payload: { orderId: number }]; closeDebt: [payload: { orderId: number }];
  renameOrder: [payload: { orderId: number; title: string | null }];
  more: [column: string, group?: string];
}>();
const expanded = ref<string[]>([]);
const expandedOrder = ref<number | null>(null);
const mobileColumn = ref('negotiation');
const workspace = ref<HTMLElement | null>(null);
const mobileScrollTops = ref<Record<string, number>>({});
const renameGroup = async (id: number, name: string) => {
  const alias = await promptDialog({ title: 'Название группы', inputLabel: 'Локальное название', initialValue: props.customerAliases?.[id] || name });
  if (alias !== null) emit('renameCustomer', { customerId: id, alias: alias.trim() || null });
};
const labels: Record<string, string> = { negotiation: 'Переговоры', execution: 'Работы', '': 'Заказы' };
const sharedDrag = useSharedOrderBoardDrag();
const drag = sharedDrag || useOrderBoardDrag({
  context: () => JSON.stringify([props.columns, props.phases, props.segment, props.compact, props.listMode]),
  disabled: () => Boolean(props.disabled), pending: () => props.movingOrderIds,
  find: id => Object.values(props.pages).flatMap(page => page.items || []).find(order => order.id === id), phases: () => props.phases,
});
const isBoard = computed(() => props.columns.length > 1);
const touchColumns = () => window.innerWidth < 768 && isBoard.value && !props.listMode && !props.compact;
const selectColumn = async (column: string, focus = false) => {
  if (column === mobileColumn.value || !props.columns.includes(column)) return;
  const pageTop = window.scrollY;
  mobileScrollTops.value[mobileColumn.value] = pageTop;
  mobileColumn.value = column;
  emit('interact');
  await nextTick();
  if (window.innerWidth < 768) {
    const style = getComputedStyle(workspace.value?.closest('main') || document.documentElement);
    const header = Number.parseFloat(style.getPropertyValue('--kitlane-sticky-header-height') || style.getPropertyValue('--kitlane-header-height')) || 72;
    const boardTop = Math.max(0, (workspace.value?.getBoundingClientRect().top || 0) + window.scrollY - header);
    window.scrollTo(0, mobileScrollTops.value[column] ?? Math.min(pageTop, boardTop));
  }
  if (focus) workspace.value?.querySelector<HTMLButtonElement>(`#order-column-tab-${column}`)?.focus({ preventScroll: true });
};
const stepColumn = (direction: number, focus = false) => {
  const index = Math.max(0, Math.min(props.columns.length - 1, props.columns.indexOf(mobileColumn.value) + direction));
  void selectColumn(props.columns[index]!, focus);
};
const columnKey = (event: KeyboardEvent) => {
  if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') { event.preventDefault(); stepColumn(event.key === 'ArrowRight' ? 1 : -1, true); }
  else if (event.key === 'Home' || event.key === 'End') { event.preventDefault(); void selectColumn(props.columns[event.key === 'Home' ? 0 : props.columns.length - 1]!, true); }
};
const swipe = useOrderColumnSwipe(touchColumns, direction => stepColumn(direction));
const toggle = (column: string, key: string) => {
  const id = `${column}/${key}`;
  if (expanded.value.includes(id)) expanded.value = expanded.value.filter(value => value !== id);
  else { expanded.value.push(id); if (!props.pages[id]) emit('more', column, key); }
};
const drop = (target: string) => { const payload = drag.drop(target); if (payload) emit('move', payload); };
defineExpose({
  captureState: (): OrderBoardState => ({ expandedOrderId: expandedOrder.value, expandedGroupIds: [...expanded.value], columnFilters: { ...props.phases }, scrollLeft: 0,
    mobileScrollTops: { ...mobileScrollTops.value, ...(window.innerWidth < 768 ? { [mobileColumn.value]: window.scrollY } : {}) },
    loadedPages: Object.fromEntries(Object.entries(props.pages).map(([key, value]) => [key, value.page])), mobileColumn: mobileColumn.value }),
  restoreState: async (state: OrderBoardState) => {
    expandedOrder.value = state.expandedOrderId;
    expanded.value = [...state.expandedGroupIds];
    mobileColumn.value = state.mobileColumn || 'negotiation';
    mobileScrollTops.value = { ...state.mobileScrollTops };
    await nextTick();
  },
});
</script>

<template>
  <div ref="workspace" class="queue-workspace" :class="{ 'touch-columns': isBoard && !listMode && !compact }" @pointerdown="swipe.down" @pointermove="swipe.move" @pointerup="swipe.up" @pointercancel="swipe.cancel" @click.capture="swipe.click">
    <label v-if="listMode && Object.values(pages).some(page => page.groups?.length)" class="mb-2 text-sm">Сортировка
      <select :value="sort" aria-label="Сортировка заказов" class="rounded border bg-white p-2 dark:bg-slate-800" @change="emit('update:sort', ($event.target as HTMLSelectElement).value)"><option value="created_at_desc">Сначала новые</option><option value="created_at_asc">Сначала старые</option><option value="followup_asc">Ближайший контакт</option><option value="margin_desc">По марже</option></select>
    </label>
    <nav v-if="isBoard" data-column-swipe-zone class="mobile-column-tabs" role="tablist" aria-label="Колонки заказов">
      <button v-for="column in columns" :id="`order-column-tab-${column}`" :key="column" type="button" role="tab" :aria-controls="`order-column-panel-${column}`" :aria-selected="mobileColumn === column" :tabindex="mobileColumn === column ? 0 : -1" class="min-h-8 shrink-0 rounded-lg px-3 text-sm font-semibold" :class="mobileColumn === column ? 'bg-brand-600 text-white' : 'text-slate-600 dark:text-slate-300'" @click="selectColumn(column)" @keydown="columnKey">
        {{ labels[column] }} <span v-if="pages[column] && !stale" class="tabular-nums">{{ pages[column].total_orders }}</span>
      </button>
      <span class="column-swipe-hint min-w-8 flex-1 self-stretch text-center text-lg text-slate-400" aria-hidden="true" title="Смахните по свободной части шапки">↔</span>
    </nav>
    <OrderDropTargets v-if="!sharedDrag" :drag="drag" @move="emit('move', $event)" />
    <div class="queue-columns" :class="{ 'queue-columns-board': isBoard }">
      <section v-for="column in columns" :key="column" :id="`order-column-panel-${column}`" :role="isBoard ? 'tabpanel' : undefined" :aria-labelledby="isBoard ? `order-column-tab-${column}` : undefined" class="queue-column rounded-xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-800"
        :class="{ 'mobile-inactive': isBoard && mobileColumn !== column, 'is-drop-target': drag.hover.value === column }" :data-drop-column="column || undefined" :data-drop-active="drag.hover.value === column" :data-drop-allowed="drag.allowed(column)"
        @dragenter="drag.enter($event, column)" @dragover="drag.over($event, column)" @dragleave="drag.leave($event, column)" @drop.prevent="drop(column)">
        <header class="queue-column-heading flex flex-wrap items-center justify-between gap-2 border-b px-3 py-2 font-semibold dark:border-slate-700">
          <h2><span v-if="drag.hover.value === column" class="mr-1" aria-hidden="true">↓</span>{{ drag.hover.value === column ? `Перенести в ${column === 'execution' ? 'работы' : 'переговоры'}` : labels[column] }} <span v-if="pages[column] && !stale" class="text-sm tabular-nums">{{ pages[column].total_orders }}</span></h2>
        </header>
        <div class="queue-scroll space-y-3 p-2 md:p-3">
          <div v-if="errors[column]" role="alert" class="text-red-700">{{ errors[column] }} <button v-if="!pages[column]" type="button" class="rounded border px-3 py-2" @click="emit('more', column)">Повторить</button></div>
          <p v-if="!pages[column] && busy[column]" role="status">Загрузка…</p>
          <template v-if="pages[column]">
            <template v-for="group in pages[column].groups" :key="`${column}/${group.key}`">
              <template v-if="group.count === 1 && pages[column].items?.some(order => order.id === group.order_id)">
                <OrdersListTable v-if="listMode" :items="(pages[column].items || []).filter(order => order.id === group.order_id).map(order => ({ type: 'order' as const, order }))" :segment="segment" :sort="sort" :selected-order-ids="selectedOrderIds" :show-queue="showQueue" :pending-order-ids="movingOrderIds" :disabled="disabled" @open="emit('open', $event)" @generate="emit('generate', $event)" @rename-order="emit('renameOrder', $event)" @update:sort="emit('update:sort', $event)" @toggle-select="emit('toggleSelect', $event)" />
                <template v-for="order in listMode ? [] : (pages[column].items || []).filter(order => order.id === group.order_id)" :key="order.id">
                  <component :is="getOrderSegment(order) === 'b2b' ? OrderCardB2B : OrderCardB2C" :order="order" :expanded="expandedOrder === order.id" :draggable-disabled="disabled || movingOrderIds.includes(order.id)" :pending="movingOrderIds.includes(order.id)"
                    @open="emit('open', $event)" @toggle-expanded="expandedOrder = expandedOrder === $event ? null : $event" @generate="emit('generate', $event)" @quick-status="emit('move', { orderId: $event.orderId, oldStatus: order.status, newStatus: $event.status })" @cancel-order="emit('cancelOrder', $event)" @close-debt="emit('closeDebt', $event)" @rename-order="emit('renameOrder', $event)" @drag-start="drag.start($event)" @drag-end="drag.cancel" @waiting="emit('waiting', $event)" />
                  <p v-if="order.is_on_hold && order.status !== 'closed'" class="text-xs text-amber-800 dark:text-amber-300">Ожидание: {{ waitingDescription(order) }}<template v-if="order.installation_date"> · Выезд {{ formatDate(order.installation_date) }}</template></p>
                </template>
              </template>
            <article v-else class="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-600 dark:bg-slate-900">
              <button type="button" class="w-full text-left" :aria-expanded="expanded.includes(`${column}/${group.key}`)" @click="toggle(column, group.key)">
                <span class="flex items-center gap-2">
                  <Folder aria-hidden="true" class="size-4 shrink-0 text-brand-600 dark:text-brand-300" />
                  <strong class="min-w-0 flex-1 break-words">{{ group.customer_id && customerAliases?.[group.customer_id] || group.customer_name }}</strong>
                  <ChevronDown aria-hidden="true" class="size-4 shrink-0 text-slate-500" :class="{ 'rotate-180': expanded.includes(`${column}/${group.key}`) }" />
                </span>
                <span v-if="!stale" class="text-xs">{{ formatOrderCount(group.count) }} · Сумма {{ formatMoney(group.total_amount) }} · Остаток {{ formatMoney(group.balance_due) }}<template v-if="group.margin != null"> · Маржа {{ formatMoney(group.margin) }}</template></span>
                <span class="mt-1 block text-xs text-brand-700 dark:text-brand-300">{{ expanded.includes(`${column}/${group.key}`) ? 'Свернуть' : 'Показать заказы' }}</span>
              </button>
              <button v-if="group.customer_id" type="button" class="mt-1 text-xs text-slate-500 underline" @click="renameGroup(group.customer_id, group.customer_name)">Переименовать группу</button>
              <div v-if="expanded.includes(`${column}/${group.key}`)" class="mt-3 space-y-2">
                <OrdersListTable v-if="listMode && pages[`${column}/${group.key}`]?.items?.length" :items="(pages[`${column}/${group.key}`]?.items || []).map(order => ({ type: 'order' as const, order }))" :segment="segment" :sort="sort" :selected-order-ids="selectedOrderIds" :show-queue="showQueue" :pending-order-ids="movingOrderIds" :disabled="disabled" @open="emit('open', $event)" @generate="emit('generate', $event)" @rename-order="emit('renameOrder', $event)" @update:sort="emit('update:sort', $event)" @toggle-select="emit('toggleSelect', $event)" @toggle-select-many="emit('toggleSelectMany', $event)" />
                <div v-for="order in listMode ? [] : pages[`${column}/${group.key}`]?.items || []" :key="order.id">
                  <label v-if="listMode" class="flex items-center gap-2 text-xs"><input type="checkbox" :aria-label="`Выбрать заказ ${order.id}`" :checked="selectedOrderIds?.includes(order.id)" @change="emit('toggleSelect', { orderId: order.id, selected: ($event.target as HTMLInputElement).checked })" /> #{{ order.id }}</label>
                  <p v-if="showQueue" class="text-xs text-slate-500">{{ orderQueueLabel(order) }}</p>
                  <component :is="getOrderSegment(order) === 'b2b' ? OrderCardB2B : OrderCardB2C" :order="order" :expanded="expandedOrder === order.id" :draggable-disabled="disabled || movingOrderIds.includes(order.id)" :pending="movingOrderIds.includes(order.id)"
                    @open="emit('open', $event)" @toggle-expanded="expandedOrder = expandedOrder === $event ? null : $event" @generate="emit('generate', $event)" @quick-status="emit('move', { orderId: $event.orderId, oldStatus: order.status, newStatus: $event.status })" @cancel-order="emit('cancelOrder', $event)" @close-debt="emit('closeDebt', $event)" @rename-order="emit('renameOrder', $event)" @drag-start="drag.start($event)" @drag-end="drag.cancel" @waiting="emit('waiting', $event)" />
                  <p v-if="order.is_on_hold && order.status !== 'closed'" class="mt-1 text-xs text-amber-800 dark:text-amber-300">Ожидание: {{ waitingDescription(order) }}<template v-if="order.installation_date"> · Выезд {{ formatDate(order.installation_date) }}</template></p>
                </div>
                <p v-if="errors[`${column}/${group.key}`]" role="alert" class="text-sm text-red-700">{{ errors[`${column}/${group.key}`] }}</p>
                <p v-if="!stale" class="text-xs text-slate-500">Загружено {{ pages[`${column}/${group.key}`]?.items?.length || 0 }} из {{ group.count }}. Итоги выше — по всей группе.</p>
                <button v-if="!pages[`${column}/${group.key}`] || pages[`${column}/${group.key}`]?.has_more" type="button" class="rounded border px-3 py-2 text-sm" :disabled="busy[`${column}/${group.key}`]" @click="emit('more', column, group.key)">{{ busy[`${column}/${group.key}`] ? 'Загрузка…' : errors[`${column}/${group.key}`] ? 'Повторить' : 'Ещё заказы' }}</button>
              </div>
            </article>
            </template>
            <OrdersListTable v-if="listMode && !compact && !pages[column].groups?.length && pages[column].items?.length" :items="(pages[column].items || []).map(order => ({ type: 'order' as const, order }))" :segment="segment" :sort="sort" :selected-order-ids="selectedOrderIds" :show-queue="showQueue" :pending-order-ids="movingOrderIds" :disabled="disabled" @open="emit('open', $event)" @generate="emit('generate', $event)" @rename-order="emit('renameOrder', $event)" @update:sort="emit('update:sort', $event)" @toggle-select="emit('toggleSelect', $event)" @toggle-select-many="emit('toggleSelectMany', $event)" />
            <div v-for="order in pages[column].groups?.length || listMode && !compact ? [] : pages[column].items" :key="order.id">
              <label v-if="listMode" class="flex items-center gap-2 text-xs"><input type="checkbox" :aria-label="`Выбрать заказ ${order.id}`" :checked="selectedOrderIds?.includes(order.id)" @change="emit('toggleSelect', { orderId: order.id, selected: ($event.target as HTMLInputElement).checked })" /> Выбрать</label>
              <p v-if="showQueue" class="mb-1 text-xs text-slate-500">{{ orderQueueLabel(order) }}</p>
              <a v-if="compact || order.status === 'closed'" :href="orderLinkUrl(order.id)" class="flex w-full flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border p-3 text-left text-sm hover:bg-slate-50 dark:border-slate-600 dark:hover:bg-slate-700" @click="handleOrderLinkClick($event, () => emit('open', order.id))">
                <strong class="min-w-0 flex-1 break-words">#{{ order.id }} · {{ order.title || order.customer?.name || 'Без названия' }}</strong>
                <span>{{ order.closing_result === 'won' ? 'Успех' : order.closing_result === 'lost' ? 'Отказ' : 'Результат не указан' }}</span>
                <span>{{ order.closed_at ? formatDate(order.closed_at) : 'Дата закрытия не указана' }}</span>
                <span>{{ formatMoney(order.total_amount) }}</span>
              </a>
              <template v-else>
                <component :is="getOrderSegment(order) === 'b2b' ? OrderCardB2B : OrderCardB2C" :order="order" :expanded="expandedOrder === order.id" :draggable-disabled="disabled || movingOrderIds.includes(order.id)" :pending="movingOrderIds.includes(order.id)"
                  @open="emit('open', $event)" @toggle-expanded="expandedOrder = expandedOrder === $event ? null : $event" @generate="emit('generate', $event)" @quick-status="emit('move', { orderId: $event.orderId, oldStatus: order.status, newStatus: $event.status })" @cancel-order="emit('cancelOrder', $event)" @close-debt="emit('closeDebt', $event)" @rename-order="emit('renameOrder', $event)" @drag-start="drag.start($event)" @drag-end="drag.cancel" @waiting="emit('waiting', $event)" />
                <p v-if="order.is_on_hold && order.status !== 'closed'" class="mt-1 text-xs text-amber-800 dark:text-amber-300">Ожидание: {{ waitingDescription(order) }}<template v-if="order.installation_date"> · Выезд {{ formatDate(order.installation_date) }}</template></p>
              </template>
            </div>
            <div v-if="pages[column].total === 0 && !busy[column] && !errors[column] && !stale" class="space-y-2 py-6 text-center text-sm text-slate-600 dark:text-slate-300">
              <p>Заказов не найдено.<template v-if="segment !== 'all'"> {{ segment === 'b2c' ? 'Выбраны только частные клиенты.' : 'Выбраны только юридические лица.' }}</template></p>
              <button
                v-if="segment !== 'all'"
                type="button"
                class="min-h-9 rounded-lg border border-slate-300 px-3 py-1.5 font-semibold text-brand-700 hover:bg-brand-50 dark:border-slate-600 dark:text-brand-300 dark:hover:bg-slate-700"
                @click="emit('update:segment', 'all')"
              >Показать все типы клиентов</button>
            </div>
            <button v-if="pages[column]?.has_more" type="button" class="w-full rounded-lg border px-3 py-2 text-sm" :disabled="busy[column]" @click="emit('more', column)">{{ busy[column] ? 'Загрузка…' : errors[column] ? 'Повторить загрузку' : 'Показать ещё' }}</button>
          </template>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.queue-workspace { min-width:0; }
.queue-columns { display:flex; align-items:flex-start; gap:0.75rem; }
.queue-column { flex:1; min-width:0; }
.queue-column-heading { position:sticky; top:var(--kitlane-sticky-header-height, var(--kitlane-header-height)); z-index:10; background:var(--kitlane-surface); border-radius:0.75rem 0.75rem 0 0; }
.queue-scroll { position:relative; }
.queue-column.is-drop-target { outline:3px solid #2563eb; outline-offset:2px; border-color:#1d4ed8; background:#dbeafe; }
.queue-column.is-drop-target .queue-column-heading { color:#1e3a8a; background:#bfdbfe; }
.queue-column.is-drop-target .queue-scroll { background:rgb(219 234 254 / 0.5); }
.dark .queue-column.is-drop-target { border-color:#60a5fa; background:#172554; }
.dark .queue-column.is-drop-target .queue-column-heading { color:#dbeafe; background:#1e40af; }
.mobile-column-tabs { display:none; }
@media (max-width:767px) {
  .touch-columns .mobile-column-tabs { touch-action:pan-y pinch-zoom; }
  .mobile-column-tabs { position:sticky; top:var(--kitlane-sticky-header-height, var(--kitlane-header-height)); z-index:15; display:flex; align-items:center; gap:0.25rem; margin-bottom:0.25rem; padding:0.125rem; border-radius:0.75rem; background:var(--kitlane-surface); box-shadow:0 1px 0 var(--kitlane-border); }
  .column-swipe-hint { display:flex; align-items:center; justify-content:center; }
  .mobile-inactive { display:none; }
  .queue-column { width:100%; }
  .queue-columns-board .queue-column-heading { display:none; }
}
</style>
