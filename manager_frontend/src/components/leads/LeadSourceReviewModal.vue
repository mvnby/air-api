<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { getApiErrorMessage } from '../../utils/api-errors';
import { api } from '../../api';
import {
  orderSourceReviewApi,
  type OrderSourceApplyPayload,
  type OrderSourcePreview,
  type SourceCustomer,
  type SourceObject,
  type SourceAppliedEvent,
  type SourceContact, type SourceSubmission,
  type SourceCommandHook, type SourceCommandEndHook, downloadSourceOriginal,
} from '../../services/order-source-review';
import { normalizeUnp } from '../../utils/legal-requisites';
import CustomerSearchSelect from '../customers/CustomerSearchSelect.vue';
import TenderStudy from './TenderStudy.vue';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';
import { useTenderDraft } from '../../composables/useTenderDraft';
import { useDrawerFocusTrap } from '../../composables/useDrawerFocusTrap';
import { canStudy } from '../../composables/useTenderStudy';
import { managerStorefrontSelection } from '../../services/manager-storefront-selection';
import { managerSession } from '../../services/manager-session';
import type { ManagerCatalogCustomerItemResponse, TenderStudyState } from '../../client';
import type { OrderScenarioOption } from '../orders/OrderScenarioSelector.vue';

const props = defineProps<{ open: boolean; orderId: number; leadStatus?: string | null;
  beforeApply?: SourceCommandHook; afterApply?: SourceCommandHook; endApply?: SourceCommandEndHook;
}>();
const emit = defineEmits<{ close: []; denied: []; updated: [state: TenderStudyState]; applied: [result: SourceAppliedEvent]; }>();

const preview = ref<OrderSourcePreview | null>(null);
const loading = ref(false);
const applying = ref(false);
const error = ref('');
const customerAction = ref<'existing' | 'create' | 'skip'>('create');
const customer = ref<SourceCustomer>({});
const contacts = ref<SourceContact[]>([]);
const relatedCustomers = ref<SourceCustomer[]>([]);
const relatedCustomerSelected = ref(false);
const submission = ref<SourceSubmission>({ method: 'unknown' });
const workSummary = ref('');
const equipmentDetails = ref('');
const objects = ref<SourceObject[]>([]);
const scenarioOptions = ref<OrderScenarioOption[]>([]);
const scenarioKey = ref('');
const scenarioChangedByManager = ref(false);
const fieldSources = ref<Record<string, string>>({});
const selectedDocumentIds = ref<string[]>([]);
const analysisSource = ref<'source' | 'ai' | 'reviewed'>('source');
const analyzedDocumentIds = ref<string[]>([]);
const selectedExistingCustomer = ref<ManagerCatalogCustomerItemResponse | null>(null);
const draftHeading = ref<HTMLElement | null>(null);
const latestStudy = ref<TenderStudyState>();
const filePicker = ref<HTMLDetailsElement | null>(null);
const chooseFiles = () => {
  if (!filePicker.value) return;
  filePicker.value.open = true;
  filePicker.value.querySelector('summary')?.focus();
};
const expandedDocuments = ref<Record<string, boolean>>({});
const dialog = ref<HTMLElement | null>(null);
const { captureFocus, restoreFocus, focusContainer, trapFocus } = useDrawerFocusTrap(dialog);
const owner = computed(canStudy);
const closing = ref(false);
const draftsChanged = ref(false);
const analysisOverwriteConfirmed = ref(false);
const confirmed = ref(false);
const downloadingDocumentId = ref<string | null>(null);
let scopeVersion = 0;
const sameScope = (orderId: number, version: number) => props.open && props.orderId === orderId && scopeVersion === version;
const draftValues = computed(() => ({
  customer_action: customerAction.value,
  customer_id: selectedExistingCustomer.value?.id ?? null,
  selected_customer_name: selectedExistingCustomer.value?.name ?? null,
  customer: customer.value,
  related_customer_selected: relatedCustomerSelected.value,
  work_summary: workSummary.value,
  equipment_details: equipmentDetails.value,
  objects: objects.value,
  document_ids: selectedDocumentIds.value,
  analysis_source: analysisSource.value,
  analyzed_document_ids: analyzedDocumentIds.value,
  submission: submission.value,
  scenario_key: scenarioKey.value,
  scenario_changed: scenarioChangedByManager.value,
  drafts_changed: draftsChanged.value,
  edited_fields: Object.keys(fieldSources.value).filter((key) => fieldSources.value[key] === 'Исправлено менеджером'),
}));
const revoke = () => {
  emit('denied');
  preview.value = null;
  latestStudy.value = undefined;
  error.value = 'Доступ к проработке закрыт. Проверьте права на заявку.';
};
const draft = useTenderDraft(draftValues, (source, values) => resetFromPreview(source, values), revoke);
const { version: draftVersion, study, analyzing, analysisError, conflict, saveError, dirty, saving, needsCheck } = draft;
const inventory = computed(() => latestStudy.value ?? study.value);
const availableFiles = computed(() => {
  const state = inventory.value;
  if (!state?.documents?.length && !state?.document_inventory_complete) return preview.value?.documents ?? [];
  return (state.documents ?? []).map(file => {
    const original = preview.value?.documents.find(doc => doc.id === file.id);
    return { ...original, ...file, download_url: original?.download_url ?? '' };
  });
});
const updateStudy = (state: TenderStudyState) => {
  if (state.order_id !== props.orderId || !owner.value || !preview.value) return;
  latestStudy.value = state;
  emit('updated', state);
};
const selectedIds = computed(() => selectedDocumentIds.value.filter(id => availableFiles.value.some(file => file.id === id)));
const formLocked = computed(() => analyzing.value || applying.value || closing.value || needsCheck.value);
const close = async () => {
  if (applying.value || closing.value) return;
  const scope = scopeVersion;
  closing.value = true;
  if (await draft.flush() && scope === scopeVersion) emit('close');
  if (scope === scopeVersion) closing.value = false;
};
const downloadDocument = async (document: OrderSourcePreview['documents'][number]) => {
  if (downloadingDocumentId.value) return;
  const orderId = props.orderId;
  const version = scopeVersion;
  const current = () => sameScope(orderId, version) && Boolean(preview.value);
  const hash = inventory.value?.documents?.find(file => file.id === document.id)?.sha256;
  downloadingDocumentId.value = document.id;
  try {
    if (hash) await downloadSourceOriginal(orderId, document.id, document.name, current, hash);
    else await downloadSourceOriginal(orderId, document.id, document.name, current);
  } catch (reason) {
    if (current() && !draft.handleError(reason)) error.value = getApiErrorMessage(reason);
  } finally { if (sameScope(orderId, version)) downloadingDocumentId.value = null; }
};
const isNewLead = computed(() => props.leadStatus === 'new_lead');
const keyForScenario = (value: { workflow_type: string; service_type?: string | null }) => `${value.workflow_type}:${value.service_type || ''}`;
const selectedScenario = computed(() => scenarioOptions.value.find((item) => keyForScenario(item) === scenarioKey.value) || null);
const prefillWarnings = computed(() => (preview.value?.equipment_prefill?.warnings || [])
  .filter((warning) => !preview.value?.equipment_prefill?.skipped.some((item) => item.message === warning)));
