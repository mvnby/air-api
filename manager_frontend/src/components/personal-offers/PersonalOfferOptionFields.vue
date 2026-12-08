<script setup lang="ts">
import { nextTick, ref } from 'vue';
import type { DraftOption } from '../../services/personal-offers';
import { productReaderUrl } from '../../services/product-reader-api';

defineProps<{
  option: DraftOption;
  title: string;
  image?: string | null;
  isPackage: boolean;
}>();
const editingNote = ref(false);
const noteField = ref<HTMLTextAreaElement | null>(null);

async function addNote() {
  editingNote.value = true;
  await nextTick();
  noteField.value?.focus();
}
</script>

<template>
  <div class="col-span-full row-start-1 flex min-w-0 items-center gap-2 lg:col-span-1 lg:col-start-2">
    <img v-if="productReaderUrl(image)" :src="productReaderUrl(image) ?? undefined" alt="" loading="lazy" class="h-10 w-12 shrink-0 rounded-md bg-gray-50 object-contain" />
    <p class="min-w-0 break-words text-sm font-semibold">{{ title }}</p>
  </div>
  <div class="col-span-full grid min-w-0 grid-cols-[minmax(6rem,8rem)_minmax(0,1fr)] items-end gap-2 lg:col-span-1 lg:col-start-3 lg:row-start-1">
    <label class="kitlane-field kitlane-field--compact">
      <span class="kitlane-label">Цена, BYN</span>
      <input v-model="option.price_byn" type="text" inputmode="decimal" maxlength="14" :aria-label="'Цена, BYN — ' + title" class="kitlane-control kitlane-control--compact" />
    </label>
    <label v-if="isPackage || editingNote || option.note" class="kitlane-field kitlane-field--compact">
      <span class="kitlane-label">{{ isPackage ? 'Помещение или пояснение' : 'Пояснение для клиента' }}</span>
      <textarea ref="noteField" v-model="option.note" rows="1" maxlength="500" class="kitlane-control kitlane-control--compact" />
    </label>
    <button v-else type="button" class="kitlane-link kitlane-link--compact justify-self-start rounded-md px-1 text-xs font-medium" @click="addNote">Добавить пояснение</button>
  </div>
</template>
