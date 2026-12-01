<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import {
  ArrowRight, ChevronDown, Info, LoaderCircle, Mail, Megaphone, Phone, Search,
  UserRound, Wrench, X, Zap,
} from 'lucide-vue-next';
import { useDrawerFocusTrap } from '../../composables/useDrawerFocusTrap';
import { api } from '../../api';
import { ManagerLeadsService } from '../../client/services/ManagerLeadsService';
import type { LeadsInboxItemResponse } from '../../api';
import type { ManagerCustomerBranchItemResponse, ManagerOrderUpdatePayload } from '../../client';
import { useBelarusPhoneMask } from '../../composables/useBelarusPhoneMask';
import { useB2BLookup } from '../../composables/useB2BLookup';
import AddressSuggestInput from '../ui/AddressSuggestInput.vue';
import OrderAttachmentsPanel from '../service-attachments/OrderAttachmentsPanel.vue';
import LeadBusinessRequisites from './LeadBusinessRequisites.vue';
import LeadCustomerTypeChooser, { type LeadCustomerType } from './LeadCustomerTypeChooser.vue';
import { notify } from '../../services/ui-feedback';
import { getApiErrorMessage } from '../../utils/api-errors';
import OrderScenarioSelector, { type OrderScenarioOption } from '../orders/OrderScenarioSelector.vue';
import type { ManagerCatalogCustomerItemResponse } from '../../client';

const props = defineProps<{
  lead: LeadsInboxItemResponse;
}>();

const emit = defineEmits<{
  (e: 'close'): void;
  (e: 'success', orderId: number): void;
}>();

type CustomerTypeChoice = '' | LeadCustomerType;
type OptionalSectionKey = 'contacts' | 'company' | 'branch' | 'extra';

const isCustomerType = (value: unknown): value is Exclude<CustomerTypeChoice, ''> =>
  value === 'individual' || value === 'individual_entrepreneur' || value === 'company';

const isBusinessCustomerType = (value: CustomerTypeChoice) => (
  value === 'individual_entrepreneur' || value === 'company'
);

const cleanText = (value: unknown) => {
  const cleaned = String(value ?? '').trim();
  return cleaned || undefined;
};

const isLoading = ref(false);
const attemptedSubmit = ref(false);

const initialCustomerType = isCustomerType(props.lead.customer_type) ? props.lead.customer_type : '';
const customerType = ref<CustomerTypeChoice>(initialCustomerType);
const customerTypeChosenByManager = ref(false);
const scenarioOptions = ref<OrderScenarioOption[]>([]);
const scenario = ref<OrderScenarioOption | null>(null);

const customerName = ref(props.lead.customer_name || props.lead.customer_full_legal_name || '');
const customerPhone = ref(props.lead.phone || '');
const customerEmail = ref(props.lead.email || '');
const phoneInputRef = ref<HTMLInputElement | null>(null);
const { unmaskedValue: unmaskedPhone } = useBelarusPhoneMask(phoneInputRef, customerPhone, { lazy: false });

const customerDeliveryAddress = ref(props.lead.customer_delivery_address || '');
const companyName = ref(props.lead.customer_name || '');
const companyInn = ref(props.lead.customer_inn || '');
const companyFullLegalName = ref(props.lead.customer_full_legal_name || '');
const companyLegalAddress = ref('');
const companyIban = ref('');
const companyBic = ref('');
const companyBankName = ref('');

const objectType = ref(props.lead.object_type || '');
const equipmentClass = ref(props.lead.equipment_class || '');
const marketingSource = ref(props.lead.marketing_source || '');
const managerComment = ref(props.lead.comment || '');

const optionalSections = ref<Record<OptionalSectionKey, boolean>>({
  contacts: false,
  company: false,
  branch: false,
  extra: false,
});

const existingCustomerId = ref<number | null>(null);
const customerCandidates = ref<ManagerCatalogCustomerItemResponse[]>([]);
const customerBranches = ref<ManagerCustomerBranchItemResponse[]>([]);
const selectedBranchId = ref<number | null>(null);
const branchesLoading = ref(false);
const newBranchName = ref('');
const newBranchAddress = ref('');
const creatingBranch = ref(false);

