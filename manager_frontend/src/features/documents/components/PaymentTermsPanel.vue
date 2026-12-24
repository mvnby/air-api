<script setup lang="ts">
import { Plus, Trash2 } from 'lucide-vue-next';
import { computed } from 'vue';
import { readBusinessTerms, type BusinessDocumentTerms, type PaymentScheduleItem } from '../model/business-document-terms';
import type { ContractPayments } from '../composables/use-contract-payments';

type Mode = NonNullable<BusinessDocumentTerms['payment_mode']>;
type Profile = NonNullable<BusinessDocumentTerms['payment_profile']>;
type Category = NonNullable<PaymentScheduleItem['category']>;
const props = defineProps<{ terms: BusinessDocumentTerms; embedded?: boolean; payments?: ContractPayments }>();
const emit = defineEmits<{ updateTerms: [terms: BusinessDocumentTerms] }>();
const categories: Record<Category, string> = { equipment: 'Оборудование', work: 'Работы', materials: 'Материалы' };
const profiles: Record<Profile, string> = {
  prepay: 'Предоплата', postpay: 'Постоплата', mixed: 'Смешанная оплата',
  budget_postpay: 'Республиканский бюджет и постоплата',
  supply_installation: 'Оборудование до поставки, работы в течение 5 рабочих дней после подписания акта',
};
const preview = computed(() => props.payments?.data);
const mode = computed(() => props.terms.payment_mode || 'percent');
const current = computed(() => !props.payments?.pending && !props.payments?.error);
const update = (patch: Partial<BusinessDocumentTerms>) => emit('updateTerms', { ...props.terms, ...patch });
const schedule = computed(() => props.terms.payment_schedule);
const updateItem = (index: number, patch: Partial<PaymentScheduleItem>) => update({
  payment_schedule: schedule.value.map((row, i) => i === index ? { ...row, ...patch } : row),
});
const baseRow = (due_event: PaymentScheduleItem['due_event']): PaymentScheduleItem =>
  ({ share_percent: null, due_event, due_days: null, due_day_kind: 'banking', note: null });
const before = computed(() => ['supply', 'supply_installation'].includes(props.terms.contract_scenario || '') ? 'before_supply' : 'before_work');
const setProfile = (key: Profile | '') => {
  const previous = props.terms;
  const clearFunding = previous.payment_profile === 'budget_postpay' && previous.funding_source === 'republican_budget'
    ? { funding_source: null, funding_text: null } : {};
  if (!key) return update({ payment_profile: null, ...clearFunding });
  const values = preview.value?.profiles[key];
  if (!values) return;
  const next = readBusinessTerms(values);
  update({
    payment_profile: key, payment_mode: next.payment_mode || 'percent',
    ...(next.funding_source ? { funding_source: next.funding_source, funding_text: next.funding_text ?? null } : clearFunding),
    payment_schedule: next.payment_schedule.length ? next.payment_schedule : [baseRow(before.value), baseRow('after_act')],
  });
};
const setMode = (next: Mode) => {
  const amounts = current.value ? preview.value?.amounts : undefined;
  const rows = schedule.value.map(({ due_event, due_days, due_day_kind, note }, i) => ({
    due_event, due_days, due_day_kind, note,
    share_percent: next === 'percent' && schedule.value.length === 1 ? 100 : null,
    ...(next === 'fixed' ? { amount: amounts?.[i] ?? null } : {}),
  }));
  if (next === 'category') {
    const present = Object.keys(categories).filter(key => preview.value?.lines.some(line => line.category === key)) as Category[];
    update({ payment_mode: next, payment_profile: null, payment_schedule: (present.length ? present : ['equipment'] as Category[])
      .map(category => ({ ...baseRow(category === 'work' ? 'after_act' : 'before_supply'), category })) });
  } else update({ payment_mode: next, payment_profile: null, payment_schedule: rows });
};
const addItem = () => {
  const row = baseRow('after_acceptance');
  if (mode.value === 'category') {
    row.category = (Object.keys(categories) as Category[]).find(key => !schedule.value.some(item => item.category === key));
  }
  update({ payment_schedule: [...schedule.value, row] });
};
const assign = (id: string, category: string) => update({
  payment_schedule: schedule.value.map(row => ({
    ...row, line_ids: [...(row.line_ids || []).filter(key => key !== id), ...(category === row.category ? [id] : [])],
  })),
});
const obsoleteIds = computed(() => {
  const lines = preview.value?.lines;
  if (!lines || !props.payments?.error || props.payments.pending) return [];
  return schedule.value.flatMap(row => (row.line_ids || []).filter(id => {
    const line = lines.find(item => item.id === id);
    return !line || (line.category && line.category !== row.category);
  }));
});
const resetObsoleteIds = () => update({
  payment_schedule: schedule.value.map(row => ({ ...row, line_ids: row.line_ids?.filter(id => !obsoleteIds.value.includes(id)) })),
});
const setFunding = (value: string) => update({
  funding_source: value as BusinessDocumentTerms['funding_source'] || null, funding_text: null,
  payment_profile: props.terms.payment_profile === 'budget_postpay' ? null : props.terms.payment_profile,
});
const valueOf = (event: Event) => (event.target as HTMLInputElement).value;
const numberOf = (event: Event) => valueOf(event) ? Number(valueOf(event)) : null;
</script>

