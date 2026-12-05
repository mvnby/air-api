<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { FilePenLine, Inbox, Mail, Plus, Search, Send, X } from 'lucide-vue-next';
import { emptyMailFilters, type MailFilters } from '../../services/mail-navigation';
import { mailStatusLabel, type MailFolder } from '../../services/mail-workspace-api';

const props = defineProps<{ folder: MailFolder; filters: MailFilters; creating: boolean; orderScoped?: boolean }>();
const emit = defineEmits<{ folder: [folder: MailFolder]; apply: [filters: MailFilters]; compose: [] }>();
const folders = [
  { value: 'inbox', label: 'Входящие', icon: Inbox },
  { value: 'outbox', label: 'Исходящие', icon: Send },
  { value: 'drafts', label: 'Черновики', icon: FilePenLine },
] as const;
const expanded = ref(false);
const form = ref(emptyMailFilters());
const searchInput = ref<HTMLInputElement | null>(null);
const toggle = ref<HTMLButtonElement | null>(null);
const activeCount = computed(() => [props.filters.q, props.filters.status, props.orderScoped ? null : props.filters.orderId].filter(Boolean).length);
const close = async () => {
  expanded.value = false;
  await nextTick();
  toggle.value?.focus({ preventScroll: true });
};
const togglePanel = async () => {
  if (expanded.value) return close();
  form.value = { q: props.filters.q, status: props.filters.status, orderId: props.filters.orderId };
  expanded.value = true;
  await nextTick();
  searchInput.value?.focus({ preventScroll: true });
};
const apply = (filters: MailFilters) => {
  emit('apply', { ...filters, q: filters.q.trim() });
  void close();
};
watch(() => props.folder, () => { expanded.value = false; });
</script>

<template>
  <header class="space-y-3">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h1 class="flex items-center gap-2 text-xl font-bold sm:text-2xl"><Mail class="h-5 w-5 text-brand-600 sm:h-6 sm:w-6" /> {{ orderScoped ? 'Переписка' : 'Почта' }}</h1>
      <div class="flex items-center gap-1.5">
        <button ref="toggle" type="button" aria-controls="mail-filters" :aria-expanded="expanded"
          :aria-label="activeCount ? `Поиск и фильтры, активно: ${activeCount}` : 'Поиск и фильтры'" title="Поиск и фильтры"
          class="inline-flex min-h-11 min-w-11 items-center justify-center gap-1.5 rounded-xl border px-2.5 text-sm font-semibold"
          :class="activeCount || expanded ? 'border-brand-500 bg-brand-50 text-brand-800 dark:bg-brand-950 dark:text-brand-200' : 'border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900'"
          @click="togglePanel">
          <X v-if="expanded" class="h-4 w-4" /><Search v-else class="h-4 w-4" />
          <span class="hidden sm:inline">Поиск и фильтры</span>
          <span v-if="activeCount" class="rounded-full bg-brand-600 px-1.5 text-xs text-white">{{ activeCount }}</span>
        </button>
        <button type="button" class="inline-flex min-h-11 items-center gap-1.5 rounded-xl bg-brand-600 px-3 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-50" :disabled="creating" @click="emit('compose')">
          <Plus class="h-4 w-4" />Новое письмо
        </button>
      </div>
    </div>
    <nav aria-label="Папки почты" class="inline-grid max-w-full grid-cols-3 gap-0.5 rounded-xl border border-slate-200 bg-slate-100 p-0.5 dark:border-slate-700 dark:bg-slate-800">
      <button v-for="item in folders" :key="item.value" type="button" :aria-current="folder === item.value ? 'page' : undefined"
        class="inline-flex min-h-10 items-center justify-center gap-1.5 rounded-[10px] px-2 text-xs font-semibold sm:px-4 sm:text-sm"
        :class="folder === item.value ? 'bg-white text-brand-800 shadow-sm dark:bg-slate-700 dark:text-brand-200' : 'text-slate-600 hover:text-slate-900 dark:text-slate-300'"
        @click="emit('folder', item.value)"><component :is="item.icon" class="hidden h-4 w-4 sm:block" />{{ item.label }}</button>
    </nav>
    <form v-show="expanded" id="mail-filters" role="search" aria-label="Поиск и фильтры писем"
      class="grid gap-3 rounded-xl border border-slate-200 bg-white p-3 text-sm dark:border-slate-700 dark:bg-slate-900 sm:grid-cols-2"
      @submit.prevent="apply(form)" @keydown.esc.stop.prevent="close">
      <label class="font-medium sm:col-span-2">Поиск писем
        <input ref="searchInput" v-model="form.q" type="search" placeholder="Тема, адрес или текст" class="mail-filter-input" />
      </label>
      <label v-if="folder !== 'inbox'" class="font-medium">Статус письма
        <select v-model="form.status" class="mail-filter-input"><option value="">Все статусы</option><option v-for="status in ['draft', 'pending', 'sending', 'sent', 'failed', 'unknown']" :key="status" :value="status">{{ mailStatusLabel(status) }}</option></select>
      </label>
      <label v-if="!orderScoped" class="font-medium">Номер заказа
        <input v-model="form.orderId" inputmode="numeric" pattern="[1-9][0-9]*" aria-label="Фильтр по заказу" placeholder="Любой заказ" class="mail-filter-input" />
      </label>
      <div class="flex items-center justify-between gap-2 sm:col-span-2">
        <button type="button" class="min-h-10 px-2 font-semibold text-slate-600 disabled:opacity-40 dark:text-slate-300" :disabled="!activeCount && !form.q && !form.status && !form.orderId" @click="apply(emptyMailFilters())">Сбросить фильтры</button>
        <button type="submit" class="min-h-10 rounded-lg bg-brand-600 px-4 font-semibold text-white">Найти</button>
      </div>
    </form>
  </header>
</template>

<style scoped>
.mail-filter-input { @apply mt-1 block min-h-10 w-full min-w-0 rounded-lg border border-slate-300 bg-transparent px-3 font-normal dark:border-slate-700 dark:bg-slate-900; }
</style>
