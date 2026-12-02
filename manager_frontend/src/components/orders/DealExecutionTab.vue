<script setup lang="ts">
import {
  Check,
  CircleCheck,
  Clock,
  Landmark,
  ReceiptText,
  RefreshCw,
  Trash2,
  Wrench,
  X,
} from 'lucide-vue-next';
import { ref, computed, watch } from 'vue';
import { ManagerOrdersService, ManagerMailService } from '../../client';
import type { BankReceiptResponse, ManagerOrderDetailResponse } from '../../client';
import OrderMoney from './OrderMoney.vue';
import MoneyAmount from '../money/MoneyAmount.vue';
import BynSymbol from '../money/BynSymbol.vue';
import DateTimeField from '../ui/DateTimeField.vue';
import { getApiErrorMessage } from '../../utils/api-errors';
import { fromLocalDateTimeInput } from '../../utils/datetime';
import { confirmDialog } from '../../services/ui-feedback';

const props = defineProps<{
  order: ManagerOrderDetailResponse;
}>();

const emit = defineEmits<{
  refresh: [];
  close: [];
}>();

// Refs and UI state
const toast = ref('');
const toastType = ref<'success' | 'error'>('success');
const setToast = (msg: string, type: 'success' | 'error' = 'success') => {
  toast.value = msg;
  toastType.value = type;
  setTimeout(() => { toast.value = ''; }, 3000);
};

const showAddStage = ref(false);
const showLegacyPickingList = false;
const newStageName = ref('');
const newStageStart = ref('');
const newStageInstaller = ref<number | null>(null);

const addStage = async () => {
    if (!newStageName.value) return;
    try {
        await ManagerOrdersService.createManagerOrderStage(props.order.id, {
            name: newStageName.value,
            start_time: fromLocalDateTimeInput(newStageStart.value) || undefined,
            installer_id: newStageInstaller.value,
        });
        showAddStage.value = false;
        newStageName.value = '';
        newStageStart.value = '';
        newStageInstaller.value = null;
        emit('refresh');
        setToast('Этап добавлен');
    } catch (e: any) {
        setToast(`Ошибка: ${getApiErrorMessage(e)}`, 'error');
    }
};

const updateStageStatus = async (stageId: number, newStatus: string) => {
    try {
        await ManagerOrdersService.updateManagerOrderStage(props.order.id, stageId, {
            status: newStatus
        });
        emit('refresh');
        setToast('Статус обновлен');
    } catch (e: any) {
        setToast(`Ошибка: ${getApiErrorMessage(e)}`, 'error');
    }
};

const deleteStage = async (stageId: number, stageName: string) => {
    if (!await confirmDialog({ title: 'Удалить выезд?', description: stageName, confirmText: 'Удалить', variant: 'danger' })) return;
    try {
        await ManagerOrdersService.deleteManagerOrderStage(props.order.id, stageId);
        emit('refresh');
        setToast('Выезд удален');
    } catch (e: any) {
        setToast(`Ошибка: ${getApiErrorMessage(e)}`, 'error');
    }
};

const closeDeal = async () => {
    try {
        await ManagerOrdersService.patchManagerOrder(props.order.id, {
            status: 'closed',
            closing_result: 'won'
        });
        setToast('Сделка успешна закрыта!');
        emit('refresh');
        emit('close');
    } catch (e: any) {
        setToast(`Ошибка: ${getApiErrorMessage(e)}`, 'error');
    }
};

const payments = computed(() => props.order.payments || []);
const bankReceipts = ref<BankReceiptResponse[]>([]);
const bankReceiptsLoading = ref(false);
const attachingReceiptId = ref<number | null>(null);
const newPaymentAmount = ref<number | null>(null);
const newPaymentType = ref<string>('postpayment');
const isAddingPayment = ref(false);
type PaymentCurrencyValue = 'BYN' | 'USD' | 'EUR';

