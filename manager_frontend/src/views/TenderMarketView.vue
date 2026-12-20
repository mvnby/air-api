<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { ManagerTenderModuleService, type TenderMarketItem, type TenderMarketResults, type TenderSourceHealth } from '../client';
import KitlaneActionButton from '../components/ui/KitlaneActionButton.vue';
import TenderMarketEvidencePanel from '../features/tenders/TenderMarketEvidencePanel.vue';
import { openManagerChild, replaceManagerLocation, returnToManager } from '../services/manager-navigation-history';
import { orderPageUrl } from '../services/order-navigation';
import { getApiErrorMessage } from '../utils/api-errors';

defineProps<{ canManageSettings?: boolean }>();
const params = new URLSearchParams(window.location.search);
const fromInbox = params.get('from') === 'inbox';
const inboxReturn = window.history.state?.managerReturn?.href;
const inboxPath = typeof inboxReturn === 'string' && inboxReturn.split('?')[0] === '/manager/leads' ? inboxReturn : '/manager/leads?source=belzakupki';
const modes = [
  { value: 'match', label: 'Подходят' },
  { value: 'review', label: 'На проверке' },
  { value: 'archive', label: 'Архив' },
] as const;
const mode = ref(modes.find((item) => item.value === params.get('show'))?.value ?? 'match');
const archive = computed(() => mode.value === 'archive');
const profile = ref((params.get('profile') || '').slice(0, 96));
const rows = ref<TenderMarketItem[]>([]);
const result = ref<TenderMarketResults | null>(null);
const loading = ref(false);
const error = ref('');
const openEvidenceId = ref<number | null>(null);
const nextId = computed(() => result.value?.next_before_id);
const portalName: Record<string, string> = {
  goszakupki_by: 'Госзакупки',
  gias_by: 'ГИАС',
  icetrade_by: 'ICETRADE',
  butb_by: 'БУТБ',
};
const sourceWarning: Record<TenderSourceHealth['state'], string> = {
  ok: '',
  blocked: 'Доступ заблокирован',
  failed: 'Ошибка поиска',
  stale: 'Данные устарели',
  unknown: 'Состояние неизвестно',
};
const crmPath = (link: NonNullable<TenderMarketItem['crm_link']>) => link.kind === 'incoming'
  ? `/manager/leads?kind=order&itemId=${link.id}&from=market` : orderPageUrl(link.id, window.location.pathname + window.location.search);
const formatDate = (value: string) => new Intl.DateTimeFormat('ru-BY', {
  timeZone: 'Europe/Minsk', dateStyle: 'medium',
}).format(new Date(value));
const formatSync = (value: string) => new Intl.DateTimeFormat('ru-BY', {
  timeZone: 'Europe/Minsk', dateStyle: 'short', timeStyle: 'short',
}).format(new Date(value));
const publicationUrl = (value: string) => {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' ? url.href : undefined;
  } catch { return undefined; }
};
let version = 0;

async function load(more = false) {
  if (more && (loading.value || !nextId.value)) return;
  const requestVersion = ++version;
  loading.value = true;
  error.value = '';
  if (!more) {
    rows.value = [];
    openEvidenceId.value = null;
  }
  try {
    const page = await ManagerTenderModuleService.listManagerTenderMarket(
      mode.value, profile.value || undefined, more ? nextId.value ?? undefined : undefined,
      more ? result.value?.settings_version : undefined,
    );
    if (requestVersion !== version) return;
    rows.value = more ? [...rows.value, ...page.items] : page.items;
    result.value = page;
  } catch (reason) {
    if (requestVersion === version) error.value = getApiErrorMessage(reason);
  } finally {
    if (requestVersion === version) loading.value = false;
  }
}

watch([mode, profile], () => {
  const url = new URL(window.location.href);
  if (url.pathname === '/manager/tenders' || url.pathname === '/manager/tenders/') {
    if (mode.value === 'match') url.searchParams.delete('show'); else url.searchParams.set('show', mode.value);
    if (profile.value) url.searchParams.set('profile', profile.value); else url.searchParams.delete('profile');
    replaceManagerLocation(url.pathname + url.search);
  }
  void load();
});
onMounted(() => void load());
onBeforeUnmount(() => { version++; });
</script>