const { lookupCompany, lookupBank, invalidateLookups, isEgrLoading, isBankLoading } = useB2BLookup({
  companyInput: () => companyInn.value,
  bankInput: () => companyIban.value,
  context: [() => props.lead, () => props.lead.id, () => customerType.value, () => existingCustomerId.value],
});
const dialog = ref<HTMLElement | null>(null);
const { captureFocus, focusContainer, trapFocus } = useDrawerFocusTrap(dialog);
onMounted(() => { captureFocus(); focusContainer(); });

const close = () => {
  invalidateLookups();
  emit('close');
};

function closeOnEscape(event: KeyboardEvent) {
  // Native selects and the address suggestion list consume Escape themselves.
  if (event.defaultPrevented || (event.target instanceof Element
    && event.target.closest('select, [role="combobox"][aria-expanded="true"]'))) return;
  event.stopPropagation();
  event.preventDefault();
  close();
}

const searchTimeout = ref<number | null>(null);
const searchStatus = ref<'idle' | 'searching' | 'found' | 'not_found'>('idle');
const foundCustomerName = ref('');
let customerSearchRequestId = 0;
let branchesRequestId = 0;
const selectedBranch = computed(() => customerBranches.value.find((branch) => branch.id === selectedBranchId.value) || null);

const missingCustomerType = computed(() => !customerType.value);
const missingServiceType = computed(() => !scenario.value);
const missingCustomerName = computed(() => !existingCustomerId.value && !cleanText(
  isBusinessCustomerType(customerType.value)
    ? (companyName.value || companyFullLegalName.value || customerName.value)
    : customerName.value,
));
const selectedCustomer = computed(() => customerCandidates.value.find((item) => item.id === existingCustomerId.value) || null);
const customerTypeConflict = computed(() => Boolean(
  selectedCustomer.value && customerType.value && selectedCustomer.value.type !== customerType.value,
));
const canSubmit = computed(() => !isLoading.value && !missingCustomerType.value && !missingServiceType.value && !missingCustomerName.value && !customerTypeConflict.value);

api.getManagerOrderScenarios().then((response) => {
  scenarioOptions.value = response.items;
  scenario.value = props.lead.workflow_type || props.lead.service_type
    ? response.items.find((item: OrderScenarioOption) => item.service_type === props.lead.service_type && (!props.lead.workflow_type || item.workflow_type === props.lead.workflow_type)) || null
    : null;
}).catch(() => notify('Не удалось загрузить сценарии заказов', 'error'));

const selectCustomerType = (value: Exclude<CustomerTypeChoice, ''>) => {
  customerType.value = value;
  customerTypeChosenByManager.value = true;
  searchCustomer();
};

const resetBranches = () => {
  branchesRequestId += 1;
  customerBranches.value = [];
  selectedBranchId.value = null;
  newBranchName.value = '';
  newBranchAddress.value = '';
};

const loadBranches = async (customerId: number) => {
  const requestId = ++branchesRequestId;
  branchesLoading.value = true;
  try {
    const response = await api.getManagerCustomerBranches(customerId);
    if (requestId !== branchesRequestId || existingCustomerId.value !== customerId) return;
    customerBranches.value = response.items || [];
    const hasCurrent = selectedBranchId.value
      ? customerBranches.value.some((branch) => branch.id === selectedBranchId.value)
      : false;
    selectedBranchId.value = hasCurrent ? selectedBranchId.value : null;
  } catch (error) {
    if (requestId !== branchesRequestId) return;
    console.error('Failed to load customer branches', error);
    resetBranches();
  } finally {
    if (requestId === branchesRequestId) {
      branchesLoading.value = false;
    }
  }
};

const searchCustomer = async () => {
  const requestId = ++customerSearchRequestId;
  existingCustomerId.value = null;
  foundCustomerName.value = '';
  resetBranches();
  const query = isBusinessCustomerType(customerType.value)
    ? companyInn.value
    : (unmaskedPhone.value || customerPhone.value);
  if (!query || query.length < 5) {
    searchStatus.value = 'idle';
    existingCustomerId.value = null;
    foundCustomerName.value = '';
    customerCandidates.value = [];
    resetBranches();
    return;
  }

  try {
    searchStatus.value = 'searching';
    const res = await api.getManagerCustomers(1, 10, query);
    if (requestId !== customerSearchRequestId) return;
    customerCandidates.value = res.items || [];
    if (customerCandidates.value.length) {
      searchStatus.value = 'found';
      return;
    }
    existingCustomerId.value = null;
    searchStatus.value = 'not_found';
    foundCustomerName.value = '';
    resetBranches();
  } catch (e) {
    if (requestId !== customerSearchRequestId) return;
    console.error('Customer search failed', e);
    searchStatus.value = 'idle';
    existingCustomerId.value = null;
    foundCustomerName.value = '';
    customerCandidates.value = [];
    resetBranches();
  }
};

