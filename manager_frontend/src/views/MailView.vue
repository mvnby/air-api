<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ArrowLeft, ChevronRight, LoaderCircle, Paperclip, RefreshCw } from 'lucide-vue-next';
import MailDraftEditor from '../components/mail/MailDraftEditor.vue';
import MailMessageContent from '../components/mail/MailMessageContent.vue';
import MailTenderInvitation from '../components/mail/MailTenderInvitation.vue';
import MailToolbar from '../components/mail/MailToolbar.vue';
import { emptyMailFilters, mailHref, openMailDetail, readMailLocation, returnToMailList, type MailListLocation, type MailComposeSource, type MailFilters } from '../services/mail-navigation';
import { invitationNumber, mailApi, mailCommandKey, mailStatusLabel, type MailAccount, type MailDraftFields, type MailFolder, type MailMessage } from '../services/mail-workspace-api';
import { navigateManager, replaceManagerLocation } from '../services/manager-navigation-history';
import { getApiErrorMessage } from '../utils/api-errors';

const props = defineProps<{ orderId?: number }>();
const hrefFor = (list: MailListLocation, detail?: number | 'compose') => mailHref(list, detail, window.location.search, props.orderId);
const location = defineModel<string>('location', { required: true });
const route = computed(() => readMailLocation(location.value, props.orderId));
const listHref = computed(() => hrefFor(route.value));
const detailOpen = computed(() => route.value.emailId !== null || route.value.compose);
const limit = 30;
const total = ref(0);
const pages = computed(() => Math.max(1, Math.ceil(total.value / limit)));
const items = ref<MailMessage[]>([]);
const selected = ref<MailMessage | null>(null);
const listPane = ref<HTMLElement | null>(null);
const editor = ref<InstanceType<typeof MailDraftEditor> | null>(null);
defineExpose({ save: () => editor.value?.save() ?? true });
const detailPane = ref<HTMLElement | null>(null);
const accounts = ref<MailAccount[]>([]);
const loading = ref(false);
const detailLoading = ref(false);
const syncing = ref(false);
const listError = ref('');
const detailError = ref('');
const accountsError = ref('');
const accountsLoading = ref(false);
const syncError = ref('');
const notice = ref('');
let listRequest = 0;
let detailRequest = 0;

const loadAccounts = async () => {
  accountsLoading.value = true;
  accountsError.value = '';
  try { accounts.value = (await mailApi.accounts()).items; }
  catch (cause) { accountsError.value = getApiErrorMessage(cause); }
  finally { accountsLoading.value = false; }
};
const initialAccounts = loadAccounts();

function restoreListPosition() {
  const position = window.history.state?.mailListPosition as { top: number; focusId?: number } | undefined;
  if (position?.focusId) listPane.value?.querySelector<HTMLElement>(`[data-mail-id="${position.focusId}"]`)?.focus({ preventScroll: true });
  const top = position?.top || 0;
  if (window.scrollY !== top) window.scrollTo(0, top);
}

const loadList = async (restore = false) => {
  const request = ++listRequest;
  const { folder, page, q, status, orderId } = route.value;
  loading.value = true;
  listError.value = '';
  try {
    const result = await mailApi.list({ folder, page, limit, q: q || undefined, status: status || undefined, order_id: orderId ? Number(orderId) : undefined });
    if (request !== listRequest) return;
    items.value = result.items;
    total.value = result.total;
    if (!detailOpen.value && page > pages.value) {
      await navigateManager(hrefFor({ ...route.value, page: pages.value }), {}, true);
      return;
    }
  } catch (cause) {
    if (request === listRequest) listError.value = getApiErrorMessage(cause);
  } finally {
    if (request === listRequest) loading.value = false;
  }
  await nextTick();
  if (request === listRequest && restore && !detailOpen.value && !listError.value) restoreListPosition();
};

const sync = async () => {
  if (syncing.value) return;
  syncing.value = true;
  syncError.value = '';
  notice.value = '';
  try {
    const result = await mailApi.sync();
    if (route.value.folder === 'inbox') {
      await loadList();
      notice.value = `Загружено новых писем: ${result.captured || 0}.` + (result.has_more ? ' Остались письма — нажмите «Обновить почту» ещё раз.' : ' Почта обновлена.');
    }
  } catch (cause) { syncError.value = getApiErrorMessage(cause); }
  finally { syncing.value = false; }
};

function showMessage(message: MailMessage) {
  selected.value = message;
  const list = route.value;
  const context = list.folder === message.folder ? list : { ...list, folder: message.folder, status: '', page: 1 };
  const href = hrefFor(context, message.id);
  if (location.value !== href) {
    // The server has resolved a direct link, created a draft, or moved it to the outbox.
    // Keep this history entry and the mounted editor while adopting its canonical URL.
    replaceManagerLocation(href);
    location.value = href;
  }
}

