<script setup lang="ts">
import { computed, nextTick, ref } from 'vue';
import { Download, Upload } from 'lucide-vue-next';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';

const props = defineProps<{
  listMode: boolean;
  visibleCount: number;
  selectedCount: number;
  loading: boolean;
  loadFailed: boolean;
  transferLoading: boolean;
}>();
const emit = defineEmits<{
  selectAll: []; clearSelection: []; export: []; import: [];
}>();

const selectDisabled = computed(() => !props.visibleCount || props.loading || props.loadFailed);
const selectButton = ref<InstanceType<typeof KitlaneActionButton> | null>(null);
const group = ref<HTMLElement | null>(null);

async function clearSelection() {
  emit('clearSelection');
  await nextTick();
  // The clear button disappears with the selection.
  if (props.selectedCount) return;
  if (selectDisabled.value) group.value?.focus();
  else selectButton.value?.focus();
}
</script>

<template>
  <div ref="group" tabindex="-1" role="group" aria-label="Выбор и перенос заказов" class="flex min-w-0 flex-wrap items-center gap-2">
    <template v-if="listMode">
      <KitlaneActionButton ref="selectButton" density="compact" appearance="plain"
        :disabled="selectDisabled" @click="emit('selectAll')">Выбрать показанные</KitlaneActionButton>
      <span v-if="selectedCount" role="status" class="text-sm tabular-nums">Выбрано: {{ selectedCount }}</span>
      <KitlaneActionButton v-if="selectedCount" density="compact" appearance="plain"
        @click="clearSelection">Снять выбор</KitlaneActionButton>
    </template>
    <KitlaneActionButton v-if="selectedCount" density="compact" :disabled="transferLoading" @click="emit('export')">
      <Download :size="16" aria-hidden="true" focusable="false" /> Экспорт {{ selectedCount }}
    </KitlaneActionButton>
    <KitlaneActionButton density="compact" :disabled="transferLoading" @click="emit('import')">
      <Upload :size="16" aria-hidden="true" focusable="false" /> Импорт заказов
    </KitlaneActionButton>
    <span v-if="transferLoading" role="status" class="kitlane-hint">Передача заказов…</span>
  </div>
</template>