const selectCustomerCandidate = async (match: ManagerCatalogCustomerItemResponse) => {
  existingCustomerId.value = match.id;
  foundCustomerName.value = match.name || match.full_legal_name || 'Неизвестно';
  const matchType = isCustomerType(match.type) ? match.type : '';
  if (matchType && !customerTypeChosenByManager.value) customerType.value = matchType;
  if (!customerName.value) customerName.value = match.name || match.full_legal_name || '';
  if (!customerEmail.value) customerEmail.value = match.email || '';
  if (!companyInn.value) companyInn.value = match.inn || '';
  if (!companyFullLegalName.value) companyFullLegalName.value = match.full_legal_name || '';
  await loadBranches(match.id);
};

const useSelectedCustomerType = () => {
  const match = selectedCustomer.value;
  if (match && isCustomerType(match.type)) {
    customerType.value = match.type;
    customerTypeChosenByManager.value = false;
  }
};

const onSearchInput = () => {
  existingCustomerId.value = null;
  foundCustomerName.value = '';
  resetBranches();
  if (searchTimeout.value) clearTimeout(searchTimeout.value);
  searchTimeout.value = window.setTimeout(searchCustomer, 500);
};

watch(() => props.lead, () => {
  if (customerPhone.value || companyInn.value) {
    searchCustomer();
  }
}, { immediate: true });

const onInnBlur = async () => {
  if (!companyInn.value || companyInn.value.length !== 9) return;
  await lookupCompany(companyInn.value, data => {
    if (!companyFullLegalName.value) companyFullLegalName.value = data.fullLegalName || '';
    if (!companyLegalAddress.value) companyLegalAddress.value = data.legalAddress || '';
    if (!companyName.value) companyName.value = data.fullLegalName || '';
  });
};

const onIbanBlur = async () => {
  if (!companyIban.value || companyIban.value.length < 15) return;
  await lookupBank(companyIban.value, data => {
    if (!companyBankName.value) companyBankName.value = data.bankName || '';
    if (!companyBic.value) companyBic.value = data.bic || '';
  });
};

const createBranchForExistingCustomer = async () => {
  if (!existingCustomerId.value || creatingBranch.value) return;
  const deliveryAddress = newBranchAddress.value.trim();
  if (!deliveryAddress) {
    notify('Введите адрес филиала', 'error');
    return;
  }
  creatingBranch.value = true;
  try {
    const created = await api.createManagerCustomerBranch(existingCustomerId.value, {
      name: newBranchName.value.trim() || undefined,
      delivery_address: deliveryAddress,
      is_default: customerBranches.value.length === 0,
    });
    customerBranches.value = [created, ...customerBranches.value.filter((branch) => branch.id !== created.id)];
    selectedBranchId.value = created.id;
    customerDeliveryAddress.value = created.delivery_address;
    newBranchName.value = '';
    newBranchAddress.value = '';
  } catch (error) {
    console.error('Failed to create branch', error);
    notify('Не удалось создать филиал', 'error');
  } finally {
    creatingBranch.value = false;
  }
};

const onSelectedBranchChange = () => {
  const branch = selectedBranch.value;
  if (!branch) return;
  customerDeliveryAddress.value = branch.delivery_address;
};

const sectionSummary = (key: OptionalSectionKey) => {
  if (key === 'contacts') {
    return [customerName.value, customerPhone.value, customerEmail.value, customerDeliveryAddress.value]
      .filter(Boolean)
      .slice(0, 2)
      .join(' · ') || 'можно заполнить позже';
  }
  if (key === 'company') {
    return [companyInn.value ? `УНП ${companyInn.value}` : '', companyFullLegalName.value || companyName.value]
      .filter(Boolean)
      .join(' · ') || 'реквизиты не обязательны';
  }
  if (key === 'branch') {
    return selectedBranch.value?.name || objectType.value || 'филиал и объект не обязательны';
  }
  return [marketingSource.value, equipmentClass.value].filter(Boolean).join(' · ') || 'дополнения не обязательны';
};