<template>
  <main class="mx-auto max-w-5xl space-y-5 p-4 sm:p-8">
    <header class="flex flex-wrap items-baseline justify-between gap-3">
      <div><a v-if="fromInbox" :href="inboxPath" class="text-sm font-semibold text-brand-700 underline" @click.exact.prevent="returnToManager(inboxPath)">Ко входящим</a><h1 class="text-2xl font-bold">Мониторинг тендеров</h1></div>
      <a v-if="canManageSettings" href="/manager/settings?tab=modules" @click.exact.prevent="openManagerChild('/manager/settings?tab=modules')" class="text-sm font-semibold text-brand-700 underline">Настройки поиска</a>
    </header>
    <div class="flex flex-wrap items-end gap-3">
      <div class="flex flex-wrap gap-2" role="group" aria-label="Выдача тендеров">
        <KitlaneActionButton v-for="item in modes" :key="item.value" density="compact"
          :variant="mode === item.value ? 'primary' : 'neutral'" :aria-pressed="mode === item.value"
          @click="mode = item.value">{{ item.label }}</KitlaneActionButton>
      </div>
      <label v-if="result?.profile_names.length" class="kitlane-field kitlane-field--compact max-w-full">
        <span class="kitlane-label">Профиль</span>
        <select v-model="profile" class="kitlane-control kitlane-control--compact">
          <option value="">Все профили</option>
          <option v-for="name in result.profile_names" :key="name" :value="name">{{ name }}</option>
        </select>
      </label>
    </div>
    <p v-if="loading" role="status" class="text-sm text-slate-500">Проверяем публикации по профилю…</p>
    <p v-if="error" role="alert" class="text-sm text-red-700">{{ error }}</p>
    <KitlaneActionButton v-if="error" density="compact" @click="load()">Обновить</KitlaneActionButton>
    <section v-if="!error && result && (result.source_health?.length || result.last_sync_at || result.syncing || result.sync_failing || result.import_health)"
      aria-label="Обновление тендеров" class="kitlane-hint space-y-2">
      <template v-if="result.source_health?.length">
        <p class="font-semibold">Последний успешный поиск по площадкам</p>
        <dl class="grid grid-cols-2 gap-3 md:grid-cols-4">
          <div v-for="entry in result.source_health" :key="entry.source">
            <dt class="font-semibold">{{ portalName[entry.source] }}</dt>
            <dd>{{ entry.last_success_at ? formatSync(entry.last_success_at) : 'Нет данных' }}</dd>
            <dd v-if="sourceWarning[entry.state]" class="kitlane-hint font-semibold" data-state="error">{{ sourceWarning[entry.state] }}</dd>
          </div>
        </dl>
      </template>
      <div class="flex flex-wrap gap-x-4 gap-y-1">
        <span v-if="result.last_sync_at">Последний полный обход {{ formatSync(result.last_sync_at) }}</span>
        <span v-if="result.sync_failing" class="kitlane-hint font-semibold" data-state="error">Не удалось обновить ленту</span>
        <span v-else-if="result.syncing">Идёт обновление ленты</span>
        <span v-if="result.import_health">
          Последний успешный импорт во входящие {{ result.import_health.last_success_at ? formatSync(result.import_health.last_success_at) : '— нет данных' }}
          <strong v-if="result.import_health.failing" class="kitlane-hint" data-state="error"> · Ошибка импорта</strong>
        </span>
        <span>Время по Минску</span>
      </div>
    </section>
    <p v-if="archive" class="kitlane-hint">Здесь собраны процедуры с истёкшим сроком подачи предложений.</p>
    <div v-if="!error && !loading && !rows.length" class="text-sm text-slate-500">
      {{ result?.last_sync_at ? 'В этой части выдачи нет подходящих публикаций.' : 'Публикации появятся после синхронизации источника.' }}
    </div>
    <ul v-if="rows.length" class="space-y-2">
      <li v-for="row in rows" :key="row.id" class="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <a v-if="!archive && publicationUrl(row.source_url)" :href="publicationUrl(row.source_url)" target="_blank" rel="noopener noreferrer" class="break-words font-semibold text-brand-700 underline">{{ row.title }}</a>
        <p v-else class="break-words font-semibold">{{ row.title }}</p>
        <p class="kitlane-hint mt-1">
          {{ portalName[row.source] || row.source }}<span v-if="row.deadline_at"> · {{ archive ? 'Срок истёк ' + formatSync(row.deadline_at) : 'До ' + formatDate(row.deadline_at) }}</span>
        </p>
        <p class="mt-2 text-xs">{{ row.profiles.map((item) => item.name).join(' · ') }}</p>
        <template v-if="!archive">
          <a v-if="row.crm_link" :href="crmPath(row.crm_link)" class="mr-3 inline-flex min-h-11 items-center text-sm font-semibold text-brand-700 underline" @click.exact.prevent="openManagerChild(crmPath(row.crm_link))">{{ row.crm_link.kind === 'incoming' ? 'Открыть во входящих' : 'Открыть заказ' }} №{{ row.crm_link.id }}</a>
          <KitlaneActionButton density="compact" class="mt-2"
            :aria-expanded="openEvidenceId === row.id" @click="openEvidenceId = openEvidenceId === row.id ? null : row.id"
          >ТЗ и оригиналы</KitlaneActionButton>
          <TenderMarketEvidencePanel v-if="openEvidenceId === row.id" :publication-id="row.id" />
        </template>
      </li>
    </ul>
    <KitlaneActionButton v-if="nextId && !error" density="compact" :disabled="loading" @click="load(true)">Следующие публикации</KitlaneActionButton>
  </main>
</template>
