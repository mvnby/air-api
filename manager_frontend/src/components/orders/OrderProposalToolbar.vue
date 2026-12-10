<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { Archive, ArrowRight, Check, Copy, MoreHorizontal, Pencil, Plus, RotateCcw, Send, ThumbsDown, ThumbsUp } from 'lucide-vue-next';
import type { OrderProposalResponse } from '../../client';
import {
  PROPOSAL_STATUS_META,
  normalizeProposalStatus,
  proposalPrimaryAction,
  proposalPrimaryActionLabel,
} from './proposal-lifecycle';
import OrderMoney from './OrderMoney.vue';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';

const props = defineProps<{
  proposals: OrderProposalResponse[];
  activeProposalId?: number | null;
  loading?: boolean;
  compact?: boolean;
  hidePrimary?: boolean;
}>();

const emit = defineEmits<{
  open: [proposal: OrderProposalResponse];
  select: [proposal: OrderProposalResponse];
  create: [];
  duplicate: [];
  rename: [];
  archive: [];
  'change-status': [status: 'draft' | 'ready_to_send' | 'sent' | 'approved' | 'rejected'];
  send: [];
}>();

const menuButton = ref<InstanceType<typeof KitlaneActionButton> | null>(null);
const menuOpen = ref(false);
const responseOpen = ref(false);
const activeProposal = computed(() => (
  props.proposals.find((proposal) => proposal.id === props.activeProposalId)
  || props.proposals.find((proposal) => proposal.is_selected)
  || props.proposals[0]
  || null
));
const lineCount = (proposal: OrderProposalResponse) => (proposal.product_lines?.length || 0) + (proposal.service_lines?.length || 0);
const activeStatus = computed(() => normalizeProposalStatus(activeProposal.value?.status));
const closeTransientActions = () => {
  menuOpen.value = false;
  responseOpen.value = false;
};
watch([() => activeProposal.value?.order_id, () => activeProposal.value?.id, activeStatus], closeTransientActions, { flush: 'sync' });
watch(() => props.loading, (loading) => { if (loading) closeTransientActions(); }, { flush: 'sync' });

const closeOnEscape = async (event: KeyboardEvent) => {
  if (!menuOpen.value && !responseOpen.value) return;
  event.stopPropagation();
  event.preventDefault();
  closeTransientActions();
  await nextTick();
  menuButton.value?.focus({ preventScroll: true });
};
const openResponse = () => {
  if (!props.loading && activeProposal.value && activeStatus.value === 'sent') responseOpen.value = true;
};
const activeLineCount = computed(() => activeProposal.value ? lineCount(activeProposal.value) : 0);
const activeCanFinish = computed(() => activeLineCount.value > 0 && Number(activeProposal.value?.total_amount || 0) > 0);
const primaryAction = computed(() => proposalPrimaryAction(activeStatus.value));
const primaryLabel = computed(() => (
  activeStatus.value === 'draft' && !activeCanFinish.value
    ? 'Заполните предложение'
    : proposalPrimaryActionLabel(activeStatus.value)
));

const statusMeta = (proposal: OrderProposalResponse) => PROPOSAL_STATUS_META[normalizeProposalStatus(proposal.status)];
const lineLabel = (proposal: OrderProposalResponse) => {
  const count = lineCount(proposal);
  const mod100 = count % 100;
  const mod10 = count % 10;
  const noun = mod100 >= 11 && mod100 <= 14 ? 'позиций' : mod10 === 1 ? 'позиция' : mod10 >= 2 && mod10 <= 4 ? 'позиции' : 'позиций';
  return `${count} ${noun}`;
};
const toneClass = (proposal: OrderProposalResponse) => ({
  slate: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
  sky: 'bg-sky-100 text-sky-700 dark:bg-sky-500/15 dark:text-sky-200',
  amber: 'bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200',
  emerald: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-200',
  rose: 'bg-rose-100 text-rose-700 dark:bg-rose-500/15 dark:text-rose-200',
}[statusMeta(proposal).tone]);

