<script setup lang="ts">
import { ref } from 'vue';
import type { OfferTermProfile } from '../../../client';
import { offerBlockKeys, offerBlocks } from '../model/offer-terms';

const profiles = defineModel<OfferTermProfile[]>({ required: true });
const activeKey = ref('');
const add = () => {
  const key = 'issuer_' + crypto.randomUUID().replace(/-/g, '');
  profiles.value = [...profiles.value, { key, label: '', blocks: {} }];
  activeKey.value = key;
};
const setBlock = (profile: OfferTermProfile, field: keyof typeof offerBlocks, text: string) => {
  if (text.trim()) profile.blocks[field] = text;
  else delete profile.blocks[field];
};
</script>

<template>
  <fieldset class="grid min-w-0 gap-3 rounded-xl border border-slate-200 p-4 sm:col-span-2 dark:border-slate-700">
    <legend class="px-1 text-sm font-semibold">Наборы условий КП</legend>
    <details v-for="item in profiles" :key="item.key" :open="item.key === activeKey" class="min-w-0 rounded-lg border p-3">
      <summary class="cursor-pointer break-words text-sm font-semibold">{{ item.label || 'Новый набор' }}</summary>
      <label class="settings-field mt-3"><span>Название набора</span><input v-model="item.label" required maxlength="100" class="settings-input" /></label>
      <label v-for="field in offerBlockKeys" :key="field" class="settings-field mt-2">
        <span>{{ offerBlocks[field] }}</span>
        <textarea :value="item.blocks[field]" maxlength="4000" rows="2" class="settings-input w-full"
          :required="field === 'payment' && !Object.values(item.blocks).some(text => text?.trim())"
          @input="setBlock(item, field, ($event.target as HTMLTextAreaElement).value)" />
      </label>
      <p v-if="!Object.values(item.blocks).some(text => text?.trim())" class="mt-2 text-xs">Заполните хотя бы одно условие.</p>
      <button type="button" class="mt-2 text-sm underline" @click="profiles = profiles.filter(p => p.key !== item.key)">Удалить набор</button>
    </details>
    <button v-if="profiles.length < 16" type="button" class="settings-button-secondary justify-self-start" @click="add">Добавить набор условий</button>
  </fieldset>
</template>
