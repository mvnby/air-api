<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import {
  ManagerStorefrontSettingsService as api,
  type ActPreview, type ApprovedInstallation, type InstallationPublicationState,
} from '../../client';
import { getApiErrorMessage } from '../../utils/api-errors';

type Photo = ApprovedInstallation['example'];
const photos: Record<Photo, string> = {
  'haier-indoor': 'Чёрный Haier в готовом интерьере',
  'suspended-ceiling-indoor': 'Установка под подвесным потолком',
  'kinghome-outdoor': 'Наружный блок KINGHOME на кронштейнах',
};
const state = ref<InstallationPublicationState>();
const dates = ref<string[]>([]);
const cases = ref<ApprovedInstallation[]>([]);
const example = ref<Photo>('haier-indoor');
const order = ref<number | ''>('');
const preview = ref<ActPreview>();
const confirmed = ref(false);
const pending = ref(false);
const error = ref('');
const message = ref('');
const dateFormat = new Intl.DateTimeFormat('ru-BY', { day: 'numeric', month: 'short', weekday: 'short', timeZone: 'UTC' });
const days = computed(() => {
  if (!state.value) return [];
  const start = Date.parse(state.value.today);
  return Array.from({ length: 30 }, (_, index) => {
    const day = new Date(start + (index + 1) * 86400000);
    const iso = day.toISOString().slice(0, 10);
    return { iso, label: dateFormat.format(day), busy: state.value!.busy.includes(iso) };
  });
});
const changed = computed(() => JSON.stringify([dates.value, cases.value]) !== JSON.stringify([state.value?.dates, state.value?.cases]));
const resetPreview = () => { preview.value = undefined; confirmed.value = false; };
const clear = () => { message.value = ''; error.value = ''; };
function apply(value: InstallationPublicationState) {
  state.value = value;
  dates.value = [...value.dates];
  cases.value = [...value.cases];
  example.value = (Object.keys(photos) as Photo[]).find(photo => !cases.value.some(c => c.example === photo)) ?? 'haier-indoor';
  resetPreview();
  order.value = '';
}
async function run(action: () => Promise<void>) {
  clear();
  pending.value = true;
  try { await action(); }
  catch (e) { error.value = getApiErrorMessage(e); }
  finally { pending.value = false; }
}
const load = () => run(async () => apply(await api.getManagerInstallationShowcase()));
onMounted(load);
function toggle(iso: string) {
  clear();
  dates.value = dates.value.includes(iso) ? dates.value.filter(d => d !== iso) : [...dates.value, iso].sort();
}
function check() {
  const id = Number(order.value);
  if (cases.value.some(item => item.example === example.value || item.order_id === id)) {
    error.value = 'Заказ или фото уже привязаны. Сначала уберите прежнюю цену.';
    return;
  }
  resetPreview();
  return run(async () => { preview.value = await api.previewManagerInstallationAct(id); });
}
function remove(photo: Photo) {
  clear();
  cases.value = cases.value.filter(item => item.example !== photo);
  if (!preview.value) example.value = photo;
}
function save() {
  if (!state.value || pending.value) return;
  const draft = [...cases.value];
  if (preview.value) {
    if (!confirmed.value) return;
    draft.push({ ...preview.value, example: example.value, confirmed: true });
  }
  const payload = { version: state.value.version, dates: dates.value, cases: draft };
  return run(async () => {
    apply(await api.updateManagerInstallationShowcase(payload));
    message.value = 'Сохранено. Сайт проверяет календарь и акты при каждом запросе.';
  });
}
</script>

