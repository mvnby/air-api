<script setup lang="ts">
import { watch } from 'vue';
import { useTenderEvidenceJob } from '../../composables/useTenderEvidenceJob';
import TenderEvidenceReport from './TenderEvidenceReport.vue';

const props = defineProps<{
  orderId: number;
  documentIds: string[];
  disabled: boolean;
  downloading: boolean;
}>();
const emit = defineEmits<{ download: [documentId: string] }>();
const { waiting, progress, report, error, check, reset } = useTenderEvidenceJob();
watch(() => [props.orderId, ...props.documentIds], reset, { flush: 'sync' });
</script>

<template>
  <div class="mt-3 rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-700">
    <button
      type="button"
      class="btn-mini-outline text-xs"
      :disabled="disabled || waiting || !documentIds.length || documentIds.length > 8"
      @click="check(orderId, [...documentIds])"
    >
      {{ report ? 'Обновить проверку' : 'Проверить полноту и цитаты' }}
    </button>
    <p v-if="waiting" role="status" class="mt-2 text-xs text-slate-500">{{ progress }}</p>
    <p v-if="error" role="alert" class="mt-2 text-xs text-red-700">{{ error }}</p>
    <TenderEvidenceReport
      v-if="report" :report="report" can-download :downloading="downloading"
      @download="emit('download', $event)"
    />
  </div>
</template>