const hasCustomerSelection = computed(() => customerAction.value === 'skip'
  || (customerAction.value === 'existing' && Boolean(selectedExistingCustomer.value?.id))
  || (customerAction.value === 'create' && Boolean(customer.value.name?.trim())));
const willSendCustomerDraft = computed(() => customerAction.value === 'create'
  || (customerAction.value === 'existing' && selectedExistingCustomer.value?.id === preview.value?.existing_customer_id));
const customerInnError = computed(() => {
  if (!willSendCustomerDraft.value || !customer.value.inn?.trim()) return '';
  return /^\d{9}$/.test(normalizeUnp(customer.value.inn)) ? '' : 'УНП должен содержать ровно 9 цифр';
});
const applyBlocker = computed(() => {
  if (loading.value) return 'Загружаем данные закупки.';
  if (conflict.value || saveError.value || closing.value) return '';
  if (needsCheck.value) return 'Проверьте состояние черновика.';
  if (analyzing.value) return 'Дождитесь разбора ТЗ.';
  if (!preview.value) return '';
  if (!selectedScenario.value) return 'Выберите сценарий заказа.';
  if (!hasCustomerSelection.value || (isNewLead.value && customerAction.value === 'skip')) return 'Укажите заказчика.';
  if (customerInnError.value) return customerInnError.value;
  if (!isNewLead.value && !confirmed.value) return 'Подтвердите проверенные данные.';
  return '';
});
const canApply = computed(() => Boolean(preview.value) && !formLocked.value && !saveError.value && !conflict.value && !applyBlocker.value);
const addresses = computed(() => [...new Set(objects.value.map((item) => item.address.trim()).filter(Boolean))]);
const chooseScenario = () => { scenarioChangedByManager.value = true; confirmed.value = false; };
const safeExternalUrl = (value?: string | null) => {
  if (!value) return null;
  try {
    const url = new URL(value);
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null;
  } catch { return null; }
};
const safeSourceUrl = computed(() => safeExternalUrl(preview.value?.source_url));
const documentsSourceUrl = computed(() => safeExternalUrl(preview.value?.documents_source_url));
const safeSubmissionUrl = computed(() => {
  const value = submission.value.url;
  if (!value) return null;
  try { const url = new URL(value); return ['http:', 'https:'].includes(url.protocol) ? url.href : null; }
  catch { return null; }
});
const submissionLabel = computed(() => submission.value.method === 'email' ? 'Подача по email'
  : submission.value.method === 'platform' ? 'Подача через ЭТП' : 'Способ подачи требует уточнения');
const purposeLabel = (purpose: SourceContact['purpose']) => purpose === 'submission' ? 'Для подачи'
  : purpose === 'general' ? 'Общий контакт' : 'Другой контакт';
