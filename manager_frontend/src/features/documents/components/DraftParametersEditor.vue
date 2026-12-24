<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue';
import { useContractPayments, needsPaymentPreview } from '../composables/use-contract-payments';
import { ManagerDocumentSystemService, type ManagedDocumentItem, type ManagedDocumentDraftParameters, type ManagedDocumentDraftParameterUpdate, type OfferTermsPatch } from '../../../client';
import { getApiErrorMessage } from '../../../utils/api-errors';
import { confirmDialog } from '../../../services/ui-feedback';
import { readBusinessTerms, type BusinessDocumentTerms } from '../model/business-document-terms';
import { createDefaultConsumerDocumentTerms, type ConsumerDocumentTerms } from '../model/consumer-document-terms';
import { createDefaultActTerms, type ActTerms } from '../model/act-terms';
import { createDefaultTransportTerms, tn2VatError, transportTermsError, type TransportTerms } from '../model/transport-terms';
import B2BContractTermsPanel from './B2BContractTermsPanel.vue';
import OfferTermsPanel from './OfferTermsPanel.vue';
import { offerBlocks, offerTermsError } from '../model/offer-terms';
import ConsumerDocumentTermsPanel from './ConsumerDocumentTermsPanel.vue';
import ContractAmendmentFields from './ContractAmendmentFields.vue';
import ActTermsPanel from './ActTermsPanel.vue';
import RepairDefectFields from './RepairDefectFields.vue';
import { repairDefectFormError, repairDefectPayload, type RepairDefectForm } from '../model/repair-defect';
import Tn2Fields from './Tn2Fields.vue';
import WaybillCargoFields from './WaybillCargoFields.vue';
import TransportTermsPanel from './TransportTermsPanel.vue';
import { installationTermsError, serializeInstallationTerms } from '../model/installation-two-stages';

const props = defineProps<{ document: ManagedDocumentItem; disabled?: boolean }>();
const emit = defineEmits<{ close: []; saved: [rebuilt: boolean]; toast: [message: string, type: 'success' | 'error'] }>();
type Form = Omit<ManagedDocumentDraftParameters, 'business_terms' | 'consumer_terms' | 'act_terms' | 'transport_terms' | 'repair_defect'> & {
  repair_defect?: RepairDefectForm | null;
  business_terms: BusinessDocumentTerms | null;
  consumer_terms: ConsumerDocumentTerms | null;
  act_terms: ActTerms | null;
  transport_terms: TransportTerms | null;
};
const form = ref<Form | null>(null);
const refreshContract = ref(false);
const payments = useContractPayments(() => props.document.doc_type === 'contract' && form.value?.business_terms ? {
  orderId: props.document.order_id, documentId: props.document.id, proposalId: props.document.proposal_id,
  refresh: refreshContract.value, terms: form.value.business_terms,
} : null);
const baseline = ref<Form | null>(null);
const loading = ref(true);
const saving = ref(false);
const refreshing = ref(false);
const refreshDefaultTerms = ref(false);
const error = ref('');
const offerProfile = ref<string | null>('');
const offerEdits = ref<OfferTermsPatch>({});
const offerError = computed(() => offerTermsError(offerEdits.value));
let active = true;
onBeforeUnmount(() => { active = false; });
const fields = ['issue_date', 'issue_city', 'business_terms', 'consumer_terms', 'act_terms', 'transport_terms', 'participant_statement', 'repair_defect', 'waybill_cargo', 'amendment_terms'] as const;
const changes = computed(() => {
  const result: Record<string, unknown> = {};
  if (!form.value || !baseline.value) return result;
  for (const name of fields) {
    const value = name === 'issue_city' ? form.value.issue_city?.trim() || null : form.value[name];
    if (JSON.stringify(value) !== JSON.stringify(baseline.value[name])) result[name] = value;
  }
  if (refreshContract.value) {
    result.business_terms = form.value.business_terms;
    result.expected_proposal_version = payments.value.data?.proposal_version;
  }
  if (form.value.offer_terms && (offerProfile.value !== '' || Object.keys(offerEdits.value).length)) {
    result.offer_terms = { ...offerEdits.value, ...(offerProfile.value !== '' ? { profile_key: offerProfile.value } : {}) };
  }
  return result;
});
const contractError = computed(() => {
  const terms = form.value?.business_terms;
  if (props.document.doc_type !== 'contract' || !terms || !changes.value.business_terms) return '';
  if (refreshContract.value) return payments.value.blocked || (payments.value.data?.proposal_version ? '' : 'Не удалось проверить версию предложения');
  if (props.document.proposal_id && !form.value?.proposal_version && terms.payment_mode && terms.payment_mode !== 'percent') {
    return 'Обновите состав и цены из предложения для нового графика оплаты';
  }
  return needsPaymentPreview(terms) ? payments.value.blocked : '';
});
const rebuilds = computed(() => Object.keys(changes.value).some((name) => name !== 'issue_date'));
const transportError = computed(() => {
  const terms = form.value?.transport_terms;
  return terms ? (props.document.tn2_print_enabled ? tn2VatError(terms) : transportTermsError(terms)) : '';
});
const defectError = computed(() => form.value?.repair_defect ? repairDefectFormError(form.value.repair_defect) : '');
const stageError = computed(() => form.value?.consumer_terms?.installation_two_stages
  ? installationTermsError(form.value.consumer_terms, Math.round(Number(form.value.total_amount) * 100)) : '');

