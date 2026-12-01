<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useEventListener, useResizeObserver } from '@vueuse/core';
import {
  Activity, ArrowLeft, ArrowRight, ChartColumn, Check, ChevronDown, Clock3,
  Pause, Pencil, Play, Printer, Save, Trash2, Undo2, Workflow, X,
} from 'lucide-vue-next';
import OrderMoney from './OrderMoney.vue';
import MoneyText from '../money/MoneyText.vue';
import { ORDER_WORKFLOW_OPTIONS, type OrderWorkflowType, type OrderWorkspaceViewModel } from './order-workspace';
import { useManagerWorkspaceActions } from '../../composables/useManagerContextHeader';
import { STICKY_HEADER_RESIZE_DURATION_MS } from '../../composables/useSmartStickyHeader';

const props = defineProps<{
  orderId?: number;
  backLabel?: string;
  title: string;
  customerName?: string;
  objectLabel?: string;
  workflow: OrderWorkflowType;
  viewModel: OrderWorkspaceViewModel;
  total: number;
  paid: number;
  balance: number;
  isWebsiteOrder?: boolean;
  isOnHold?: boolean;
  canWait?: boolean;
  waitingSummary?: string;
  canPrintEnvelope?: boolean;
  dirty?: boolean;
  pendingLineEdits?: boolean;
  saving?: boolean;
  writeBlocked?: boolean;
  titleResetVersion?: number;
  autosaveEnabled?: boolean;
  saveFailed?: boolean;
  saveStatusText?: string;
  compact?: boolean;
  workspace?: boolean;
  unified?: boolean;
  keyboardEditing?: boolean;
  usageEnabled?: boolean;
  canViewUsageReport?: boolean;
}>();

const emit = defineEmits<{
  'update:title': [value: string];
  'change-workflow': [value: OrderWorkflowType];
  next: [];
  payments: [];
  hold: [];
  delete: [];
  discard: [];
  save: [];
  close: [];
  envelope: [];
  'toggle-autosave': [];
  'usage-toggle': [];
  'usage-report': [];
}>();

const editingTitle = ref(false);
const menuOpen = ref(false);
const restoringFocus = ref(false);
const titleDraft = ref('');
const headerRef = ref<HTMLElement | null>(null);
const contentRef = ref<HTMLElement | null>(null);
const focusLocksCompactMode = ref(false);
const globalActionsHost = ref<HTMLElement | null>(null);
const hasShell = useManagerWorkspaceActions(globalActionsHost, () => Boolean(props.workspace && props.unified));
const unifiedHeader = computed(() => Boolean(hasShell && props.workspace && props.unified));
const expandedMenu = ref(false);
let menuObserver: MutationObserver | null = null;
const effectiveCompact = computed(() => Boolean(props.workspace || (props.compact && !editingTitle.value && !menuOpen.value && !focusLocksCompactMode.value)));
const workspaceCollapsed = computed(() => Boolean(
  props.workspace && props.compact
  && !editingTitle.value && !menuOpen.value && !expandedMenu.value
  && !focusLocksCompactMode.value && !restoringFocus.value
));
const titleTriggerRef = ref<HTMLButtonElement | null>(null);
const titleInputRef = ref<HTMLInputElement | null>(null);
const menuTriggerRef = ref<HTMLButtonElement | null>(null);
const menuRef = ref<HTMLElement | null>(null);
const saveLabel = computed(() => props.saving ? 'Сохраняем' : props.saveFailed ? 'Не удалось сохранить' : props.pendingLineEdits ? 'Строка не применена' : props.dirty ? 'Есть изменения' : 'Сохранено');
const showCustomerName = computed(() => {
  const customerName = String(props.customerName || '').trim();
  return Boolean(customerName);
});
let resizeAnimation: Animation | null = null;
let contentAnimation: Animation | null = null;
let resizeGeneration = 0;

const clearResizeAnimation = () => {
  resizeGeneration += 1;
  resizeAnimation?.cancel();
  resizeAnimation = null;
  contentAnimation?.cancel();
  contentAnimation = null;
  headerRef.value?.style.removeProperty('overflow');
};