const replyAccountAvailable = computed(() => accounts.value.some(account => account.id === selected.value?.account_id));
const unavailableAccount = 'Аккаунт исходного письма недоступен. Проверьте подключение почты.';

const boundedReply = (text: string, limit: number) => text.slice(0, limit).replace(/[\uD800-\uDBFF]$/, '');

function replyFields(original: MailMessage, procedure?: string): MailDraftFields {
  let intro = '';
  if (procedure !== undefined) {
    const invitation = original.tender_invitations?.find(item => item.procedure === procedure);
    if (!invitation || original.folder !== 'inbox') throw new Error('Приглашение изменилось. Откройте письмо заново.');
    intro = `Здравствуйте!\n\nБлагодарим за приглашение по закупке ${invitationNumber(invitation)}.`;
    if (invitation.url && original.tender_invitations?.some(item =>
      item.external_id === invitation.external_id && item.procedure !== invitation.procedure)) {
      intro += `\n${invitation.url}`;
    }
  }
  const quoted = original.body_text.split('\n').map(line => `> ${line}`).join('\n');
  return {
    to: original.folder === 'inbox' ? (original.reply_to?.length ? original.reply_to : original.sender_email ? [original.sender_email] : []) : original.to,
    in_reply_to: original.message_id || undefined,
    references: [...(original.references || []), ...(original.message_id ? [original.message_id] : [])].slice(-50),
    subject: boundedReply(/^re:/i.test(original.subject) ? original.subject : `Re: ${original.subject}`, 998),
    body_text: boundedReply(`${intro}\n\n${original.sender_email || ''} писал(а):\n${quoted}`, 100_000),
    order_id: original.order_id, customer_id: original.customer_id,
  };
}

async function createDraft(previous: MailMessage | null, current: () => boolean) {
  const { orderId, customerId } = route.value;
  const state = window.history.state;
  const source: MailComposeSource | undefined = state?.mailComposeSource;
  // A retry or a history traversal must recover the same draft after a lost response.
  const key: string = state?.mailComposeKey || mailCommandKey();
  if (!state?.mailComposeKey) window.history.replaceState({ ...state, mailComposeKey: key }, '');
  const needsOriginal = source?.kind === 'reply' || (props.orderId && source?.kind === 'copy');
  const original = source && needsOriginal ? (previous?.id === source.id ? previous : await mailApi.get(source.id)) : null;
  if (!current()) return null;
  if (original) assertOrder(original);
  if (source?.kind === 'copy') return mailApi.copy(source.id, source.version, key);
  let fields: MailDraftFields = {};
  if (source?.kind === 'reply' && original) fields = replyFields(original, source.procedure);
  else {
    if (orderId) fields.order_id = Number(orderId);
    if (customerId) fields.customer_id = Number(customerId);
  }
  await initialAccounts;
  if (!current()) return null;
  if (source?.kind === 'reply') {
    const account = accounts.value.find(item => item.id === original?.account_id);
    if (!account) throw new Error(unavailableAccount);
    return mailApi.create({ ...fields, account_id: account.id }, key);
  }
  return mailApi.create({ account_id: accounts.value[0]?.id || 'system', ...fields }, key);
}

function assertOrder(message: MailMessage) {
  if (props.orderId && message.order_id !== props.orderId) throw new Error('Письмо недоступно в этом заказе');
}

async function loadDetail() {
  const request = ++detailRequest;
  const href = location.value;
  const { emailId } = route.value;
  const previous = selected.value;
  const current = () => request === detailRequest && href === window.location.pathname + window.location.search;
  selected.value = null;
  detailError.value = '';
  detailLoading.value = true;
  try {
    const message = emailId !== null ? await mailApi.get(emailId) : await createDraft(previous, current);
    if (!message || !current()) return;
    assertOrder(message);
    showMessage(message);
    if (emailId === null && message.folder === route.value.folder) void loadList();
  } catch (cause) {
    if (request === detailRequest) detailError.value = getApiErrorMessage(cause);
  } finally {
    if (request === detailRequest) detailLoading.value = false;
  }
}

watch([listHref, detailOpen], ([href, open], [previous]) => {
  if (href !== previous || !open) {
    notice.value = '';
    syncError.value = '';
    void loadList(!open);
  }
}, { immediate: true });

watch(location, async () => {
  ++detailRequest;
  if (!detailOpen.value) {
    selected.value = null;
    detailLoading.value = false;
    detailError.value = '';
    return;
  }
  if (selected.value && route.value.emailId === selected.value.id) return;
  void loadDetail();
  await nextTick();
  if (window.scrollY) window.scrollTo(0, 0);
  detailPane.value?.focus({ preventScroll: true });
}, { immediate: true });