const load = async () => {
  try {
    const response = await ManagerDocumentSystemService.getManagerManagedDocumentDraftParameters(props.document.id);
    if (!active) return;
    const business = response.business_terms;
    const loaded: Form = {
      ...response,
      issue_city: response.issue_city?.trim() || null,
      business_terms: business ? readBusinessTerms(business) : null,
      consumer_terms: response.consumer_terms ? { ...createDefaultConsumerDocumentTerms(), ...response.consumer_terms } : null,
      act_terms: response.act_terms ? { ...createDefaultActTerms(), ...response.act_terms, claims_status: response.act_terms.claims_status as ActTerms['claims_status'] } : null,
      transport_terms: props.document.doc_type === 'ttn1' ? { ...createDefaultTransportTerms(), ...response.transport_terms }
        : props.document.tn2_print_enabled ? response.transport_terms ?? null : null,
    };
    form.value = loaded;
    baseline.value = structuredClone(loaded);
  } catch (failure) {
    if (active) error.value = getApiErrorMessage(failure);
  } finally {
    if (active) loading.value = false;
  }
};
void load();

const previewRefresh = async () => {
  if (!form.value || refreshing.value) return;
  refreshing.value = true;
  error.value = '';
  try {
    const saved = await ManagerDocumentSystemService.getManagerManagedDocumentDraftParameters(props.document.id, true, refreshDefaultTerms.value);
    if (!active || !form.value) return;
    if (saved.revision !== form.value.revision) throw new Error('Черновик изменился. Откройте параметры заново.');
    form.value.offer_refresh = saved.offer_refresh;
  } catch (failure) {
    if (active) error.value = getApiErrorMessage(failure);
  } finally {
    refreshing.value = false;
  }
};

const applyRefresh = async () => {
  const preview = form.value?.offer_refresh;
  if (!form.value || !preview || refreshing.value || Object.keys(changes.value).length) return;
  const reset = form.value.has_editable_copy;
  refreshing.value = true;
  error.value = '';
  try {
    if (reset && !await confirmDialog({ title: 'Пересобрать рабочую копию?',
      description: 'Документ будет собран из обновлённых данных заказа и сохранённых условий КП.', confirmText: 'Обновить' })) return;
    if (!active) return;
    await ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters(props.document.id, {
      expected_revision: preview.document_revision,
      offer_refresh: { proposal_version: preview.proposal_version, refresh_version: preview.refresh_version,
        refresh_default_terms: refreshDefaultTerms.value },
      reset_editable_copy: reset,
    });
    if (!active) return;
    emit('toast', 'Данные КП обновлены.', 'success');
    emit('saved', true);
  } catch (failure) {
    if (active) error.value = getApiErrorMessage(failure);
  } finally {
    refreshing.value = false;
  }
};

const describeFact = (value: NonNullable<ManagedDocumentDraftParameters['offer_refresh']>['changes'][number]['before']) => {
  if (Array.isArray(value)) return value.map(line => `${line.title} · ${line.quantity} ${line.unit} · ${line.amount} BYN`).join('\n');
  if (value && typeof value === 'object') return [value.equipment_description, value.requirements_source,
    ...(value.equipment || []).map(unit => [unit.brand, unit.model, unit.serial].filter(Boolean).join(' '))].filter(Boolean).join('\n');
  return value || '—';
};
const changeLabel = (field: string) => {
  if (field === 'lines') return 'Состав предложения';
  if (field === 'offer_details') return 'Оборудование и источник';
  if (!field.startsWith('offer.')) return field;
  const key = field.split('.').pop() as keyof typeof offerBlocks;
  return [offerBlocks[key], field.startsWith('offer.default.') ? '(типовой текст)' : ''].filter(Boolean).join(' ');
};