<template>
  <section :class="embedded ? 'mt-2' : 'mt-4'" data-testid="payment-terms-panel">
    <h4 v-if="!embedded" class="text-sm font-bold">Порядок оплаты</h4>
    <p class="kitlane-hint">График не подтверждает поступление денег.</p>
    <template v-if="payments">
      <p class="mt-2 text-sm">Плательщик · {{ preview?.payer_name || (payments.pending ? 'Загрузка…' : 'Не указан') }}</p>
      <div class="mt-3 grid gap-2 sm:grid-cols-2">
        <label class="kitlane-field">
          <span class="kitlane-label">Набор условий</span>
          <select class="kitlane-control" data-testid="payment-profile" :value="terms.payment_profile || ''" @change="setProfile(valueOf($event) as Profile)">
            <option value="">Свой график</option>
            <option v-for="(_, key) in preview?.profiles" :key="key" :value="key">{{ profiles[key as Profile] }}</option>
          </select>
        </label>
        <label class="kitlane-field">
          <span class="kitlane-label">Источник финансирования</span>
          <select class="kitlane-control" data-testid="funding-source" :value="terms.funding_source || ''" @change="setFunding(valueOf($event))">
            <option value="">По шаблону</option>
            <option value="own">Собственные средства</option>
            <option value="republican_budget">Республиканский бюджет</option>
            <option value="manual">Своя формулировка</option>
          </select>
        </label>
      </div>
      <label v-if="terms.funding_source === 'manual'" class="kitlane-field mt-2">
        <span class="kitlane-label">Формулировка источника финансирования</span>
        <textarea class="kitlane-control" data-testid="funding-text" maxlength="2000" :value="terms.funding_text || ''" :aria-invalid="!terms.funding_text?.trim()"
          @input="update({ funding_text: valueOf($event) })"></textarea>
      </label>
      <p v-else-if="current && preview?.funding_label" class="kitlane-hint mt-2">{{ preview.funding_label }}</p>
      <label class="kitlane-field mt-3">
        <span class="kitlane-label">Распределение платежей</span>
        <select class="kitlane-control" data-testid="payment-mode" :value="mode" @change="setMode(valueOf($event) as Mode)">
          <option value="percent">Проценты</option><option value="fixed">Фиксированные суммы</option><option value="category">По категориям</option>
        </select>
      </label>
    </template>
    <div v-else class="mt-3 flex flex-wrap gap-2">
      <button class="kitlane-button kitlane-button--compact" type="button" @click="update({ payment_schedule: [{ ...baseRow(before), share_percent: 100 }] })">100% предоплата</button>
      <button class="kitlane-button kitlane-button--compact" type="button" @click="update({ payment_schedule: [{ ...baseRow('before_supply'), share_percent: 50 }, { ...baseRow('after_acceptance'), share_percent: 50 }] })">50% аванс до поставки</button>
      <button class="kitlane-button kitlane-button--compact" type="button" @click="update({ payment_schedule: [{ ...baseRow('after_acceptance'), share_percent: 100 }] })">Оплата после работ</button>
      <button class="kitlane-button kitlane-button--compact" type="button" @click="update({ payment_schedule: [{ ...baseRow('before_work'), share_percent: 50 }, { ...baseRow('after_acceptance'), share_percent: 50 }] })">Свой график</button>
    </div>
    <div v-for="(item, index) in schedule" :key="index" class="mt-3 grid grid-cols-2 items-end gap-2 rounded-xl bg-slate-50 p-3 md:grid-cols-4 dark:bg-slate-800">
      <label v-if="mode === 'category'" class="kitlane-field kitlane-field--compact col-span-2 md:col-span-1">
        <span class="kitlane-label">Категория</span>
        <select class="kitlane-control kitlane-control--compact" :value="item.category" @change="updateItem(index, { category: valueOf($event) as Category })">
          <option v-for="(label, key) in categories" :key="key" :value="key">{{ label }}</option>
        </select>
      </label>
      <label v-else-if="mode === 'fixed'" class="kitlane-field kitlane-field--compact col-span-2 md:col-span-1">
        <span class="kitlane-label">Сумма, BYN</span>
        <input class="kitlane-control kitlane-control--compact" inputmode="decimal" :value="item.amount || ''" data-testid="payment-amount"
          @input="updateItem(index, { amount: valueOf($event).replace(',', '.') })" />
      </label>
      <label v-else class="kitlane-field kitlane-field--compact col-span-2 md:col-span-1">
        <span class="kitlane-label">Доля, %</span>
        <input :value="item.share_percent" class="kitlane-control kitlane-control--compact" type="number" min="0.01" max="100" step="0.01" @input="updateItem(index, { share_percent: numberOf($event) })" />
      </label>
      <label class="kitlane-field kitlane-field--compact col-span-2 md:col-span-1">
        <span class="kitlane-label">Событие</span>
        <select :value="item.due_event" class="kitlane-control kitlane-control--compact" data-testid="payment-event" @change="updateItem(index, { due_event: valueOf($event) as PaymentScheduleItem['due_event'] })">
          <option value="before_supply">До поставки</option><option value="before_work">До начала работ</option><option value="after_supply">После поставки</option><option value="after_work">После выполнения работ</option><option value="after_acceptance">После приёмки</option>
          <option value="after_act">После подписания акта</option>
        </select>
      </label>
      <label class="kitlane-field kitlane-field--compact"><span class="kitlane-label">Дней</span>
        <input :value="item.due_days ?? ''" class="kitlane-control kitlane-control--compact" data-testid="payment-days" type="number" min="1" max="3650" placeholder="Без срока" @input="updateItem(index, { due_days: numberOf($event) })" />
      </label>
      <label class="kitlane-field kitlane-field--compact"><span class="kitlane-label">Вид дней</span>
        <select :value="item.due_day_kind" class="kitlane-control kitlane-control--compact" @change="updateItem(index, { due_day_kind: valueOf($event) as PaymentScheduleItem['due_day_kind'] })">
          <option value="banking">Банковские</option><option value="calendar">Календарные</option><option value="working">Рабочие</option>
        </select>
      </label>
      <label class="kitlane-field kitlane-field--compact col-span-2 md:col-span-3"><span class="kitlane-label">Пояснение</span>
        <input :value="item.note || ''" class="kitlane-control kitlane-control--compact" maxlength="1000" placeholder="Необязательно" @input="updateItem(index, { note: valueOf($event) || null })" />
      </label>
      <div class="col-span-2 flex items-center justify-between gap-1 md:col-span-1">
        <span v-if="!payments?.pending && !payments?.unavailable && preview?.amounts[index]" class="text-sm">{{ preview.amounts[index] }} BYN</span>
        <button class="kitlane-button kitlane-button--compact kitlane-button--danger ml-auto" type="button" :aria-label="`Удалить платёж ${index + 1}`"
          :disabled="schedule.length === 1" @click="update({ payment_schedule: schedule.filter((_, i) => i !== index) })"><Trash2 :size="18" aria-hidden="true" /></button>
      </div>
    </div>
    <button class="kitlane-button kitlane-button--compact mt-3" type="button" :disabled="schedule.length >= (mode === 'category' ? 3 : 20)" @click="addItem"><Plus :size="17" aria-hidden="true" />Добавить этап</button>
    <template v-if="mode === 'category'">
      <p class="kitlane-hint mt-2">Добавьте отдельный этап для материалов. Для строк без типа выберите этап вручную.</p>
      <button v-if="obsoleteIds.length" type="button" class="kitlane-link" @click="resetObsoleteIds">
        Убрать привязки удалённых и изменённых строк ({{ obsoleteIds.length }})
      </button>
      <div v-for="line in preview?.lines" :key="line.id" class="mt-2 flex flex-wrap items-center justify-between gap-1 text-sm">
        <span>{{ line.title }} · {{ line.amount }} BYN</span>
        <span v-if="line.category">{{ categories[line.category as Category] }}</span>
        <label v-else class="kitlane-field kitlane-field--compact">
          <span class="kitlane-label">Категория строки</span>
          <select data-testid="payment-line" :value="schedule.find(row => row.line_ids?.includes(line.id))?.category || ''" class="kitlane-control kitlane-control--compact" @change="assign(line.id, valueOf($event))">
            <option value="">Выберите этап</option>
            <option v-for="row in schedule" :key="row.category || ''" :value="row.category">{{ row.category && categories[row.category] }}</option>
          </select>
        </label>
      </div>
    </template>
    <div v-if="payments" class="mt-3 space-y-1 text-sm" aria-live="polite">
      <p v-if="payments.pending">Считаем график…</p>
      <template v-else-if="preview && !payments.unavailable">
        <p>Всего {{ preview.total }} BYN <span v-if="preview.remaining != null">· Остаток {{ preview.remaining }} BYN</span></p>
        <p v-if="current" class="whitespace-pre-line">{{ preview.summary }}</p>
      </template>
      <p v-if="payments.error" class="kitlane-hint" data-state="error">{{ payments.error }}</p>
      <button type="button" class="kitlane-link" :disabled="payments.pending" @click="payments.reload">Проверить ещё раз</button>
    </div>
  </section>
</template>
