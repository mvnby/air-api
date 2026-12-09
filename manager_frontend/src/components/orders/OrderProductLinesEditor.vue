<script setup lang="ts">
import ProductSearchMiniCard from '../products/ProductSearchMiniCard.vue';
import OrderMoney from './OrderMoney.vue';
import OrderLineEditorActions from './OrderLineEditorActions.vue';
import { Pencil, Trash2, X } from 'lucide-vue-next';
import { useMediaQuery } from '@vueuse/core';
import LineFormattedText from './LineFormattedText.vue';
import { computed, nextTick, onScopeDispose, ref, shallowRef, watch } from 'vue';
import { beginLineEdit, cancelLineEdit, commitLineEdit, focusInvalidLineEditor, focusLineEditor, hasLineEdits, lineErrors, lineKey } from './order-line-drafts';
import type { ProductLine, ProductOption } from './order-editor-types';
import { formatMoney, toIntegerMoney } from './order-utils';
import { MANAGER_CAPABILITY, hasManagerCapability } from '../../manager-capabilities';
import { managerSession } from '../../services/manager-session';
import { useDemoReadOnly } from '../../services/manager-demo';

type SupplyBadge = { label: string; requestId: number; status: string } | null;
type ProductEditField = 'price' | 'quantity' | 'client_description';

const props = defineProps<{
  productOptions: ProductOption[];
  productLookupById: Record<number, ProductOption>;
  productLookupLoading: boolean;
  activeSuggestionIndex: number | null;
  supplyActionLoadingLineId: number | null;
  productsError?: string;
  catalogAvailable?: boolean;
  catalogOpening?: boolean;
  catalogNeedsSave?: boolean;
  compact?: boolean;
  hideActions?: boolean;
  showCosts?: boolean;
  supplyBadgeForLine: (line: ProductLine) => SupplyBadge;
}>();

const emit = defineEmits<{
  focus: [index: number];
  input: [index: number, previewQuery?: string];
  stopSearch: [index: number];
  blur: [index: number];
  select: [payload: { index: number; option: ProductOption }];
  open: [index: number];
  remove: [index: number];
  add: [];
  catalog: [];
  fillDescription: [index: number];
  supply: [payload: { line: ProductLine; intent: 'order' | 'reserve' }];
}>();

const lines = defineModel<ProductLine[]>('lines', { required: true });
const searchInStock = defineModel<boolean>('searchInStock', { required: true });
const canManagePlatform = computed(() => hasManagerCapability(
  managerSession.auth.value,
  MANAGER_CAPABILITY.platformManage,
));
const demoReadOnly = useDemoReadOnly();
const editingLine = ref<ProductLine | null>(null);
const rows = new Map<number, HTMLElement>();
const touched = ref<Record<number, string[]>>({});
const revealedCostRows = ref(new Set<number>());
const errorsFor = (line: ProductLine): Record<string, string> => ({ ...lineErrors(line, line.product_query, true),
  ...((line.client_description?.length || 0) > 2000 ? { description: 'Не более 2000 символов' } : {}) });
const touch = (line: ProductLine, field: string) => {
  const key = lineKey(line);
  touched.value[key] = [...(touched.value[key] || []), field];
};
const fieldError = (line: ProductLine, field: string) => touched.value[lineKey(line)]?.includes(field) ? errorsFor(line)[field] : '';
const errorSummary = (line: ProductLine) => !props.showCosts && fieldError(line, 'cost')
  ? `Себестоимость: ${fieldError(line, 'cost')}` : '';
const prepareValidation = (line: ProductLine) => {
  // Supplier conversion costs can be fractional. Apply the existing integer
  // payload policy before validating new rows AND restored pending drafts.
  if (typeof line.cost === 'number' && Number.isFinite(line.cost) && line.cost >= 0) {
    const cost = toIntegerMoney(line.cost);
    if (cost !== null && Number.isSafeInteger(cost)) line.cost = cost;
  }
  if (errorsFor(line).cost) revealedCostRows.value = new Set([...revealedCostRows.value, lineKey(line)]);
};
const clearRevealedCost = (line: ProductLine) => {
  const next = new Set(revealedCostRows.value);
  next.delete(lineKey(line));
  revealedCostRows.value = next;
};
const focusEditor = async (line: ProductLine, field?: ProductEditField) => {
  await nextTick();
  focusLineEditor(rows.get(lineKey(line)), field);
};
const focusInvalidEditor = (line: ProductLine) => focusInvalidLineEditor(rows.get(lineKey(line)));
const visibleCosts = computed(() => Boolean(props.showCosts && !demoReadOnly.value));