<template>
  <div class="space-y-4">
    <fieldset v-if="state" :disabled="pending" class="min-w-0 space-y-4">
      <section class="space-y-3 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h2 class="kitlane-label">Дни для монтажа в Витебске</h2>
        <p v-if="!state.enabled" class="kitlane-hint" data-state="error">Услуга «Монтаж» отключена. Даты и цены на сайте скрыты.</p>
        <p class="kitlane-hint">Отметьте дни, когда бригада готова выехать. Время минское. Клиент указывает пожелание без бронирования.</p>
        <p class="kitlane-hint">На время замера, монтажа или этапа работ скрывается весь день. После отмены выезда выбранная дата снова появится. Чтобы исключить её, снимите отметку.</p>
        <div class="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6">
          <button v-for="day in days" :key="day.iso" type="button" class="kitlane-button kitlane-button--compact"
            :class="{ 'kitlane-button--primary': dates.includes(day.iso) }" :aria-pressed="dates.includes(day.iso)"
            :disabled="day.busy && !dates.includes(day.iso)" @click="toggle(day.iso)">
            {{ dates.includes(day.iso) ? '✓ ' : '' }}{{ day.label }}{{ day.busy ? ' · занято' : '' }}
          </button>
        </div>
      </section>
      <section class="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h2 class="kitlane-label">Стоимость работ в <a class="kitlane-link" href="https://mvn.by/montaj-konditionerov/#installation-examples" target="_blank" rel="noopener">галерее mvn.by ↗</a></h2>
        <p class="kitlane-hint">Нужен успешно закрытый заказ с одним действующим актом одноэтапного монтажа для физлица. На сайте видны только дата акта и стоимость работ без оборудования.</p>
        <div v-for="item in cases" :key="item.example" class="flex flex-wrap items-center justify-between gap-2">
          <div class="kitlane-field">
            <strong class="kitlane-label">{{ photos[item.example] }}</strong>
            <span class="kitlane-hint">Заказ №{{ item.order_id }} · {{ item.completed_on }} · {{ item.price_byn }} BYN</span>
            <span v-if="state.hidden_examples.includes(item.example)" class="kitlane-hint" data-state="error">Акт изменился или недоступен. Цена скрыта.</span>
          </div>
          <button type="button" class="kitlane-button kitlane-button--danger" @click="remove(item.example)">Убрать цену</button>
        </div>
        <form v-if="cases.length < 3" class="grid items-end gap-3 md:grid-cols-[minmax(0,1fr)_9rem_auto]" @submit.prevent="check">
          <label class="kitlane-field"><span class="kitlane-label">Фото</span>
            <select v-model="example" class="kitlane-control" @change="resetPreview">
              <option v-for="(label, key) in photos" :key="key" :value="key" :disabled="cases.some(c => c.example === key)">{{ label }}</option>
            </select>
          </label>
          <label class="kitlane-field"><span class="kitlane-label">Номер заказа</span>
            <input v-model.number="order" class="kitlane-control" required type="number" min="1" max="2147483647" @input="resetPreview" />
          </label>
          <button type="submit" class="kitlane-button" :disabled="cases.some(c => c.example === example)">Проверить акт</button>
        </form>
        <div v-if="preview" class="kitlane-field">
          <strong class="kitlane-label">Заказ №{{ preview.order_id }} · {{ preview.completed_on }} · {{ preview.price_byn }} BYN</strong>
          <label class="flex items-start gap-2 text-sm"><input v-model="confirmed" type="checkbox" class="mt-1 h-4 w-4 shrink-0" />
            Подтверждаю, что фото относится к заказу, работы выполнены, акт подписан и клиент согласен на публикацию фото, даты и суммы.</label>
          <button type="button" class="kitlane-button kitlane-button--plain" @click="resetPreview">Отменить привязку</button>
        </div>
      </section>
      <div class="flex flex-wrap gap-3">
        <button type="button" class="kitlane-button kitlane-button--primary" :disabled="preview ? !confirmed : !changed" @click="save">Сохранить для mvn.by</button>
        <button type="button" class="kitlane-button" @click="load">{{ changed || preview ? 'Сбросить изменения' : 'Обновить' }}</button>
      </div>
    </fieldset>
    <p v-if="pending" role="status" class="kitlane-hint">Проверяем данные…</p>
    <p v-if="error" role="alert" class="kitlane-hint" data-state="error">{{ error }}</p>
    <button v-if="!state && !pending" class="kitlane-button" type="button" @click="load">Повторить</button>
    <p v-if="message" role="status" class="kitlane-hint" data-state="success">{{ message }}</p>
  </div>
</template>
