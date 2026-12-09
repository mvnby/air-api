<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue';
import type { useOrderCommercialEditor } from '../../composables/useOrderCommercialEditor';
import type { useOrderProposalLifecycle } from '../../composables/useOrderProposalLifecycle';
import OrderProposalClientPreview from './OrderProposalClientPreview.vue';
import { useDemoReadOnly } from '../../services/manager-demo';
import OrderProductLinesEditor from './OrderProductLinesEditor.vue';
import OrderMultiSplitConfigurator from './OrderMultiSplitConfigurator.vue';
import OrderProposalToolbar from './OrderProposalToolbar.vue';
import OrderServiceLinesEditor from './OrderServiceLinesEditor.vue';
import OrderInstallationEstimatePanel from './OrderInstallationEstimatePanel.vue';
import type { OrderWorkflowType } from './order-workspace';
import { ManagerInstallationEstimatesService, type ManagerOrderDetailResponse, type ManagerInstallationStandardTariff } from '../../client';
import { groupSuggestedInstallations, standardServiceChoice } from './service-installation-choices';
import { managerSession } from '../../services/manager-session';
import { hasLineEdits } from './order-line-drafts';

const props = defineProps<{
  commercial: ReturnType<typeof useOrderCommercialEditor>;
  proposal: ReturnType<typeof useOrderProposalLifecycle>;
  title: string;
  orderTitle?: string;
  customerName?: string;
  objectAddress?: string;
  showProductLines: boolean;
  productsError?: string;
  servicesError?: string;
  catalogAvailable?: boolean;
  catalogOpening?: boolean;
  catalogNeedsSave?: boolean;
  formatServiceKind: (kind?: string | null) => string;
  workflow: OrderWorkflowType;
  customerId?: number | null;
  orderId: number | null;
  beforeInstallationAction: () => Promise<boolean>;
  beginInstallationAttach: (orderId: number, proposalId: number, scopeKey: string, token: string) => Promise<boolean>;
  afterInstallationAttach: (orderId: number, proposalId: number, scopeKey: string, token: string) => Promise<boolean>;
  endInstallationAttach: (token: string) => void;
  beforeMultiSplitSave: () => Promise<boolean>;
  beforePreview?: () => Promise<boolean>;
}>();

const emit = defineEmits<{ catalog: []; documents: []; multiSplitUpdated: [order: ManagerOrderDetailResponse] }>();
defineModel<boolean>('expanded', { required: true });
const clientPreview = defineModel<boolean>('clientPreview', { default: false });
const showCosts = defineModel<boolean>('showCosts', { default: false });
const demoReadOnly = useDemoReadOnly();
const toolbarRef = ref<InstanceType<typeof OrderProposalToolbar> | null>(null);
const productEditorRef = ref<InstanceType<typeof OrderProductLinesEditor> | null>(null);
const serviceEditorRef = ref<InstanceType<typeof OrderServiceLinesEditor> | null>(null);
let invalidLineEditor: 'product' | 'service' | null = null;
const installationPanelRef = ref<InstanceType<typeof OrderInstallationEstimatePanel> | null>(null);
const previewOpenButton = ref<HTMLButtonElement | null>(null);
const previewReturnButton = ref<HTMLButtonElement | null>(null);
const previewOpening = ref(false);
const openClientPreview = async () => {
  if (previewOpening.value) return;
  const orderId = props.orderId, proposalId = proposal.activeProposal?.id;
  previewOpening.value = true;
  try {
    if (props.beforePreview && !await props.beforePreview()) return;
    if (props.orderId !== orderId || proposal.activeProposal?.id !== proposalId) return;
    clientPreview.value = true;
  } finally { previewOpening.value = false; }
};
watch(clientPreview, async (preview) => {
  await nextTick();
  (preview ? previewReturnButton.value : previewOpenButton.value)?.focus({ preventScroll: true });
});
const commercial = reactive(props.commercial);
const proposal = reactive(props.proposal);
const multiSplitOpen = ref(false);
const canCalculateDetailed = computed(() => Boolean(props.orderId && proposal.activeProposal?.id
  && ['sales_installation', 'service_work'].includes(props.workflow)));