// Promote the already-focused textarea to the top layer; mounting a second
// input or teleporting the live one would lose focus/IME on mobile browsers.
const mobile = useMediaQuery('(max-width: 767px)');
type MobileSearchTarget = {
  line: ProductLine;
  panel: HTMLElement;
  field: HTMLTextAreaElement;
};
type MobileSearch = MobileSearchTarget & {
  scroll: HTMLElement | null;
  scrollTop: number;
  anchorHeight: number;
};
const mobileSearch = shallowRef<MobileSearch | null>(null);
const pendingMobileSearch = shallowRef<MobileSearchTarget | null>(null);
const searchQuery = ref('');
const searchAvailableHeight = ref('');
const searchViewportTop = ref('');
const isMobileSearching = (line: ProductLine) => mobileSearch.value?.line === line;
const isWaitingForSuggestions = (line: ProductLine) => pendingMobileSearch.value?.line === line;
const queryFor = (line: ProductLine) => isMobileSearching(line) || isWaitingForSuggestions(line)
  ? searchQuery.value : line.product_query;
const hasPendingTitle = () => Boolean(pendingMobileSearch.value
  && searchQuery.value !== pendingMobileSearch.value.line.product_query);
const updateSearchViewport = () => {
  const visual = window.visualViewport;
  searchAvailableHeight.value = visual && visual.height > 0 ? `${visual.height}px` : '';
  searchViewportTop.value = visual ? `${visual.offsetTop}px` : '';
};
const trackSearchViewport = (active: boolean) => {
  const method = active ? 'addEventListener' : 'removeEventListener';
  window.visualViewport?.[method]('resize', updateSearchViewport);
  window.visualViewport?.[method]('scroll', updateSearchViewport);
  window[method]('resize', updateSearchViewport);
};

const closeMobileSearch = (choice?: ProductOption | 'manual', returnFocus = true) => {
  const search = mobileSearch.value;
  if (!search) return;
  const index = lines.value.indexOf(search.line);
  const title = searchQuery.value.trim();
  if (index >= 0) {
    if (choice === 'manual' && title) {
      search.line.product_query = title;
      emit('input', index);
    } else if (choice && choice !== 'manual') {
      emit('select', { index, option: choice });
    }
    emit('stopSearch', index);
  }
  trackSearchViewport(false);
  if (search.panel.contains(document.activeElement)) (document.activeElement as HTMLElement).blur();
  search.panel.hidePopover();
  search.panel.removeAttribute('popover');
  // The actual DOM input was reused. Restore its text immediately, even when
  // Vue sees the same model value it held before the overlay opened.
  search.field.value = search.line.product_query;
  mobileSearch.value = null;
  searchQuery.value = '';
  if (returnFocus) {
    search.panel.focus({ preventScroll: true });
    if (search.scroll) search.scroll.scrollTop = search.scrollTop;
    void nextTick(() => {
      if (search.scroll?.isConnected && !mobileSearch.value) search.scroll.scrollTop = search.scrollTop;
    });
  }
};
const clearPendingMobileSearch = (keepTypedTitle: boolean) => {
  const search = pendingMobileSearch.value;
  if (!search) return;
  pendingMobileSearch.value = null;
  const index = lines.value.indexOf(search.line);
  if (index >= 0) {
    if (keepTypedTitle && search.line.product_query !== searchQuery.value) {
      search.line.product_query = searchQuery.value;
      emit('input', index);
    }
    emit('stopSearch', index);
  }
  search.field.value = search.line.product_query;
  searchQuery.value = '';
};

// The shared lookup publishes options only for the current row and request.
// Wait for real matches before opening, and never move a field after focus left it.
watch(() => [props.activeSuggestionIndex, props.productOptions, props.productLookupLoading], () => {
  const target = pendingMobileSearch.value;
  if (!target || mobileSearch.value || !mobile.value || !props.compact
    || target.field !== document.activeElement || !target.field.isConnected
    || searchQuery.value.trim().length < 2 || props.productLookupLoading
    || !props.productOptions.length || props.activeSuggestionIndex == null
    || lines.value[props.activeSuggestionIndex] !== target.line) return;

  const scroll = target.field.closest<HTMLElement>('[data-order-scroll]');
  const anchorHeight = target.panel.getBoundingClientRect().height;
  pendingMobileSearch.value = null;
  mobileSearch.value = { ...target, scroll, scrollTop: scroll?.scrollTop ?? 0, anchorHeight };
  updateSearchViewport();
  trackSearchViewport(true);
  target.panel.setAttribute('popover', 'manual');
  target.panel.showPopover();
}, { flush: 'post' });