watch([effectiveCompact, workspaceCollapsed, () => props.keyboardEditing], async ([isCompact]) => {
  const header = headerRef.value;
  if (!header) return;
  const generation = ++resizeGeneration;
  const fromHeight = header.getBoundingClientRect().height;
  resizeAnimation?.cancel();
  resizeAnimation = null;
  contentAnimation?.cancel();
  contentAnimation = null;
  header.style.removeProperty('overflow');

  await nextTick();
  if (generation !== resizeGeneration || headerRef.value !== header) return;
  const toHeight = header.getBoundingClientRect().height;
  if (
    props.keyboardEditing
    || Math.abs(toHeight - fromHeight) < 1
    || window.matchMedia('(prefers-reduced-motion: reduce)').matches
    || typeof header.animate !== 'function'
  ) return;

  header.style.overflow = 'hidden';
  const animation = header.animate(
    [{ height: `${fromHeight}px` }, { height: `${toHeight}px` }],
    {
      duration: STICKY_HEADER_RESIZE_DURATION_MS,
      easing: 'cubic-bezier(0.4, 0, 0.2, 1)',
    },
  );
  resizeAnimation = animation;
  const content = contentRef.value;
  if (content && typeof content.animate === 'function') {
    contentAnimation = content.animate(
      [
        {
          opacity: 0.68,
          transform: `translateY(${isCompact ? '10px' : '-10px'})`,
        },
        { opacity: 1, transform: 'translateY(0)' },
      ],
      {
        duration: Math.round(STICKY_HEADER_RESIZE_DURATION_MS * 0.82),
        easing: 'cubic-bezier(0.4, 0, 0.2, 1)',
      },
    );
    const activeContentAnimation = contentAnimation;
    activeContentAnimation.addEventListener('finish', () => {
      if (contentAnimation === activeContentAnimation) contentAnimation = null;
    }, { once: true });
  }
  animation.addEventListener('finish', () => {
    if (resizeAnimation !== animation) return;
    resizeAnimation = null;
    header.style.removeProperty('overflow');
  }, { once: true });
}, { flush: 'pre' });

onBeforeUnmount(clearResizeAnimation);

const refreshFocusLock = (event: FocusEvent) => {
  const activeElement = event.type === 'focusout' ? event.relatedTarget as Node | null : document.activeElement;
  // Any focused control must remain visible, including back/save and menu triggers.
  focusLocksCompactMode.value = Boolean(activeElement && headerRef.value?.contains(activeElement) && (props.workspace || (activeElement instanceof HTMLElement && (activeElement.matches('input, select, textarea') || activeElement.hasAttribute('data-sticky-header-lock')))));
};
const startTitleEdit = async () => {
  titleDraft.value = props.title;
  editingTitle.value = true;
  await nextTick();
  titleInputRef.value?.focus();
};
const finishTitleEdit = async () => {
  restoringFocus.value = true;
  editingTitle.value = false;
  await nextTick();
  titleTriggerRef.value?.focus();
  restoringFocus.value = false;
};
// Only an explicit successful discard resets an open editor; normal saves preserve input and caret.
watch(() => props.titleResetVersion, () => {
  titleDraft.value = props.title;
  if (editingTitle.value) void finishTitleEdit();
});
const closeMenu = async (restoreFocus = true) => {
  restoringFocus.value = restoreFocus;
  menuOpen.value = false;
  if (!restoreFocus) return;
  await nextTick();
  menuTriggerRef.value?.focus();
  restoringFocus.value = false;
};
const runMenuAction = async (action: () => void) => {
  await closeMenu();
  action();
};
const fitMenu = () => {
  const menu = menuRef.value;
  const trigger = menuTriggerRef.value?.getBoundingClientRect();
  const header = headerRef.value;
  if (!menu || !trigger || !header) return;
  const bounds = header.getBoundingClientRect();
  const panel = header.closest('aside')?.getBoundingClientRect();
  const inset = 8;
  menu.style.maxWidth = `${Math.max(0, bounds.width - 2 * inset)}px`;
  menu.style.right = `${Math.min(0, trigger.right - bounds.left - inset - menu.offsetWidth)}px`;
  const above = trigger.top - Math.max(0, panel?.top ?? 0) - inset - 4;
  const below = Math.min(window.innerHeight, panel?.bottom ?? window.innerHeight) - trigger.bottom - inset - 4;
  const opensAbove = below < menu.scrollHeight && above > below;
  menu.style.top = opensAbove ? 'auto' : 'calc(100% + 4px)';
  menu.style.bottom = opensAbove ? 'calc(100% + 4px)' : 'auto';
  menu.style.maxHeight = `${Math.max(0, opensAbove ? above : below)}px`;
};
useResizeObserver(headerRef, fitMenu);
useEventListener(window, 'resize', fitMenu);

