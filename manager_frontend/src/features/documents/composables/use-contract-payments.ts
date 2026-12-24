import { computed, ref, shallowRef, watch } from 'vue';
import { ManagerDocumentSystemService, type ContractPaymentPreview } from '../../../client';
import { getApiErrorMessage } from '../../../utils/api-errors';
import { businessTermsValidationError, type BusinessDocumentTerms } from '../model/business-document-terms';

type Context = {
  orderId: number;
  proposalId?: number | null;
  documentId?: number;
  refresh?: boolean;
  terms: BusinessDocumentTerms;
};

export const useContractPayments = (context: () => Context | null) => {
  const result = shallowRef<ContractPaymentPreview>();
  const pending = ref(false);
  const failure = ref('');
  const retry = ref(0);
  const request = computed(() => {
    const source = context();
    if (!source) return null;
    const { orderId, proposalId, documentId, refresh, terms } = source;
    const { contract_scenario, payment_mode, payment_profile, payment_schedule, funding_source, funding_text, valid_until } = terms;
    return {
      orderId,
      payload: {
        proposal_id: proposalId, document_id: documentId, refresh_proposal: refresh,
        business_terms: { contract_scenario, payment_mode, payment_profile, payment_schedule, funding_source, funding_text, valid_until },
      },
    };
  });
  const invalid = computed(() => {
    const terms = context()?.terms;
    return terms ? businessTermsValidationError('contract', terms) : '';
  });
  const error = computed(() => invalid.value || failure.value || result.value?.error || '');
  const state = computed(() => ({
    unavailable: Boolean(invalid.value || failure.value),
    blocked: pending.value ? 'Считаем график…' : error.value,
    data: result.value,
    pending: pending.value,
    error: error.value,
    reload: () => { retry.value++; },
  }));

  const scope = computed(() => {
    const source = context();
    return source && JSON.stringify([source.orderId, source.proposalId, source.documentId, source.refresh]);
  });
  watch([() => JSON.stringify(request.value), scope, retry, invalid], ([key, id], [previous, oldId], onCleanup) => {
    const source = request.value;
    failure.value = '';
    pending.value = false;
    if (!source || id !== oldId) result.value = undefined;
    if (!source || invalid.value) return;
    pending.value = true;
    let active = true;
    let task: ReturnType<typeof ManagerDocumentSystemService.previewManagerContractPayments> | undefined;
    const run = async () => {
      try {
        task = ManagerDocumentSystemService.previewManagerContractPayments(source.orderId, source.payload);
        const preview = await task;
        if (active) result.value = preview;
      } catch (reason) {
        if (active) failure.value = getApiErrorMessage(reason);
      } finally {
        if (active) pending.value = false;
      }
    };
    const timer = result.value && previous !== key ? window.setTimeout(run, 220) : undefined;
    if (timer === undefined) void run();
    onCleanup(() => { active = false; window.clearTimeout(timer); task?.cancel?.(); });
  }, { immediate: true });

  return state;
};

export type ContractPayments = ReturnType<typeof useContractPayments>['value'];

export const needsPaymentPreview = (terms: BusinessDocumentTerms) => Boolean(
  (terms.payment_mode && terms.payment_mode !== 'percent') || terms.payment_profile || terms.funding_source
    || terms.payment_schedule.some(row => row.due_event === 'after_act'),
);