const recommendationChoices = ref<Array<{ product_id: number; tariff: ManagerInstallationStandardTariff }>>([]);
const suggestedInstallations = computed(() => groupSuggestedInstallations(
  commercial.productLines, recommendationChoices.value, commercial.serviceLines,
));
let recommendationRequest = 0;
watch(() => JSON.stringify([
  managerSession.auth.value?.tenant_id, managerSession.auth.value?.staff_user_id,
  props.orderId, proposal.activeProposal?.id, props.workflow,
  [...new Set(commercial.productLines.map((line) => line.product_id).filter((id) => id > 0))].sort((a, b) => a - b),
]), async () => {
  const attempt = ++recommendationRequest;
  recommendationChoices.value = [];
  if (!['sales_installation', 'service_work'].includes(props.workflow)) return;
  const productIds = [...new Set(commercial.productLines.map((line) => line.product_id).filter((id) => id > 0))];
  if (!productIds.length) return;
  try {
    const response = await ManagerInstallationEstimatesService.suggestManagerInstallationStandardTariffs({ product_ids: productIds.slice(0, 100) });
    if (attempt === recommendationRequest) recommendationChoices.value = response.items || [];
  } catch { /* Optional recommendations never block adding an ordinary service. */ }
}, { immediate: true });
onBeforeUnmount(() => { recommendationRequest += 1; });
const addSuggested = (index: number) => {
  const blank = commercial.serviceLines[index];
  if (!blank || blank.title.trim() || blank.price) return;
  const groups = suggestedInstallations.value;
  if (!groups.length) return;
  const completed: number[] = [];
  groups.forEach((group, groupIndex) => {
    if (groupIndex > 0) commercial.addServiceLine();
    const target = groupIndex === 0 ? index : commercial.serviceLines.length - 1;
    commercial.selectServiceTariffForLine(target, standardServiceChoice(group.tariff), group.quantity);
    completed.push(target);
  });
  for (const target of completed) delete commercial.serviceLines[target]!.editor;
  commercial.editingServiceLineIndex = null;
};

defineExpose({
  hasPendingProductTitle: () => productEditorRef.value?.hasPendingTitle?.() ?? false,
  applyLineEdits: () => {
    const productsValid = productEditorRef.value?.validateDrafts() ?? true;
    const servicesValid = serviceEditorRef.value?.validateDrafts() ?? true;
    invalidLineEditor = !productsValid ? 'product' : !servicesValid ? 'service' : null;
    // Validate the entire proposal first: one invalid row cannot partially
    // publish the other editor's working copy.
    if (!productsValid || !servicesValid) return false;
    productEditorRef.value?.commitDrafts();
    serviceEditorRef.value?.commitDrafts();
    return true;
  },
  focusLineEdits: () => {
    if (invalidLineEditor === 'product') productEditorRef.value?.focusDraft();
    else if (invalidLineEditor === 'service') serviceEditorRef.value?.focusDraft();
    else if (productEditorRef.value?.hasPendingTitle?.() || hasLineEdits(commercial.productLines)) productEditorRef.value?.focusDraft();
    else serviceEditorRef.value?.focusDraft();
  },
  addProduct: () => commercial.addProductLine(),
  addService: () => commercial.addServiceLine(),
  openResponse: () => toolbarRef.value?.openResponse(),
});
</script>