const buildPayload = (): ManagerOrderUpdatePayload => {
  const payload: ManagerOrderUpdatePayload = {
    status: 'negotiation',
    workflow_type: scenario.value?.workflow_type,
    service_type: scenario.value?.service_type ?? null,
  };

  if (existingCustomerId.value) {
    payload.customer_id = existingCustomerId.value;
  } else {
    payload.customer_type = customerType.value || undefined;
  }
  if (selectedBranchId.value !== null) {
    payload.customer_branch_id = selectedBranchId.value;
  }

  const deliveryAddress = cleanText(customerDeliveryAddress.value || selectedBranch.value?.delivery_address);
  if (deliveryAddress) payload.customer_delivery_address = deliveryAddress;

  const name = cleanText(isBusinessCustomerType(customerType.value)
    ? (companyName.value || companyFullLegalName.value || customerName.value)
    : customerName.value);
  if (name && !existingCustomerId.value) payload.customer_name = name;

  const phone = cleanText(unmaskedPhone.value || customerPhone.value);
  if (phone && !existingCustomerId.value) payload.customer_phone = phone;

  const email = cleanText(customerEmail.value);
  if (email && !existingCustomerId.value) payload.customer_email = email;

  if (isBusinessCustomerType(customerType.value) && !existingCustomerId.value) {
    const inn = cleanText(companyInn.value);
    const fullLegalName = cleanText(companyFullLegalName.value || companyName.value);
    const legalAddress = cleanText(companyLegalAddress.value);
    const iban = cleanText(companyIban.value);
    const bic = cleanText(companyBic.value);
    const bankName = cleanText(companyBankName.value);
    if (inn) payload.customer_inn = inn;
    if (fullLegalName) payload.customer_full_legal_name = fullLegalName;
    if (legalAddress) payload.customer_legal_address = legalAddress;
    if (iban) payload.customer_iban = iban;
    if (bic) payload.customer_bic = bic;
    if (bankName) payload.customer_bank_name = bankName;
  }

  const comment = cleanText(managerComment.value);
  if (comment) payload.comment = comment;

  const selectedObjectType = cleanText(objectType.value);
  const selectedEquipmentClass = cleanText(equipmentClass.value);
  const selectedMarketingSource = cleanText(marketingSource.value);
  if (selectedObjectType) payload.object_type = selectedObjectType;
  if (selectedEquipmentClass) payload.equipment_class = selectedEquipmentClass;
  if (selectedMarketingSource) payload.marketing_source = selectedMarketingSource;

  return payload;
};

const submitQualify = async () => {
  attemptedSubmit.value = true;
  if (!canSubmit.value) return;

  isLoading.value = true;
  try {
    const payload = buildPayload();
    if (props.lead.entity_kind === 'lead') {
      const result = await ManagerLeadsService.qualifyManagerLead(props.lead.id, {
        expected_version: props.lead.intake_version ?? undefined,
        customer_id: payload.customer_id ?? undefined,
        customer_branch_id: payload.customer_branch_id ?? undefined,
        customer_type: payload.customer_type ?? undefined,
        name: payload.customer_name,
        phone: payload.customer_phone,
        email: payload.customer_email,
        inn: payload.customer_inn,
        full_legal_name: payload.customer_full_legal_name,
        legal_address: payload.customer_legal_address,
        iban: payload.customer_iban,
        bic: payload.customer_bic,
        bank_name: payload.customer_bank_name,
        delivery_address: payload.customer_delivery_address,
        order_comment: payload.comment,
        workflow_type: payload.workflow_type,
        service_type: payload.service_type,
      });
      emit('success', result.order_id);
    } else {
      await api.patchManagerOrder(props.lead.id, payload);
      emit('success', props.lead.id);
    }
  } catch (e) {
    console.error(e);
    notify(getApiErrorMessage(e), 'error');
  } finally {
    isLoading.value = false;
  }
};
</script>

