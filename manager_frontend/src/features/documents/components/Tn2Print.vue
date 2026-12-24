<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue';
import type { ManagedDocumentItem } from '../../../client';
import { getApiErrorMessage } from '../../../utils/api-errors';
import { useTn2Printers } from '../composables/use-tn2-printers';
import { openTn2Print } from '../integrations/native-document-preview';
import { validOffset } from '../model/tn2-print';

const props = defineProps<{ document: ManagedDocumentItem; disabled: boolean }>();
const { printer, settings, add, storageError } = useTn2Printers();
const name = ref('');
const busy = ref(false);
const error = ref('');
const hint = useId();
const axes = ['x', 'y'] as const;
const offsets = ref({ x: '', y: '' });
watch(printer, p => { offsets.value = { x: String(p.x), y: String(p.y) }; }, { immediate: true, deep: true });
const valid = computed(() => axes.every(axis => offsets.value[axis] !== '' && validOffset(Number(offsets.value[axis]))));
const save = () => {
  if (valid.value) Object.assign(printer.value, { x: Number(offsets.value.x), y: Number(offsets.value.y) });
};
const print = async (test: boolean) => {
  if (props.disabled || busy.value || !valid.value) return;
  busy.value = true;
  error.value = '';
  try {
    await openTn2Print(props.document, { x: Number(offsets.value.x), y: Number(offsets.value.y) }, test);
  } catch (failure) {
    error.value = getApiErrorMessage(failure);
  } finally { busy.value = false; }
};
</script>

<template>
  <details data-testid="tn2-print" class="min-w-0">
    <summary class="kitlane-button">Печать на бланке</summary>
    <div class="mt-3 space-y-3">
      <p class="kitlane-label">А4, фактический размер (100%), без подгонки под область печати</p>
      <label class="kitlane-field">
        <span class="kitlane-label">Профиль принтера</span>
        <select v-model="settings.selected" class="kitlane-control">
          <option v-for="(p, index) in settings.printers" :key="index" :value="index">{{ p.name }}</option>
        </select>
      </label>
      <details>
        <summary class="kitlane-link cursor-pointer">Добавить профиль</summary>
        <div class="mt-2 flex flex-wrap items-end gap-2">
          <label class="kitlane-field flex-1">
            <span class="kitlane-label">Название принтера</span>
            <input v-model.trim="name" class="kitlane-control" maxlength="64" />
          </label>
          <button type="button" class="kitlane-button" :disabled="!name || settings.printers.some(p => p.name === name)"
            @click="add(name); name = ''">Добавить</button>
        </div>
      </details>
      <div class="grid grid-cols-2 gap-3">
        <label v-for="axis in axes" :key="axis" class="kitlane-field">
          <span class="kitlane-label">Сдвиг {{ axis.toUpperCase() }}, мм</span>
          <input v-model="offsets[axis]" type="number" step="any" min="-5" max="5" class="kitlane-control"
            :aria-describedby="hint" :aria-invalid="!valid" @change="save" />
        </label>
      </div>
      <p :id="hint" class="kitlane-hint" :data-state="valid ? undefined : 'error'">От −5 до +5 мм. Положительные значения сдвигают вправо и вниз. Профили сохраняются в этом браузере.</p>
      <p v-if="storageError" class="kitlane-hint" data-state="error" role="alert">Браузер не смог сохранить профиль.</p>
      <div class="flex flex-wrap gap-2">
        <button type="button" class="kitlane-button kitlane-button--primary" :disabled="disabled || busy || !valid" @click="print(false)">
          {{ document.status === 'draft' ? 'Открыть черновик PDF' : 'Открыть PDF для печати' }}
        </button>
        <button type="button" class="kitlane-button" :disabled="disabled || busy || !valid" @click="print(true)">Проба с линейкой 100 мм</button>
      </div>
      <p v-if="error" class="kitlane-hint" data-state="error" role="alert">{{ error }}</p>
    </div>
  </details>
</template>