const leaveMenu = (event: FocusEvent) => {
  const next = event.relatedTarget;
  if (menuOpen.value && next instanceof Node && !(event.currentTarget as HTMLElement).contains(next)) void closeMenu(false);
};
const toggleMenu = async () => {
  if (menuOpen.value) return closeMenu();
  menuOpen.value = true;
  await nextTick();
  fitMenu();
  const menu = menuRef.value;
  (menu?.querySelector<HTMLElement>('button:enabled, select:enabled') ?? menu)?.focus({ preventScroll: true });
};
const onDocumentPointerDown = (event: PointerEvent) => {
  const target = event.target as Node | null;
  if (menuOpen.value && target && !menuRef.value?.contains(target) && !menuTriggerRef.value?.contains(target)) void closeMenu(false);
};
onMounted(() => {
  document.addEventListener('pointerdown', onDocumentPointerDown);
  menuObserver = new MutationObserver(() => {
    expandedMenu.value = Boolean(headerRef.value?.querySelector('[aria-expanded="true"]'));
  });
  if (headerRef.value) menuObserver.observe(headerRef.value, {
    subtree: true,
    childList: true,
    attributes: true,
    attributeFilter: ['aria-expanded'],
  });
});
onBeforeUnmount(() => menuObserver?.disconnect());
onBeforeUnmount(() => document.removeEventListener('pointerdown', onDocumentPointerDown));

const commitTitle = () => {
  emit('update:title', titleDraft.value.trim());
  void finishTitleEdit();
};

const onWorkflowChange = async (event: Event) => {
  const select = event.target as HTMLSelectElement;
  emit('change-workflow', select.value as OrderWorkflowType);
  await nextTick();
  select.value = props.workflow;
};
</script>

