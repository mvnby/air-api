<script setup lang="ts">
import { defineManagerAsyncComponent } from '../../../services/manager-async-component';
import { computed, nextTick, ref, watch } from 'vue';
import { Archive, Ban, CheckCheck, ChevronDown, Download, Ellipsis, Eye, FilePenLine, FilePlus2, FileText, LoaderCircle, PenLine, Send, SlidersHorizontal, Trash2 } from 'lucide-vue-next';
import { DOCUMENT_ROLE_OPTIONS, EXTERNAL_CONTRACT_FILE_ACCEPT } from '../model/document-constants';
import { ManagerDocsService, type ManagedDocumentItem, type ManagerOrderDetailResponse, type ManagerOrderDocumentItem } from '../../../client';
import DocumentSendModal from '../../../components/orders/DocumentSendModal.vue';
import { getOrderDocumentAccess } from '../../../components/orders/order-document-access';
import { MANAGER_CAPABILITY, hasManagerCapability } from '../../../manager-capabilities';
import { managerSession } from '../../../services/manager-session';
import { orderPageUrl, readOrderPage } from '../../../services/order-navigation';
import { navigateManager, openManagerChild } from '../../../services/manager-navigation-history';
import { useManagedDocumentWorkspace } from '../composables/use-managed-document-workspace';
import ConsumerDocumentTermsPanel from './ConsumerDocumentTermsPanel.vue';
import ContractAmendmentFields from './ContractAmendmentFields.vue';
import DraftParametersEditor from './DraftParametersEditor.vue';
import OfferTermsPanel from './OfferTermsPanel.vue';
import { downloadNativeDraftDocx } from '../integrations/native-document-preview';
import { getApiErrorMessage } from '../../../utils/api-errors';
import DocumentVersionHistory from './DocumentVersionHistory.vue';
import { groupDocumentVersions } from '../model/document-version-history';
import B2BContractTermsPanel from './B2BContractTermsPanel.vue';
import ContractScenarioChooser from './ContractScenarioChooser.vue';
import ExternalContractForm from './ExternalContractForm.vue';
import ExternalOrderDocuments from './ExternalOrderDocuments.vue';
import { hasExternalOrigin, matchesOrderDocumentSite, type OrderDocumentWithEvidence } from '../integrations/external-order-documents-api';
import DocumentList from './DocumentList.vue';
import FacsimilePdfEditor from './FacsimilePdfEditor.vue';
import { canEditDocumentFacsimile } from '../model/facsimile-placement';
import { useDocumentFileActions } from '../composables/use-document-file-actions';
import ActTermsPanel from './ActTermsPanel.vue';
import RepairDefectFields from './RepairDefectFields.vue';
import { REPAIR_DEFECT_DOCUMENT, repairDefectFormError } from '../model/repair-defect';
import ContractActNumberConfirmation from './ContractActNumberConfirmation.vue';
import type { ContractActConfirmation } from '../model/contract-act-number';
import WarrantyEquipmentPicker from './WarrantyEquipmentPicker.vue';
import NativeActComposition from './NativeActComposition.vue';
import { formatDocumentDate as formatDate, useNativeDocumentBasis } from '../composables/use-native-document-basis';
import { useNativeActComposition } from '../composables/use-native-act-composition';
import { useOrderActSites } from '../composables/use-order-act-sites';
import Tn2Fields from './Tn2Fields.vue';
import Tn2Print from './Tn2Print.vue';
import NativeWaybillComposition from './NativeWaybillComposition.vue';
import TransportTermsPanel from './TransportTermsPanel.vue';
import { transportTermsError } from '../model/transport-terms';
import GoogleDocumentEditorActions from './GoogleDocumentEditorActions.vue';
import { useGoogleDocumentEditor } from '../composables/use-google-document-editor';
import type { GoogleDocumentEditTarget } from '../integrations/google-document-editor-api';
import { isConsumerDocumentType } from '../model/consumer-document-terms';
import ConsumerWorkComposition from './ConsumerWorkComposition.vue';
import { isCustomerEquipmentWorkAct } from '../model/consumer-document-terms';
import { proposalLineTotalCents } from '../model/installation-two-stages';
import { isBusinessTermsDocumentType } from '../model/business-document-terms';
import { contractScenarioForWorkflow, withContractScenario, type ContractScenario } from '../model/business-document-terms';
import { checksCustomerTemplate, documentReplacementConflict, getCustomerDocumentWarnings, manualFieldLabels } from '../model/customer-document-readiness';
import {
  hasInitialDocumentForm, BUSINESS_NATIVE_DOCUMENT_TYPES,
  CONSUMER_NATIVE_DOCUMENT_TYPES,
  documentTypeIcon,
  documentTypeName,
  documentArtifactName,
  managedDocumentStatus,
  managedDocumentStatusClass,
  officialDocumentTitle,
} from '../model/native-document-options';

const OrderTemplateEditor = defineManagerAsyncComponent('OrderTemplateEditor', () => import('./OrderTemplateEditor.vue'), 'panel');

const props = defineProps<{
  order: ManagerOrderDetailResponse;
  workflowType?: string | null;
  activeProposalId?: number | null;
  beforeGenerate?: (type: string) => BeforeGenerateResult | Promise<BeforeGenerateResult>;
}>();
const emit = defineEmits<{
  refresh: [];
  toast: [payload: { message: string; type?: 'success' | 'error' }];
}>();

const formRef = ref<HTMLElement | null>(null);
const sendOpen = ref(false);
const facsimileTarget = ref<{ id: number; title: string } | null>(null);
watch(() => props.order.id, () => { facsimileTarget.value = null; });
watch(() => props.order.status, () => { if (!getOrderDocumentAccess(props.order.status).canCreate) facsimileTarget.value = null; });
const preparingDraft = ref(false);
type BeforeGenerateResult = boolean | void | { proceed?: boolean; mutated?: boolean };
type DocumentAudience = 'business' | 'consumer';
const documentAudience = ref<DocumentAudience>('business');
const proposalId = computed(() => {
  if (props.activeProposalId) return props.activeProposalId;
  return props.order.proposals?.find((item) => item.is_selected && !item.is_archived)?.id
    || props.order.proposals?.find((item) => !item.is_archived)?.id
    || null;
});
const activeProposal = computed(() => props.order.proposals?.find((item) => item.id === proposalId.value) || null);
const materialIds = ref<number[] | null>(null);
const proposalProducts = computed(() => activeProposal.value?.product_lines ?? (props.order.product_lines || [])
  .filter(line => proposalId.value === null || line.proposal_id === proposalId.value));
const proposalServices = computed(() => activeProposal.value?.service_lines ?? (props.order.service_lines || [])
  .filter(line => proposalId.value === null || line.proposal_id === proposalId.value));