const safeDocumentUrl = (value: string) => (
  value.startsWith(`/api/manager/orders/${props.orderId}/source-documents/`) ? value : null
);
const documentExcerpt = (value: string) => value.length > 1_200 ? `${value.slice(0, 1_200)}…` : value;
const sourceFor = (key: string) => fieldSources.value[key] || 'Добавлено менеджером';
const markCustomerChanged = (key: string) => { fieldSources.value[key] = 'Исправлено менеджером'; confirmed.value = false; };
const refreshCustomerSources = (sourceLabels: Record<string, string>, value: SourceCustomer, fallback?: string) => {
  fieldSources.value = Object.fromEntries(Object.entries(fieldSources.value).filter(([key]) => !key.startsWith('customer.')));
  for (const key of ['name', 'inn', 'type', 'phone', 'email', 'legal_address', 'bank_name', 'bic', 'iban'] as const) {
    const fieldKey = `customer.${key}`;
    if (sourceLabels[fieldKey]) fieldSources.value[fieldKey] = sourceLabels[fieldKey];
    else if (fallback && value[key]) fieldSources.value[fieldKey] = fallback;
  }
};
const selectCustomerDraft = (value: SourceCustomer, existing = false, related = false) => {
  relatedCustomerSelected.value = related;
  customer.value = { ...value };
  refreshCustomerSources(related ? {} : preview.value?.field_sources || {}, value, related ? 'Данные филиала из источника' : undefined);
  customerAction.value = existing ? 'existing' : 'create';
  selectedExistingCustomer.value = existing && preview.value?.existing_customer_id
    ? { id: preview.value.existing_customer_id, name: value.name || `Клиент #${preview.value.existing_customer_id}` } as ManagerCatalogCustomerItemResponse
    : null;
  confirmed.value = false;
};
const selectRelatedCustomer = (value: SourceCustomer) => {
  selectCustomerDraft(value, false, true);
};
const selectMainCustomer = () => {
  if (!preview.value) return;
  selectCustomerDraft(preview.value.customer, Boolean(preview.value.existing_customer_id));
  contacts.value = preview.value.contacts?.map((contact) => ({ ...contact })) || [];
};
const chooseContactEmail = (contact: SourceContact) => {
  customer.value.email = contact.email;
  markCustomerChanged('customer.email');
};
const markDraftChanged = (key?: string) => {
  draftsChanged.value = true; analysisOverwriteConfirmed.value = false; confirmed.value = false;
  if (key) fieldSources.value[key] = 'Исправлено менеджером';
};
const markObjectsChanged = () => {
  markDraftChanged();
  for (const key of Object.keys(fieldSources.value)) {
    if (key.startsWith('objects.')) fieldSources.value[key] = 'Исправлено менеджером';
  }
};
const addObject = () => { objects.value.push({ address: '', equipment: [] }); markObjectsChanged(); };
const removeObject = (index: number) => { objects.value.splice(index, 1); markObjectsChanged(); };
const addEquipment = (object: SourceObject) => { object.equipment.push({ brand: '', model: '', quantity: 1 }); markObjectsChanged(); };
const removeEquipment = (object: SourceObject, index: number) => { object.equipment.splice(index, 1); markObjectsChanged(); };
const needsConfirmation = computed(() => draftsChanged.value || analysisSource.value !== 'source'
  || ['failed', 'uncertain'].includes(draft.status.value));
const analyze = () => {
  if (!owner.value || !selectedIds.value.length || selectedIds.value.length > 8
    || formLocked.value || conflict.value || saveError.value) return;
  if (needsConfirmation.value && !analysisOverwriteConfirmed.value) {
    analysisOverwriteConfirmed.value = true;
    return;
  }
  analysisOverwriteConfirmed.value = false;
  void draft.check([...selectedIds.value], needsConfirmation.value);
};
watch(selectedIds, () => { analysisOverwriteConfirmed.value = false; });

const resetFromPreview = (value: OrderSourcePreview, values: Partial<typeof draftValues.value> = {}) => {
  relatedCustomerSelected.value = false;
  preview.value = value;
  customerAction.value = value.existing_customer_id ? 'existing' : 'create';
  selectedExistingCustomer.value = value.existing_customer_id
    ? { id: value.existing_customer_id, name: value.customer.name || `Клиент #${value.existing_customer_id}` } as ManagerCatalogCustomerItemResponse
    : null;
  customer.value = { ...value.customer };
  contacts.value = value.contacts?.map((contact) => ({ ...contact })) || [];
  relatedCustomers.value = value.related_customers?.map((candidate) => ({ ...candidate })) || [];
  submission.value = { ...(value.submission || { method: 'unknown' }) };
  scenarioKey.value = isNewLead.value
    ? (value.suggested_scenario ? keyForScenario(value.suggested_scenario) : '')
    : (value.current_scenario ? keyForScenario(value.current_scenario) : '');
  scenarioChangedByManager.value = false;
  workSummary.value = value.work_summary || '';
  equipmentDetails.value = value.equipment_details || '';
  objects.value = value.objects.map((item) => ({ ...item, equipment: item.equipment.map((equipment) => ({ ...equipment })) }));
  fieldSources.value = { ...value.field_sources };
  selectedDocumentIds.value = value.documents.map((document) => document.id);
  analysisSource.value = value.analysis_source || 'source';
  analyzedDocumentIds.value = value.analyzed_document_ids || [];
  expandedDocuments.value = {};
  // A fresh analysis keeps deliberate customer edits, including fields cleared by hand.
  if (values.customer_action) {
    customerAction.value = values.customer_action;
    selectedExistingCustomer.value = values.customer_id
      ? { id: values.customer_id, name: values.selected_customer_name || `Клиент #${values.customer_id}` } as ManagerCatalogCustomerItemResponse
      : null;
  }
  if (values.customer) {
    relatedCustomerSelected.value = Boolean(values.related_customer_selected);
    if (relatedCustomerSelected.value) {
      customer.value = { ...values.customer };
      refreshCustomerSources({}, values.customer, 'Данные филиала из источника');
    } else {
      for (const [key, field] of Object.entries(values.customer)) {
        if (field || values.edited_fields?.includes(`customer.${key}`)) {
          (customer.value as Record<string, unknown>)[key] = field;
        }
      }
    }
  }
  for (const key of values.edited_fields || []) fieldSources.value[key] = 'Исправлено менеджером';
  workSummary.value = values.work_summary ?? workSummary.value;
  equipmentDetails.value = values.equipment_details ?? equipmentDetails.value;
  objects.value = values.objects ?? objects.value;
  selectedDocumentIds.value = values.document_ids?.filter(id => value.documents.some(file => file.id === id))
    ?? selectedDocumentIds.value;
  analyzedDocumentIds.value = values.analyzed_document_ids ?? analyzedDocumentIds.value;
  analysisSource.value = values.analysis_source ?? analysisSource.value;
  submission.value = values.submission ?? submission.value;
  scenarioChangedByManager.value = Boolean(values.scenario_changed);
  scenarioKey.value = values.scenario_key ?? scenarioKey.value;
  draftsChanged.value = Boolean(values.drafts_changed);
  analysisOverwriteConfirmed.value = false;
  confirmed.value = false;
};