<template>
  <header
    ref="headerRef"
    :inert="workspaceCollapsed"
    :data-scroll-collapsed="workspaceCollapsed || undefined"
    class="sticky top-0 z-40 border-b border-slate-200 bg-white/95 px-3 shadow-sm backdrop-blur dark:border-slate-700 dark:bg-slate-950/95 sm:px-5"
    :class="[workspace ? 'py-1' : effectiveCompact ? 'py-2' : 'py-3', { 'order-header-scroll-collapsed': workspaceCollapsed, 'order-header-unified': unifiedHeader }]"
    @focusin="refreshFocusLock"
    @focusout="refreshFocusLock"
  >
    <div ref="contentRef">
    <button v-if="backLabel && !workspace" type="button" class="mb-1 inline-flex min-h-9 items-center gap-1.5 text-sm font-semibold text-brand-700 dark:text-brand-200" @click="emit('close')"><ArrowLeft :size="17" />{{ backLabel }}</button>
    <div class="order-header-identity-row flex gap-2 sm:gap-3" :class="effectiveCompact ? 'min-h-9 items-center' : 'items-start'">
      <button v-if="backLabel && workspace" type="button" class="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-brand-700 hover:bg-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600 dark:text-brand-200 dark:hover:bg-slate-800" :aria-label="backLabel" :title="backLabel" @click="emit('close')"><ArrowLeft :size="18" aria-hidden="true" /></button>
      <div class="order-header-title min-w-0 flex-1">
        <div v-if="effectiveCompact" class="flex h-6 min-w-0 items-center gap-2">
          <span class="shrink-0 text-xs font-semibold text-slate-600 dark:text-slate-300">№{{ orderId }}</span>
          <div v-if="editingTitle" class="flex h-6 min-w-0 flex-1 items-center gap-1">
            <input ref="titleInputRef" :disabled="writeBlocked" v-model="titleDraft" class="field-input h-7 min-w-0 flex-1 py-0 text-sm font-semibold" maxlength="160" aria-label="Название заказа" @input="emit('update:title', ($event.target as HTMLInputElement).value)" @keydown.enter.prevent="commitTitle" @keydown.esc.stop.prevent="finishTitleEdit" />
            <button type="button" class="btn-mini-outline h-7 px-1" aria-label="Применить название" @click="commitTitle"><Check :size="15" aria-hidden="true" /></button>
          </div>
          <button v-else ref="titleTriggerRef" :disabled="writeBlocked" type="button" class="min-w-0 flex-1 truncate rounded text-left text-sm font-semibold leading-5 text-slate-950 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600 dark:text-white" :title="title || 'Без названия'" :aria-label="`Изменить название: ${title || 'Без названия'}`" @click="startTitleEdit">{{ title || 'Без названия' }}</button>
      <span v-if="unifiedHeader" class="order-header-stage" :title="viewModel.stageLabel" data-order-header-stage>{{ viewModel.stageLabel }}</span>
        </div>
        <p v-if="effectiveCompact && !workspace" class="h-5 truncate text-xs leading-5 text-slate-600 dark:text-slate-300" :title="[customerName || 'Клиент не указан', objectLabel].filter(Boolean).join(' · ')" data-order-header-customer>{{ customerName || 'Клиент не указан' }}<span v-if="objectLabel"> · {{ objectLabel }}</span></p>
        <template v-if="!effectiveCompact">
        <div class="flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
          <span class="font-semibold text-slate-700 dark:text-slate-200">Заказ №{{ orderId }}</span>
          <span v-if="isWebsiteOrder" class="rounded-full bg-emerald-50 px-2 py-0.5 font-semibold text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-200">Сайт</span>
          <span class="inline-flex items-center gap-1">
            <Clock3 :size="13" aria-hidden="true" />
            {{ viewModel.stageLabel }} · {{ viewModel.stageAge }}
          </span>
        </div>

        <div v-if="editingTitle" class="mt-1.5 flex gap-2">
          <input
            ref="titleInputRef" :disabled="writeBlocked"
            v-model="titleDraft"
            @input="emit('update:title', ($event.target as HTMLInputElement).value)"
            class="field-input h-9 min-w-0 flex-1 font-semibold"
            maxlength="160"
            aria-label="Название заказа"
            @keydown.enter.prevent="commitTitle"
            @keydown.esc.stop.prevent="finishTitleEdit"
          />
          <button type="button" class="btn-mini-outline h-9 px-2" aria-label="Применить название" @click="commitTitle">
            <Check :size="17" />
          </button>
        </div>
        <button v-else ref="titleTriggerRef" :disabled="writeBlocked" type="button" class="mt-1 flex max-w-full items-start gap-1.5 text-left" :title="title || 'Без названия'" :aria-label="`Изменить название: ${title || 'Без названия'}`" @click="startTitleEdit">
          <span class="break-words text-base font-semibold leading-5 text-slate-950 dark:text-white sm:text-lg sm:leading-6">{{ title || 'Без названия' }}</span>
          <Pencil :size="14" class="mt-1 shrink-0 text-slate-400" aria-hidden="true" />
        </button>
        <p v-if="showCustomerName" class="mt-1 break-words text-xs leading-4 text-slate-500 dark:text-slate-400">
          {{ customerName }}
        </p>
        </template>
      </div>

      <div class="order-header-actions flex shrink-0 items-center gap-1">
        <button
          v-if="!unifiedHeader && (effectiveCompact || workspace) && (dirty || pendingLineEdits || saveFailed)"
          type="button"
          class="btn-mini h-9 w-9 justify-center p-0"
          :disabled="saving || writeBlocked"
          :title="saving ? 'Сохраняем' : saveFailed ? 'Повторить сохранение' : 'Сохранить изменения'"
          :aria-label="saving ? 'Сохраняем изменения' : saveFailed ? 'Повторить сохранение' : 'Сохранить изменения'"
          @click="emit('save')"
        >
          <Save :size="15" />
        </button>
        <button v-if="!unifiedHeader && workspace && dirty" type="button" class="btn-mini-outline h-9 w-9 justify-center p-0" :disabled="saving" title="Отменить изменения" aria-label="Отменить изменения" @click="emit('discard')"><Undo2 :size="15" /></button>
        <div class="relative" @focusout="leaveMenu">
          <button
            ref="menuTriggerRef"
            type="button"
            class="inline-flex min-h-11 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-brand-500 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800 sm:min-h-9"
            aria-label="Дополнительные действия"
            :aria-expanded="menuOpen"
            :aria-controls="`order-actions-${orderId || 'new'}`"
            @click="toggleMenu"
            @keydown.esc.stop.prevent="closeMenu()"
          >
            Действия
            <ChevronDown :size="15" :class="{ 'rotate-180': menuOpen }" aria-hidden="true" />
          </button>
          <div
            v-if="menuOpen" :id="`order-actions-${orderId || 'new'}`" ref="menuRef"
            role="group" aria-label="Действия с заказом" tabindex="-1"
            class="absolute right-0 z-50 w-72 overflow-y-auto overscroll-contain rounded-lg border border-slate-200 bg-white p-1.5 shadow-xl dark:border-slate-700 dark:bg-slate-900"
            @keydown.esc.stop.prevent="closeMenu()"
          >
            <button
              v-if="canPrintEnvelope" type="button" class="order-action"
              :aria-labelledby="`envelope-action-${orderId || 'new'}`" :aria-describedby="`envelope-help-${orderId || 'new'}`"
              @click="runMenuAction(() => emit('envelope'))"
            >
              <Printer :size="18" aria-hidden="true" />
              <span>
                <span :id="`envelope-action-${orderId || 'new'}`" class="block font-semibold">Печать конверта</span>
                <span :id="`envelope-help-${orderId || 'new'}`" class="block text-xs text-slate-500 dark:text-slate-400">PDF для бумажного конверта</span>
              </span>
            </button>
            <button type="button" class="order-action" :disabled="writeBlocked" @click="runMenuAction(() => emit('hold'))">
              <Play v-if="isOnHold" :size="18" aria-hidden="true" />
              <Pause v-else :size="18" aria-hidden="true" />
              {{ isOnHold ? 'Вернуть в работу' : 'Перевести в ожидание' }}
            </button>
            <label class="block px-2.5 py-2 text-sm text-slate-700 dark:text-slate-200">
              <span class="flex items-center gap-2.5"><Workflow :size="18" aria-hidden="true" />Сценарий заказа</span>
              <select :disabled="writeBlocked" :value="workflow" class="field-input mt-2 min-h-10 w-full text-sm" data-order-usage="workflow-change" @change="onWorkflowChange">
                <option v-for="option in ORDER_WORKFLOW_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
              </select>
            </label>
            <div v-if="usageEnabled !== undefined || canViewUsageReport" class="order-action-group">
              <button v-if="usageEnabled !== undefined" type="button" class="order-action" :aria-pressed="usageEnabled" data-order-usage="usage-toggle" @click="emit('usage-toggle')">
                <Activity :size="18" aria-hidden="true" />Сбор статистики
                <span class="ml-auto text-xs text-slate-500 dark:text-slate-400">{{ usageEnabled ? 'вкл.' : 'выкл.' }}</span>
              </button>
              <button v-if="canViewUsageReport" type="button" class="order-action" data-order-usage="usage-report" @click="runMenuAction(() => emit('usage-report'))">
                <ChartColumn :size="18" aria-hidden="true" />Отчёт по использованию
              </button>
            </div>
            <div class="order-action-group">
              <button type="button" class="order-action order-action-delete" :disabled="writeBlocked" @click="runMenuAction(() => emit('delete'))">
                <Trash2 :size="18" aria-hidden="true" />Удалить заказ
              </button>
            </div>
          </div>
        </div>
        <button v-if="canWait && !workspace" type="button" class="min-h-9 rounded-lg border px-3 py-1 text-xs font-semibold disabled:opacity-50" :disabled="writeBlocked" @click="emit('hold')">{{ isOnHold ? 'Вернуть в работу' : 'В ожидание' }}</button>
        <button v-if="!backLabel" type="button" class="flex h-9 w-9 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800" aria-label="Закрыть карточку заказа" @click="emit('close')">
          <X :size="20" />
        </button>
      </div>
      <div v-if="unifiedHeader" ref="globalActionsHost" class="order-header-shell-actions" />
    </div>

    <p v-if="isOnHold" class="mt-1 break-words text-xs text-amber-800 dark:text-amber-300">Ожидание: {{ waitingSummary || 'Причина не указана' }}</p>
    <div class="order-header-details-row flex min-h-8 items-center gap-x-2 text-xs" :class="workspace ? 'flex-nowrap' : 'mt-1 flex-wrap gap-y-1'">
      <p v-if="workspace" class="min-w-0 flex-1 truncate leading-5 text-slate-600 dark:text-slate-300" :title="[customerName || 'Клиент не указан', objectLabel].filter(Boolean).join(' · ')" data-order-header-customer>{{ customerName || 'Клиент не указан' }}<span v-if="objectLabel"> · {{ objectLabel }}</span></p>
      <div class="order-header-save-controls" :class="{ 'is-unified': unifiedHeader }">
      <button
        type="button"
        role="switch"
        :aria-checked="Boolean(autosaveEnabled)"
        aria-label="Автосохранение заказа"
        :title="`Автосохранение ${autosaveEnabled ? 'вкл.' : 'выкл.'}`"
        data-order-usage="autosave-toggle"
        class="inline-flex min-h-8 items-center gap-2 font-medium text-slate-700 dark:text-slate-200"
        @click="emit('toggle-autosave')"
      >
        <span class="relative h-4 w-7 rounded-full" :class="autosaveEnabled ? 'bg-brand-600' : 'bg-slate-400'" aria-hidden="true">
          <span class="absolute top-0.5 h-3 w-3 rounded-full bg-white transition-transform" :class="autosaveEnabled ? 'left-0.5 translate-x-3' : 'left-0.5'" />
        </span>
        <span v-if="workspace" :class="unifiedHeader ? '' : 'lg:hidden'">Авто</span>
        <span :class="unifiedHeader ? 'hidden' : workspace ? 'hidden lg:inline' : ''">Автосохранение {{ autosaveEnabled ? 'вкл.' : 'выкл.' }}</span>
      </button>
      <span role="status" aria-live="polite" class="order-header-save-status shrink-0 text-[11px] sm:text-xs" :title="saveStatusText" :class="saveFailed && !saving ? 'text-red-700 dark:text-red-300' : 'text-slate-500 dark:text-slate-400'">{{ saveLabel }}</span>
      <div v-if="unifiedHeader" class="order-header-save-actions">
        <button v-if="dirty || pendingLineEdits || saveFailed" type="button" class="btn-mini h-9 w-9 justify-center p-0" :disabled="saving || writeBlocked" :title="saving ? 'Сохраняем' : saveFailed ? 'Повторить сохранение' : 'Сохранить изменения'" :aria-label="saving ? 'Сохраняем изменения' : saveFailed ? 'Повторить сохранение' : 'Сохранить изменения'" @click="emit('save')"><Save :size="15" /></button>
        <button v-if="dirty" type="button" class="btn-mini-outline h-9 w-9 justify-center p-0" :disabled="saving" title="Отменить изменения" aria-label="Отменить изменения" @click="emit('discard')"><Undo2 :size="15" /></button>
      </div>
      </div>
      <span v-if="workspace && !unifiedHeader" class="hidden min-w-0 max-w-48 truncate xl:inline-block rounded-md bg-slate-100 px-2 py-1 text-xs font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300" :title="viewModel.stageLabel">{{ viewModel.stageLabel }}</span>
    </div>

    <div v-if="effectiveCompact && !workspace" class="mt-2 flex h-8 min-w-0 items-center gap-2">
      <span
        class="inline-flex min-w-0 max-w-[42%] items-center gap-1.5 rounded-lg bg-slate-100 px-2.5 py-1.5 text-xs font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300"
        :title="viewModel.stageLabel"
      >
        <Clock3 :size="14" class="shrink-0" aria-hidden="true" />
        <span class="truncate">{{ viewModel.stageLabel }}</span>
      </span>
      <button
        type="button"
        class="btn-mini h-8 min-w-0 flex-1 justify-center gap-1.5 px-2.5 text-xs"
        :title="viewModel.nextAction.label"
        :disabled="writeBlocked" @click="emit('next')"
      >
        <span class="truncate"><MoneyText :text="viewModel.nextAction.label" /></span>
        <ArrowRight :size="14" class="shrink-0" aria-hidden="true" />
      </button>
    </div>

    <div v-if="!effectiveCompact && !workspace" class="mt-2.5 flex flex-wrap items-center gap-2">
      <span class="rounded-lg bg-slate-100 px-2 py-1 text-xs font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">Сумма <OrderMoney class="relative" :value="total" /></span>
      <span class="text-xs text-slate-500 dark:text-slate-400">оплачено <OrderMoney class="relative" :value="paid" /></span>
      <span class="text-xs font-semibold" :class="balance > 0 ? 'text-rose-600 dark:text-rose-300' : 'text-emerald-700 dark:text-emerald-300'">
        <template v-if="balance > 0">долг <OrderMoney class="relative" :value="balance" /></template><template v-else>долга нет</template>
      </span>
    </div>

    <div v-if="!effectiveCompact && !workspace" class="mt-2.5 flex items-center gap-2">
      <button type="button" class="btn-mini min-w-0 flex-1 justify-center text-xs sm:flex-none" :disabled="writeBlocked" @click="emit('next')"><MoneyText :text="viewModel.nextAction.label" /></button>
      <button v-if="balance > 0" type="button" class="btn-mini-outline hidden h-9 text-xs sm:inline-flex" @click="emit('payments')">Внести оплату</button>
      <div v-if="dirty" class="flex shrink-0 items-center gap-1.5">
        <button type="button" class="btn-mini-outline h-9 w-9 justify-center p-0" :disabled="saving" title="Отменить изменения" aria-label="Отменить изменения" @click="emit('discard')">
          <Undo2 :size="15" />
        </button>
        <button type="button" class="btn-mini h-9 gap-1.5 px-3 text-xs" :disabled="saving || writeBlocked" @click="emit('save')">
          <Save :size="15" />
          <span class="hidden sm:inline">{{ saving ? 'Сохраняем' : 'Сохранить' }}</span>
        </button>
      </div>
    </div>
    </div>
  </header>