const compositionTotalCents = (type: string) => {
  const workAct = isCustomerEquipmentWorkAct(type);
  if (workAct && proposalProducts.value.length && materialIds.value === null) return null;
  return proposalLineTotalCents({
    product_lines: workAct ? proposalProducts.value.filter(line => materialIds.value?.includes(line.id)) : proposalProducts.value,
    service_lines: proposalServices.value,
  });
};
const waybillSelection = ref<import('../../../client').WaybillComposition_Input | null>(null);
const access = computed(() => getOrderDocumentAccess(props.order.status));
const contractSource = ref<'ours' | 'customer'>('ours');
const orderDocuments = ref<ManagerOrderDocumentItem[]>([]);
watch(() => props.order.documents, (documents) => { orderDocuments.value = documents || []; }, { immediate: true });
const externalEvidenceScope = computed(() => {
  const auth = managerSession.auth.value;
  return auth?.tenant_id && auth.storefront_id ? `${auth.tenant_id}:${auth.storefront_id}` : null;
});
const canUseStaffDocumentCommands = computed(() => {
  const auth = managerSession.auth.value;
  return Boolean(auth?.staff_user_id && !auth.demo_read_only && !auth.must_change_password
    && ['owner', 'admin', 'manager'].includes(auth.role || ''));
});
const externalDocuments = ref<OrderDocumentWithEvidence[]>([]);
const documentSiteFilter = ref<number | null>(null);
watch([() => props.order.id, externalEvidenceScope], () => {
  externalDocuments.value = [];
  documentSiteFilter.value = null;
}, { flush: 'sync' });
const allSavedOrderDocuments = computed(() => {
  const records = new Map(orderDocuments.value.map(document => [document.id, document]));
  for (const document of externalDocuments.value) if (hasExternalOrigin(document)) records.set(document.id, document);
  return [...records.values()];
});
const canManageDocumentSettings = computed(() => (
  hasManagerCapability(managerSession.auth.value, MANAGER_CAPABILITY.documentsManage)
));
const canSendNativeEmail = computed(() => managerSession.auth.value?.is_system_tenant === true);
const actComposition = useNativeActComposition(
  () => props.order, proposalId, (message, type = 'success') => emit('toast', { message, type }),
);
const actSites = useOrderActSites(() => props.order.id);
const workspace = useManagedDocumentWorkspace({
  canUseStaffDocumentCommands: () => canUseStaffDocumentCommands.value,
  completionSiteIds: () => actSites.selectedIds.value,
  waybillSelection: () => waybillSelection.value,
  actScope: () => actComposition.payload.value,
  customerContext: () => props.order.customer,
  repairOrder: () => props.order,
  orderId: () => props.order.id,
  workflowType: () => props.workflowType || props.order.workflow_type,
  proposalId: () => proposalId.value,
  proposalTotalCents: compositionTotalCents,
  selectedMaterialIds: () => proposalProducts.value.length ? materialIds.value : [],
  notify: (message, type = 'success') => emit('toast', { message, type }),
  refresh: () => emit('refresh'),
});
watch([
  () => props.order.id, () => props.order.customer?.id, proposalId, workspace.documentType, workspace.replacesDocumentId,
  () => proposalProducts.value.map(line => line.id).sort((left, right) => left - right).join(','),
], () => { materialIds.value = null; }, { flush: 'sync' });
const facsimileSaved = async () => {
  facsimileTarget.value = null;
  await workspace.loadDocuments();
  emit('refresh');
  emit('toast', { message: 'PDF с подписью и печатью сохранён.', type: 'success' });
};
const registeringCustomerContract = computed(() => workspace.documentType.value === 'contract' && contractSource.value === 'customer');
const sendableDocuments = computed(() => workspace.documents.value.filter((document) => (
  ['issued', 'sent', 'signed'].includes(document.status)
)));
const nativeDocumentIds = computed(() => new Set(workspace.documents.value.map((document) => document.id)));
const nativeEvidenceRevision = computed(() => workspace.documents.value.map(document => `${document.id}:${document.status}`).join(','));
const otherContracts = computed(() => allSavedOrderDocuments.value.filter((document) => (
  document.doc_type === 'contract' && !nativeDocumentIds.value.has(document.id) && !hasExternalOrigin(document)
  && matchesOrderDocumentSite(document, documentSiteFilter.value)
)));
const loadOrderDocuments = async () => {
  const orderId = props.order.id;
  const response = await ManagerDocsService.getManagerOrderDocuments(orderId);
  if (props.order.id === orderId) orderDocuments.value = response.items;
};
const processingContractId = ref<number | null>(null);
const contractFileActions = useDocumentFileActions({
  orderId: () => props.order.id,
  access,
  fileInput: ref(null),
  isUploading: ref(false),
  processingDocumentId: processingContractId,
  loadDocuments: loadOrderDocuments,
  refresh: () => emit('refresh'),
  notify: (message, type = 'success') => emit('toast', { message, type }),
});
const visibleNativeDocuments = computed(() => {
  const siteId = documentSiteFilter.value;
  if (siteId === null) return workspace.documents.value;
  const matchingIds = new Set(externalDocuments.value.filter(document => matchesOrderDocumentSite(document, siteId)).map(document => document.id));
  return workspace.documents.value.filter(document => matchingIds.has(document.id));
});
const documentGroups = computed(() => groupDocumentVersions(visibleNativeDocuments.value));
const reviewDocumentId = ref<number | null>(null);
watch(() => props.order.id, () => { reviewDocumentId.value = null; }, { flush: 'sync' });
const linkedDocumentId = computed(() => {
  if (reviewDocumentId.value) return reviewDocumentId.value;
  const location = new URL(window.location.href);
  if (readOrderPage(location.href)?.orderId !== props.order.id || location.searchParams.get('section') !== 'documents') return null;
  if (location.searchParams.get('action') === 'attachExternalDocument') return null;
  const ids = location.searchParams.getAll('documentId');
  return ids.length === 1 && /^[1-9]\d*$/.test(ids[0]!) ? Number(ids[0]) : null;
});
const linkedCard = ref<HTMLElement | null>(null);
const focusLinkedCard = (card: HTMLElement | null) => {
  card?.focus({ preventScroll: true });
  card?.scrollIntoView?.({ block: 'center' });
};
watch(linkedCard, focusLinkedCard, { flush: 'post' });
const reviewReplacementDraft = (id: number) => {
  if (linkedDocumentId.value === id) focusLinkedCard(linkedCard.value);
  else reviewDocumentId.value = id;
};
const replacementDraftHref = (id: number) => {
  const returnTo = readOrderPage(window.location.href)?.returnTo;
  const url = new URL(orderPageUrl(props.order.id, returnTo, null, 'documents'), window.location.origin);
  url.searchParams.set('documentId', String(id));
  return `${url.pathname}${url.search}`;
};
const isRepairOrder = computed(() => (props.workflowType || props.order.workflow_type) === 'repair');
const documentTypes = computed(() => {
  const byAudience = documentAudience.value === 'business' ? BUSINESS_NATIVE_DOCUMENT_TYPES : CONSUMER_NATIVE_DOCUMENT_TYPES;
  return isRepairOrder.value ? [REPAIR_DEFECT_DOCUMENT, ...byAudience] : byAudience;
});
const hasInitialTemplate = computed(() => hasInitialDocumentForm(workspace.documentType.value));
const setContractScenario = (scenario: ContractScenario) => {
  workspace.businessTerms.value = withContractScenario(
    workspace.businessTerms.value, scenario, workspace.selectedGoodsWarrantyDefault.value,
  );
};
const googleEditor = useGoogleDocumentEditor({
  notify: (message, type = 'success') => emit('toast', { message, type }),
  onSynced: async (target, _result, isCurrent = () => true) => {
    if (target.kind !== 'managed-document' || !isCurrent()) return;
    workspace.participantStatementConfirmations.value[target.documentId] = false;
    await workspace.loadDocuments(isCurrent);
    if (!isCurrent()) return;
    emit('refresh');
  },
});

const basis = useNativeDocumentBasis({
  order: () => props.order, documents: workspace.documents, orderDocuments: allSavedOrderDocuments,
  documentType: workspace.documentType, issueDate: workspace.issueDate,
  legalEntityId: workspace.selectedLegalEntityId, legalEntities: workspace.legalEntities,
  baseDocumentId: workspace.baseDocumentId, baseCustomerContractId: workspace.baseCustomerContractId,
});
const { required: basisRequired, supported: basisSupported, value: selectedBasisValue, options: basisOptions } = basis;
const selectedContract = computed(() => basis.selected.value?.contract);
const actNeedsRole = computed(() => workspace.documentType.value === 'act' &&
  selectedContract.value && !selectedContract.value.document_role_type);
watch(() => selectedContract.value?.id, () => {
  if (workspace.documentType.value === 'act') workspace.documentRoleType.value = null;
}, { flush: 'sync' });
watch(() => props.order.id, actSites.reset, { flush: 'sync' });
watch([() => workspace.documentType.value === 'act', () => props.order.id, () => props.order.customer?.id], ([active]) => {
  if (active) {
    void actComposition.loadBranches();
    void actSites.load();
  }
}, { immediate: true });

const issuerProfileUrl = computed(() => {
  const params = new URLSearchParams({ customerId: String(props.order.customer?.id), section: 'documents' });
  const current = new URLSearchParams(window.location.search);
  for (const key of ['company', 'site']) {
    const value = current.get(key);
    if (value) params.set(key, value);
  }
  if (basis.missingIssuer.value.length === 1) params.set('editContractId', String(basis.missingIssuer.value[0]!.id));
  return `/manager/customers/profile?${params}`;
});
const selectionError = computed(() => {
  if (isCustomerEquipmentWorkAct(workspace.documentType.value) && !workspace.replacesDocumentId.value) {
    if (!proposalServices.value.some(line => line.quantity > 0)) return 'Добавьте работы в выбранное предложение';
    if (proposalProducts.value.length && materialIds.value === null) return 'Выберите состав заказ-акта';
  }
  if (workspace.documentType.value === 'ttn1') {
    const error = transportTermsError(workspace.transportTerms.value);
    if (error) return error;
  }
  if (['tn2', 'ttn1'].includes(workspace.documentType.value) && !waybillSelection.value) return 'Проверьте состав накладной';
  if (workspace.documentType.value === 'repair_defect_act') return repairDefectFormError(workspace.repairDefect.value);
  if (workspace.documentType.value === 'retail_receipt') {
    if (props.order.customer?.type !== 'individual') return 'Для товарного чека выберите покупателя-физлицо';
    if (!(activeProposal.value ? activeProposal.value.product_lines : props.order.product_lines)?.length) return 'В выбранном предложении нет товаров';
  }
  if (workspace.documentType.value === 'warranty_certificate' && !workspace.warrantyEquipmentId.value)
    return 'Выберите оборудование для гарантийного талона';
  if (basisSupported.value && basis.loading.value) return 'Загружаем договоры клиента…';
  if (basisRequired.value && basis.loadError.value) return 'Повторите загрузку договоров клиента';
  if (basisRequired.value && !basis.selected.value) return basisOptions.value.length
    ? 'Выберите документ-основание' : 'Нет подходящего документа-основания на выбранную дату';
  if (actNeedsRole.value && !workspace.documentRoleType.value) return 'Выберите названия сторон по оригиналу договора';
  if (workspace.documentType.value === 'act') {
    if (actSites.loading.value) return workspace.draftBlockedReason.value || 'Загружаем объекты заказа…';
    if (actSites.error.value) return 'Повторите загрузку объектов заказа';
    if (actSites.sites.value.length && !actSites.selectedIds.value.length) return 'Выберите объекты для акта';
    if (actSites.selectedIds.value.length && !proposalId.value) return 'Выберите согласованное предложение';
    if (actSites.selectedIds.value.length && !basis.selected.value) return 'Выберите договор-основание';
    if (!actComposition.selectedServiceLineIds.value.length) return 'Выберите хотя бы одну выполненную работу';
  }
  return '';
});
const waybillName = computed(() => ({ tn2: 'ТН-2', ttn1: 'ТТН-1' }[workspace.documentType.value] || ''));
const waybillTemplateState = computed(() => {
  if (!waybillName.value || !workspace.selectedLegalEntityId.value) return null;
  const issuer = workspace.legalEntities.value.find(item => item.id === workspace.selectedLegalEntityId.value)?.display_name;
  if (workspace.templatesLoading.value || workspace.templateVersionsLoading.value)
    return { kind: 'loading', text: `Загружаем шаблон ${waybillName.value}…` };
  if (workspace.templateLoadError.value || workspace.versionLoadError.value)
    return { kind: 'error', text: `Не удалось загрузить шаблон ${waybillName.value} для «${issuer}».` };
  if (!workspace.selectedTemplateId.value)
    return { kind: 'missing', text: `Для «${issuer}» нужно подключить шаблон ${waybillName.value}.` };
  if (!workspace.activeTemplateVersionId.value)
    return { kind: 'inactive', text: `У выбранного шаблона ${waybillName.value} для «${issuer}» нет активной версии DOCX.` };
  return null;
});
const draftBlockedReason = computed(() => waybillTemplateState.value?.text || selectionError.value || workspace.draftBlockedReason.value);
const partyRolesSupported = computed(() => ['contract', 'invoice', 'act', 'offer'].includes(workspace.documentType.value));
const isConsumerDocument = computed(() => isConsumerDocumentType(workspace.documentType.value));
const isBusinessTermsDocument = computed(() => isBusinessTermsDocumentType(workspace.documentType.value));
const downloadOffer = async (id: number) => {
  try { await downloadNativeDraftDocx(id); }
  catch (error) { emit('toast', { message: getApiErrorMessage(error), type: 'error' }); }
};
const customerIsConsumer = computed(() => props.order.customer?.type === 'individual');
const customerTypeLabel = computed(() => {
  if (props.order.customer?.type === 'company') return 'юрлицо';
  if (props.order.customer?.type === 'individual_entrepreneur') return 'ИП';
  return 'физлицо';
});
const customerWarnings = computed(() => checksCustomerTemplate(workspace.documentType.value)
  ? manualFieldLabels(workspace.customerReadiness.value)
  : getCustomerDocumentWarnings(props.order.customer, workspace.documentType.value));