const paymentCurrency = computed<PaymentCurrencyValue>(() => {
  const currency = props.order.target_currency;
  return currency === 'USD' || currency === 'EUR' ? currency : 'BYN';
});

const addPayment = async () => {
  if (!newPaymentAmount.value || isAddingPayment.value) return;
  isAddingPayment.value = true;
  try {
    await ManagerOrdersService.addManagerOrderPayment(props.order.id, {
        amount: newPaymentAmount.value,
        type: newPaymentType.value,
        currency: paymentCurrency.value,
    });
    newPaymentAmount.value = null;
    emit('refresh');
    setToast('Платеж добавлен');
  } catch (error) {
    setToast(`Ошибка: ${getApiErrorMessage(error)}`, 'error');
  } finally {
    isAddingPayment.value = false;
  }
};

const loadCandidateBankReceipts = async () => {
  const inn = props.order.customer?.inn;
  if (!inn) {
    bankReceipts.value = [];
    return;
  }
  bankReceiptsLoading.value = true;
  try {
    const response = await ManagerMailService.listManagerBankReceipts(1, 20, 'requires_review', inn);
    bankReceipts.value = response.items || [];
  } catch (error) {
    console.error('Failed to load bank receipts', error);
    bankReceipts.value = [];
  } finally {
    bankReceiptsLoading.value = false;
  }
};

const attachBankReceipt = async (receipt: BankReceiptResponse) => {
  attachingReceiptId.value = receipt.id;
  try {
    await ManagerMailService.attachManagerBankReceipt(receipt.id, {
      order_id: props.order.id,
      payment_type: 'postpayment',
    });
    await loadCandidateBankReceipts();
    emit('refresh');
    setToast('Поступление прикреплено');
  } catch (error) {
    setToast(`Ошибка привязки: ${getApiErrorMessage(error)}`, 'error');
  } finally {
    attachingReceiptId.value = null;
  }
};

const receiptCandidateHint = (receipt: BankReceiptResponse) => {
  const meta = receipt.match_meta as any;
  const docs = Array.isArray(meta?.document_candidates) ? meta.document_candidates : [];
  if (docs.length) {
    const doc = docs[0];
    return `${doc.doc_type || 'документ'} ${doc.number || ''} · заказ #${doc.order_id}`;
  }
  const ids = Array.isArray(meta?.candidate_order_ids) ? meta.candidate_order_ids : [];
  if (ids.length) return `кандидат: заказ #${ids[0]}`;
  return '';
};

const formatReceiptDate = (value?: string | null) => {
  if (!value) return 'дата не указана';
  return new Date(value).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
};

const formatPaymentType = (value?: string | null) => (value === 'prepayment' ? 'Аванс' : 'Доплата');

const formatBankPaymentDate = (value?: string | null) => {
  if (!value) return 'дата не указана';
  return new Date(value).toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
};

const openBankReceiptJournal = () => {
  window.history.pushState({}, '', `/manager/payments?orderId=${props.order.id}`);
  window.dispatchEvent(new PopStateEvent('popstate'));
};

// Load execution helpers on mount
watch(() => props.order.id, () => {
  loadCandidateBankReceipts();
}, { immediate: true });
</script>