const onTitleFocus = (index: number) => {
  if (mobileSearch.value) return;
  emit('focus', index);
};
const onTitleBlur = (line: ProductLine, index: number) => {
  if (isMobileSearching(line)) return;
  if (isWaitingForSuggestions(line)) {
    // Keep typed text local until Apply. Committing on blur would move the
    // action buttons under the finger when catalog/validation hints appear.
    emit('stopSearch', index);
    return;
  }
  touch(line, 'title');
  emit('blur', index);
};
const onTitleInput = (line: ProductLine, index: number, event: Event) => {
  if ((event as InputEvent).isComposing) return;
  const field = event.target as HTMLTextAreaElement;
  const value = field.value;
  const panel = field.closest<HTMLElement>('[data-order-product-search]');
  if (!mobileSearch.value && props.compact && mobile.value && panel && typeof panel.showPopover === 'function'
    && !isWaitingForSuggestions(line) && value !== line.product_query) {
    if (pendingMobileSearch.value) clearPendingMobileSearch(true);
    pendingMobileSearch.value = { line, panel, field };
    searchQuery.value = line.product_query;
  }
  if (isMobileSearching(line) || isWaitingForSuggestions(line)) {
    if (searchQuery.value === value) return;
    searchQuery.value = value;
    emit('input', index, value);
  } else if (value !== line.product_query) {
    line.product_query = value;
    emit('input', index);
  }
};
const selectSuggestion = (line: ProductLine, option: ProductOption) => {
  const index = lines.value.indexOf(line);
  if (index < 0 || !suggestionsFor(index).includes(option)) return;
  if (isMobileSearching(line)) closeMobileSearch(option);
  else emit('select', { index, option });
};
const onSearchKeyDown = (event: KeyboardEvent) => {
  const search = mobileSearch.value;
  if (!search || event.isComposing) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    closeMobileSearch();
  } else if (event.key === 'Tab') {
    const focusable = [...search.panel.querySelectorAll<HTMLElement>('textarea, button:not([disabled])')];
    const current = focusable.indexOf(document.activeElement as HTMLElement);
    if ((!event.shiftKey && current === focusable.length - 1) || (event.shiftKey && current <= 0)) {
      event.preventDefault();
      (event.shiftKey ? focusable[focusable.length - 1] : focusable[0])?.focus();
    }
  } else if (event.key === 'Enter' && event.target === search.field) {
    event.preventDefault();
  }
};
watch(mobile, active => {
  if (!active) {
    closeMobileSearch();
    clearPendingMobileSearch(true);
  }
});
onScopeDispose(() => {
  closeMobileSearch(undefined, false);
  clearPendingMobileSearch(false);
});

watch(
  () => [...lines.value],
  (nextLines, previousLines) => {
    if (mobileSearch.value && !nextLines.includes(mobileSearch.value.line)) closeMobileSearch(undefined, false);
    if (pendingMobileSearch.value && !nextLines.includes(pendingMobileSearch.value.line)) clearPendingMobileSearch(false);
    if (editingLine.value && !nextLines.includes(editingLine.value)) {
      editingLine.value = null;
    }
    if (
      props.compact
      && nextLines.length > previousLines.length
      && nextLines.length === previousLines.length + 1
    ) {
      const appended = nextLines[nextLines.length - 1];
      if (appended && !appended.product_id && !appended.product_query.trim()) {
        appended.editor ||= { original: null };
        editingLine.value = appended;
        void focusEditor(appended);
      }
    }
  },
  { flush: 'sync' },
);

const editLine = (line: ProductLine, field?: ProductEditField) => {
  beginLineEdit(line);
  editingLine.value = line;
  void focusEditor(line, field);
};
const finishEditing = (line: ProductLine) => {
  if (isWaitingForSuggestions(line)) clearPendingMobileSearch(true);
  prepareValidation(line);
  touched.value[lineKey(line)] = ['title', 'quantity', 'price', 'cost', 'description'];
  if (Object.keys(errorsFor(line)).length) { void focusInvalidEditor(line); return; }
  commitLineEdit(line);
  clearRevealedCost(line);
  editingLine.value = null;
};
const cancelEditing = (line: ProductLine) => {
  if (isWaitingForSuggestions(line)) clearPendingMobileSearch(false);
  cancelLineEdit(lines.value, line);
  clearRevealedCost(line);
  editingLine.value = null;
};
const isEditing = (line: ProductLine) => Boolean(line.editor) || editingLine.value === line;
const validateDrafts = () => {
  clearPendingMobileSearch(true);
  const drafts = lines.value.filter(line => line.editor && (line.editor.original || hasLineEdits([line])));
  for (const line of drafts) {
    prepareValidation(line);
    touched.value[lineKey(line)] = ['title', 'quantity', 'price', 'cost', 'description'];
  }
  const invalid = drafts.find(line => Object.keys(errorsFor(line)).length);
  if (invalid) void focusInvalidEditor(invalid);
  return !invalid;
};
const commitDrafts = () => {
  clearPendingMobileSearch(true);
  for (const line of [...lines.value]) {
    if (!line.editor) continue;
    if (!line.editor.original && !hasLineEdits([line])) cancelLineEdit(lines.value, line);
    else commitLineEdit(line);
    clearRevealedCost(line);
  }
  editingLine.value = null;
};
const cancelDrafts = () => {
  closeMobileSearch(undefined, false);
  clearPendingMobileSearch(false);
  for (const line of [...lines.value]) if (line.editor) {
    cancelLineEdit(lines.value, line);
    clearRevealedCost(line);
  }
  editingLine.value = null;
};
const focusDraft = () => {
  const invalid = lines.value.find(line => line.editor && touched.value[lineKey(line)]?.length && Object.keys(errorsFor(line)).length);
  const line = invalid || pendingMobileSearch.value?.line
    || lines.value.find(line => hasLineEdits([line])) || lines.value.find(line => line.editor);
  if (line) void (invalid ? focusInvalidEditor(line) : focusEditor(line));
};
defineExpose({ validateDrafts, commitDrafts, cancelDrafts, focusDraft, hasPendingTitle });