const save = async () => {
  if (!form.value || saving.value || props.disabled || contractError.value || stageError.value || defectError.value || transportError.value || offerError.value || !Object.keys(changes.value).length) return;
  const rebuilt = rebuilds.value;
  const reset = rebuilt && form.value.has_editable_copy;
  const payload = { ...changes.value, expected_revision: form.value.revision, reset_editable_copy: reset } as ManagedDocumentDraftParameterUpdate;
  if (payload.waybill_cargo && form.value.waybill_cargo) {
    payload.waybill_cargo = form.value.waybill_cargo.map(({ line_number, seats, mass_kg }) => ({ line_number, seats, mass_kg }));
  }
  if (payload.repair_defect && form.value.repair_defect) payload.repair_defect = repairDefectPayload(form.value.repair_defect);
  if (payload.consumer_terms && form.value.consumer_terms) payload.consumer_terms = serializeInstallationTerms(form.value.consumer_terms);
  saving.value = true;
  error.value = '';
  try {
    if (reset && !await confirmDialog({
      title: 'Пересобрать рабочую копию?',
      description: 'Параметры сохранятся в этом черновике. Рабочий файл будет собран заново; ручные текстовые правки в него не перенесутся. Прежняя копия останется в Google Drive. Изменение только даты сохраняет ручные правки.',
      confirmText: 'Сохранить и пересобрать', variant: 'danger',
    })) return;
    if (!active) return;
    await ManagerDocumentSystemService.updateManagerManagedDocumentDraftParameters(props.document.id, payload);
    if (!active) return;
    emit('toast', 'Параметры черновика сохранены.', 'success');
    emit('saved', rebuilt);
  } catch (failure) {
    if (active) error.value = getApiErrorMessage(failure);
  } finally {
    if (active) saving.value = false;
  }
};
</script>