<template>
<div class="space-y-6">
  <Transition name="fade">
    <div v-if="toast" class="fixed top-6 right-6 z-[100] text-white px-6 py-3 rounded-xl shadow-2xl font-medium" :class="toastType === 'success' ? 'bg-emerald-600' : 'bg-red-500'">
      {{ toast }}
    </div>
  </Transition>

  <div v-if="order.is_on_hold" class="rounded-xl border border-amber-300 bg-amber-50 p-4 mb-4 flex items-center justify-between">
    <div>
        <h4 class="text-amber-800 font-bold mb-1">Сделка на паузе</h4>
        <p class="text-sm text-amber-700">{{ order.on_hold_reason || 'Ожидает действий клиента или менеджера' }}</p>
    </div>
  </div>

  <!-- ZONE 1: Timeline -->
  <section v-if="showLegacyPickingList" class="rounded-2xl bg-white border border-slate-200 p-5 shadow-sm">
    <div class="flex items-center justify-between mb-4 border-b border-slate-100 pb-3">
        <h3 class="text-lg font-bold text-slate-800 font-['Space_Grotesk']">Хронология выездов</h3>
        <button v-if="!showAddStage" class="btn-mini" @click="showAddStage = true">+ Добавить выезд</button>
    </div>

    <!-- Timeline List -->
    <div class="space-y-4 relative before:absolute before:inset-0 before:ml-5 before:-translate-x-px md:before:mx-auto md:before:translate-x-0 before:h-full before:w-0.5 before:bg-gradient-to-b before:from-transparent before:via-slate-300 before:to-transparent">
        <div v-for="stage in order.work_stages" :key="stage.id" class="relative flex items-center justify-between md:justify-normal md:odd:flex-row-reverse group is-active">
            <div class="flex items-center justify-center w-10 h-10 rounded-full border border-white shrink-0 shadow z-10" :class="stage.status === 'canceled' ? 'bg-slate-400' : 'bg-brand-500'" >
                <component :is="stage.status === 'completed' ? Check : (stage.status === 'canceled' ? X : (stage.status === 'in_progress' ? Wrench : Clock))" class="inline-block text-white shrink-0" :size="20" aria-hidden="true" />
            </div>
            
            <div class="w-[calc(100%-4rem)] md:w-[calc(50%-2.5rem)] p-4 rounded-xl border border-slate-200 bg-slate-50 shadow text-sm" :class="{ 'opacity-50': stage.status === 'canceled' }">
                <div class="flex items-center justify-between mb-2">
                    <span class="font-bold text-slate-800">{{ stage.name }}</span>
                    <div class="flex items-center gap-1">
                        <select :value="stage.status" @change="updateStageStatus(stage.id, ($event.target as HTMLSelectElement).value)" class="text-xs bg-white border border-slate-300 rounded px-1 py-0.5 text-slate-700">
                            <option value="planned">Планируется</option>
                            <option value="in_progress">В работе</option>
                            <option value="completed">Выполнено</option>
                            <option value="canceled">Отменено</option>
                        </select>
                        <button :aria-label="`Удалить выезд «${stage.name}»`" @click="deleteStage(stage.id, stage.name)" class="text-slate-400 hover:text-red-500 transition-colors p-0.5" title="Удалить выезд">
                            <Trash2 class="inline-block shrink-0" :size="16" aria-hidden="true" />
                        </button>
                    </div>
                </div>
                <div class="text-slate-500 text-xs mt-1">
                    {{ stage.start_time ? new Date(stage.start_time).toLocaleString() : 'План: не задан' }}
                </div>
            </div>
        </div>
        
        <div v-if="!order.work_stages?.length && !showAddStage" class="text-center py-6 text-slate-500 italic">
            Нет запланированных выездов. Начните планирование.
        </div>
    </div>

    <!-- Add Form -->
    <div v-if="showAddStage" class="mt-4 p-4 border border-brand-200 bg-brand-50/30 rounded-xl">
        <h4 class="font-bold text-brand-800 mb-3 text-sm">Новый выезд</h4>
        <div class="grid grid-cols-1 md:grid-cols-2 gap-3 mb-3">
            <label class="field-label !mb-0 text-xs">Название (Этап)
                <select v-model="newStageName" class="field-input mt-1">
                    <option value="" disabled>Выберите из пресетов...</option>
                    <option value="Монтаж 'под ключ'">Монтаж 'под ключ'</option>
                    <option value="Закладка трассы (Черновой)">Закладка трассы (Черновой)</option>
                    <option value="Навеска блоков (Чистовой)">Навеска блоков (Чистовой)</option>
                    <option value="Доп. выезд">Доп. выезд</option>
                </select>
            </label>
            <DateTimeField v-model="newStageStart" label="Дата и время" />
        </div>
        <div class="flex items-center gap-2 justify-end">
            <button class="btn-mini-outline" @click="showAddStage = false">Отмена</button>
            <button class="btn-mini" :disabled="!newStageName" @click="addStage">Сохранить</button>
        </div>
    </div>
  </section>

  <!-- ZONE 3: Finance -->
  <section class="rounded-2xl bg-slate-50 border border-slate-200 p-5 shadow-sm">
          <h3 class="text-lg font-bold text-slate-800 font-['Space_Grotesk'] mb-4">Финансы</h3>
          <div class="mb-4 text-center border border-slate-200 rounded-xl py-6 bg-white shadow-inner">
              <p class="text-sm font-medium text-slate-500 uppercase tracking-wide">Остаток к оплате</p>
              <p class="relative text-2xl sm:text-4xl font-black mt-2 tracking-tight" :class="(order.balance_due || 0) > 0 ? 'text-red-500' : 'text-brand-600'">
                  <OrderMoney :value="typeof order.balance_due === 'number' ? order.balance_due : null" />
              </p>
          </div>
          
          <div class="flex items-end gap-2 bg-white p-3 rounded-xl border border-slate-200 shadow-sm">
              <label class="flex-1 field-label !mb-0 text-xs"><span>Внести сумму (<span v-if="paymentCurrency === 'BYN'" class="relative inline-flex items-baseline"><span class="sr-only">BYN</span><BynSymbol /></span><template v-else>{{ paymentCurrency }}</template>)</span>
                  <input v-model.number="newPaymentAmount" type="number" min="0" class="field-input mt-1 shadow-sm" placeholder="0.00" />
              </label>
              <button type="button" data-order-usage="payment_add" class="btn-mini h-[38px] w-[100px]" :disabled="!newPaymentAmount || isAddingPayment" @click="addPayment">
                {{ isAddingPayment ? '...' : 'Внести' }}
              </button>
          </div>

          <div v-if="(order.balance_due || 0) > 0 && order.customer?.inn" class="mt-4 rounded-xl border border-amber-200 bg-amber-50/60 p-3">
            <div class="mb-3 flex items-center justify-between gap-3">
              <div>
                <p class="text-sm font-semibold text-amber-900">Поступления по УНП</p>
                <p class="text-xs text-amber-700">Только платежи, которые требуют ручной проверки.</p>
              </div>
              <RefreshCw v-if="bankReceiptsLoading" class="inline-block animate-spin text-amber-600 shrink-0" :size="24" aria-hidden="true" />
            </div>
            <div v-if="bankReceipts.length" class="space-y-2">
              <div v-for="receipt in bankReceipts" :key="receipt.id" class="rounded-lg border border-amber-100 bg-white p-3 text-xs shadow-sm">
                <div class="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div class="min-w-0">
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="relative font-bold text-slate-900 dark:text-slate-100"><OrderMoney :value="typeof receipt.amount === 'number' ? receipt.amount : null" /></span>
                      <span class="text-slate-500">{{ formatReceiptDate(receipt.received_at) }}</span>
                      <span v-if="receipt.payment_document_number" class="rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-500">№ {{ receipt.payment_document_number }}</span>
                    </div>
                    <p v-if="receiptCandidateHint(receipt)" class="mt-1 text-amber-700">{{ receiptCandidateHint(receipt) }}</p>
                    <p class="mt-1 text-slate-500">{{ receipt.payment_purpose || 'Назначение не указано' }}</p>
                  </div>
                  <button class="btn-mini h-8 shrink-0" :disabled="attachingReceiptId === receipt.id" @click="attachBankReceipt(receipt)">
                    {{ attachingReceiptId === receipt.id ? '...' : 'Прикрепить' }}
                  </button>
                </div>
              </div>
            </div>
            <div v-else-if="!bankReceiptsLoading" class="rounded-lg border border-dashed border-amber-200 bg-white/70 p-3 text-center text-xs text-amber-700">
              Нет неподтвержденных поступлений по УНП {{ order.customer.inn }}
            </div>
          </div>

          <div class="mt-4 space-y-2 max-h-56 overflow-y-auto pr-1">
              <div v-for="p in payments" :key="p.id" class="rounded-lg bg-white border border-slate-100 px-3 py-2 text-xs shadow-sm">
                  <div class="flex flex-wrap items-center justify-between gap-2">
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="text-slate-500">{{ new Date(p.date).toLocaleDateString() }}</span>
                      <span
                        v-if="p.bank_receipt"
                        class="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-semibold text-emerald-700"
                      >
                        <Landmark class="inline-block shrink-0" :size="13" aria-hidden="true" />
                        Банк
                      </span>
                    </div>
                    <span class="relative font-bold text-slate-800 dark:text-slate-100" :class="p.currency !== 'BYN' ? 'text-blue-600 dark:text-blue-300' : ''">
                      <MoneyAmount v-if="p.currency && p.currency !== 'BYN'" :value="typeof p.amount === 'number' ? p.amount : null" :formatted-value="typeof p.amount === 'number' ? p.amount.toFixed(2) : undefined" :currency="p.currency" />
                      <OrderMoney v-else :value="typeof p.amount === 'number' ? p.amount : null" />
                    </span>
                    <span class="text-slate-400 w-16 text-right">{{ formatPaymentType(p.type) }}</span>
                  </div>
                  <div v-if="p.bank_receipt" class="mt-2 rounded-lg border border-emerald-100 bg-emerald-50/40 p-2 text-[11px] text-slate-600">
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="font-semibold text-emerald-800">ПП № {{ p.bank_receipt.payment_document_number || p.bank_receipt.payment_document_raw || p.bank_receipt.id }}</span>
                      <span>{{ formatBankPaymentDate(p.bank_receipt.received_at || p.date) }}</span>
                      <span v-if="p.bank_receipt.payer_unp">УНП {{ p.bank_receipt.payer_unp }}</span>
                    </div>
                    <p v-if="p.bank_receipt.payer_name" class="mt-1 truncate font-medium text-slate-700">{{ p.bank_receipt.payer_name }}</p>
                    <p v-if="p.bank_receipt.payment_purpose" class="mt-1 line-clamp-2 text-slate-500">{{ p.bank_receipt.payment_purpose }}</p>
                    <button class="mt-1 inline-flex items-center gap-1 font-semibold text-emerald-700 hover:text-emerald-900" @click="openBankReceiptJournal">
                      <ReceiptText class="inline-block shrink-0" :size="13" aria-hidden="true" />
                      Открыть в журнале
                    </button>
                  </div>
              </div>
          </div>
  </section>

  <section class="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
    <button
      class="flex w-full items-center justify-center gap-2 rounded-xl py-4 text-lg font-bold shadow-lg transition-transform active:scale-95"
      :class="(order.balance_due || 0) > 0 ? 'bg-slate-300 text-slate-500 cursor-not-allowed' : 'bg-brand-500 text-white hover:bg-brand-600'"
      :disabled="(order.balance_due || 0) > 0"
      :title="(order.balance_due || 0) > 0 ? 'Нельзя закрыть при наличии долга' : 'Завершить сделку'"
      @click="closeDeal"
    >
      <CircleCheck class="inline-block shrink-0" :size="24" aria-hidden="true" />
      Завершить сделку
    </button>
    <p v-if="(order.balance_due || 0) > 0" class="mt-2 text-center text-xs font-medium text-red-400">Оплатите остаток для закрытия сделки</p>
  </section>
</div>
</template>