const suggestionsFor = (index: number) => (
  props.activeSuggestionIndex === index ? props.productOptions.slice(0, 10) : []
);
const catalogPrice = (productId: number) => {
  const option = props.productLookupById[productId];
  if (!option || option.catalog_price_known === false) return null;
  return option.price ?? null;
};
const priceAdjustment = (line: ProductLine) => {
  const catalog = Number(catalogPrice(line.product_id));
  const price = Number(line.price);
  if (!Number.isFinite(catalog) || !Number.isFinite(price) || catalog <= 0 || price <= 0) return null;

  const difference = Number((price - catalog).toFixed(2));
  if (difference === 0) return null;

  const amount = Math.abs(difference);
  const percent = Number((amount / catalog * 100).toFixed(1));
  const direction = difference < 0 ? 'discount' : 'markup';
  const description = direction === 'discount' ? 'Скидка' : 'Наценка';
  const percentLabel = `${percent.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`;
  const details = `${description} ${formatMoney(amount)} (${percentLabel}) относительно каталожной цены ${formatMoney(catalog)}`;
  return { direction, description, percentLabel, details };
};
const isPriceDifferent = (line: ProductLine) => {
  const price = catalogPrice(line.product_id);
  return price !== null && Number(line.price) !== Number(price);
};
const productQueryRows = (query: string) => Math.min(5, Math.max(2, Math.ceil(query.length / 36)));
const lineTotal = (line: ProductLine) => Number(line.quantity || 0) * Number(line.price || 0);
</script>