<template>
  <section id="order-workspace-proposal" class="order-proposal-container min-w-0" :aria-label="title">
    <div v-if="clientPreview" class="mb-3 flex justify-end">
      <button ref="previewReturnButton" type="button" class="kitlane-button kitlane-button--compact" aria-pressed="true" @click="clientPreview = false">Вернуться в редактор</button>
    </div>
    <OrderProposalClientPreview v-if="clientPreview" :product-lines="commercial.productLines" :service-lines="commercial.serviceLines" :title="orderTitle" :customer-name="customerName" :address="objectAddress" />
    <div v-show="!clientPreview" class="min-w-0">
      <OrderProposalToolbar
        ref="toolbarRef"
        class="my-2"
        compact
        hide-primary
        :proposals="proposal.proposals"
        :active-proposal-id="proposal.activeProposal?.id"
        :loading="proposal.proposalActionLoading"
        @open="proposal.onProposalClick"
        @select="proposal.selectProposalForOrder"
        @create="proposal.createProposal"
        @duplicate="proposal.duplicateProposal"
        @rename="proposal.renameProposal"
        @archive="proposal.archiveProposal"
        @change-status="proposal.changeActiveProposalStatus"
        @send="emit('documents')"
      >
        <template #controls>
          <label v-if="!demoReadOnly" class="inline-flex min-h-8 cursor-pointer items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300"><input v-model="showCosts" type="checkbox" class="rounded border-slate-300 text-brand-600" />Себестоимость</label>
          <button ref="previewOpenButton" type="button" class="kitlane-button kitlane-button--compact" aria-pressed="false" :disabled="previewOpening" @click="openClientPreview">Предпросмотр для клиента</button>
        </template>
      </OrderProposalToolbar>

      <template v-if="orderId && workflow === 'sales_installation'">
        <OrderMultiSplitConfigurator
          v-if="multiSplitOpen"
          :order-id="orderId"
          :proposals="proposal.proposals"
          :before-save="beforeMultiSplitSave"
          @updated="emit('multiSplitUpdated', $event)"
        />
      </template>

      <div v-if="proposal.activeProposalLocked" class="mb-3 flex flex-col gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-100 sm:flex-row sm:items-center sm:justify-between">
        <span>Эта редакция уже {{ proposal.activeProposalStatus === 'approved' ? 'принята клиентом' : 'отправлена' }}. Чтобы изменить состав или стоимость, создайте копию либо верните её в черновик.</span>
        <div class="flex shrink-0 gap-2">
          <button type="button" class="kitlane-button kitlane-button--compact" @click="proposal.duplicateProposal">Создать копию</button>
          <button type="button" class="kitlane-button kitlane-button--compact" @click="proposal.changeActiveProposalStatus('draft')">В черновик</button>
        </div>
      </div>

      <fieldset :disabled="proposal.activeProposalLocked" :class="proposal.activeProposalLocked ? 'opacity-60' : ''">
        <div class="mb-2 flex flex-wrap items-center gap-2" aria-label="Добавить в предложение">
          <button v-if="catalogAvailable && showProductLines" type="button" class="kitlane-button kitlane-button--compact" :disabled="catalogOpening" @click="emit('catalog')">{{ catalogOpening ? 'Открываем подбор…' : catalogNeedsSave ? 'Сохранить и подобрать' : 'Подобрать по параметрам' }}</button>
          <slot name="source-equipment" />
          <button type="button" class="kitlane-link kitlane-link--compact px-1 text-xs" :aria-expanded="commercial.showEstimateImport" @click="commercial.toggleEstimateImport">Из сметы</button>
        </div>
        <div class="proposal-table-heading hidden gap-2 rounded-t-lg border-b border-slate-200 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-500 dark:border-slate-700 dark:bg-slate-900" :data-costs="showCosts && !demoReadOnly" :class="showCosts && !demoReadOnly ? 'grid-cols-[minmax(0,1fr)_3.5rem_6rem_6.5rem_6rem_3rem]' : 'grid-cols-[minmax(0,1fr)_3.5rem_6rem_6.5rem_3rem]'" aria-hidden="true">
          <span>Наименование и состав</span><span class="text-center">Кол-во</span><span class="text-right">Цена</span><span class="text-right">Сумма</span><span v-if="showCosts && !demoReadOnly" class="text-right">Себест.</span><span />
        </div>
        <OrderProductLinesEditor
          v-if="showProductLines"
          ref="productEditorRef"
          compact
          hide-actions
          :show-costs="showCosts"
          v-model:lines="commercial.productLines"
          v-model:search-in-stock="commercial.searchInStock"
          :product-options="commercial.productOptions"
          :product-lookup-by-id="commercial.productLookupById"
          :product-lookup-loading="commercial.productLookupLoading"
          :active-suggestion-index="commercial.activeSuggestionIndex"
          :supply-action-loading-line-id="commercial.supplyActionLoadingLineId"
          :products-error="productsError"
          :supply-badge-for-line="commercial.supplyBadgeForLine"
          :catalog-available="catalogAvailable"
          :catalog-opening="catalogOpening"
          :catalog-needs-save="catalogNeedsSave"
          @catalog="emit('catalog')"
          @focus="commercial.onProductInputFocus"
          @input="commercial.onProductQueryInput"
          @stop-search="commercial.stopProductLookup"
          @blur="commercial.onProductInputBlur"
          @select="commercial.selectProductForLine($event.index, $event.option)"
          @open="commercial.openSelectedProduct"
          @remove="commercial.removeProductLine"
          @add="commercial.addProductLine"
          @fill-description="commercial.fillProductClientDescription"
          @supply="async ({ line, intent }) => { if (await beforeInstallationAction()) await commercial.createSupplyFromProductLine(line, intent); }"
        />

        <OrderServiceLinesEditor
          ref="serviceEditorRef"
          compact
          hide-actions
          :show-costs="showCosts"
          v-model:lines="commercial.serviceLines"
          v-model:editing-index="commercial.editingServiceLineIndex"
          v-model:show-estimate-import="commercial.showEstimateImport"
          v-model:selected-estimate-id="commercial.selectedEstimateId"
          v-model:estimate-search-query="commercial.estimateSearchQuery"
          v-model:estimate-import-mode="commercial.estimateImportMode"
          v-model:description-mode="commercial.serviceDescriptionMode"
          :service-options="commercial.serviceTariffOptions"
          :service-lookup-loading="commercial.serviceTariffLookupLoading"
          :active-suggestion-index="commercial.activeServiceSuggestionIndex"
          :services-error="servicesError"
          :estimate-options="commercial.estimateOptions"
          :estimate-options-loading="commercial.estimateOptionsLoading"
          :importing-estimate="commercial.importingEstimate"
          :format-service-kind="formatServiceKind"
          :workflow="workflow"
          :customer-id="customerId"
          :suggested-installations="suggestedInstallations"
          :can-open-installation-estimate="false"
          @focus="commercial.onServiceTitleFocus"
          @input="commercial.onServiceTitleInput"
          @blur="commercial.onServiceTitleBlur"
          @select="commercial.selectServiceTariffForLine($event.index, $event.option, $event.quantity)"
          @description-mode="commercial.setServiceLineDescriptionMode($event.index, $event.mode)"
          @remove="commercial.removeServiceLine"
          @edit-installation="(index, displayIndex) => commercial.editInstallationLine(index, displayIndex, true)"
          @add="commercial.addServiceLine"
          @add-suggested="addSuggested"
          @add-tariff="commercial.addServiceTariff"
          @append-estimate="commercial.addCreatedEstimate($event.id, $event.lines)"
          @toggle-estimate="commercial.toggleEstimateImport"
          @import-estimate="commercial.applyEstimateToServices"
          @load-estimates="commercial.loadEstimateOptions"
          @remember-description-mode="commercial.setDefaultServiceDescriptionMode"
          @standard-installation="(tariff) => commercial.addServiceTariff(standardServiceChoice(tariff))"
        />
        <div class="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
          <button v-if="canCalculateDetailed" type="button" class="min-h-8 hover:text-brand-700" @click="installationPanelRef?.openPanel()">Подробная смета монтажа</button>

          <button v-if="orderId && workflow === 'sales_installation'" type="button" class="min-h-8 hover:text-brand-700" :aria-expanded="multiSplitOpen" @click="multiSplitOpen = !multiSplitOpen">{{ multiSplitOpen ? 'Скрыть мультисплит' : 'Собрать мультисплит' }}</button>
        </div>
        <OrderInstallationEstimatePanel
          v-if="canCalculateDetailed && orderId && proposal.activeProposal?.id"
          ref="installationPanelRef" compact hide-actions
          :order-id="orderId" :proposal-id="proposal.activeProposal.id"
          :before-action="beforeInstallationAction" :begin-attach="beginInstallationAttach"
          :after-attach="afterInstallationAttach" :end-attach="endInstallationAttach"
        />
      </fieldset>
      <button v-if="commercial.total > 0" type="button" class="mt-2 min-h-8 text-xs text-brand-700 hover:underline" data-testid="proposal-to-documents" @click="emit('documents')">Перейти к документам →</button>
    </div>
  </section>
</template>

<style scoped>
.order-proposal-container { container: order-proposal / inline-size; }
@container order-proposal (min-width: 650px) {
  .proposal-table-heading[data-costs="false"] { display: grid; }
}
@container order-proposal (min-width: 750px) {
  .proposal-table-heading[data-costs="true"] { display: grid; }
}
</style>
