<script setup lang="ts">
import { computed } from 'vue';
import { ChevronDown, Download } from 'lucide-vue-next';
import type { ManagerTenderEvidenceReport, TenderQualificationFact } from '../../client';
import { labels } from './tender-evidence';

const props = defineProps<{
  report: ManagerTenderEvidenceReport;
  unavailable: string[];
  disabled: boolean;
}>();
const emit = defineEmits<{ download: [documentId: string, hash?: string | null] }>();
const groups = computed(() => Object.entries(labels).flatMap(([kind, label]) => {
  const values = new Map<string, TenderQualificationFact[]>();
  for (const fact of props.report.findings) {
    if (fact.kind !== kind || !fact.value.trim() || (!fact.evidence && fact.source !== 'procedure_metadata')) continue;
    const value = fact.value.trim();
    const matches = values.get(value) ?? [];
    values.set(value, [...matches, fact]);
  }
  return values.size ? [{ kind, label: kind === 'estimated_budget' ? 'Бюджет заказчика' : label, values: Array.from(values) }] : [];
}));
const clarify = computed(() => {
  const questions = [];
  if (groups.value.some(group => group.values.some(([, facts]) => facts.some(fact => fact.confidence === 'low'))))
    questions.push('Сверьте с оригиналами сведения с пометкой «Уточнить».');
  if (groups.value.some(group => group.values.length > 1 && ['submission_deadline', 'equipment_count', 'offer_price', 'estimated_budget'].includes(group.kind)))
    questions.push('В документах указаны разные значения. Проверьте, относятся ли они к одному лоту.');
  if (!groups.value.some(group => group.kind === 'submission_method'))
    questions.push('В разобранных файлах способ подачи не найден.');
  return questions;
});
</script>

<template>
  <div class="space-y-2">
    <h3 class="font-semibold">Кратко по ТЗ</h3>
    <p v-if="report.analysis_status === 'local_evidence_only'" class="kitlane-hint">
      ИИ временно недоступен. Показаны требования, найденные в прочитанном тексте.
    </p>
    <p v-else-if="report.analysis_status === 'not_requested'" class="kitlane-hint">Анализ ИИ не проводился.</p>
    <dl v-if="groups.length" aria-label="Требования из документов">
      <div v-for="group in groups" :key="group.kind" class="fact">
        <dt>{{ group.label }}</dt>
        <dd v-for="[value, facts] in group.values" :key="value">
          <details>
            <summary>
              <span>{{ value }} <small v-if="facts.some(fact => fact.confidence === 'low')" class="text-amber-800 dark:text-amber-400">Уточнить</small></span>
              <ChevronDown :size="16" class="shrink-0" aria-hidden="true" />
            </summary>
            <div v-for="({ evidence }, index) in facts" :key="index" class="quote">
              <template v-if="evidence">
                <blockquote class="whitespace-pre-line">{{ evidence.quote }}</blockquote>
                <p class="kitlane-hint">{{ evidence.filename }} · {{ evidence.location || `фрагмент ${evidence.start + 1}–${evidence.end}` }}</p>
                <p v-if="unavailable.includes(evidence.document_id)" class="kitlane-hint">Прежний оригинал недоступен. Цитата сохранена.</p>
                <button v-else type="button" class="kitlane-link kitlane-link--compact" :disabled="disabled"
                  @click="emit('download', evidence.document_id, evidence.document_sha256)">
                  <Download :size="16" aria-hidden="true" /> Скачать оригинал
                </button>
              </template>
              <span v-else class="kitlane-hint">Из карточки закупки на площадке</span>
            </div>
          </details>
        </dd>
      </div>
    </dl>
    <p v-else class="kitlane-hint">Подтверждённые требования пока не найдены.</p>
    <p v-for="question in clarify" :key="question" class="kitlane-hint">{{ question }}</p>
  </div>
</template>

<style scoped>
.fact { display: grid; align-items: baseline; grid-template-columns: minmax(7rem, 24%) minmax(0, 1fr); column-gap: 1rem; border-bottom: 1px solid var(--kitlane-border); }
dt { color: var(--kitlane-muted); font-size: .8125rem; }
dd { grid-column: 2; }
summary { display: flex; align-items: center; justify-content: space-between; gap: .5rem; cursor: pointer; min-height: var(--kitlane-control-size-compact); padding: .375rem 0; }
summary::-webkit-details-marker { display: none; }
summary svg { color: var(--kitlane-accent-text); }
details[open] summary svg { transform: rotate(180deg); }
.quote { margin: .25rem 0 .75rem; border-inline-start: 2px solid var(--kitlane-control-focus); padding-inline-start: .75rem; font-size: .8125rem; }
@container (max-width: 32rem) {
  .fact { display: block; padding-top: .5rem; }
  summary { min-height: 44px; }
}
</style>