<template>
  <section class="order-lines" :class="compact ? '' : 'mt-2'" aria-label="Товары">
    <div v-if="!hideActions" class="mb-2 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
      <div class="flex flex-wrap items-center gap-3">
        <h4 class="text-md font-semibold text-gray-800" :class="compact ? 'text-sm' : ''">Товары</h4>
        <button v-if="catalogAvailable" type="button" class="rounded-lg border border-brand-200 bg-brand-50 px-3 py-2 text-xs font-semibold text-brand-800 disabled:opacity-50" :disabled="catalogOpening" @click="emit('catalog')">{{ catalogOpening ? 'Открываем подбор…' : catalogNeedsSave ? 'Сохранить и подобрать' : 'Подобрать по параметрам' }}</button>
        <label v-if="canManagePlatform" class="flex cursor-pointer items-center gap-1 rounded border border-gray-200 bg-white px-2 py-1 text-xs text-gray-600 shadow-sm transition-colors hover:bg-gray-50">
          <input v-model="searchInStock" type="checkbox" class="h-3 w-3 rounded border-gray-300 text-brand-600 focus:ring-brand-500" />
          В наличии
        </label>
      </div>
    </div>
    <slot v-if="!hideActions" name="source-equipment" />
    <p v-if="productsError" class="mb-2 text-xs text-red-300">{{ productsError }}</p>
    <div :class="compact ? 'divide-y divide-slate-100 dark:divide-slate-800' : 'space-y-2'">
      <div v-for="(line, index) in lines" :key="lineKey(line)" :ref="element => { if (element) rows.set(lineKey(line), element as HTMLElement); else rows.delete(lineKey(line)); }" data-testid="product-line-row" class="relative" :class="compact ? 'bg-white dark:bg-slate-950' : 'rounded-xl border border-gray-200 bg-white p-3 shadow-sm'">
        <template v-if="!compact || isEditing(line)">
        <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-2.5 dark:border-slate-800">
          <span class="text-xs font-semibold text-slate-600 dark:text-slate-300">{{ line.editor?.original === null ? 'Новый товар' : 'Редактирование товара' }}</span>
          <label v-if="hideActions && canManagePlatform" class="flex items-center gap-1 text-xs text-slate-500"><input v-model="searchInStock" type="checkbox" />Искать в наличии</label>
        </div>
        <div class="order-line-form grid grid-cols-6 items-start gap-3" :class="compact ? 'p-3' : ''">
          <p v-if="errorSummary(line)" data-testid="product-line-errors" role="alert" class="col-span-full rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">Проверьте строку: {{ errorSummary(line) }}</p>
          <div class="col-span-full min-w-0" :style="isMobileSearching(line) ? { minHeight: `${mobileSearch?.anchorHeight}px` } : undefined">
            <div
              data-order-product-search
              data-line-field
              :data-order-mobile-search-active="isMobileSearching(line) || undefined"
              :role="isMobileSearching(line) ? 'dialog' : undefined"
              :aria-modal="isMobileSearching(line) ? true : undefined"
              :aria-label="isMobileSearching(line) ? 'Поиск товара в каталоге' : 'Название товара'"
              :style="isMobileSearching(line) ? { '--search-viewport-height': searchAvailableHeight, '--search-viewport-top': searchViewportTop } : undefined"
              class="order-product-search relative min-w-0 space-y-1"
              tabindex="-1"
              @keydown="onSearchKeyDown"
            >
              <div class="order-product-search-heading flex items-center justify-between gap-2 px-1 text-xs font-medium text-gray-500 md:h-6">
                <label :for="`order-product-name-${lineKey(line)}`">{{ isMobileSearching(line) ? 'Поиск в каталоге' : 'Название' }}</label>
                <button v-if="isMobileSearching(line)" type="button" class="grid h-11 w-11 shrink-0 place-items-center rounded-lg border border-slate-200 text-slate-600 dark:border-slate-700 dark:text-slate-300" aria-label="Закрыть поиск" @click="closeMobileSearch()">
                  <X class="h-5 w-5" aria-hidden="true" />
                </button>
                <button v-else-if="line.product_id && canManagePlatform" type="button" data-order-usage="order_product_open_catalog" class="text-xs font-semibold text-brand-700 hover:text-brand-900" @click="emit('open', index)">
                  Открыть ↗
                </button>
              </div>
              <textarea
                :id="`order-product-name-${lineKey(line)}`"
                :value="queryFor(line)"
                class="field-input order-product-name min-h-[56px] w-full min-w-0 resize-y overflow-y-auto text-sm leading-snug sm:text-base"
                :rows="isMobileSearching(line) ? 1 : productQueryRows(line.product_query)"
                placeholder="Найти в каталоге или ввести название"
                :aria-invalid="!isMobileSearching(line) && Boolean(fieldError(line, 'title'))"
                :aria-describedby="!isMobileSearching(line) && fieldError(line, 'title') ? `product-title-error-${lineKey(line)}` : undefined"
                @focus="onTitleFocus(index)"
                @input="onTitleInput(line, index, $event)"
                @compositionend="onTitleInput(line, index, $event)"
                @blur="onTitleBlur(line, index)"
              />
              <p v-if="!isMobileSearching(line) && fieldError(line, 'title')" :id="`product-title-error-${lineKey(line)}`" class="text-xs text-red-600" role="alert">{{ fieldError(line, 'title') }}</p>
              <div v-if="isMobileSearching(line) || (!isWaitingForSuggestions(line) && !line.product_id && line.product_query.trim().length >= 2 && (productLookupLoading || suggestionsFor(index).length))" data-line-suggestions class="order-product-suggestions relative mt-2 max-h-80 overflow-auto rounded-[12px] border border-gray-200 bg-white p-1 shadow-xl dark:border-slate-800 dark:bg-slate-950">
                <div v-if="productLookupLoading" role="status" class="px-3 py-2 text-xs text-gray-500">Поиск товаров...</div>
                <div v-else-if="isMobileSearching(line) && !suggestionsFor(index).length" role="status" class="px-3 py-2 text-sm text-slate-500">
                  {{ searchQuery.trim().length < 2 ? 'Введите ещё один символ для поиска.' : 'Нет совпадений в каталоге.' }}
                </div>
                <button
                  v-for="item in suggestionsFor(index)"
                  :key="`product-suggest-${lineKey(line)}-${item.id}`"
                  type="button"
                  :data-testid="`select-product-${item.id}`"
                  data-order-usage="order_product_select"
                  class="mb-1 block w-full rounded-[12px] px-3 py-2 text-left text-xs text-gray-700 hover:bg-slate-100 dark:hover:bg-slate-800 last:mb-0"
                  @mousedown.prevent
                  @click.prevent="selectSuggestion(line, item)"
                >
                  <ProductSearchMiniCard :product="item" />
                </button>
                <button
                  v-if="isMobileSearching(line) && searchQuery.trim()"
                  type="button"
                  class="min-h-11 w-full rounded-lg px-3 py-2 text-left text-sm font-medium text-brand-700 hover:bg-brand-50 dark:text-brand-300 dark:hover:bg-brand-950"
                  @mousedown.prevent
                  @click="closeMobileSearch('manual')"
                >Использовать введённое название</button>
              </div>
            </div>
          </div>
          <label class="col-span-3 kitlane-field kitlane-field--compact">
            <span class="kitlane-label flex items-center px-1 md:h-6">Цена</span>
            <input v-model.number="line.price" name="price" aria-label="Цена" type="number" inputmode="numeric" min="0" class="kitlane-control kitlane-control--compact" placeholder="0" :aria-invalid="Boolean(fieldError(line, 'price'))" :aria-describedby="fieldError(line, 'price') ? `order-product-${lineKey(line)}-price-error` : undefined" @blur="touch(line, 'price')" />
            <p v-if="fieldError(line, 'price')" class="kitlane-hint" data-state="error" :id="`order-product-${lineKey(line)}-price-error`" role="alert">{{ fieldError(line, 'price') }}</p>
          </label>
          <label class="col-span-3 kitlane-field kitlane-field--compact">
            <span class="kitlane-label flex items-center px-1 md:h-6 whitespace-nowrap">Кол-во</span>
            <input v-model.number="line.quantity" name="quantity" aria-label="Кол-во" type="number" inputmode="numeric" min="1" class="kitlane-control kitlane-control--compact" placeholder="1" :aria-invalid="Boolean(fieldError(line, 'quantity'))" :aria-describedby="fieldError(line, 'quantity') ? `order-product-${lineKey(line)}-quantity-error` : undefined" @blur="touch(line, 'quantity')" />
            <p v-if="fieldError(line, 'quantity')" class="kitlane-hint" data-state="error" :id="`order-product-${lineKey(line)}-quantity-error`" role="alert">{{ fieldError(line, 'quantity') }}</p>
          </label>
          <label v-if="!demoReadOnly && (!compact || visibleCosts || revealedCostRows.has(lineKey(line)))" class="col-span-3 kitlane-field kitlane-field--compact">
            <span class="kitlane-label flex items-center px-1 md:h-6">Себест.</span>
            <input v-model.number="line.cost" aria-label="Себестоимость" type="number" min="0" class="kitlane-control kitlane-control--compact" placeholder="0" :aria-invalid="Boolean(fieldError(line, 'cost'))" :aria-describedby="fieldError(line, 'cost') ? `order-product-${lineKey(line)}-cost-error` : undefined" @blur="touch(line, 'cost')" />
            <p v-if="fieldError(line, 'cost')" class="kitlane-hint" data-state="error" :id="`order-product-${lineKey(line)}-cost-error`" role="alert">{{ fieldError(line, 'cost') }}</p>
          </label>
          <div class="col-span-3 min-w-0 space-y-1">
            <span class="flex h-auto items-center px-1 text-xs font-medium text-gray-500 md:h-6">Итого</span>
            <div class="rounded-lg bg-gray-50 px-2 py-1.5 md:px-3 md:py-2"><p class="whitespace-nowrap text-sm font-semibold leading-tight text-gray-900 md:text-base"><OrderMoney :value="lineTotal(line)" /></p></div>
          </div>
          <label class="col-span-full kitlane-field kitlane-field--compact">
            <span class="kitlane-label flex items-center justify-between gap-2 px-1">
              <span>Описание для клиента</span>
              <button
                v-if="line.product_id"
                type="button"
                data-order-usage="order_product_fill_description"
                class="text-xs font-semibold text-brand-700 hover:text-brand-900"
                @click="emit('fillDescription', index)"
              >
                Заполнить из каталога
              </button>
            </span>
            <textarea
              v-model="line.client_description"
              name="client_description"
              aria-label="Описание для клиента"
              inputmode="text"
              enterkeyhint="enter"
              :aria-invalid="Boolean(fieldError(line, 'description'))"
              :aria-describedby="fieldError(line, 'description') ? `order-product-${lineKey(line)}-description-error` : undefined"
              @blur="touch(line, 'description')"
              data-order-usage="order_product_description"
              class="kitlane-control kitlane-control--compact min-h-[64px]"
              rows="2"
              maxlength="2000"
              placeholder="Ключевые характеристики и уточнения для клиента"
            />
            <p v-if="fieldError(line, 'description')" :id="`order-product-${lineKey(line)}-description-error`" class="kitlane-hint" data-state="error" role="alert">{{ fieldError(line, 'description') }}</p>
          </label>
          <p v-if="!line.product_id && line.product_query.trim()" role="note" class="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-relaxed text-amber-800 col-span-full">Товар не связан с каталогом; наличие и цена не подтверждены</p>
          <p v-if="isPriceDifferent(line)" class="rounded-md border border-amber-300 bg-amber-50 px-2 py-1 text-xs text-amber-700 col-span-full">
            Цена строки отличается от каталожной (<OrderMoney :value="catalogPrice(line.product_id) || 0" />).
          </p>
          <div v-if="canManagePlatform && line.product_id" class="flex flex-wrap items-center gap-2 border-t border-gray-100 pt-2 col-span-full">
            <span v-if="supplyBadgeForLine(line)" class="inline-flex items-center gap-1 rounded-full bg-brand-50 px-2 py-1 text-xs font-semibold text-brand-700">
              Поставка: {{ supplyBadgeForLine(line)?.label }}
            </span>
            <span v-else-if="line.link_id" class="text-xs text-gray-500">Поставка не создана</span>
            <button type="button" data-order-usage="order_product_supply" class="rounded-lg border border-brand-200 px-3 py-1.5 text-xs font-semibold text-brand-700 hover:bg-brand-50 disabled:opacity-50" :disabled="!line.product_id || supplyActionLoadingLineId === line.link_id" @click="emit('supply', { line, intent: 'order' })">В поставку</button>
            <button type="button" data-order-usage="order_product_reserve" class="rounded-lg border border-indigo-200 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 disabled:opacity-50" :disabled="!line.product_id || supplyActionLoadingLineId === line.link_id" @click="emit('supply', { line, intent: 'reserve' })">Забронировать</button>
          </div>
        </div>
        <OrderLineEditorActions
          :in-flow="compact && mobile"
          :add="line.editor?.original === null"
          :commit-label="line.editor?.original === null ? 'Добавить товар' : 'Применить'"
          :commit-aria-label="line.editor?.original === null ? `Добавить товар #${index + 1}` : `Применить: товар #${index + 1}`"
          :cancel-aria-label="`Отмена: товар #${index + 1}`"
          :remove-label="line.editor?.original !== null ? `Удалить товар #${index + 1}` : undefined"
          remove-usage="order_product_remove"
          @commit="finishEditing(line)" @cancel="cancelEditing(line)" @remove="emit('remove', index)"
        />
        </template>
        <div v-else class="order-line-row grid items-center gap-2 px-3 py-2.5 text-sm" :class="{ 'has-costs': visibleCosts }">
          <div class="order-line-name min-w-0">
            <p class="break-words text-sm font-semibold text-gray-900 dark:text-slate-100"><LineFormattedText :text="line.product_query || 'Новый товар'" /></p>
            <p v-if="!line.product_id" role="note" class="mt-1 text-xs leading-relaxed text-amber-700 dark:text-amber-300">Товар не связан с каталогом; наличие и цена не подтверждены</p>
            <button v-if="line.client_description" type="button" title="Изменить описание" class="order-line-edit-value mt-0.5 block max-w-full break-words text-left text-xs font-normal leading-relaxed text-gray-500 dark:text-slate-400" @click="editLine(line, 'client_description')">
              <span class="sr-only">Изменить описание товара #{{ index + 1 }}, </span><LineFormattedText :text="line.client_description" />
            </button>
          </div>
          <button type="button" title="Изменить количество" class="order-line-edit-value order-line-quantity flex flex-col justify-center gap-1" @click="editLine(line, 'quantity')">
            <span class="sr-only">Изменить количество товара #{{ index + 1 }}, </span>
            <span aria-hidden="true" class="order-line-mobile-label text-xs text-gray-500">Кол-во</span>
            <span class="font-medium text-gray-700 dark:text-slate-300">{{ line.quantity }}</span>
          </button>
          <div class="flex flex-col gap-1">
            <button type="button" title="Изменить цену" class="order-line-edit-value flex flex-col justify-center gap-1 [text-align:inherit]" @click="editLine(line, 'price')">
              <span class="sr-only">Изменить цену товара #{{ index + 1 }}, </span>
              <span aria-hidden="true" class="order-line-mobile-label text-xs text-gray-500">Цена</span>
              <span class="font-medium text-gray-700 dark:text-slate-300"><OrderMoney :value="line.price" /></span>
            </button>
            <span
              v-if="priceAdjustment(line)"
              data-testid="product-price-adjustment"
              class="mt-0.5 block text-[11px] leading-tight"
              role="note"
              :class="priceAdjustment(line)?.direction === 'discount' ? 'text-emerald-700 dark:text-emerald-300' : 'text-amber-700 dark:text-amber-300'"
              :aria-label="priceAdjustment(line)?.details"
              :title="priceAdjustment(line)?.details"
            >{{ priceAdjustment(line)?.direction === 'discount' ? '↓' : '↑' }} {{ priceAdjustment(line)?.description }} {{ priceAdjustment(line)?.percentLabel }}</span>
          </div>
          <p class="flex flex-col gap-1"><span class="order-line-mobile-label text-xs text-gray-500">Итого</span><span class="font-semibold text-gray-900 dark:text-slate-100"><OrderMoney :value="lineTotal(line)" /></span></p>
          <p v-if="visibleCosts" class="order-line-cost flex flex-col gap-1"><span class="order-line-mobile-label text-xs text-gray-500">Себест.</span><span class="font-medium text-gray-700 dark:text-slate-300"><OrderMoney :value="line.cost" /></span></p>
          <div class="order-line-actions flex items-center justify-end gap-2">
            <button type="button" data-order-usage="order_product_edit" class="kitlane-button kitlane-button--compact h-11 w-11 shrink-0" :aria-label="`Редактировать товар #${index + 1}`" title="Редактировать" @click="editLine(line)"><Pencil class="h-5 w-5 shrink-0" aria-hidden="true" /></button>
            <button type="button" data-order-usage="order_product_remove" class="kitlane-button kitlane-button--compact kitlane-button--danger h-11 w-11 shrink-0" :aria-label="`Удалить товар #${index + 1}`" title="Удалить" @click="emit('remove', index)"><Trash2 class="h-5 w-5 shrink-0" aria-hidden="true" /></button>
          </div>
        </div>
      </div>
    </div>
    <button v-if="!hideActions" type="button" data-testid="add-product-line" data-order-usage="order_product_add" class="btn-mini mt-3 justify-center" :class="compact ? '' : 'w-full'" @click="emit('add')">+ товар</button>
  </section>
