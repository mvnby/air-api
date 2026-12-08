<script setup lang="ts">
import { computed } from 'vue';
import type { ManagerProductCollectionProductOptionResponse } from '../../client';
import { productReaderUrl } from '../../services/product-reader-api';
import MoneyAmount from '../money/MoneyAmount.vue';

type MiniCardProduct = Pick<ManagerProductCollectionProductOptionResponse,
  'title' | 'price' | 'main_image' | 'search_features' | 'min_cost_byn' |
  'recommended_price_byn' | 'availability_status' | 'vitebsk_qty' | 'minsk_qty'
>;

const props = defineProps<{ product: MiniCardProduct }>();
const facts = computed(() => props.product.search_features);
const image = computed(() => productReaderUrl(props.product.main_image));
const availability = computed(() => {
  const item = props.product;
  const cities = [];
  if (item.vitebsk_qty) cities.push(`Витебск: ${item.vitebsk_qty}`);
  if (item.minsk_qty) cities.push(`Минск: ${item.minsk_qty}`);
  if (cities.length) return cities.join(' · ');
  const labels: Record<string, string> = {
    in_stock_now: 'В наличии', available_2_3_days: 'Через 2–3 дня',
    out_of_stock: 'Нет в наличии', check_availability: 'Уточнить наличие',
  };
  return labels[item.availability_status || ''] || 'Наличие уточняется';
});
</script>

<template>
  <span class="flex min-w-0 items-start gap-2">
    <img v-if="image" :src="image" alt="" loading="lazy" class="h-10 w-10 shrink-0 rounded object-contain" />
    <span class="min-w-0 space-y-1">
      <strong class="block break-words text-sm">{{ product.title }}</strong>
      <span class="block text-xs">{{ availability }}<template v-if="!image && facts?.indoor_form"> · {{ facts.indoor_form }}</template></span>
      <span class="flex flex-wrap gap-x-3 gap-y-1 text-xs">
        <span>Розница <MoneyAmount :value="product.price" :formatted-value="String(product.price)" /></span>
        <span v-if="'min_cost_byn' in product">Закупка <MoneyAmount v-if="product.min_cost_byn != null" :value="product.min_cost_byn" /><template v-else>Уточнить</template></span>
        <span v-if="'recommended_price_byn' in product">РРЦ <MoneyAmount :value="product.recommended_price_byn" /></span>
      </span>
      <span v-if="facts" class="flex flex-wrap gap-x-2 text-xs text-slate-500">
        <span v-if="facts.cooling_kw">Охлаждение {{ facts.cooling_kw }} кВт</span>
        <span v-if="facts.inverter != null">{{ facts.inverter ? 'Инвертор' : 'On/Off' }}</span>
        <span v-if="facts.heating_min_c != null">Обогрев от {{ facts.heating_min_c }} °C</span>
        <span v-if="facts.wifi">Wi-Fi {{ facts.wifi === 'builtin' ? 'встроенный' : 'опция' }}</span>
      </span>
    </span>
  </span>
</template>