<template>
  <form class="mt-4 rounded-xl border border-brand-200 bg-slate-50 p-4 dark:border-brand-900 dark:bg-slate-900" data-testid="draft-parameters-editor" @submit.prevent="save">
    <h5 class="text-sm font-bold">Параметры черновика</h5>
    <p class="mt-1 text-xs text-slate-500">Изменения сохраняются в этот документ. Дата в готовом файле будет взята отсюда; её изменение сохраняет ручные правки.</p>
    <p v-if="loading" class="mt-3 text-sm">Загружаем параметры…</p>
    <fieldset v-if="form" :disabled="saving || disabled" class="mt-3">
      <WaybillCargoFields v-if="form.waybill_cargo?.length" v-model="form.waybill_cargo" />
      <div class="grid gap-3 sm:grid-cols-2">
        <label class="native-field"><span>Дата документа</span><input v-model="form.issue_date" type="date" class="native-input" data-testid="draft-issue-date" required /></label>
        <label class="native-field"><span>Город документа</span><input v-model="form.issue_city" class="native-input" data-testid="draft-issue-city" maxlength="160" /></label>
      </div>
      <ContractAmendmentFields v-if="form.amendment_terms" v-model="form.amendment_terms" />
      <OfferTermsPanel v-if="form.offer_terms" v-model="offerEdits" v-model:profile="offerProfile" :issuer-id="document.legal_entity_id" :saved="form.offer_terms" />
      <B2BContractTermsPanel v-else-if="form.business_terms" :document-type="document.doc_type" :payments="payments" :terms="form.business_terms" :order-conditions="form.order_conditions" @update-terms="form.business_terms = $event" />
      <label v-if="document.doc_type === 'contract' && form.business_terms && document.proposal_id" class="mt-3 flex items-center gap-2 text-sm">
        <input v-model="refreshContract" type="checkbox" data-testid="refresh-contract" />
        Обновить состав и цены из предложения при сохранении. Сейчас в черновике {{ form.total_amount }} BYN.
      </label>
      <p v-if="refreshContract && !payments.pending && payments.data" class="kitlane-hint">Новая сумма {{ payments.data.total }} BYN. Проверьте график оплаты перед сохранением.</p>
      <ConsumerDocumentTermsPanel v-if="form.consumer_terms" :order-id="document.order_id" :source-document-id="document.id" :document-type="document.doc_type" :terms="form.consumer_terms" :proposal-total-cents="Math.round(Number(form.total_amount) * 100)" @update-terms="form.consumer_terms = $event" />
      <RepairDefectFields v-if="form.repair_defect" :terms="form.repair_defect" @update-terms="form.repair_defect = $event" />
      <ActTermsPanel v-if="form.act_terms" :terms="form.act_terms" @update-terms="form.act_terms = $event" />
      <Tn2Fields v-if="document.tn2_print_enabled && form.transport_terms" v-model="form.transport_terms" :personal-name="form.tn2_personal_name" />
      <TransportTermsPanel v-else-if="form.transport_terms" expanded :terms="form.transport_terms" @update-terms="form.transport_terms = $event" />
      <div v-if="form.participant_statement" class="mt-3 space-y-3">
        <label class="native-field"><span>Процедура: номер / ссылка</span><input v-model="form.participant_statement.procedure_reference" class="native-input" maxlength="1000" /></label>
        <label class="native-field"><span>Лот</span><input v-model="form.participant_statement.lot" class="native-input" maxlength="500" /></label>
        <label class="native-field"><span>Заказчик закупки</span><input v-model="form.participant_statement.buyer_name" class="native-input" maxlength="500" /></label>
        <label class="native-field"><span>Текст заявления</span><textarea v-model="form.participant_statement.declaration_text" class="native-input" rows="6" maxlength="20000" /></label>
      </div>
    </fieldset>
    <section v-if="form?.offer_terms" class="mt-3 space-y-2" aria-label="Обновление данных КП">
      <label class="flex items-center gap-2 text-sm"><input v-model="refreshDefaultTerms" type="checkbox" :disabled="refreshing || saving"
        @change="form.offer_refresh = null" /> Сравнить также типовые условия</label>
      <button class="native-action" type="button" :disabled="disabled || refreshing || saving" @click="previewRefresh">Проверить данные заказа</button>
      <template v-if="form.offer_refresh">
        <p v-if="!form.offer_refresh.changes.length" class="text-sm text-slate-500">Состав и реквизиты совпадают с заказом.</p>
        <dl v-else class="grid gap-2 text-sm">
          <div v-for="change in form.offer_refresh.changes" :key="change.field" class="rounded-lg border border-slate-200 p-2 dark:border-slate-700">
            <dt class="font-medium">{{ changeLabel(change.field) }}</dt>
            <dd class="grid gap-2 whitespace-pre-wrap sm:grid-cols-2"><span>{{ describeFact(change.before) }}</span><span>{{ describeFact(change.after) }}</span></dd>
          </div>
        </dl>
        <button class="native-action" type="button" :disabled="disabled || refreshing || saving || Boolean(Object.keys(changes).length)" @click="applyRefresh">Обновить данные КП</button>
      </template>
    </section>
    <p v-if="contractError" class="kitlane-hint mt-3" data-state="error">{{ contractError }}</p>
    <p v-if="transportError" class="mt-3 text-sm text-amber-700">{{ transportError }}</p>
    <p v-if="defectError" class="mt-3 text-sm text-amber-700">{{ defectError }}</p>
    <p v-if="offerError" class="mt-3 text-sm text-amber-700">{{ offerError }}</p>
    <p v-if="error" class="mt-3 text-sm text-rose-700" role="alert">{{ error }}</p>
    <div class="mt-4 flex flex-wrap gap-2">
      <button v-if="form" class="native-action-primary" type="submit" data-testid="save-draft-parameters" :disabled="saving || disabled || Boolean(contractError || stageError || defectError || transportError || offerError) || !Object.keys(changes).length">{{ saving ? 'Сохраняем…' : 'Сохранить параметры' }}</button>
      <button class="native-action" type="button" :disabled="saving" @click="emit('close')">Отмена</button>
    </div>
  </form>
</template>

<style scoped>
.native-field { @apply flex min-w-0 flex-col gap-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300; }
.native-input { @apply h-10 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/15 dark:border-slate-700 dark:bg-slate-900 dark:text-white; }
textarea.native-input { @apply h-auto py-2; }
.native-action { @apply inline-flex items-center justify-center rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200; }
.native-action-primary { @apply inline-flex items-center justify-center rounded-lg bg-brand-600 px-3 py-2 text-xs font-bold text-white disabled:opacity-50; }
</style>