const audienceMismatchWarning = computed(() => (
  isConsumerDocument.value && !customerIsConsumer.value
    ? `Карточка клиента отмечена как ${customerTypeLabel.value}. Заказ-акт для физлица лучше не выпускать до проверки типа клиента.`
    : ''
));
watch(workspace.documentType, (type) => {
  if (!['contract_amendment', 'repair_defect_act', 'warranty_certificate'].includes(type))
    documentAudience.value = isConsumerDocumentType(type) || type === 'retail_receipt' ? 'consumer' : 'business';
});

const setAudience = (audience: DocumentAudience) => {
  documentAudience.value = audience;
  workspace.documentType.value = audience === 'consumer'
    ? CONSUMER_NATIVE_DOCUMENT_TYPES[0].value
    : BUSINESS_NATIVE_DOCUMENT_TYPES[0].value;
};

watch(() => props.order.id, () => {
  contractSource.value = 'ours';
  const audience: DocumentAudience = customerIsConsumer.value ? 'consumer' : 'business';
  documentAudience.value = audience;
  workspace.documentType.value = isRepairOrder.value ? 'repair_defect_act'
    : audience === 'consumer' ? CONSUMER_NATIVE_DOCUMENT_TYPES[0].value : 'offer';
  void workspace.loadWorkspace();
}, { immediate: true });
const onExternalContractRegistered = (document: ManagerOrderDocumentItem) => {
  orderDocuments.value = [...orderDocuments.value.filter((item) => item.id !== document.id), document];
  basis.preferRegistered(document.id);
  contractSource.value = 'ours';
  emit('refresh');
};
watch(isRepairOrder, (enabled) => {
  if (!enabled && workspace.documentType.value === 'repair_defect_act') setAudience(documentAudience.value);
});
watch(() => props.workflowType, (next, previous) => {
  if (!previous || !next || next === previous) return;
  if (workspace.businessTerms.value.contract_scenario === contractScenarioForWorkflow(previous)) {
    setContractScenario(contractScenarioForWorkflow(next));
  }
  const roleFor = (workflow: string) => workflow === 'sales_installation' ? 'seller_buyer' : 'executor_customer';
  if (workspace.documentRoleType.value === roleFor(previous)) {
    workspace.documentRoleType.value = roleFor(next);
  }
});

const openCustomerProfile = () => {
  if (!props.order.customer?.id) return;
  const returnTo = `${window.location.pathname}${window.location.search}`;
  return openManagerChild(`/manager/customers/profile?customerId=${props.order.customer.id}&returnTo=${encodeURIComponent(returnTo)}`);
};

const openSettings = () => {
  if (!canManageDocumentSettings.value) return;
  return navigateManager('/manager/settings/documents');
};
const isOrderTechnicalAct = (document: ManagedDocumentItem) =>
  document.doc_type === 'technical_inspection_act' || document.doc_type === 'defect_act';
const technicalReplacementHref = (document: ManagedDocumentItem) => {
  if (!isOrderTechnicalAct(document) || document.order_id !== props.order.id
    || document.scope_site_ids?.length !== 1 || !document.scope_equipment_ids?.length) return '';
  const params = new URLSearchParams({
    section: 'work', orderSiteId: String(document.scope_site_ids[0]), replaceTechnicalActId: String(document.id),
  });
  const current = new URL(window.location.href).searchParams;
  for (const key of ['company', 'site', 'returnTo']) {
    const value = current.get(key);
    if (value) params.set(key, value);
  }
  return `/manager/orders/${props.order.id}?${params}#order-workspace-sites`;
};
const prepareReplacement = (document: Parameters<typeof workspace.prepareReplacement>[0]) => {
  if (isOrderTechnicalAct(document)) return;
  workspace.prepareReplacement(document);
  if (document.doc_type === 'act') {
    void actSites.load().then(() => {
      if (workspace.replacesDocumentId.value === document.id && props.order.id === document.order_id) {
        actSites.selectedIds.value = [...(document.scope_site_ids || [])];
      }
    });
  }
  if (isCustomerEquipmentWorkAct(document.doc_type)) {
    const saved = document.scope_product_line_ids;
    materialIds.value = saved && document.proposal_id === proposalId.value
      && saved.every(id => proposalProducts.value.some(line => line.id === id)) ? [...saved] : null;
  }
  selectedBasisValue.value = document.base_document_id
    ? `document:${document.base_document_id}`
    : document.base_customer_contract_id
      ? `customer-contract:${document.base_customer_contract_id}`
      : '';
  if (document.doc_type === 'act') workspace.documentRoleType.value = document.document_role_type || null;
  requestAnimationFrame(() => formRef.value?.scrollIntoView({ behavior: 'smooth', block: 'center' }));
};
const googleTarget = (documentId: number): GoogleDocumentEditTarget => ({
  kind: 'managed-document',
  documentId,
});
const loadGoogleDocumentSessions = () => {
  if (!googleEditor.connected.value) return;
  for (const document of workspace.documents.value) {
    if (document.status === 'draft' && !document.tn2_print_enabled) void googleEditor.loadSession(googleTarget(document.id));
  }
};
watch([googleEditor.connected, workspace.documents], ([connected]) => {
  if (connected) loadGoogleDocumentSessions();
});
const syncGoogleDocument = async (documentId: number) => {
  await googleEditor.sync(googleTarget(documentId));
};
const googleDraftBusy = (documentId: number) => {
  const target = googleTarget(documentId);
  const session = googleEditor.getSession(target);
  return googleEditor.isBusy(target) || session?.status === 'syncing';
};
const issueDocument = async (document: Parameters<typeof workspace.issue>[0], confirmation?: ContractActConfirmation) => {
  const action = workspace.beginIssueAction(document);
  if (!await workspace.checkDocumentReadiness(document, action) || !action.canIssue()) return;
  const target = googleTarget(document.id);
  if (googleEditor.connected.value && !document.tn2_print_enabled) {
    await googleEditor.loadSession(target);
    if (!action.canIssue()) return;
    const session = googleEditor.getSession(target);
    if (session?.status === 'changed' && session.can_edit) {
      const synced = await googleEditor.sync(target, action.isCurrent);
      if (!synced || !action.canIssue()) return;
      if (document.doc_type === 'participant_statement') {
        workspace.participantStatementConfirmations.value[document.id] = false;
        emit('toast', { message: 'Текст заявления обновлён из Google Docs. Проверьте предпросмотр и подтвердите актуальные факты перед выпуском.', type: 'success' });
        return;
      }
    } else if (session && session.status !== 'ready') {
      emit('toast', {
        message: 'Черновик ещё не синхронизирован с Google Docs',
        type: 'error',
      });
      return;
    }
  }
  await workspace.issue(document, action, confirmation);
};
const handleEmailSent = async () => {
  await workspace.loadDocuments();
  emit('refresh');
  emit('toast', { message: 'Письмо с документами отправлено', type: 'success' });
};

const editingDraftId = ref<number | null>(null);
const draftParametersSaved = async (documentId: number) => {
  editingDraftId.value = null;
  workspace.participantStatementConfirmations.value[documentId] = false;
  await workspace.loadDocuments();
  if (!workspace.documents.value.find(doc => doc.id === documentId)?.tn2_print_enabled) {
    await googleEditor.loadSession(googleTarget(documentId));
  }
  emit('refresh');
};
const canChangeDraft = (document: Parameters<typeof workspace.issue>[0]) => document.status === 'draft'
  && !document.official_number && !document.official_date && !document.issued_at
  && (document.artifacts || []).every((item) => item.kind === 'source_docx');
const canDiscardOfferDraft = (document: ManagedDocumentItem) =>
  document.status === 'draft' && document.doc_type === 'offer' && Boolean(document.revision);
const documentIssueBlockedReason = (document: ManagedDocumentItem) =>
  documentReplacementConflict(document)?.message || document.customer_readiness?.issue_blocked_reason || workspace.issueBlockedReason.value;
const currentDocumentTitle = (document: ManagedDocumentItem) => {
  if (document.status !== 'draft') return officialDocumentTitle(document);
  const type = document.doc_type === 'invoice' && document.business_role === 'offer' ? 'Счёт-оферта' : documentTypeName(document.doc_type);
  return document.official_number
    ? `${type} · зарезервирован № ${document.official_full_number || document.official_number}`
    : `${type} · номер ещё не присвоен`;
};