</template>

<style scoped>
.order-action {
  @apply flex min-h-11 w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-sm text-slate-700 hover:bg-slate-100 focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand-500 disabled:opacity-50 dark:text-slate-200 dark:hover:bg-slate-800;
}
.order-action > svg {
  flex-shrink: 0;
}
.order-action-delete {
  @apply text-rose-700 hover:bg-rose-50 dark:text-rose-300 dark:hover:bg-rose-950/30;
}
.order-action-group {
  @apply mt-1 border-t border-slate-200 pt-1 dark:border-slate-700;
}
.order-header-scroll-collapsed.order-header-unified, .order-header-scroll-collapsed {
  height: 0;
  min-height: 0;
  padding-top: 0;
  padding-bottom: 0;
  border: 0;
  overflow: hidden;
  visibility: hidden;
}
.order-header-save-controls {
  display: contents;
}
.order-header-unified {
  padding-top: 4px;
  padding-bottom: 4px;
}
.order-header-unified .order-header-identity-row {
  min-height: 44px;
  gap: 8px;
}
.order-header-unified .order-header-stage {
  flex-shrink: 0;
  max-width: 12rem;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  color: var(--kitlane-muted);
}
.order-header-unified .order-header-shell-actions {
  flex-shrink: 0;
  padding-left: 8px;
  border-left: 1px solid var(--kitlane-border);
}
.order-header-unified .order-header-title button[aria-label^="Изменить название:"] {
  flex: 0 1 auto;
}
.order-header-unified .order-header-details-row {
  min-height: 36px;
  gap: 12px;
}
.order-header-save-controls.is-unified {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.is-unified .order-header-save-status {
  width: 8.5rem;
  white-space: normal;
  line-height: 16px;
}
.order-header-save-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  width: 76px;
}
@media (max-width:1023px) {
  .order-header-unified .order-header-stage {
    display: none;
  }
}
@media (max-width:767px) {
  .order-header-unified .order-header-identity-row {
    flex-wrap: wrap;
    gap: 4px;
  }
  .order-header-unified .order-header-shell-actions {
    order: -1;
    flex-basis: 100%;
    padding-left: 0;
    border-left: 0;
  }
  .order-header-unified .order-header-details-row {
    flex-wrap: wrap;
    gap: 0;
  }
  .order-header-unified [data-order-header-customer] {
    flex-basis: 100%;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    white-space: normal;
    line-height: 18px;
  }
  .order-header-save-controls.is-unified {
    width: 100%;
    justify-content: flex-end;
    gap: 6px;
  }
  .order-header-unified button {
    min-height: 44px;
  }
  .is-unified .order-header-save-status {
    width: 8rem;
  }
  .order-header-unified .order-header-save-actions {
    width: 92px;
  }
  .order-header-unified .order-header-save-actions button {
    width: 44px;
  }
  .order-header-unified .order-header-identity-row > button {
    width: 44px;
  }
}
</style>