const load = async () => {
  draft.reset();
  latestStudy.value = undefined;
  const orderId = props.orderId; const version = ++scopeVersion;
  loading.value = true;
  error.value = '';
  analysisError.value = '';
  preview.value = null;
  scenarioOptions.value = [];
  try {
    const [source, scenarios] = await Promise.allSettled([
      owner.value ? draft.load(orderId) : orderSourceReviewApi.preview(orderId), api.getManagerOrderScenarios(),
    ]);
    if (!sameScope(orderId, version)) return;
    if (source.status === 'rejected') throw source.reason;
    if (source.value) resetFromPreview(source.value);
    if (scenarios.status === 'fulfilled') scenarioOptions.value = scenarios.value.items;
    else error.value = 'Не удалось загрузить сценарии заказов. Повторно откройте проработку.';
  } catch (reason) {
    if (sameScope(orderId, version) && !draft.handleError(reason)) error.value = getApiErrorMessage(reason);
  } finally {
    if (sameScope(orderId, version)) loading.value = false;
  }
};

const apply = async () => {
  if (customerInnError.value) {
    error.value = customerInnError.value;
    return;
  }
  if (!canApply.value) return;
  const chosenScenario = selectedScenario.value!;
  const payload: OrderSourceApplyPayload = {
    customer_action: customerAction.value,
    workflow_type: chosenScenario.workflow_type,
    service_type: chosenScenario.service_type ?? null,
    work_summary: workSummary.value.trim() || undefined,
    equipment_details: equipmentDetails.value.trim() || undefined,
    objects: objects.value.filter((item) => item.address.trim() || item.equipment.some((equipment) => equipment.model?.trim())).map((item) => ({
      address: item.address.trim(), equipment: item.equipment
        .filter((equipment) => equipment.brand?.trim() || equipment.model?.trim() || Number(equipment.quantity) > 0)
        .map((equipment) => ({
          brand: equipment.brand?.trim() || undefined,
          model: equipment.model?.trim() || undefined,
          quantity: Number(equipment.quantity) >= 1 && Number.isInteger(Number(equipment.quantity))
            ? Number(equipment.quantity) : undefined,
        })),
    })),
    document_ids: selectedIds.value,
    analysis_source: analysisSource.value,
    analyzed_document_ids: analyzedDocumentIds.value,
    submission: { ...submission.value },
  };
  if (customerAction.value === 'existing' && selectedExistingCustomer.value?.id) payload.customer_id = selectedExistingCustomer.value.id;
  if (willSendCustomerDraft.value) {
    payload.customer = { ...customer.value, inn: customer.value.inn ? normalizeUnp(customer.value.inn) : customer.value.inn };
  }
  applying.value = true;
  error.value = '';
  const orderId = props.orderId;
  const version = scopeVersion;
  let started = false;
  let applied = false;
  try {
    if (!await draft.flush() || !sameScope(orderId, version)) return;
    if (draftVersion.value != null) payload.expected_draft_version = draftVersion.value;
    if (await props.beforeApply?.() === false) return;
    started = true;
    if (!sameScope(orderId, version)) return;
    const result = await orderSourceReviewApi.apply(orderId, payload);
    applied = true;
    if (!sameScope(orderId, version)) return;
    if (await props.afterApply?.() === false || !sameScope(orderId, version)) return;
    emit('applied', { orderId: result.order_id, customerId: result.customer_id || null, appliedFields: result.applied_fields, customerAction: customerAction.value, equipmentPrefill: result.equipment_prefill });
  } catch (reason) {
    if (sameScope(orderId, version) && (applied || !owner.value || !draft.handleError(reason))) error.value = `${applied ? 'Данные применены, но карточку не удалось обновить. Повторно откройте заказ. ' : ''}${getApiErrorMessage(reason)}`;
  } finally {
    if (started) props.endApply?.();
    if (sameScope(orderId, version)) applying.value = false;
  }
};

watch([() => props.open, () => props.orderId], ([open]) => {
  scopeVersion++;
  applying.value = closing.value = false;
  downloadingDocumentId.value = null;
  if (open) {
    captureFocus();
    void nextTick(focusContainer);
    void load();
  } else {
    draft.reset();
    preview.value = null;
    restoreFocus();
  }
}, { immediate: true });

watch([owner, managerStorefrontSelection.selectedSlug, () => managerSession.auth.value?.tenant_id, () => managerSession.auth.value?.storefront_id,
  () => managerSession.auth.value?.staff_user_id, () => managerSession.auth.value?.username], () => {
  scopeVersion++;
  draft.reset();
  preview.value = null;
  if (props.open) emit('close');
}, { flush: 'sync' });
onBeforeUnmount(() => { scopeVersion++; });
</script>