const documentCards = computed(() => documentGroups.value.current.map(({ document, previousVersions }) => {
  const artifacts = document.artifacts || [];
  const isPdf = (artifact: (typeof artifacts)[number]) => ['pdf', 'signed_pdf'].includes(artifact.kind);
  const pdfs = artifacts.filter(isPdf);
  const otherFiles = artifacts.filter(artifact => !isPdf(artifact));
  const canVoid = ['issued', 'sent', 'signed'].includes(document.status) && !document.replacement_draft_id && access.value.canReplace;
  const canCreateRevision = canVoid && !document.maintenance_source_order_id;
  const canRemoveDraft = !document.maintenance_source_order_id && access.value.canDelete;
  const canDiscard = canRemoveDraft && canDiscardOfferDraft(document) && canUseStaffDocumentCommands.value;
  const more = {
    draftDocx: document.status === 'draft' && Boolean(document.offer_terms),
    facsimile: access.value.canCreate && canEditDocumentFacsimile(document),
    template: !document.tn2_print_enabled && canManageDocumentSettings.value && access.value.canCreate && canChangeDraft(document)
      && Boolean(document.template_version_id && document.document_template_id && document.legal_entity_id),
    replaceHref: canCreateRevision && technicalReplacementHref(document),
    replace: canCreateRevision && !isOrderTechnicalAct(document),
    discard: canDiscard,
    deleteDraft: canRemoveDraft && !canDiscard && canChangeDraft(document),
    void: canVoid,
  };
  const proposal = props.order.proposals?.find(item => item.id === document.proposal_id);
  return { document, previousVersions, proposal, pdfs, otherFiles, more, hasMore: otherFiles.length > 0 || Object.values(more).some(Boolean) };
}));

type TemplateTarget = {
  legalEntityId: number; templateId: number; sourceVersionId: number; documentType: string; draftId?: number;
};
const templateTarget = ref<TemplateTarget | null>(null);
watch(() => props.order.id, () => { templateTarget.value = null; });
const editTemplate = (draft?: ManagedDocumentItem) => {
  if (!canManageDocumentSettings.value || !access.value.canCreate) return;
  const templateId = draft ? draft.document_template_id : workspace.selectedTemplateId.value;
  const legalEntityId = draft ? draft.legal_entity_id : workspace.selectedLegalEntityId.value;
  const sourceVersionId = draft ? draft.template_version_id : workspace.activeTemplateVersionId.value;
  if (!templateId || !legalEntityId || !sourceVersionId) return;
  templateTarget.value = {
    templateId, legalEntityId, sourceVersionId, draftId: draft?.id,
    documentType: draft?.doc_type || workspace.documentType.value,
  };
};
const templateChanged = (draftId?: number) => {
  if (draftId) void draftParametersSaved(draftId);
  else void workspace.loadTemplateVersions();
};

const createDraft = async () => {
  if (preparingDraft.value || workspace.busy.value || draftBlockedReason.value) return;
  preparingDraft.value = true;
  const orderId = props.order.id;
  const type = workspace.documentType.value;
  const proposal = proposalId.value;
  try {
    const result = type === 'contract_amendment' ? undefined : await props.beforeGenerate?.(workspace.documentType.value);
    if (result === false || (result && typeof result === 'object' && result.proceed === false)) {
      emit('toast', { message: 'Сначала сохраните изменения заказа перед созданием черновика.', type: 'error' });
      return;
    }
    // The save callback may replace the order in the parent; let its new props reach this workspace.
    await nextTick();
    if (orderId !== props.order.id || type !== workspace.documentType.value || proposal !== proposalId.value || draftBlockedReason.value) return;
    const created = await workspace.createDraft();
    if (created?.doc_type === 'ttn1' && type === workspace.documentType.value
      && orderId === props.order.id && proposal === proposalId.value) editingDraftId.value = created.id;
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Не удалось сохранить изменения заказа.';
    emit('toast', { message, type: 'error' });
  } finally {
    preparingDraft.value = false;
  }
};
const createFormRequested = ref(false);
watch([formRef, workspace.loading, workspace.templatesLoading, createFormRequested], async () => {
  if (!createFormRequested.value || workspace.loading.value || workspace.templatesLoading.value || !formRef.value) return;
  await nextTick();
  if (!createFormRequested.value || !formRef.value) return;
  // The list and selected template must finish layout before locating the form.
  const verdict = workspace.documentType.value === 'repair_defect_act'
    ? formRef.value.querySelector<HTMLSelectElement>('[data-testid="repair-verdict"]') : null;
  if (verdict) {
    verdict.scrollIntoView({ behavior: 'instant', block: 'center' });
    verdict.focus({ preventScroll: true });
  } else {
    formRef.value.scrollIntoView({ behavior: 'instant', block: 'start' });
    formRef.value.querySelector<HTMLButtonElement>('[data-testid="native-document-type"] button')?.focus({ preventScroll: true });
  }
  createFormRequested.value = false;
}, { flush: 'post' });
const openCreateForm = () => { createFormRequested.value = true; };
defineExpose({
  openOffer: async () => {
    documentAudience.value = 'business';
    workspace.documentType.value = 'offer';
    await nextTick();
    openCreateForm();
  },
  openRepairDefectAct: async () => {
    if (!isRepairOrder.value || !access.value.canCreate) return;
    workspace.cancelReplacement();
    workspace.documentType.value = 'repair_defect_act';
    await nextTick();
    openCreateForm();
  },
  openCreate: openCreateForm,
  openSend: () => { if (access.value.canSend && canSendNativeEmail.value) sendOpen.value = true; },
});
</script>