</template>

<style scoped>
.order-lines { container-type: inline-size; }
.order-product-suggestions { max-height: var(--order-line-suggestions-height, 20rem); }
.order-product-search[data-order-mobile-search-active] {
  box-sizing: border-box;
  position: fixed;
  inset: var(--search-viewport-top, 0) 0 auto;
  width: 100%;
  max-width: none;
  height: var(--search-viewport-height, 100dvh);
  max-height: none;
  margin: 0;
  padding: max(0.5rem, env(safe-area-inset-top)) 0.75rem 0.5rem;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  color: inherit;
  background: white;
}
:global(.dark) .order-product-search[data-order-mobile-search-active] { background: rgb(2 6 23); }
.order-product-search[data-order-mobile-search-active]::backdrop { background: rgb(15 23 42 / 45%); }
.order-product-search[data-order-mobile-search-active] .order-product-search-heading { flex: 0 0 auto; }
.order-product-search[data-order-mobile-search-active] .order-product-name {
  flex: 0 0 auto;
  min-height: 2.75rem;
  max-height: 2.75rem;
  resize: none;
  font-size: 1rem;
}
.order-product-search[data-order-mobile-search-active] .order-product-suggestions {
  flex: 1 1 0;
  min-height: 0;
  max-height: none;
  position: static;
  overscroll-behavior: contain;
  box-shadow: none;
}
.order-line-row { grid-template-columns: var(--line-columns, repeat(3, minmax(0, 1fr))); }
.order-line-row > * { text-align: var(--line-align, left); }
.order-line-row > .order-line-name { grid-column: var(--line-name-column, span 3 / span 3); text-align: left; }
.order-line-row > .order-line-quantity { text-align: var(--line-quantity-align, left); }
.order-line-cost { grid-column: var(--line-cost-column, span 2 / span 2); }
.order-line-mobile-label { display: var(--line-label-display, block); }
.order-line-edit-value { text-decoration: underline dotted; text-underline-offset: 0.2em; }
.order-line-edit-value:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
@media (pointer: coarse) {
  .order-line-edit-value { min-height: 44px; }
}
.order-line-actions { grid-column: var(--line-actions-column, span 3 / span 3); flex-direction: var(--line-actions-direction, row); }
.has-costs .order-line-actions { grid-column: var(--line-actions-column, auto); }
@container (min-width: 650px) {
  .order-line-form { grid-template-columns: repeat(12, minmax(0, 1fr)); }
  .order-line-row:not(.has-costs) {
    --line-columns: minmax(0, 1fr) 3.5rem 6rem 6.5rem 3rem;
    --line-name-column: auto;
    --line-actions-column: auto;
    --line-label-display: none;
    --line-align: right;
    --line-quantity-align: center;
    --line-actions-direction: column;
  }
}
@container (min-width: 750px) {
  .order-line-row.has-costs {
    --line-columns: minmax(0, 1fr) 3.5rem 6rem 6.5rem 6rem 3rem;
    --line-name-column: auto;
    --line-actions-column: auto;
    --line-cost-column: auto;
    --line-label-display: none;
    --line-align: right;
    --line-quantity-align: center;
    --line-actions-direction: column;
  }
}
</style>
