<script setup lang="ts">
import { computed, useId } from 'vue';
import type { TransportTerms } from '../model/transport-terms';
import { tn2VatError } from '../model/transport-terms';

defineProps<{ personalName?: string | null }>();
const terms = defineModel<TransportTerms>({ required: true });
const sender = computed(() => terms.value.tn2_sender);
const vatHint = useId();
const rows = [
  { title: 'Отпуск разрешил', position: 'authorized_position', name: 'authorized_name' },
  { title: 'Сдал грузоотправитель', position: 'handed_position', name: 'handed_name' },
] as const;
const value = (event: Event) => (event.target as HTMLInputElement).value;
const updateSender = (key: string, field: string | boolean) => {
  if (sender.value) terms.value = { ...terms.value, tn2_sender: { ...sender.value, [key]: field } };
};
</script>

<template>
  <div class="my-4 space-y-3" data-testid="tn2-fields">
    <label v-if="terms.tn2_vat_rate != null" class="kitlane-field">
      <span class="kitlane-label">Ставка НДС, % (НДС включён в цену)</span>
      <input :value="terms.tn2_vat_rate" class="kitlane-control" inputmode="decimal" maxlength="6"
        :aria-invalid="Boolean(tn2VatError(terms))" :aria-describedby="vatHint" data-testid="tn2-vat-rate"
        @input="terms = { ...terms, tn2_vat_rate: value($event).replace(',', '.') }" />
      <span :id="vatHint" class="kitlane-hint" :data-state="tn2VatError(terms) ? 'error' : undefined">
        {{ tn2VatError(terms) || 'Ставка применяется ко всем строкам ТН-2.' }}
      </span>
    </label>
    <template v-if="sender && personalName != null">
      <label class="kitlane-label flex items-center gap-2">
        <input type="checkbox" :checked="sender.personally" @change="updateSender('personally', !sender.personally)" />
        ИП лично разрешает отпуск и сдаёт товар
      </label>
      <p v-if="sender.personally && !personalName" class="kitlane-hint">Проверьте ФИО в реквизитах ИП или заполните строки вручную.</p>
      <fieldset v-for="row in rows" :key="row.name" class="min-w-0">
        <legend class="kitlane-label">{{ row.title }}</legend>
        <div class="mt-1 grid gap-2 sm:grid-cols-2">
          <label class="kitlane-field kitlane-field--compact">
            <span class="kitlane-label">Должность</span>
            <input class="kitlane-control kitlane-control--compact" maxlength="200" :name="row.position"
              :value="sender[row.position] ?? (sender.personally ? '—' : '')" @input="updateSender(row.position, value($event))" />
          </label>
          <label class="kitlane-field kitlane-field--compact">
            <span class="kitlane-label">Фамилия и инициалы</span>
            <input class="kitlane-control kitlane-control--compact" maxlength="200" :name="row.name"
              :value="sender[row.name] ?? (sender.personally ? personalName : '')" @input="updateSender(row.name, value($event))" />
          </label>
        </div>
      </fieldset>
      <p class="kitlane-hint">Подписи остаются свободными. При отключении автозаполнения ручные правки сохранятся.</p>
    </template>
  </div>
</template>