<template>
  <section class="rounded-2xl border border-brand-200 bg-white p-4 shadow-sm dark:border-brand-900/70 dark:bg-slate-900/60 sm:p-5" data-testid="native-documents-workspace">
    <OrderTemplateEditor v-if="templateTarget && canManageDocumentSettings && access.canCreate"
      v-bind="templateTarget" @close="templateTarget = null" @changed="templateChanged" />
    <DocumentSendModal
      v-model="sendOpen"
      transport="native"
      :order="order"
      :documents="sendableDocuments"
      @sent="handleEmailSent"
    />
    <div class="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4 dark:border-slate-800">
      <div class="min-w-0">
        <div class="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <h3 class="text-lg font-bold text-slate-900 dark:text-white">Документы CRM</h3>
          <p v-if="activeProposal" class="min-w-0 break-words text-sm text-slate-500 dark:text-slate-400" data-testid="document-proposal-context">Вариант: {{ activeProposal.name }}</p>
        </div>
        <p v-if="access.canCreate && !workspace.loading.value && !workspace.documents.value.length" class="mt-1 text-xs text-slate-500 dark:text-slate-400">Создайте черновик, чтобы проверить документ перед выпуском.</p>
        <p v-if="googleEditor.connectionState.value === 'connected'" class="mt-1 text-xs font-semibold text-emerald-700 dark:text-emerald-300" data-testid="document-google-connected">
          Google подключён<span v-if="googleEditor.accountLabel.value">: {{ googleEditor.accountLabel.value }}</span>. Черновики можно править онлайн; изменения сохраняются в CRM после возвращения во вкладку.
        </p>
        <p v-else-if="googleEditor.connectionState.value === 'disconnected'" class="mt-1 text-xs text-slate-500" data-testid="document-google-disconnected">
          <template v-if="googleEditor.canConnect.value">Для онлайн-редактирования <button class="font-semibold text-brand-700 underline underline-offset-2" type="button" @click="googleEditor.connect">подключите Google</button>.</template>
          <template v-else>Для онлайн-редактирования обратитесь к владельцу аккаунта.</template>
        </p>
      </div>
      <div v-if="access.canCreate" class="flex max-w-full flex-wrap items-center gap-2">
        <button type="button" class="btn-mini inline-flex min-h-11 items-center gap-1.5 px-3 focus-visible:ring-2 focus-visible:ring-brand-500 sm:min-h-9" @click="openCreateForm">
          <FilePlus2 :size="16" class="shrink-0" aria-hidden="true" />Новый документ
        </button>
        <button type="button" class="btn-mini-outline inline-flex min-h-11 items-center gap-1.5 px-3 focus-visible:ring-2 focus-visible:ring-brand-500 sm:min-h-9"
          aria-label="Создать дополнительное соглашение" data-testid="create-contract-amendment"
          @click="workspace.cancelReplacement(); workspace.documentType.value = 'contract_amendment'; openCreateForm()">
          <FilePenLine :size="16" class="shrink-0" aria-hidden="true" />Дополнительное соглашение
        </button>
      </div>
    </div>

    <ExternalOrderDocuments
      :order-id="order.id" :proposal-id="proposalId" :scope-key="externalEvidenceScope"
      :can-import="canUseStaffDocumentCommands && access.canUpload" :can-write="canUseStaffDocumentCommands" :native-revision="nativeEvidenceRevision"
      @updated="externalDocuments = $event" @site-filter="documentSiteFilter = $event" @refresh="emit('refresh')" @toast="emit('toast', $event)"
    />

    <div v-if="workspace.loading.value" class="flex items-center justify-center gap-2 py-10 text-sm text-slate-500">
      <LoaderCircle :size="20" class="animate-spin shrink-0" aria-hidden="true" />Загружаем документный контур…
    </div>

    <template v-else>
      <div v-if="workspace.issueBlockedReason.value && (!registeringCustomerContract || visibleNativeDocuments.some(doc => doc.status === 'draft'))"
        role="status" class="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-200" data-testid="pdf-runtime-warning">
        <strong>Выпуск временно недоступен:</strong> {{ workspace.issueBlockedReason.value }}. Черновики создавать можно; официальный номер не будет занят до успешного выпуска.
      </div>
      <p v-if="sendableDocuments.length && !canSendNativeEmail" class="mt-4 text-xs text-slate-500" data-testid="native-email-unavailable">
        Отправка из CRM появится после подключения почты вашей организации. PDF уже можно скачать и отправить вручную.
      </p>

      <h4 v-if="documentCards.length" class="mt-5 text-sm font-bold text-slate-800 dark:text-white">Текущие документы <span class="font-normal text-slate-500 dark:text-slate-400">({{ documentCards.length }})</span></h4>
      <div class="mt-3 space-y-3">
        <article v-for="{ document, previousVersions, proposal, pdfs, otherFiles, more, hasMore } in documentCards" :key="document.id" class="rounded-xl border border-slate-200 p-4 dark:border-slate-700" :data-testid="`current-document-${document.id}`"
          :ref="el => { if (document.id === linkedDocumentId) linkedCard = el as HTMLElement | null }"
          :class="{ 'ring-2 ring-brand-500': document.id === linkedDocumentId }"
          :aria-labelledby="`native-document-title-${document.id}`" :tabindex="document.id === linkedDocumentId ? -1 : undefined">
          <div class="flex min-w-0 flex-col gap-3">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <h5 class="flex min-w-0 items-start gap-2 font-bold text-slate-900 dark:text-white" :id="`native-document-title-${document.id}`">
                  <component :is="documentTypeIcon(document.doc_type)" :size="18" class="mt-0.5 shrink-0 text-brand-700 dark:text-brand-300" aria-hidden="true" />
                  <span class="min-w-0 break-words">{{ currentDocumentTitle(document) }}</span>
                </h5>
                <span class="rounded-full px-2 py-0.5 text-[11px] font-bold" :class="managedDocumentStatusClass(document.status)">{{ managedDocumentStatus(document.status) }}</span>
              </div>
              <p class="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600 dark:text-slate-400">
                <span>от {{ formatDate(document.official_date || document.date) }}</span>
                <span v-if="document.proposal_id" class="break-words">Вариант: {{ proposal?.name || `#${document.proposal_id}` }}</span>
                <span class="font-mono">CRM #{{ document.id }}</span>
              </p>
              <div v-if="['draft', 'issued', 'sent'].includes(document.status) && document.customer_readiness?.missing_fields?.length"
                class="mt-2 min-w-0 break-words text-xs leading-5 text-slate-600 dark:text-slate-300" data-testid="native-manual-fields">
                <p class="font-semibold">{{ document.doc_type === 'contract_amendment' ? 'Проверьте заполненность' : isConsumerDocumentType(document.doc_type) && document.customer_readiness?.can_issue === false ? 'Заполните до выпуска' : 'Можно вписать от руки' }}</p>
                <p>{{ manualFieldLabels(document.customer_readiness).join(', ') }}</p>
                <button v-if="document.status === 'draft' && order.customer?.id" type="button" class="mt-1 text-brand-700 underline underline-offset-2 dark:text-brand-300" @click="openCustomerProfile">Открыть карточку клиента</button>
              </div>
              <p v-if="document.doc_type === 'contract_amendment'" class="mt-2 text-sm" data-testid="amendment-summary">
                К договору № {{ document.basis_number || 'не указан' }} от {{ document.basis_date || 'не указана' }} (CRM #{{ document.base_document_id }}). Допработы: {{ document.amendment_change_amount }} BYN; расчётный итог: {{ document.amendment_new_total }} BYN.
              </p>
              <p v-if="document.replaces_document_id" class="mt-1 text-xs font-semibold text-blue-600">Заменяет CRM-документ #{{ document.replaces_document_id }}</p>
              <p v-if="documentReplacementConflict(document)" role="status" class="mt-2 text-sm text-amber-800 dark:text-amber-300">
                {{ documentReplacementConflict(document)?.message }}
                <span v-if="documentReplacementConflict(document)?.can_detach && access.canReplace && !canUseStaffDocumentCommands">
                  Для восстановления войдите под учётной записью сотрудника.
                </span>
              </p>
              <p v-else-if="document.customer_readiness?.issue_blocked_reason" role="status" class="mt-2 text-sm text-amber-800 dark:text-amber-300">
                {{ document.customer_readiness.issue_blocked_reason }}
              </p>
              <p v-if="document.replacement_draft_id" class="mt-2 text-sm text-amber-800 dark:text-amber-300">
                Аннулирование заблокировано, пока активен черновик замены.
                <button v-if="visibleNativeDocuments.some(item => item.id === document.replacement_draft_id)" class="font-semibold underline underline-offset-2" type="button" @click="reviewReplacementDraft(document.replacement_draft_id)">
                  Открыть черновик #{{ document.replacement_draft_id }}
                </button>
                <a v-else :href="replacementDraftHref(document.replacement_draft_id)" target="_blank" rel="noopener" class="font-semibold underline underline-offset-2">
                  Открыть черновик #{{ document.replacement_draft_id }}
                </a>
              </p>
              <p v-if="document.void_reason" class="mt-1 text-xs text-rose-600">Причина: {{ document.void_reason }}</p>
              <p v-if="document.status === 'draft' && document.offer_terms && document.offer_customer_id !== (order.customer?.id ?? null)" class="mt-1 text-xs text-amber-700 dark:text-amber-300">
                Клиент заказа изменился. Проверьте обновление данных в параметрах КП.
              </p>
            </div>

            <div class="document-card-actions flex flex-wrap items-start gap-2">
              <label v-if="document.status === 'draft' && document.doc_type === 'participant_statement'" class="flex w-full items-start gap-2 text-sm text-slate-700 dark:text-slate-200">
                <input v-model="workspace.participantStatementConfirmations.value[document.id]" type="checkbox" :data-testid="`participant-statement-confirm-${document.id}`" />
                <span>Проверил(а) текущий текст заявления, достоверность фактов и требования этой закупки.</span>
              </label>
              <button v-if="document.status === 'draft'" class="native-action" type="button" :disabled="workspace.busy.value || googleDraftBusy(document.id) || Boolean(workspace.issueBlockedReason.value)" @click="workspace.previewDraft(document)">
                <Eye :size="17" class="shrink-0" aria-hidden="true" />Предпросмотр
              </button>
              <button v-if="document.status === 'draft' && access.canCreate && workspace.contractActPrompt.value?.documentId !== document.id" class="native-action-primary" type="button" :disabled="workspace.busy.value || googleDraftBusy(document.id) || Boolean(documentIssueBlockedReason(document)) || editingDraftId === document.id || (document.doc_type === 'participant_statement' && !workspace.participantStatementConfirmations.value[document.id])" :title="documentIssueBlockedReason(document)" @click="issueDocument(document)"><CheckCheck :size="17" aria-hidden="true" />Выпустить</button>
              <button v-for="artifact in pdfs" :key="artifact.id" class="native-action" type="button" @click="workspace.downloadArtifact(artifact.id, artifact.filename)">
                <Download :size="17" class="shrink-0" aria-hidden="true" />{{ documentArtifactName(artifact.kind) }}
              </button>
              <GoogleDocumentEditorActions
                v-if="document.status === 'draft' && !document.offer_terms && !document.tn2_print_enabled && access.canCreate && googleEditor.connected.value"
                :session="googleEditor.getSession(googleTarget(document.id))"
                :busy="googleEditor.isBusy(googleTarget(document.id))"
                @open="googleEditor.open(googleTarget(document.id))"
                @sync="syncGoogleDocument(document.id)"
              />
              <button v-if="canChangeDraft(document) && access.canCreate" class="native-action" type="button" :disabled="workspace.busy.value || googleDraftBusy(document.id)" @click="editingDraftId = editingDraftId === document.id ? null : document.id"><SlidersHorizontal :size="16" aria-hidden="true" />{{ document.doc_type === 'ttn1' ? 'Груз и параметры' : 'Изменить параметры' }}</button>
              <button v-if="document.status === 'draft' && document.revision && documentReplacementConflict(document)?.can_detach && access.canReplace && canUseStaffDocumentCommands" class="native-action" type="button" :disabled="workspace.busy.value || googleDraftBusy(document.id) || editingDraftId === document.id" @click="workspace.detachReplacement(document)">Сделать самостоятельным КП</button>
              <a v-if="document.maintenance_source_order_id" :href="`/manager/orders/kanban?orderId=${document.maintenance_source_order_id}`" target="_blank" rel="noopener" class="native-action">Исходное ТО #{{ document.maintenance_source_order_id }} · замечания и новые версии</a>
              <details v-if="hasMore || document.internal_reference" class="document-more min-w-0" :data-testid="`document-more-${document.id}`">
                <summary class="native-action w-fit cursor-pointer list-none">
                  {{ hasMore ? 'Ещё действия' : 'Сведения' }}<span class="sr-only">, документ CRM #{{ document.id }}</span>
                  <ChevronDown :size="16" aria-hidden="true" />
                </summary>
                <div class="mt-2 flex flex-wrap gap-2 rounded-lg bg-slate-50 p-2 dark:bg-slate-800/60">
                  <button v-if="more.draftDocx" class="native-action" type="button" @click="downloadOffer(document.id)">
                    <Download :size="16" aria-hidden="true" />DOCX черновика
                  </button>
                  <button v-for="artifact in otherFiles" :key="artifact.id" class="native-action" type="button" @click="workspace.downloadArtifact(artifact.id, artifact.filename)">
                    <Download :size="16" aria-hidden="true" />{{ documentArtifactName(artifact.kind) }}
                  </button>
                  <button v-if="more.facsimile" class="native-action" type="button" :disabled="workspace.busy.value" @click="facsimileTarget = { id: document.id, title: officialDocumentTitle(document) }">
                    <PenLine :size="16" aria-hidden="true" />{{ document.artifacts?.some((item) => item.kind === 'signed_pdf') ? 'Изменить размещение' : 'Подготовить PDF с подписью и печатью' }}
                  </button>
                  <button v-if="more.template" class="native-action" type="button" :disabled="workspace.busy.value || googleDraftBusy(document.id) || editingDraftId === document.id"
                    data-testid="edit-draft-template" @click="editTemplate(document)"><FilePenLine :size="16" aria-hidden="true" />Редактировать шаблон</button>
                  <a v-if="more.replaceHref" :href="more.replaceHref" class="native-action" target="_blank" rel="noopener"><FilePenLine :size="16" aria-hidden="true" />Создать исправленную редакцию</a>
                  <button v-if="more.replace" class="native-action" type="button" @click="prepareReplacement(document)"><FilePenLine :size="16" aria-hidden="true" />Создать исправленную редакцию</button>
                  <button v-if="more.discard" class="native-action-danger" type="button" :disabled="workspace.busy.value || googleDraftBusy(document.id) || editingDraftId === document.id" @click="workspace.discardOfferDraft(document)"><Archive :size="16" aria-hidden="true" />Закрыть черновик</button>
                  <button v-if="more.deleteDraft" class="native-action-danger" type="button" :disabled="workspace.busy.value || googleDraftBusy(document.id)" @click="workspace.deleteDraft(document)"><Trash2 :size="16" aria-hidden="true" />Удалить черновик</button>
                  <button v-if="more.void" class="native-action-danger" type="button" :disabled="workspace.busy.value" @click="workspace.requestVoid(document)"><Ban :size="16" aria-hidden="true" />Аннулировать</button>
                  <p v-if="document.internal_reference" class="basis-full break-all text-xs text-slate-600 dark:text-slate-400">Внутренний код <span class="font-mono">{{ document.internal_reference }}</span></p>
                </div>
              </details>
            </div>
          </div>

          <Tn2Print v-if="document.tn2_print_enabled" :document="document" class="mt-3"
            :disabled="workspace.busy.value || editingDraftId === document.id || (document.status === 'draft' && Boolean(workspace.issueBlockedReason.value))" />
          <ContractActNumberConfirmation
            v-if="document.status === 'draft' && access.canCreate && workspace.contractActPrompt.value?.documentId === document.id"
            :previous="workspace.contractActPrompt.value.previous"
            :busy="workspace.busy.value || googleDraftBusy(document.id) || Boolean(documentIssueBlockedReason(document)) || editingDraftId === document.id"
            @confirm="issueDocument(document, $event)" @cancel="workspace.contractActPrompt.value = null"
          />
          <DraftParametersEditor v-if="editingDraftId === document.id && canChangeDraft(document) && access.canCreate" :key="`${order.id}:${document.id}`" :document="document" :disabled="workspace.busy.value || googleDraftBusy(document.id)" @close="editingDraftId = null" @saved="draftParametersSaved(document.id)" @toast="(message, type) => emit('toast', { message, type })" />
          <form v-if="workspace.voidTarget.value?.id === document.id && !document.replacement_draft_id && access.canReplace" class="mt-3 flex flex-col gap-2 rounded-lg bg-rose-50 p-3 dark:bg-rose-950/30 sm:flex-row sm:items-end" @submit.prevent="workspace.voidDocument">
            <label class="native-field flex-1"><span>Причина аннулирования</span><input v-model="workspace.voidReason.value" class="native-input" placeholder="Ошибка в реквизитах" /></label>
            <button class="native-action-danger h-10" type="submit" :disabled="workspace.busy.value || !workspace.voidReason.value.trim()">Подтвердить</button>
            <button class="native-action h-10" type="button" :disabled="workspace.busy.value" @click="workspace.cancelVoid">Отмена</button>
          </form>
          <DocumentVersionHistory :documents="previousVersions" class="mt-3 border-t border-slate-100 pt-2 dark:border-slate-800" :test-id="`previous-versions-${document.id}`" @download="workspace.downloadArtifact" />
        </article>

        <DocumentVersionHistory :key="order.id" :documents="documentGroups.archived" title="История документов" test-id="native-document-history" @download="workspace.downloadArtifact" />

        <div v-if="!visibleNativeDocuments.length" class="rounded-xl border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
          <FileText :size="32" class="shrink-0" aria-hidden="true" />
          <p class="mt-2 text-sm font-semibold text-slate-600 dark:text-slate-300">{{ documentSiteFilter ? 'Внутренних документов по объекту пока нет' : 'Внутренних документов пока нет' }}</p>
        </div>
      </div>
      <div v-if="access.canSend && canSendNativeEmail" class="mt-4 flex justify-end border-t border-slate-100 pt-4 dark:border-slate-800">
        <button class="inline-flex h-10 items-center gap-2 rounded-xl bg-brand-600 px-5 text-sm font-bold text-white hover:bg-brand-700" type="button" data-testid="native-document-email" @click="sendOpen = true"><Send :size="18" class="shrink-0" aria-hidden="true" />{{ sendableDocuments.length ? 'Отправить письмо с документом' : 'Отправить письмо' }}</button>
      </div>
      <div v-if="otherContracts.length" class="mt-5" data-testid="saved-order-contracts">
        <DocumentList
          title="Сохранённые договоры"
          :documents="otherContracts"
          :can-create="false"
          :can-replace="access.canReplace"
          :can-delete="access.canDelete"
          :access-summary="access.summary"
          :processing-document-id="processingContractId"
          :file-accept="EXTERNAL_CONTRACT_FILE_ACCEPT"
          @download="contractFileActions.downloadDocument"
          @attach="contractFileActions.handleAttachDocumentFile"
          @delete="contractFileActions.deleteDocument"
        />
      </div>

      <div v-if="!workspace.legalEntities.value.length && !registeringCustomerContract" class="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        <strong>Нужно один раз заполнить реквизиты.</strong>
        <button v-if="canManageDocumentSettings" class="ml-2 underline underline-offset-2" type="button" @click="openSettings">Открыть настройки</button>
        <span v-else class="ml-1">Обратитесь к владельцу аккаунта.</span>
      </div>

      <div v-if="access.canCreate" ref="formRef" data-testid="native-document-create-form" class="mt-4 rounded-xl bg-slate-50 p-4 dark:bg-slate-800/60">
        <div v-if="workspace.replacesDocumentId.value" class="mb-4 flex items-center justify-between gap-3 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-900">
          <span>Готовим замену для документа CRM #{{ workspace.replacesDocumentId.value }}</span>
          <button class="font-bold" type="button" @click="workspace.cancelReplacement()">Отменить</button>
        </div>

        <div class="mb-4 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <div class="inline-flex w-fit rounded-xl border border-slate-200 bg-white p-1 dark:border-slate-700 dark:bg-slate-900" data-testid="native-document-audience-toggle">
            <button type="button" class="rounded-lg px-3 py-1.5 text-sm font-semibold transition" :class="documentAudience === 'business' ? 'bg-brand-600 text-white' : 'text-slate-600 dark:text-slate-300'" data-testid="native-audience-business" @click="setAudience('business')">Для организаций и ИП</button>
            <button type="button" class="rounded-lg px-3 py-1.5 text-sm font-semibold transition" :class="documentAudience === 'consumer' ? 'bg-brand-600 text-white' : 'text-slate-600 dark:text-slate-300'" data-testid="native-audience-consumer" @click="setAudience('consumer')">Для физлиц</button>
          </div>
          <span class="text-xs font-semibold text-slate-500">В карточке клиента: {{ customerTypeLabel }}</span>
        </div>

        <div class="flex items-center justify-between gap-3">
          <h4 class="text-sm font-bold text-slate-800 dark:text-white">Выберите документ</h4>
          <details class="relative" data-testid="native-document-more">
            <summary class="flex h-9 w-9 cursor-pointer list-none items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:text-brand-700 dark:border-slate-700 dark:bg-slate-900" aria-label="Дополнительные настройки документов"><Ellipsis :size="18" class="shrink-0" aria-hidden="true" /></summary>
            <div class="absolute right-0 z-20 mt-1 w-64 rounded-xl border border-slate-200 bg-white p-3 shadow-lg dark:border-slate-700 dark:bg-slate-900">
              <label class="native-field"><span>Наше юрлицо</span><select v-model="workspace.selectedLegalEntityId.value" class="native-input" data-testid="native-legal-entity"><option v-for="entity in workspace.legalEntities.value" :key="entity.id" :value="entity.id">{{ entity.display_name }}</option></select></label>
              <button v-if="canManageDocumentSettings" class="mt-3 text-xs font-semibold text-brand-700 underline" type="button" @click="openSettings">Юрлица и шаблоны</button>
            </div>
          </details>
        </div>
        <div class="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-4" data-testid="native-document-type">
          <button v-for="type in documentTypes" :key="type.value" type="button" class="flex min-h-14 min-w-0 flex-col sm:flex-row items-center justify-center gap-1 rounded-xl border px-2 py-2 text-center text-xs font-bold transition" :class="workspace.documentType.value === type.value ? 'border-brand-600 bg-brand-600 text-white' : 'border-slate-200 bg-white text-slate-700 hover:border-brand-400 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200'" :aria-pressed="workspace.documentType.value === type.value" :data-testid="`native-document-type-${type.value}`" @click="workspace.documentType.value = type.value">
            <component :is="documentTypeIcon(type.value)" :size="22" class="shrink-0" aria-hidden="true" />{{ type.label }}
          </button>
        </div>
        <button v-if="registeringCustomerContract" type="button" class="mt-3 text-xs font-semibold text-brand-700 hover:underline dark:text-brand-300" data-testid="cancel-external-contract" @click="contractSource = 'ours'">← К нашему договору</button>
        <button v-else-if="workspace.documentType.value === 'contract' && !workspace.legalEntities.value.length" type="button" class="mt-3 text-xs font-semibold text-brand-700 hover:underline" data-testid="attach-customer-contract" @click="contractSource = 'customer'">Прикрепить договор</button>
        <ExternalContractForm
          v-if="registeringCustomerContract"
          :key="order.id"
          :order-id="order.id"
          :can-create="access.canCreate"
          :access-summary="access.summary"
          @registered="onExternalContractRegistered"
          @toast="emit('toast', $event)"
        />
        <template v-else-if="workspace.legalEntities.value.length">
          <ContractScenarioChooser v-if="workspace.documentType.value === 'contract'" :model-value="workspace.businessTerms.value.contract_scenario" @update:model-value="setContractScenario" @attach-contract="contractSource = 'customer'" />
          <div v-if="waybillTemplateState" role="status" data-testid="waybill-template-status" class="mt-3 rounded-xl bg-slate-100 p-3 text-sm text-slate-700 dark:bg-slate-950 dark:text-slate-200">
            <p class="font-semibold">{{ waybillTemplateState.text }}</p>
            <button v-if="waybillTemplateState.kind === 'error'" type="button" class="mt-2 font-semibold underline" @click="workspace.templateLoadError.value ? workspace.loadTemplates() : workspace.loadTemplateVersions()">Повторить загрузку</button>
            <template v-else-if="waybillTemplateState.kind !== 'loading'">
              <p v-if="workspace.templates.value.length > 1" class="mt-1">Можно выбрать другой шаблон ниже.</p>
              <button v-if="canManageDocumentSettings" type="button" class="mt-2 font-semibold underline" @click="openSettings">Юрлица и шаблоны</button>
              <p v-else class="mt-1">Подключить шаблон может владелец или администратор.</p>
            </template>
          </div>
          <details v-if="!waybillTemplateState || workspace.templates.value.length" :open="Boolean(waybillName)"
            class="mt-3 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-700 dark:bg-slate-900" data-testid="native-document-options">
            <summary class="cursor-pointer break-words text-sm font-semibold text-slate-700 dark:text-slate-200">{{ waybillTemplateState ? 'Шаблон' : 'Шаблон и реквизиты' }} <span class="font-normal text-slate-500">· {{ workspace.templates.value.find((item) => item.id === workspace.selectedTemplateId.value)?.name || (hasInitialTemplate ? 'Начальная редактируемая форма' : 'не выбран') }}</span></summary>
            <div class="mt-3 grid gap-3 sm:grid-cols-3">
              <div class="min-w-0">
                <label class="native-field"><span>Шаблон</span><select v-model="workspace.selectedTemplateId.value" class="native-input" data-testid="native-document-template"><option v-if="hasInitialTemplate && !workspace.templates.value.length" :value="null">Начальная редактируемая форма</option><option v-for="template in workspace.templates.value" :key="template.id" :value="template.id">{{ template.name }}</option></select></label>
                <button v-if="canManageDocumentSettings && access.canCreate && workspace.activeTemplateVersionId.value && !workspace.usesTn2Print.value" type="button"
                  class="mt-1 min-h-8 text-left text-xs font-semibold text-brand-700 underline-offset-2 hover:underline dark:text-brand-300"
                  data-testid="edit-selected-template" @click="editTemplate()">Редактировать шаблон</button>
              </div>
              <label v-if="!waybillTemplateState" class="native-field"><span>Дата документа</span><input v-model="workspace.issueDate.value" class="native-input" data-testid="native-document-issue-date" type="date" /></label>
              <label v-if="!waybillTemplateState" class="native-field"><span>Город документа</span><input v-model="workspace.issueCity.value" class="native-input" data-testid="native-document-issue-city" placeholder="Витебск" /></label>
            </div>
          </details>

          <template v-if="!waybillTemplateState">
          <div v-if="customerWarnings.length || audienceMismatchWarning" class="mt-4 rounded-xl px-3 py-2 text-sm"
            :class="audienceMismatchWarning ? 'bg-amber-50 text-amber-900' : 'bg-slate-100 text-slate-700 dark:bg-slate-900 dark:text-slate-300'" data-testid="native-customer-readiness-warning">
            <p v-if="audienceMismatchWarning">{{ audienceMismatchWarning }}</p>
            <template v-if="customerWarnings.length">
              <p class="font-semibold">{{ isConsumerDocumentType(workspace.documentType.value) && workspace.customerReadiness.value?.can_issue === false ? 'Заполните до выпуска' : checksCustomerTemplate(workspace.documentType.value) ? 'Можно вписать от руки' : 'В карточке клиента не указаны' }}</p>
              <p class="break-words">{{ customerWarnings.join(', ') }}</p>
            </template>
            <button v-if="order.customer?.id" class="mt-1 text-xs text-brand-700 underline underline-offset-2 dark:text-brand-300" type="button" @click="openCustomerProfile">Открыть карточку клиента</button>
          </div>

          <label v-if="basisSupported" class="native-field mt-4">
            <span>Документ-основание</span>
            <select v-model="selectedBasisValue" class="native-input" data-testid="native-document-basis">
              <option value="" :disabled="basisRequired">{{ basisRequired ? 'Выберите договор, счёт-оферту или КП' : 'Автоматически' }}</option>
              <option v-for="basis in basisOptions" :key="basis.value" :value="basis.value">{{ basis.label }}</option>
            </select>
            <span v-if="basis.loading.value" class="font-normal text-slate-500">Загружаем договоры клиента…</span>
          </label>

          <p v-if="basisSupported && basis.missingIssuer.value.length" class="mt-1 text-xs text-slate-600 dark:text-slate-300">
            {{ basis.missingIssuer.value.length === 1 ? `У договора № ${basis.missingIssuer.value[0]!.number} не указано наше юрлицо.` : 'У нескольких договоров клиента не указано наше юрлицо.' }}
            <a class="font-semibold text-brand-700 underline dark:text-brand-300" :href="issuerProfileUrl" target="_blank" rel="noopener noreferrer" data-testid="verify-contract-issuer" @click="basis.reloadOnReturn">Сверить в карточке клиента</a>
          </p>
          <div v-if="basisSupported && basis.loadError.value" role="status" class="mt-2 flex flex-wrap items-center gap-x-2 text-xs text-amber-800 dark:text-amber-300">
            Не удалось загрузить договоры клиента.
            <button type="button" class="font-semibold underline" @click="basis.reload">Повторить</button>
          </div>

          <label v-if="partyRolesSupported" class="native-field mt-4">
            <span>Названия сторон</span>
            <select v-model="workspace.documentRoleType.value" class="native-input" data-testid="native-document-party-roles">
              <option :value="null" :disabled="Boolean(actNeedsRole)">{{ actNeedsRole ? 'Выберите названия сторон' : ['act', 'invoice'].includes(workspace.documentType.value) ? 'Как в договоре' : 'По шаблону / настройкам заказа' }}</option>
              <option v-for="option in DOCUMENT_ROLE_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
            <span v-if="actNeedsRole" class="font-normal text-slate-600 dark:text-slate-300">В карточке договора стороны не указаны. Сверьте их с оригиналом.</span>
            <span v-else-if="selectedContract?.document_role_type && !workspace.documentRoleType.value" class="font-normal text-slate-600 dark:text-slate-300">{{ DOCUMENT_ROLE_OPTIONS.find((option) => option.value === selectedContract?.document_role_type)?.label }}</span>
          </label>

          <RepairDefectFields v-if="workspace.documentType.value === 'repair_defect_act'" :key="order.id"
            :terms="workspace.repairDefect.value" :order="workspace.replacesDocumentId.value ? undefined : order"
            @update-terms="workspace.repairDefect.value = $event" />
          <NativeActComposition v-if="workspace.documentType.value === 'act'" :scope="actComposition" :order-sites="actSites" />

          <div v-if="workspace.documentType.value === 'invoice'" class="mt-4">
            <span class="text-xs font-bold text-slate-500">Роль счёта</span>
            <div class="mt-1.5 inline-flex rounded-xl border border-slate-200 bg-white p-1 dark:border-slate-700 dark:bg-slate-900" data-testid="invoice-role-toggle">
              <button type="button" class="rounded-lg px-3 py-1.5 text-sm font-semibold transition" :class="workspace.businessRole.value === 'payment_request' ? 'bg-brand-600 text-white' : 'text-slate-600 dark:text-slate-300'" @click="workspace.businessRole.value = 'payment_request'">Документ для оплаты</button>
              <button type="button" class="rounded-lg px-3 py-1.5 text-sm font-semibold transition" :class="workspace.businessRole.value === 'offer' ? 'bg-brand-600 text-white' : 'text-slate-600 dark:text-slate-300'" @click="workspace.businessRole.value = 'offer'">Счёт-оферта</button>
            </div>
            <p class="mt-1.5 text-xs text-slate-500">{{ workspace.businessRole.value === 'payment_request' ? 'После появления договора закрывающие документы будут ссылаться на договор.' : 'Оферта может сама стать основанием сделки.' }}</p>
          </div>
          <label v-if="workspace.documentType.value === 'retail_receipt'" class="native-field mt-4">
            <span>Примечание к чеку <span class="font-normal text-slate-500">(необязательно)</span></span>
            <textarea v-model="workspace.receiptNote.value" rows="2" maxlength="1500" class="native-input" data-testid="receipt-note" placeholder="Например, срок гарантии конкретной модели или этап монтажа" />
          </label>
          <WarrantyEquipmentPicker v-if="workspace.documentType.value === 'warranty_certificate'" v-model="workspace.warrantyEquipmentId.value" :order="order" :proposal-id="proposalId" />
          <div v-if="workspace.documentType.value === 'participant_statement'" class="mt-4 space-y-3" data-testid="participant-statement-fields">
            <p class="text-sm text-slate-600 dark:text-slate-300">Сверьте форму с требованиями конкретной закупки. Укажите только проверенные факты; сведения о задолженности, судимости и другие заверения автоматически не добавляются.</p>
            <div class="grid gap-3 sm:grid-cols-2">
              <label class="native-field"><span>Процедура: номер / ссылка</span><input v-model="workspace.participantStatement.value.procedure_reference" class="native-input" maxlength="1000" data-testid="participant-statement-procedure" /></label>
              <label class="native-field"><span>Лот</span><input v-model="workspace.participantStatement.value.lot" class="native-input" maxlength="500" data-testid="participant-statement-lot" placeholder="Номер / наименование или «Все лоты»" /></label>
            </div>
            <label class="native-field"><span>Заказчик закупки</span><input v-model="workspace.participantStatement.value.buyer_name" class="native-input" maxlength="500" data-testid="participant-statement-buyer" /></label>
            <label class="native-field"><span>Текст заявления о соответствии</span><textarea v-model="workspace.participantStatement.value.declaration_text" class="native-input participant-statement-text" rows="8" maxlength="20000" data-testid="participant-statement-text" placeholder="Введите подтверждаемые сведения согласно требованиям закупки" /></label>
            <p class="text-xs text-slate-500">Участник и подписант берутся из выбранного нашего юрлица или ИП. Дата — в реквизитах выше. После создания черновика проверьте предпросмотр; текст можно отредактировать до выпуска.</p>
          </div>
          <div v-if="workspace.documentType.value === 'contract_amendment'" class="mt-4">
            <label class="native-field"><span>Исходный договор</span>
              <select v-model="workspace.amendmentBasisId.value" class="native-input" data-testid="amendment-basis" :disabled="Boolean(workspace.replacesDocumentId.value)">
                <option :value="null">Выберите договор</option>
                <option v-for="base in workspace.amendmentBases.value" :key="base.document_id" :value="base.document_id">№ {{ base.number }} · {{ base.date || 'дата не указана' }} · {{ managedDocumentStatus(base.status) }} · {{ base.agreed_total }} BYN</option>
              </select>
            </label>
            <p v-if="!workspace.amendmentBases.value.length" class="mt-2 text-sm text-amber-700">Нет доступных нативных договоров с зафиксированной суммой в BYN. Обновите основания или сверьте договор.</p>
            <button type="button" class="mt-2 text-xs underline" @click="workspace.loadAmendmentBases">Обновить основания</button>
            <p v-if="workspace.selectedAmendmentBasis.value" class="mt-2 text-sm">Первоначальная сумма: {{ workspace.selectedAmendmentBasis.value.original_amount }} BYN; действующие изменения: {{ workspace.selectedAmendmentBasis.value.effective_additions }} BYN.</p>
            <ContractAmendmentFields v-model="workspace.amendmentTerms.value" />
          </div>
          <p v-if="isConsumerDocument && workspace.replacesDocumentId.value" class="mt-3 text-sm text-slate-600 dark:text-slate-300" data-testid="replacement-frozen-composition">Состав и сумма наследуются из исходного документа: {{ (workspace.consumerProposalTotalCents.value ?? 0) / 100 }} BYN.</p>
          <ConsumerWorkComposition v-if="isCustomerEquipmentWorkAct(workspace.documentType.value) && !workspace.replacesDocumentId.value" v-model="materialIds"
            :services="proposalServices" :products="proposalProducts" :total="compositionTotalCents(workspace.documentType.value)" />
          <ConsumerDocumentTermsPanel
            v-if="isConsumerDocument"
            :document-type="workspace.documentType.value"
            :terms="workspace.consumerTerms.value"
            :order-id="order.id"
            :source-document-id="workspace.replacesDocumentId.value"
            :proposal-total-cents="workspace.consumerProposalTotalCents.value"
            @update-terms="workspace.updateConsumerTerms"
          />
          <template v-if="workspace.usesOfferBlocks.value">
            <label v-if="workspace.inheritableOffers.value.length" class="native-field">
              <span>Условия для нового КП</span>
              <select v-model="workspace.inheritOfferId.value" class="native-input" data-testid="offer-inherit-source">
                <option :value="null">С нуля</option>
                <option v-for="doc in workspace.inheritableOffers.value" :key="doc.id" :value="doc.id">
                  Из аннулированного КП {{ doc.display_number }} · {{ doc.official_date || doc.date.slice(0, 10) }} · ID {{ doc.id }}
                </option>
              </select>
            </label>
            <p v-if="workspace.inheritOfferId.value" class="mt-2 text-sm" role="status">
              Проверьте даты и суммы в перенесённых формулировках. Состав и цены нового КП берутся из выбранного предложения.
            </p>
            <OfferTermsPanel v-model="workspace.offerEdits.value" v-model:profile="workspace.offerProfile.value"
              :issuer-id="workspace.selectedLegalEntityId.value" :saved="workspace.offerDefaults.value" :loading="workspace.offerDefaultsLoading.value" />
            <div v-if="!workspace.replacesDocumentId.value" class="grid gap-3 sm:grid-cols-2">
              <label class="native-field"><span>Оборудование</span><input v-model="workspace.offerEquipment.value" class="native-input" maxlength="2000" /></label>
              <label class="native-field"><span>Источник требований</span><input v-model="workspace.offerRequirementsSource.value" class="native-input" maxlength="2000" /></label>
            </div>
          </template>
          <B2BContractTermsPanel
            v-else-if="isBusinessTermsDocument"
            :document-type="workspace.documentType.value"
            :terms="workspace.businessTerms.value"
            :payments="workspace.contractPayments.value"
            :order-conditions="order.additional_conditions"
            @update-terms="workspace.businessTerms.value = $event"
          />
          <ActTermsPanel
            v-if="workspace.documentType.value === 'act'"
            :terms="workspace.actTerms.value"
            @update-terms="workspace.actTerms.value = $event"
          />
          <NativeWaybillComposition v-if="['tn2', 'ttn1'].includes(workspace.documentType.value)" :key="workspace.documentType.value"
            :order-id="order.id" :proposal-id="proposalId" :replacement-id="workspace.replacesDocumentId.value"
            :prior="workspace.documents.value.find(doc => doc.id === workspace.replacesDocumentId.value)?.waybill_composition"
            @change="waybillSelection = $event" />
          <Tn2Fields v-if="workspace.tn2Terms.value" v-model="workspace.tn2Terms.value"
            :personal-name="workspace.tn2Issuer.value?.tn2_personal_name" />
          <TransportTermsPanel
            v-if="workspace.documentType.value === 'ttn1'"
            :terms="workspace.transportTerms.value"
            @update-terms="workspace.transportTerms.value = $event"
          />
          </template>
          <p v-if="workspace.documentType.value === 'contract' && workspace.customerReadiness.value?.issue_blocked_reason"
            role="alert" class="kitlane-hint mt-3" data-state="error">{{ workspace.customerReadiness.value.issue_blocked_reason }}</p>
          <p v-if="!waybillTemplateState && draftBlockedReason && !workspace.hasInstallationTwoStagesError.value" class="mt-3 text-xs font-semibold text-amber-700 dark:text-amber-300" data-testid="native-draft-blocked-reason">{{ draftBlockedReason }}. <button v-if="canManageDocumentSettings && !selectionError && workspace.documentType.value !== 'contract_amendment'" class="underline" type="button" @click="openSettings">Исправить в настройках</button></p>
          <div class="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4 dark:border-slate-700">
            <span v-if="!waybillTemplateState" class="text-xs text-slate-500">{{ workspace.documentType.value === 'ttn1' ? 'В черновике укажите грузовые места и массу по строкам.' : 'Черновик можно проверить до присвоения номера.' }}</span>
            <button class="inline-flex h-10 items-center justify-center rounded-xl bg-brand-600 px-5 text-sm font-bold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50" type="button" data-testid="create-native-draft" data-order-usage="document_create" :disabled="preparingDraft || workspace.busy.value || Boolean(draftBlockedReason)" :title="draftBlockedReason" @click="createDraft()">Создать черновик</button>
          </div>
        </template>
      </div>

      <p v-else-if="!access.canCreate" class="mt-4 rounded-xl bg-slate-50 p-3 text-sm text-slate-500 dark:bg-slate-800">{{ access.summary }}</p>

    </template>
    <FacsimilePdfEditor v-if="facsimileTarget" :document-id="facsimileTarget.id" :title="facsimileTarget.title" @close="facsimileTarget = null" @saved="facsimileSaved" />
  </section>
</template>

<style scoped>
.native-field { @apply flex min-w-0 flex-col gap-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300; }
.native-input { @apply h-10 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm font-normal text-slate-900 outline-none focus:border-brand-500 focus:ring-2 focus:ring-brand-500/15 dark:border-slate-700 dark:bg-slate-900 dark:text-white; }
.participant-statement-text { height: auto; min-height: 10rem; padding-top: 0.5rem; padding-bottom: 0.5rem; }
.native-action { @apply inline-flex h-9 items-center justify-center gap-1 rounded-lg border border-slate-200 px-3 text-xs font-semibold text-slate-600 hover:border-brand-400 hover:text-brand-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300; }
.native-action-primary { @apply inline-flex h-9 items-center justify-center gap-1 rounded-lg bg-brand-600 px-3 text-xs font-bold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-50; }
.native-action-danger { @apply inline-flex h-9 items-center justify-center gap-1 rounded-lg border border-rose-200 px-3 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900 dark:text-rose-300 dark:hover:bg-rose-950; }
.document-more[open] { flex-basis: 100%; }
.document-more[open] > summary svg { transform: rotate(180deg); }
.document-more > summary::-webkit-details-marker { display: none; }
.document-card-actions :is(button, summary, a):focus-visible { @apply outline outline-2 outline-offset-2 outline-brand-500; }
@media (max-width: 639px) {
  .document-card-actions :is(.native-action, .native-action-primary, .native-action-danger) {
    @apply h-auto min-h-11 max-w-full px-2 py-1.5;
  }
}
</style>