onBeforeUnmount(() => { ++listRequest; ++detailRequest; });

const open = (id: number) => openMailDetail(hrefFor(route.value, id), detailOpen.value, undefined, id);
const compose = (kind?: MailComposeSource['kind'], procedure?: string) => {
  const original = kind ? selected.value : null;
  const source = original && kind ? { kind, id: original.id, version: original.version, procedure } : undefined;
  const list = { ...emptyMailFilters(), folder: 'drafts' as const, page: 1, orderId: original?.order_id ? String(original.order_id) : '' };
  return openMailDetail(hrefFor(list, 'compose'), detailOpen.value, source);
};
const back = () => returnToMailList(route.value, hrefFor(route.value));
const switchFolder = (folder: MailFolder) => navigateManager(hrefFor({ ...route.value, folder, status: '', page: 1 }));
const applyFilters = (filters: MailFilters) => navigateManager(hrefFor({ ...route.value, ...filters, page: 1 }), {}, true);
const paginate = (page: number) => navigateManager(hrefFor({ ...route.value, page }), {}, true);
const saved = (message: MailMessage) => {
  if (message.folder === route.value.folder) selected.value = message;
  else showMessage(message);
  const index = items.value.findIndex(item => item.id === message.id);
  if (index >= 0) items.value[index] = message;
};
</script>