<template>
  <div class="fixed inset-0 z-[100] flex items-center justify-center bg-black/50 p-4 font-sans text-slate-800 backdrop-blur-sm dark:text-slate-200">
    <div ref="dialog" role="dialog" aria-modal="true" aria-labelledby="qualify-lead-heading" tabindex="-1"
      @keydown="trapFocus" @keydown.esc="closeOnEscape"
      class="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl dark:bg-slate-900">
      <div class="flex shrink-0 items-center justify-between border-b border-slate-100 bg-slate-50/70 px-6 py-4 dark:border-slate-800 dark:bg-slate-900/60">
        <div class="min-w-0">
          <h2 id="qualify-lead-heading" class="flex items-center gap-2 text-lg font-bold">
            <Zap :size="22" class="shrink-0 text-brand-600 dark:text-brand-500" aria-hidden="true" />
            Перевести в переговоры #{{ lead.id }}
          </h2>
          <p class="mt-1 text-xs text-slate-500">Минимум для сделки: тип клиента и суть задачи.</p>
        </div>
        <button
          type="button" aria-label="Закрыть квалификацию"
          class="flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-slate-500 focus-visible:ring-2 focus-visible:ring-brand-500 transition-colors hover:bg-slate-200 dark:hover:bg-slate-700"
          @click="close"
        >
          <X :size="20" class="shrink-0" aria-hidden="true" />
        </button>
      </div>

      <div class="flex-1 space-y-5 overflow-y-auto p-6">
        <section class="rounded-2xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-700 dark:bg-slate-800/60">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="min-w-0">
              <p class="text-xs font-bold uppercase tracking-wide text-slate-400">Входящий запрос</p>
              <p class="mt-1 text-sm font-semibold text-slate-900 dark:text-white">
                {{ lead.customer_name || lead.customer_full_legal_name || customerPhone || customerEmail || 'Контакт не указан' }}
              </p>
              <div class="mt-2 flex flex-wrap gap-2 text-xs text-slate-500 dark:text-slate-400">
                <span v-if="customerPhone" class="inline-flex items-center gap-1">
                  <Phone :size="14" class="shrink-0" aria-hidden="true" />
                  {{ customerPhone }}
                </span>
                <span v-if="customerEmail" class="inline-flex items-center gap-1">
                  <Mail :size="14" class="shrink-0" aria-hidden="true" />
                  {{ customerEmail }}
                </span>
                <span v-if="lead.source" class="inline-flex items-center gap-1">
                  <Megaphone :size="14" class="shrink-0" aria-hidden="true" />
                  {{ lead.source }}
                </span>
              </div>
            </div>
            <span
              v-if="searchStatus === 'found'"
              class="inline-flex items-center gap-1 rounded-full bg-brand-100 px-3 py-1 text-xs font-bold text-brand-700 dark:bg-brand-500/10 dark:text-brand-300"
            >
              <Search :size="15" class="shrink-0" aria-hidden="true" />
              Клиент найден
            </span>
          </div>
          <p v-if="lead.comment" class="mt-3 whitespace-pre-line rounded-xl bg-white p-3 text-sm leading-relaxed text-slate-700 dark:bg-slate-900/70 dark:text-slate-200">
            {{ lead.comment }}
          </p>
        </section>

        <OrderAttachmentsPanel
          v-if="lead.attachment_count"
          :key="`lead-attachments-${lead.id}`"
          :order-id="lead.id"
          :initial-count="lead.attachment_count"
          :default-expanded="true"
          :readonly="true"
          @error="notify($event, 'error')"
        />

        <section class="space-y-4">
          <div>
            <div class="mb-2 flex items-center justify-between gap-3">
              <h3 class="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <UserRound :size="18" class="shrink-0 text-brand-600 dark:text-brand-400" aria-hidden="true" />
                Клиент
              </h3>
              <span v-if="attemptedSubmit && missingCustomerType" class="text-xs font-semibold text-red-500">Выберите тип клиента</span>
            </div>
            <LeadCustomerTypeChooser
              :model-value="customerType"
              :show-error="attemptedSubmit && missingCustomerType"
              @update:model-value="selectCustomerType($event)"
            />
          </div>

          <div>
            <div class="mb-2 flex items-center justify-between gap-3">
              <h3 class="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-white">
                <Wrench :size="18" class="shrink-0 text-brand-600 dark:text-brand-400" aria-hidden="true" />
                Суть задачи
              </h3>
              <span v-if="attemptedSubmit && missingServiceType" class="text-xs font-semibold text-red-500">Выберите задачу</span>
            </div>
            <OrderScenarioSelector v-model="scenario" :options="scenarioOptions" :disabled="isLoading" />
          </div>
        </section>

        <div v-if="searchStatus === 'found'" class="rounded-xl border border-brand-200 bg-brand-50 px-4 py-3 text-sm text-brand-800 dark:border-brand-800 dark:bg-brand-900/30 dark:text-brand-300">
          <Info :size="17" class="shrink-0 mt-0.5 text-brand-500" aria-hidden="true" />
          <div>
            <strong>{{ existingCustomerId ? `Выбран клиент: ${foundCustomerName}` : 'Возможные клиенты — выберите карточку или оставьте нового' }}</strong>
            <a
              v-if="existingCustomerId"
              :href="'/manager/customers/profile?customerId=' + existingCustomerId"
              target="_blank"
              class="ml-2 font-semibold underline hover:text-brand-600 dark:hover:text-brand-200"
              title="Открыть в новой вкладке"
            >
              Профиль
            </a>
            <p v-if="existingCustomerId" class="mt-1 text-xs">Данные входящего запроса останутся в заказе; карточка клиента не изменится.</p>
            <p v-if="customerTypeConflict" class="mt-2 rounded-lg bg-amber-100 p-2 text-xs text-amber-900">
              Тип найденной карточки отличается от выбранного. Проверьте клиента или
              <button type="button" class="font-semibold underline" @click="useSelectedCustomerType">используйте тип карточки</button>.
            </p>
          </div>
          <div class="mt-3 flex flex-wrap gap-2">
            <button
              v-for="candidate in customerCandidates"
              :key="candidate.id"
              type="button"
              class="rounded-lg border px-3 py-2 text-left text-xs"
              :class="existingCustomerId === candidate.id ? 'border-brand-500 bg-brand-100 dark:bg-brand-900' : 'border-brand-200 bg-white dark:bg-slate-800'"
              @click="selectCustomerCandidate(candidate)"
            >
              {{ candidate.full_legal_name || candidate.name || `Клиент #${candidate.id}` }}
              <span v-if="candidate.inn" class="block opacity-70">УНП {{ candidate.inn }}</span>
              <span v-else-if="candidate.phone" class="block opacity-70">{{ candidate.phone }}</span>
            </button>
            <button type="button" class="rounded-lg border border-brand-200 px-3 py-2 text-xs" @click="existingCustomerId = null; foundCustomerName = ''; resetBranches()">Новый клиент</button>
          </div>
        </div>

        <section class="space-y-2">
          <button
            type="button"
            class="flex w-full items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700/70"
            :aria-expanded="optionalSections.contacts"
            @click="optionalSections.contacts = !optionalSections.contacts"
          >
            <span>
              <span class="block text-sm font-bold">Контакты и адрес</span>
              <span class="block text-xs text-slate-500">{{ sectionSummary('contacts') }}</span>
            </span>
            <ChevronDown :size="18" class="shrink-0 text-slate-400" :class="{ 'rotate-180': optionalSections.contacts }" aria-hidden="true" />
          </button>
          <div v-if="optionalSections.contacts" class="grid grid-cols-1 gap-4 rounded-xl bg-slate-50 p-4 dark:bg-slate-800/60 md:grid-cols-2">
            <label class="block text-xs font-semibold text-slate-500">
              Имя / контакт
              <input v-model="customerName" type="text" class="mt-1 w-full rounded-xl border-0 bg-white px-4 py-2.5 text-sm focus:ring-2 focus:ring-brand-500 dark:bg-slate-900">
            </label>
            <label class="block text-xs font-semibold text-slate-500">
              Телефон
              <input ref="phoneInputRef" v-model="customerPhone" type="text" class="mt-1 w-full rounded-xl border-0 bg-white px-4 py-2.5 text-sm font-medium focus:ring-2 focus:ring-brand-500 dark:bg-slate-900" @input="onSearchInput">
            </label>
            <label class="block text-xs font-semibold text-slate-500 md:col-span-2">
              Email
              <input v-model="customerEmail" type="email" class="mt-1 w-full rounded-xl border-0 bg-white px-4 py-2.5 text-sm font-medium focus:ring-2 focus:ring-brand-500 dark:bg-slate-900">
            </label>
            <AddressSuggestInput
              v-model="customerDeliveryAddress"
              class="md:col-span-2"
              label="Адрес объекта / доставки"
              placeholder="Адрес можно добавить позже"
              input-class="bg-white text-sm dark:bg-slate-900"
            />
          </div>

          <button
            v-if="isBusinessCustomerType(customerType)"
            type="button"
            class="flex w-full items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700/70"
            :aria-expanded="optionalSections.company"
            @click="optionalSections.company = !optionalSections.company"
          >
            <span>
              <span class="block text-sm font-bold">Реквизиты бизнеса</span>
              <span class="block text-xs text-slate-500">{{ sectionSummary('company') }}</span>
            </span>
            <ChevronDown :size="18" class="shrink-0 text-slate-400" :class="{ 'rotate-180': optionalSections.company }" aria-hidden="true" />
          </button>
          <LeadBusinessRequisites
            v-if="isBusinessCustomerType(customerType) && optionalSections.company"
            :inn="companyInn"
            :name="companyName"
            :full-legal-name="companyFullLegalName"
            :legal-address="companyLegalAddress"
            :iban="companyIban"
            :bic="companyBic"
            :bank-name="companyBankName"
            :is-egr-loading="isEgrLoading"
            :is-bank-loading="isBankLoading"
            @update:inn="companyInn = $event"
            @update:name="companyName = $event"
            @update:full-legal-name="companyFullLegalName = $event"
            @update:legal-address="companyLegalAddress = $event"
            @update:iban="companyIban = $event"
            @update:bic="companyBic = $event"
            @update:bank-name="companyBankName = $event"
            @search-input="onSearchInput"
            @inn-blur="onInnBlur"
            @iban-blur="onIbanBlur"
          />

          <button
            type="button"
            class="flex w-full items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700/70"
            :aria-expanded="optionalSections.branch"
            @click="optionalSections.branch = !optionalSections.branch"
          >
            <span>
              <span class="block text-sm font-bold">Филиал и объект</span>
              <span class="block text-xs text-slate-500">{{ sectionSummary('branch') }}</span>
            </span>
            <ChevronDown :size="18" class="shrink-0 text-slate-400" :class="{ 'rotate-180': optionalSections.branch }" aria-hidden="true" />
          </button>
          <div v-if="optionalSections.branch" class="grid grid-cols-1 gap-4 rounded-xl bg-slate-50 p-4 dark:bg-slate-800/60 md:grid-cols-2">
            <label v-if="existingCustomerId" class="block text-xs font-semibold text-slate-500 md:col-span-2">
              Филиал клиента
              <select
                v-model="selectedBranchId"
                class="mt-1 w-full rounded-xl border-0 bg-white px-4 py-2.5 text-sm focus:ring-2 focus:ring-brand-500 dark:bg-slate-900"
                :disabled="branchesLoading"
                @change="onSelectedBranchChange"
              >
                <option :value="null">Без филиала</option>
                <option v-for="branch in customerBranches" :key="`branch-${branch.id}`" :value="branch.id">
                  {{ branch.name || `Филиал #${branch.id}` }} — {{ branch.delivery_address }}
                </option>
              </select>
              <span v-if="branchesLoading" class="mt-1 block text-xs text-slate-500">Загрузка филиалов...</span>
              <span v-else-if="!customerBranches.length" class="mt-1 block text-xs text-slate-500">У клиента пока нет филиалов.</span>
            </label>
            <template v-if="existingCustomerId">
              <label class="block text-xs font-semibold text-slate-500">
                Новый филиал
                <input v-model="newBranchName" type="text" class="mt-1 w-full rounded-xl border-0 bg-white px-4 py-2.5 text-sm focus:ring-2 focus:ring-brand-500 dark:bg-slate-900" placeholder="Склад / Объект">
              </label>
              <AddressSuggestInput
                v-model="newBranchAddress"
                label="Адрес филиала"
                placeholder="Минск, Ленина 1"
                input-class="bg-white text-sm dark:bg-slate-900"
              />
              <div class="md:col-span-2">
                <button
                  type="button"
                  class="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 transition-colors hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-700"
                  :disabled="creatingBranch || !existingCustomerId"
                  @click="createBranchForExistingCustomer"
                >
                  {{ creatingBranch ? 'Создаем филиал...' : 'Создать филиал и выбрать' }}
                </button>
              </div>
            </template>
            <label class="block text-xs font-semibold text-slate-500 md:col-span-2">
              Тип объекта
              <select v-model="objectType" class="mt-1 w-full rounded-xl border-0 bg-white px-4 py-2.5 text-sm focus:ring-2 focus:ring-brand-500 dark:bg-slate-900">
                <option value="">Не указано</option>
                <option value="apartment">Квартира</option>
                <option value="house">Частный дом</option>
                <option value="office">Офис / магазин</option>
                <option value="industrial">Пром / серверная</option>
              </select>
            </label>
          </div>

          <button
            type="button"
            class="flex w-full items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700/70"
            :aria-expanded="optionalSections.extra"
            @click="optionalSections.extra = !optionalSections.extra"
          >
            <span>
              <span class="block text-sm font-bold">Дополнительно</span>
              <span class="block text-xs text-slate-500">{{ sectionSummary('extra') }}</span>
            </span>
            <ChevronDown :size="18" class="shrink-0 text-slate-400" :class="{ 'rotate-180': optionalSections.extra }" aria-hidden="true" />
          </button>
          <div v-if="optionalSections.extra" class="grid grid-cols-1 gap-4 rounded-xl bg-slate-50 p-4 dark:bg-slate-800/60 md:grid-cols-2">
            <label class="block text-xs font-semibold text-slate-500">
              Источник
              <select v-model="marketingSource" class="mt-1 w-full rounded-xl border-0 bg-white px-4 py-2.5 text-sm focus:ring-2 focus:ring-brand-500 dark:bg-slate-900">
                <option value="">Не указано</option>
                <option value="site">Сайт</option>
                <option value="instagram">Instagram / TikTok</option>
                <option value="referral">Рекомендация</option>
                <option value="onliner">Onliner</option>
                <option value="kufar">Kufar / 103</option>
                <option value="email">Email</option>
                <option value="phone">Телефон</option>
                <option value="manager">Менеджер</option>
              </select>
            </label>
            <label class="block text-xs font-semibold text-slate-500">
              Предпочтения по классу
              <select v-model="equipmentClass" class="mt-1 w-full rounded-xl border-0 bg-white px-4 py-2.5 text-sm focus:ring-2 focus:ring-brand-500 dark:bg-slate-900">
                <option value="">Не определился</option>
                <option value="economy">Эконом</option>
                <option value="standard">Цена / качество</option>
                <option value="premium">Премиум</option>
              </select>
            </label>
            <label class="block text-xs font-semibold text-slate-500 md:col-span-2">
              Комментарий
              <textarea
                v-model="managerComment"
                rows="3"
                class="mt-1 w-full resize-y rounded-xl border-0 bg-white px-4 py-3 text-sm focus:ring-2 focus:ring-brand-500 dark:bg-slate-900"
                placeholder="Контекст для сделки, КП или выезда"
              ></textarea>
            </label>
          </div>
        </section>
      </div>

      <div class="flex shrink-0 gap-3 border-t border-slate-100 bg-slate-50 px-6 py-4 dark:border-slate-800 dark:bg-slate-900">
        <p v-if="attemptedSubmit && missingCustomerName" class="self-center text-xs font-semibold text-red-600">Укажите клиента или выберите существующего</p>
        <button
          class="flex flex-1 items-center justify-center gap-2 rounded-xl bg-brand-600 py-3 font-bold text-white transition-colors hover:bg-brand-700 disabled:opacity-50"
          :disabled="isLoading"
          @click="submitQualify"
        >
          <LoaderCircle v-if="isLoading" :size="18" class="shrink-0 animate-spin" aria-hidden="true" />
          <ArrowRight v-else :size="18" class="shrink-0" aria-hidden="true" />
          В переговоры
        </button>
      </div>
    </div>
  </div>
</template>