<template>
  <div v-if="open" class="fixed inset-0 z-[80] flex items-center justify-center bg-black/60 sm:p-4" @click.self="close">
    <section ref="dialog" tabindex="-1" @keydown.tab.stop="trapFocus" @keydown.esc.stop.prevent="close"
      class="flex max-h-[100dvh] w-full max-w-3xl flex-col overflow-hidden bg-white text-slate-900 shadow-2xl [overflow-wrap:anywhere] sm:max-h-[92dvh] sm:rounded-2xl dark:bg-slate-900 dark:text-slate-100" role="dialog" aria-modal="true" aria-label="Проработка источника">
      <header class="flex items-start justify-between gap-4 border-b border-slate-200 px-5 py-4 dark:border-slate-700">
        <div class="min-w-0"><h2 class="text-lg font-bold">Тендер #{{ orderId }}</h2>
          <p v-if="preview?.title" class="mt-1 line-clamp-2 text-sm">{{ preview.title }}</p>
          <p v-if="preview" class="mt-1 text-xs font-semibold text-slate-700 dark:text-slate-200">{{ submissionLabel }}<span v-if="submission.method === 'email' && submission.email"> · {{ submission.email }}</span><a v-else-if="submission.method === 'platform' && safeSubmissionUrl" :href="safeSubmissionUrl" target="_blank" rel="noopener noreferrer" class="ml-1 text-brand-700 underline dark:text-brand-300">Открыть ЭТП</a></p>
          <p v-if="preview && (submission.source || submission.evidence)" class="mt-1 max-w-xl line-clamp-2 text-xs text-slate-500 dark:text-slate-400">{{ [submission.source, submission.evidence].filter(Boolean).join(' · ') }}</p>
        </div>
        <button type="button" class="icon-action" aria-label="Закрыть" :disabled="applying || closing" @click="close">×</button>
      </header>
      <div class="min-h-0 overflow-y-auto overscroll-contain p-3 sm:p-5">
        <p v-if="loading" class="text-sm text-slate-500 dark:text-slate-400">Загружаем исходные данные…</p>
        <div v-if="error" role="alert" class="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{{ error }}
          <button v-if="!preview && !loading" type="button" class="underline" @click="load">Повторить</button>
        </div>
        <template v-if="preview">
          <div class="flex flex-wrap gap-3 text-sm">
            <a v-if="safeSourceUrl && safeSourceUrl !== inventory?.source_url" :href="safeSourceUrl" target="_blank" rel="noopener noreferrer" class="font-semibold text-brand-700 underline dark:text-brand-300">Открыть источник</a>
            <a v-if="documentsSourceUrl && documentsSourceUrl !== safeSourceUrl && documentsSourceUrl !== inventory?.source_url" :href="documentsSourceUrl" target="_blank" rel="noopener noreferrer" class="font-semibold text-brand-700 underline dark:text-brand-300">ТЗ с Госзакупок</a>
            <span v-if="preview.deadline_at">
              Приём до {{ new Date(preview.deadline_at).toLocaleString('ru-RU', {
                timeZone: 'Europe/Minsk', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit',
              }) }} по Минску
            </span>
            <button v-if="owner" type="button" class="ml-auto font-semibold text-brand-700 underline dark:text-brand-300" @click="draftHeading?.focus()">К черновику ↓</button>
          </div>
          <TenderStudy v-if="owner" class="mt-3" :order-id="orderId" :expanded="true" :initial="study"
            :selected-document-ids="selectedDocumentIds" :documents="preview.documents"
            :disabled="applying || closing" @updated="updateStudy" @denied="draft.handleError({ status: 403 })" />
          <div class="mt-4 border-t border-slate-200 pt-4 dark:border-slate-700">
            <h3 ref="draftHeading" tabindex="-1" class="font-semibold">Черновик заявки</h3>
            <p v-if="owner" class="mt-1 text-xs text-slate-600 dark:text-slate-300">Правки сохраняются автоматически. Заказчик, вложения и этап изменятся только после подтверждения внизу.</p>
            <p v-if="owner && availableFiles.length" class="mt-2 text-sm">ИИ может заполнить состав работ, адреса и модели оборудования по выбранным файлам. Это отдельный платный анализ.</p>
            <div v-if="owner && availableFiles.length" class="mt-2 flex flex-wrap items-center gap-2">
              <KitlaneActionButton density="compact" data-testid="reread-tender-documents"
                :disabled="!selectedIds.length || selectedIds.length > 8 || formLocked || Boolean(conflict || saveError)"
                @click="analyze">
                {{ analysisOverwriteConfirmed ? 'Заменить черновик из ТЗ' : needsConfirmation ? 'Подготовить заново с ИИ' : 'Заполнить из ТЗ с ИИ' }}
              </KitlaneActionButton>
              <button v-if="analysisOverwriteConfirmed" type="button" class="text-sm underline" @click="analysisOverwriteConfirmed = false">Отменить замену</button>
              <button type="button" class="text-sm underline" @click="chooseFiles">Выбрать файлы · {{ selectedIds.length }} из {{ availableFiles.length }}</button>
            </div>
            <p v-if="analysisOverwriteConfirmed" role="status" class="mt-2 text-sm text-amber-800 dark:text-amber-300">Повторный анализ платный. Он заменит ваши правки в составе работ, оборудовании и адресах. Выбор заказчика и ручной выбор сценария сохранятся.</p>
            <p v-if="owner && selectedIds.length > 8" class="mt-1 text-xs">Выберите до восьми документов для разбора.</p>
            <p v-if="analyzing && !needsCheck" role="status" class="mt-2 text-sm">Читаем выбранные документы и готовим черновик. Можно закрыть форму.</p>
            <p v-if="analysisError || draft.status.value === 'uncertain' || needsCheck" role="alert" class="mt-2 text-sm text-amber-800 dark:text-amber-300">
              {{ analysisError }} <span v-if="needsCheck || (!analysisError && draft.status.value === 'uncertain')">Результат пока неизвестен. Автоматического повтора не будет.</span>
              <button v-if="needsCheck" type="button" class="underline" @click="draft.check()">Проверить состояние</button>
            </p>
          </div>
          <fieldset class="min-w-0" :disabled="formLocked">
          <section class="mt-4" aria-labelledby="source-work-heading">
            <h3 id="source-work-heading" class="text-sm font-semibold">Что хочет заказчик</h3>
            <template v-if="!analyzing || needsCheck">
              <p v-if="workSummary" class="mt-2 whitespace-pre-line text-sm">{{ documentExcerpt(workSummary) }}</p>
              <p v-else class="mt-2 text-sm text-slate-500 dark:text-slate-400">Состав работ нужно уточнить по источнику.</p>
              <p v-if="equipmentDetails" class="mt-2 line-clamp-3 text-sm">{{ documentExcerpt(equipmentDetails) }}</p>
              <ul v-if="addresses.length" class="mt-2 list-disc space-y-1 pl-5 text-sm">
                <li v-for="address in addresses.slice(0, 3)" :key="address">{{ address }}</li>
              </ul>
            </template>
            <details class="mt-3 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
              <summary class="cursor-pointer text-sm font-semibold">Уточнить состав и оборудование</summary>
              <label class="mt-2 block text-xs">Состав · {{ sourceFor('work_summary') }}<textarea v-model="workSummary" class="field-input mt-1 min-h-20" placeholder="Состав работ" @input="markDraftChanged('work_summary')" /></label>
              <label class="mt-2 block text-xs">Оборудование · {{ sourceFor('equipment_details') }}<textarea v-model="equipmentDetails" class="field-input mt-1 min-h-16" placeholder="Оборудование" @input="markDraftChanged('equipment_details')" /></label>
            </details>
          </section>
          <div v-if="preview.warnings.length" class="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-800">{{ preview.warnings.join(' ') }}</div>
          <div v-if="preview.equipment_prefill" class="mt-3 text-sm" aria-label="Результат переноса оборудования">
            <p class="font-semibold">Последний перенос оборудования</p>
            <p v-for="(item, index) in preview.equipment_prefill.added" :key="`added-${index}`">{{ item.message }}</p>
            <p v-for="(item, index) in preview.equipment_prefill.skipped" :key="`skipped-${index}`" class="text-amber-800">{{ item.message }}</p>
            <p v-for="(warning, index) in prefillWarnings" :key="`warning-${index}`" class="text-amber-800">{{ warning }}</p>
          </div>

          <label class="mt-4 block text-sm font-semibold">Сценарий заказа
            <select v-model="scenarioKey" class="field-input mt-1" aria-label="Сценарий заказа" @change="chooseScenario">
              <option value="">Выберите сценарий</option>
              <option v-for="option in scenarioOptions" :key="keyForScenario(option)" :value="keyForScenario(option)">{{ option.label }}</option>
            </select>
          </label>
          <p v-if="preview.suggested_scenario" class="mt-1 text-xs text-slate-500 dark:text-slate-400">По смыслу работ предложено: {{ preview.suggested_scenario.label }}. Проверьте перед сохранением.</p>
          <p v-else-if="isNewLead" class="mt-1 text-xs text-amber-700 dark:text-amber-300">Сценарий не удалось определить однозначно. Выберите его вручную.</p>
          <p v-if="selectedScenario?.workflow_type === 'sales_installation'" class="mt-2 text-xs text-slate-500 dark:text-slate-400">После подтверждения полные модели с единственным точным совпадением и достаточным наличием добавятся в черновик по текущей цене каталога. Количество по объектам суммируется. Остальные позиции останутся для ручного подбора. Остаток не резервируется. Монтаж добавляется отдельно в предложении.</p>

          <section class="mt-4"><h3 class="text-sm font-semibold">Заказчик</h3>
            <p class="mt-1 text-sm">{{ (customerAction === 'existing' ? selectedExistingCustomer?.name : customer.name) || 'Укажите заказчика' }}</p>
            <p v-if="isNewLead && customerAction === 'create' && customer.name" class="mt-1 text-xs text-slate-500 dark:text-slate-400">Карточка заказчика будет создана при переводе.</p>
            <details class="mt-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
            <summary class="cursor-pointer text-sm font-semibold">Выбор заказчика и реквизиты</summary>
            <div class="mt-2 flex flex-wrap gap-2">
              <button type="button" class="btn-mini-outline text-xs" @click="selectMainCustomer">Основной заказчик · {{ preview.customer.name || 'без названия' }}</button>
              <button v-for="(candidate, index) in relatedCustomers" :key="`related-${index}`" type="button" class="btn-mini-outline text-xs" @click="selectRelatedCustomer(candidate)">{{ candidate.name || 'Связанный заказчик' }}{{ candidate.inn ? ` · УНП ${candidate.inn}` : '' }}</button>
            </div>
            <div v-if="contacts.length" class="mt-3 space-y-2" aria-label="Контакты из источника">
              <div v-for="(contact, index) in contacts" :key="`${contact.email}-${index}`" class="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2 text-xs dark:bg-slate-800">
                <span><strong>{{ purposeLabel(contact.purpose) }}:</strong> {{ contact.email }}<span class="block text-slate-500 dark:text-slate-400">{{ contact.source }} · {{ contact.evidence }}</span></span>
                <button type="button" class="font-semibold text-brand-700 underline dark:text-brand-300" @click="chooseContactEmail(contact)">Использовать как email клиента</button>
              </div>
            </div>
            <div class="mt-2 flex flex-wrap gap-2 text-sm">
              <button type="button" class="btn-mini-outline" :class="customerAction === 'existing' ? 'border-brand-500 text-brand-700' : ''" @click="customerAction = 'existing'">Выбрать существующего</button>
              <button type="button" class="btn-mini-outline" :class="customerAction === 'create' ? 'border-brand-500 text-brand-700' : ''" @click="customerAction = 'create'">Создать клиента</button>
              <button v-if="!isNewLead" type="button" class="btn-mini-outline" :class="customerAction === 'skip' ? 'border-brand-500 text-brand-700' : ''" @click="customerAction = 'skip'">Не менять клиента</button>
            </div>
            <div v-if="customerAction === 'existing'" class="mt-2"><p v-if="preview.existing_customer_id" class="mb-2 text-sm text-slate-600">Найден клиент #{{ preview.existing_customer_id }}. Можно выбрать другого.</p><CustomerSearchSelect v-model="selectedExistingCustomer" result-test-id-prefix="source-customer" /></div>
            <p v-if="customerAction === 'existing' && willSendCustomerDraft" class="mt-2 text-xs text-slate-500 dark:text-slate-400">После подтверждения эти данные дополнят пустые реквизиты в карточке клиента.</p>
            <div v-if="customerAction === 'create' || (customerAction === 'existing' && willSendCustomerDraft)" class="mt-2 grid gap-2 sm:grid-cols-2">
              <label v-if="customerAction === 'create'" class="text-xs sm:col-span-2">Название · {{ sourceFor('customer.name') }}<input v-model="customer.name" class="field-input mt-1" placeholder="Название или имя" @input="markCustomerChanged('customer.name')" /></label>
              <label v-if="customerAction === 'create'" class="text-xs">Тип · {{ sourceFor('customer.type') }}<select v-model="customer.type" class="field-input mt-1" @change="markCustomerChanged('customer.type')"><option value="individual">Физлицо</option><option value="individual_entrepreneur">ИП</option><option value="company">Юрлицо</option></select></label>
              <label class="text-xs">УНП · {{ sourceFor('customer.inn') }}<input v-model="customer.inn" class="field-input mt-1" :aria-invalid="Boolean(customerInnError)" aria-describedby="source-customer-inn-error" placeholder="УНП" @input="markCustomerChanged('customer.inn')" @blur="customer.inn = customer.inn ? normalizeUnp(customer.inn) : customer.inn" /><span v-if="customerInnError" id="source-customer-inn-error" class="mt-1 block text-red-700 dark:text-red-300" role="alert">{{ customerInnError }}.</span></label>
              <label class="text-xs">Email · {{ sourceFor('customer.email') }}<input v-model="customer.email" class="field-input mt-1" placeholder="Email" @input="markCustomerChanged('customer.email')" /></label>
              <label class="text-xs">Телефон · {{ sourceFor('customer.phone') }}<input v-model="customer.phone" class="field-input mt-1" placeholder="Телефон" @input="markCustomerChanged('customer.phone')" /></label>
              <label class="text-xs sm:col-span-2">Юридический адрес · {{ sourceFor('customer.legal_address') }}<input v-model="customer.legal_address" class="field-input mt-1" placeholder="Юридический адрес" @input="markCustomerChanged('customer.legal_address')" /></label>
              <label class="text-xs sm:col-span-2">Банк · {{ sourceFor('customer.bank_name') }}<input v-model="customer.bank_name" class="field-input mt-1" placeholder="Название банка" @input="markCustomerChanged('customer.bank_name')" /></label>
              <label class="text-xs">БИК · {{ sourceFor('customer.bic') }}<input v-model="customer.bic" class="field-input mt-1" placeholder="БИК" @input="markCustomerChanged('customer.bic')" /></label>
              <label class="text-xs">IBAN · {{ sourceFor('customer.iban') }}<input v-model="customer.iban" class="field-input mt-1" placeholder="BY…" @input="markCustomerChanged('customer.iban')" /></label>
            </div>
            </details>
          </section>

          <details class="mt-4 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
            <summary class="cursor-pointer text-sm font-semibold">Адреса и оборудование по объектам<span v-if="addresses.length > 3"> · {{ addresses.length }}</span></summary>
            <div class="mt-2 flex justify-end"><button type="button" class="btn-mini-outline text-xs" @click="addObject">Добавить объект</button></div>
            <div v-for="(object, index) in objects" :key="index" class="mt-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
              <p class="mb-1 text-xs text-slate-500 dark:text-slate-400">Адрес · {{ sourceFor(`objects.${index}.address`) }}</p>
              <div class="flex gap-2"><input v-model="object.address" class="field-input min-w-0 flex-1" :aria-label="`Адрес объекта ${index + 1}`" placeholder="Адрес объекта" @input="markDraftChanged(`objects.${index}.address`)" /><button type="button" class="btn-mini-outline text-xs" :aria-label="`Удалить объект ${index + 1}`" @click="removeObject(index)">Удалить</button></div>
              <div v-for="(equipment, equipmentIndex) in object.equipment" :key="equipmentIndex" class="mt-2 grid grid-cols-2 sm:grid-cols-[1fr_1fr_5rem_auto] gap-2">
                <p class="col-span-full text-xs text-slate-500 dark:text-slate-400">Оборудование · {{ sourceFor(`objects.${index}.equipment.${equipmentIndex}`) }}</p>
                <input v-model="equipment.brand" class="field-input min-w-0" :aria-label="`Бренд объекта ${index + 1}, строка ${equipmentIndex + 1}`" placeholder="Бренд" @input="markDraftChanged(`objects.${index}.equipment.${equipmentIndex}`)" />
                <input v-model="equipment.model" class="field-input min-w-0" :aria-label="`Модель объекта ${index + 1}, строка ${equipmentIndex + 1}`" placeholder="Модель" @input="markDraftChanged(`objects.${index}.equipment.${equipmentIndex}`)" />
                <input v-model.number="equipment.quantity" class="field-input min-w-0" :aria-label="`Количество объекта ${index + 1}, строка ${equipmentIndex + 1}`" type="number" min="1" placeholder="Шт." @input="markDraftChanged(`objects.${index}.equipment.${equipmentIndex}`)" />
                <button type="button" class="btn-mini-outline text-xs" :aria-label="`Удалить оборудование объекта ${index + 1}, строка ${equipmentIndex + 1}`" @click="removeEquipment(object, equipmentIndex)">×</button>
              </div>
              <button type="button" class="mt-2 text-xs font-semibold text-brand-700" @click="addEquipment(object)">Добавить оборудование</button>
            </div>
            <p v-if="!objects.length" class="mt-2 text-sm text-slate-500 dark:text-slate-400">Объекты не извлечены из источника.</p>
          </details>
          <details v-if="availableFiles.length" ref="filePicker" class="mt-4 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
            <summary class="cursor-pointer text-sm font-semibold">Вложить в заявку · {{ selectedIds.length }} из {{ availableFiles.length }}</summary>
            <p v-if="owner" class="mt-2 text-xs">Этот же выбор используется при заполнении черновика из ТЗ.</p>
            <label v-for="document in availableFiles" :key="document.id" class="mt-2 flex gap-2 rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-700">
              <input v-model="selectedDocumentIds" type="checkbox" :aria-label="`Вложить ${document.name}`" :value="document.id" :disabled="analyzing || applying" />
              <span class="min-w-0">
                <button v-if="safeDocumentUrl(document.download_url)" type="button" :disabled="Boolean(downloadingDocumentId)" class="break-all text-left font-semibold text-brand-700 underline dark:text-brand-300" @click.prevent="downloadDocument(document)">{{ downloadingDocumentId === document.id ? 'Скачиваем…' : document.name }}</button>
                <span v-else class="font-semibold">{{ document.name }}</span>
                <span v-if="document.extracted_text" class="mt-1 block whitespace-pre-line text-xs text-slate-500 dark:text-slate-400">{{ expandedDocuments[document.id] ? document.extracted_text : documentExcerpt(document.extracted_text) }}</span>
                <button v-if="document.extracted_text && document.extracted_text.length > 1200" type="button" class="mt-1 text-xs font-semibold text-brand-700" @click="expandedDocuments[document.id] = !expandedDocuments[document.id]">{{ expandedDocuments[document.id] ? 'Свернуть' : 'Показать полностью' }}</button>
              </span>
            </label>
          </details>
          <p v-else class="mt-3 text-xs text-slate-500 dark:text-slate-400">Перечень оригиналов в источнике пуст. Полнота ТЗ неизвестна.</p>
          <label v-if="!isNewLead" class="mt-5 flex gap-2 text-sm"><input v-model="confirmed" type="checkbox" />Подтверждаю применение проверенных данных.</label>
          </fieldset>
        </template>
      </div>
      <footer class="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 p-3 sm:p-4 dark:border-slate-700">
        <div v-if="conflict || saveError" role="alert" class="w-full text-sm text-red-700 dark:text-red-300">
          <p v-if="conflict">{{ conflict }} <span v-if="dirty">Скопируйте нужные правки перед загрузкой новой версии.</span></p>
          <p v-else>Не удалось сохранить. {{ saveError }}</p>
          <div class="mt-1 flex flex-wrap gap-3">
            <button v-if="conflict" type="button" class="underline" @click="load">{{ dirty ? 'Отбросить мои правки и открыть актуальную версию' : 'Открыть актуальную версию' }}</button>
            <button v-else type="button" class="underline" @click="draft.retrySave()">Повторить сохранение</button>
            <button v-if="dirty" type="button" class="underline" @click="emit('close')">Закрыть без сохранения</button>
          </div>
        </div>
        <p v-else-if="owner && preview" role="status" class="mr-auto text-xs text-slate-600 dark:text-slate-300">
          {{ dirty || saving ? 'Сохраняем…' : 'Сохранено' }}<span class="hidden sm:inline"> · Черновик</span>
        </p>
        <p v-if="applyBlocker" id="tender-apply-blocker" aria-live="polite" class="mr-auto text-sm text-slate-600 dark:text-slate-300">{{ applyBlocker }}</p>
        <p v-else-if="!owner && isNewLead && canApply" class="mr-auto text-sm text-slate-600 dark:text-slate-300">После перевода откроется черновик предложения.</p>
        <button type="button" class="btn-mini-outline" :disabled="applying || closing || Boolean((saveError || conflict) && dirty)" @click="close">Закрыть</button>
        <button type="button" class="btn-mini" :disabled="!canApply" :aria-describedby="applyBlocker ? 'tender-apply-blocker' : undefined" @click="apply">
          {{ applying ? 'Применяем…' : isNewLead ? 'В переговоры' : 'Применить к заявке' }}
        </button>
      </footer>
    </section>
  </div>
</template>