const runPrimary = () => {
  if (!activeProposal.value || props.loading) return;
  if (!activeProposal.value.is_selected) {
    emit('select', activeProposal.value);
    return;
  }
  if (primaryAction.value === 'finish' && activeCanFinish.value) emit('change-status', 'ready_to_send');
  else if (primaryAction.value === 'send') emit('send');
  else if (primaryAction.value === 'record_response') {
    if (responseOpen.value) responseOpen.value = false;
    else openResponse();
  }
  else if (primaryAction.value === 'create_variant') emit('duplicate');
};

const changeResponse = (status: 'approved' | 'rejected') => {
  if (!responseOpen.value || props.loading || !activeProposal.value || activeStatus.value !== 'sent') return;
  responseOpen.value = false;
  emit('change-status', status);
};

defineExpose({
  openResponse,
});
</script>

<template>
  <div :class="compact ? '' : 'border-b border-slate-200 pb-3 dark:border-slate-700'" @keydown.esc="closeOnEscape">
    <div v-if="proposals.length > 1" class="flex gap-2 overflow-x-auto pb-1">
      <button
        v-for="proposal in proposals"
        :key="proposal.id"
        type="button"
        class="min-w-[9.5rem] shrink-0 rounded-xl border px-3 py-2 text-left text-xs transition disabled:cursor-not-allowed disabled:opacity-60"
        :class="proposal.id === activeProposal?.id
          ? 'border-brand-500 bg-brand-50 text-brand-950 shadow-sm dark:border-brand-400 dark:bg-brand-500/10 dark:text-brand-100'
          : 'border-slate-200 bg-white text-slate-600 hover:border-brand-200 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300'"
        :disabled="loading"
        @click="emit('open', proposal)"
      >
        <span class="flex min-w-0 items-center gap-1 font-semibold">
          <span class="truncate">{{ proposal.name }}</span>
          <Check v-if="proposal.is_selected" :size="13" class="shrink-0 text-brand-600" aria-label="Активное предложение" />
        </span>
        <span class="mt-1 flex items-center gap-1.5">
          <span class="rounded-full px-1.5 py-0.5 text-[10px] font-semibold" :class="toneClass(proposal)">{{ statusMeta(proposal).label }}</span>
          <span class="whitespace-nowrap opacity-70"><OrderMoney class="relative" :value="proposal.total_amount" /></span>
        </span>
      </button>
    </div>

    <div v-if="activeProposal" class="flex min-w-0 flex-wrap items-center gap-2" :class="compact ? '' : 'mt-2'">
      <div class="min-w-[10rem] flex-1">
        <div class="flex min-w-0 flex-wrap items-center gap-1.5 text-xs">
          <span class="truncate font-semibold text-slate-900 dark:text-white">{{ activeProposal.name }}</span>
          <span v-if="activeProposal.is_selected" class="rounded-full bg-brand-50 px-2 py-0.5 font-semibold text-brand-700 dark:bg-brand-500/15 dark:text-brand-200">Активное</span>
          <span class="rounded-full px-2 py-0.5 font-semibold" :class="toneClass(activeProposal)">{{ statusMeta(activeProposal).label }}</span>
        </div>
        <p v-if="!compact" class="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">{{ lineLabel(activeProposal) }} · <OrderMoney class="relative" :value="activeProposal.total_amount" /></p>
      </div>

      <div v-if="$slots.controls" class="order-last flex w-full min-w-0 flex-wrap items-center gap-2 sm:order-none sm:w-auto"><slot name="controls" /></div>
      <KitlaneActionButton
        v-if="!activeProposal.is_selected || (!hidePrimary && primaryAction)"
        type="button"
        density="compact" variant="primary" class="shrink-0 max-w-full"
        :disabled="loading"
        @click="runPrimary"
      >
        <Check v-if="!activeProposal.is_selected || primaryAction === 'finish'" :size="15" aria-hidden="true" focusable="false" class="shrink-0" />
        <ArrowRight v-else-if="primaryAction === 'send'" :size="15" aria-hidden="true" focusable="false" class="shrink-0" />
        <Plus v-else-if="primaryAction === 'create_variant'" :size="15" aria-hidden="true" focusable="false" class="shrink-0" />
        <span>{{ !activeProposal.is_selected ? 'Сделать активным' : primaryLabel }}</span>
      </KitlaneActionButton>

      <div class="relative ml-auto shrink-0">
        <KitlaneActionButton ref="menuButton" type="button" density="compact" class="aspect-square" :disabled="loading" aria-label="Действия с предложением" :aria-expanded="menuOpen" @click="menuOpen = !menuOpen">
          <MoreHorizontal :size="17" aria-hidden="true" focusable="false" class="shrink-0" />
        </KitlaneActionButton>
        <div v-if="menuOpen" class="absolute right-0 top-full z-30 mt-2 w-56 rounded-xl border border-slate-200 bg-[var(--kitlane-surface)] p-1.5 shadow-xl dark:border-slate-700">
          <KitlaneActionButton type="button" density="compact" appearance="plain" :disabled="loading" class="w-full !justify-start text-left" @click="emit('rename'); menuOpen = false"><Pencil :size="15" aria-hidden="true" focusable="false" class="shrink-0" />Переименовать</KitlaneActionButton>
          <KitlaneActionButton type="button" density="compact" appearance="plain" :disabled="loading" class="w-full !justify-start text-left" @click="emit('duplicate'); menuOpen = false"><Copy :size="15" aria-hidden="true" focusable="false" class="shrink-0" />Создать копию</KitlaneActionButton>
          <KitlaneActionButton type="button" density="compact" appearance="plain" :disabled="loading" class="w-full !justify-start text-left" @click="emit('create'); menuOpen = false"><Plus :size="15" aria-hidden="true" focusable="false" class="shrink-0" />Альтернативный вариант</KitlaneActionButton>
          <KitlaneActionButton v-if="activeStatus === 'ready_to_send'" type="button" density="compact" appearance="plain" :disabled="loading" class="w-full !justify-start text-left" @click="emit('change-status', 'sent'); menuOpen = false"><Send :size="15" aria-hidden="true" focusable="false" class="shrink-0" />Отметить отправленным</KitlaneActionButton>
          <KitlaneActionButton v-if="activeStatus !== 'draft'" type="button" density="compact" appearance="plain" :disabled="loading" class="w-full !justify-start text-left" @click="emit('change-status', 'draft'); menuOpen = false"><RotateCcw :size="15" aria-hidden="true" focusable="false" class="shrink-0" />Вернуть в черновик</KitlaneActionButton>
          <KitlaneActionButton v-if="proposals.length > 1" type="button" density="compact" appearance="plain" :disabled="loading" variant="danger" class="w-full !justify-start text-left" @click="emit('archive'); menuOpen = false"><Archive :size="15" aria-hidden="true" focusable="false" class="shrink-0" />Перенести в архив</KitlaneActionButton>
        </div>
      </div>
    </div>

    <div v-if="responseOpen" class="mt-2 flex flex-wrap items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 p-2 dark:border-amber-500/30 dark:bg-amber-500/10">
      <span class="mr-auto text-xs font-medium text-amber-900 dark:text-amber-100">Как ответил клиент?</span>
      <KitlaneActionButton type="button" density="compact" variant="primary" :disabled="loading" @click="changeResponse('approved')"><ThumbsUp :size="14" aria-hidden="true" focusable="false" class="shrink-0" />Принято</KitlaneActionButton>
      <KitlaneActionButton type="button" density="compact" :disabled="loading" @click="changeResponse('rejected')"><ThumbsDown :size="14" class="shrink-0 text-[var(--kitlane-control-danger)]" aria-hidden="true" focusable="false" /><span class="text-[var(--kitlane-control-danger)]">Отклонено</span></KitlaneActionButton>
    </div>

    <KitlaneActionButton v-if="!proposals.length" type="button" variant="primary" class="w-full" :disabled="loading" @click="emit('create')"><Plus :size="16" aria-hidden="true" focusable="false" class="shrink-0" />Создать предложение</KitlaneActionButton>
  </div>
</template>