<template>
  <div :class="orderId ? '' : 'min-h-screen'" class="bg-slate-50 p-3 text-slate-900 dark:bg-slate-950 dark:text-slate-100 sm:p-6">
    <div class="mx-auto max-w-7xl">
      <MailToolbar :class="detailOpen ? 'hidden lg:block' : ''" class="mb-3 sm:mb-4" :order-scoped="Boolean(orderId)" :folder="route.folder" :filters="route"
        :creating="route.compose && detailLoading" @folder="switchFolder" @compose="compose()" @apply="applyFilters" />
      <div class="grid min-w-0 items-start gap-4" :class="detailOpen ? 'lg:grid-cols-[minmax(260px,1fr)_minmax(0,2fr)]' : ''">
        <section ref="listPane" aria-label="Список писем" class="min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
          :class="detailOpen ? 'hidden lg:block' : ''">
          <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-3 py-1 text-xs text-slate-500 dark:border-slate-800">
            <span role="status">{{ loading ? 'Загружаем письма…' : listError ? 'Ошибка загрузки' : `Писем: ${total}` }}</span>
            <div class="flex items-center gap-1">
              <button v-if="!orderId && route.folder === 'inbox'" type="button" class="min-h-9 rounded-lg px-2 font-semibold text-brand-700 disabled:opacity-50 dark:text-brand-300" :disabled="syncing" @click="sync">{{ syncing ? 'Обновляем почту…' : 'Обновить почту' }}</button>
              <button type="button" class="inline-flex h-9 w-9 items-center justify-center rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="Обновить список писем" title="Обновить список писем" :disabled="loading" @click="loadList()"><RefreshCw class="h-4 w-4" :class="{ 'animate-spin': loading }" /></button>
            </div>
          </div>
          <p v-if="notice" role="status" class="px-4 py-2 text-sm text-emerald-700 dark:text-emerald-300">{{ notice }}</p>
          <p v-if="syncError" role="alert" class="px-4 py-2 text-sm text-red-700 dark:text-red-300">{{ syncError }}</p>
          <p v-if="listError" role="alert" class="space-x-2 p-4 text-sm text-red-700 dark:text-red-300"><span>{{ listError }}</span><button type="button" class="font-semibold underline" @click="loadList(true)">Повторить</button></p>
          <p v-else-if="!loading && !items.length" class="p-5 text-sm text-slate-500">Писем не найдено.</p>
          <ul v-else-if="!loading" class="divide-y divide-slate-200 dark:divide-slate-800">
            <li v-for="message in items" :key="message.id">
              <button type="button" :data-mail-id="message.id" class="group flex w-full min-w-0 items-center gap-2 px-4 py-3 text-left hover:bg-slate-50 focus-visible:outline-offset-[-3px] dark:hover:bg-slate-800"
                :aria-current="route.emailId === message.id ? 'true' : undefined" :class="{ 'bg-brand-50 dark:bg-brand-950/30': route.emailId === message.id }" @click="open(message.id)">
                <span class="min-w-0 flex-1 space-y-1">
                  <span class="flex flex-wrap items-center justify-between gap-x-2 text-xs text-slate-500"><span>{{ mailStatusLabel(message.status) }}</span><time>{{ new Date(message.updated_at || message.created_at).toLocaleString('ru-RU') }}</time></span>
                  <span class="line-clamp-2 break-words text-sm font-semibold sm:text-base">{{ message.subject || 'Без темы' }}</span>
                  <span class="block truncate text-xs text-slate-500">{{ message.folder === 'inbox' ? message.sender_email : message.to.join(', ') || 'Получатель не указан' }}</span>
                  <span v-if="message.attachments.length" class="flex items-center gap-1 text-xs text-slate-500"><Paperclip class="h-3 w-3" />{{ message.attachments.length }} влож.</span>
                </span>
                <ChevronRight class="h-4 w-4 shrink-0 text-slate-400 group-hover:text-brand-600" />
              </button>
            </li>
          </ul>
          <footer v-if="pages > 1 && !listError" aria-label="Страницы писем" class="flex items-center justify-between gap-2 border-t border-slate-200 px-3 py-1 text-sm dark:border-slate-800">
            <button type="button" :disabled="route.page <= 1 || loading" class="min-h-10 px-2 disabled:opacity-40" @click="paginate(route.page - 1)">Назад</button>
            <span>{{ route.page }} / {{ pages }}</span>
            <button type="button" :disabled="route.page >= pages || loading" class="min-h-10 px-2 disabled:opacity-40" @click="paginate(route.page + 1)">Далее</button>
          </footer>
        </section>

        <section v-if="detailOpen" ref="detailPane" tabindex="-1" aria-label="Открытое письмо" class="flex min-w-0 flex-col gap-2 focus:outline-none">
          <button type="button" class="inline-flex min-h-11 items-center gap-1.5 self-start rounded-lg px-1 text-sm font-semibold text-brand-700 dark:text-brand-300 lg:hidden" @click="back"><ArrowLeft class="h-4 w-4" />Назад к письмам</button>
          <p v-if="accountsError" role="alert" class="rounded-xl bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950 dark:text-amber-100">{{ accountsError }} <button type="button" class="font-semibold underline" @click="loadAccounts">Повторить загрузку аккаунтов</button></p>
          <div v-if="detailLoading || detailError" class="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <p v-if="detailLoading" role="status" class="flex items-center gap-2 text-sm"><LoaderCircle class="h-4 w-4 animate-spin" />{{ route.compose ? 'Создаём черновик…' : 'Загружаем письмо…' }}</p>
            <div v-else role="alert" class="space-y-2 text-sm"><p class="text-red-700 dark:text-red-300">{{ detailError }}</p><button type="button" class="min-h-10 rounded-lg border px-3 font-semibold" @click="loadDetail">Повторить</button></div>
            <button type="button" class="mt-2 hidden text-sm font-semibold text-slate-500 lg:inline-block" @click="back">Назад к письмам</button>
          </div>
          <MailDraftEditor ref="editor" :fixed-order="Boolean(orderId)" v-else-if="selected?.status === 'draft'" :key="selected.id" :initial="selected" :accounts="accounts" :accounts-loading="accountsLoading" mailbox @saved="saved" @close="back" @deleted="back" />
          <div v-else-if="selected" class="min-w-0 space-y-4 rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 sm:p-5">
            <header class="flex items-start justify-between gap-3"><h2 class="min-w-0 break-words text-lg font-bold">{{ selected.subject || 'Без темы' }}</h2><button type="button" class="hidden shrink-0 text-sm font-semibold text-slate-500 lg:inline-block" @click="back">Закрыть</button></header>
            <MailMessageContent :message="selected" />
            <template v-if="selected.folder === 'inbox'">
              <MailTenderInvitation
                v-for="invitation in selected.tender_invitations" :key="`${selected.id}:${invitation.procedure}`"
                :message-id="selected.id" :invitation="invitation" :can-reply="replyAccountAvailable"
                @reply="compose('reply', invitation.procedure)"
              />
            </template>
            <p v-if="(selected.folder === 'inbox' || selected.status === 'sent') && !accountsLoading && !replyAccountAvailable"
              role="alert" class="kitlane-hint" data-state="error">{{ unavailableAccount }}</p>
            <div class="flex flex-wrap gap-3">
              <button v-if="selected.folder === 'inbox' || selected.status === 'sent'" type="button" class="rounded-xl bg-brand-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50" :disabled="!replyAccountAvailable" @click="compose('reply')">Ответить</button>
              <button v-if="['sent', 'failed'].includes(selected.status)" type="button" class="rounded-xl border border-slate-300 px-4 py-2 text-sm dark:border-slate-700" @click="compose('copy')">Создать новый черновик с теми же файлами</button>
              <button v-if="['pending', 'sending', 'unknown'].includes(selected.status)" type="button" class="text-sm font-semibold text-brand-700 dark:text-brand-300" @click="loadDetail">Проверить статус</button>
            </div>
            <p v-if="selected.status === 'sent'" class="text-xs text-slate-500">Это сохранённая история отправки. Почтовый сервер принял письмо; доставка адресату не подтверждена.</p>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>
