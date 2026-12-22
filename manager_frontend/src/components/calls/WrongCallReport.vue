<script setup lang="ts">
import { computed, ref } from 'vue';
import type { CallDriveStatus } from '../../services/call-recordings-api';

const props = defineProps<{ status: CallDriveStatus }>();
type Day = NonNullable<CallDriveStatus['wrong_call_days']>[number];
const days = computed(() => [...(props.status.wrong_call_days ?? [])].sort((a, b) => b.day.localeCompare(a.day)));
const years = computed(() => [...new Set(days.value.map(row => row.day.slice(0, 4)))]);
const chosenYear = ref('');
const year = computed(() => years.value.includes(chosenYear.value) ? chosenYear.value : years.value[0]);
const expandedMonth = ref('');
const monthLabel = new Intl.DateTimeFormat('ru-RU', { month: 'long', timeZone: 'Europe/Minsk' });

function totals(rows: Day[]) {
  const direct = rows.reduce((sum, row) => sum + row.direct, 0);
  const similar = rows.reduce((sum, row) => sum + row.similar, 0);
  return { direct, similar, count: direct + similar };
}
const all = computed(() => totals(days.value));
const annual = computed(() => {
  // The backend already provides Minsk calendar dates, not UTC timestamps.
  const entries = days.value.filter(row => row.day.slice(0, 4) === year.value);
  const groups = new Map<string, Day[]>();
  for (const row of entries) {
    const key = row.day.slice(0, 7);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(row);
  }
  const months = [...groups].map(([key, rows]) => ({
    key, label: monthLabel.format(new Date(key + '-01T00:00:00+03:00')), rows, ...totals(rows),
  }));
  return { months, ...totals(entries) };
});
</script>

<template>
  <details data-testid="wrong-call-report">
    <summary class="cursor-pointer px-4 py-4 sm:px-5">
      <span class="font-semibold">Ошибочные звонки в «Пятый элемент»</span>
      <span class="kitlane-hint mt-1 block">
        Назвали сеть — {{ all.direct }} · Похожие — {{ all.similar }} · {{ status.wrong_calls_enabled ? 'Автоочистка включена' : 'Автоочистка выключена' }}
      </span>
    </summary>
    <div class="space-y-4 border-t border-slate-100 p-4 sm:p-5 dark:border-slate-800">
      <slot />
      <div v-if="all.count" class="space-y-3">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <h2 class="font-semibold">Всего за период наблюдения — {{ all.count }}</h2>
          <label class="flex items-center gap-2">
            <span class="kitlane-label">Год</span>
            <select class="kitlane-control kitlane-control--compact" :value="year" @change="chosenYear = ($event.target as HTMLSelectElement).value; expandedMonth = ''">
              <option v-for="value in years" :key="value" :value="value">{{ value }}</option>
            </select>
          </label>
        </div>
        <p class="kitlane-hint">Учтены и удалённые записи. В похожих разговорах звонивший ошибся номером, но точный адресат неизвестен. Выберите месяц, чтобы увидеть дни со звонками по минскому времени.</p>
        <div class="max-h-96 overflow-auto">
          <table class="w-full text-right text-sm tabular-nums">
            <caption class="sr-only">Ошибочные звонки за {{ year }} год</caption>
            <thead class="sticky top-0 bg-slate-50 text-xs dark:bg-slate-800">
              <tr><th scope="col" class="py-2 text-left">Месяц</th><th scope="col">Назвали сеть</th><th scope="col">Похожие</th><th scope="col">Всего</th></tr>
            </thead>
            <tbody v-for="month in annual.months" :key="month.key" class="border-b border-slate-100 dark:border-slate-800">
              <tr>
                <th scope="row" class="text-left">
                  <button type="button" class="kitlane-link kitlane-link--compact min-h-11 capitalize" :aria-expanded="expandedMonth === month.key" @click="expandedMonth = expandedMonth === month.key ? '' : month.key">
                    {{ month.label }} <span aria-hidden="true">{{ expandedMonth === month.key ? '−' : '+' }}</span>
                  </button>
                </th>
                <td>{{ month.direct }}</td><td>{{ month.similar }}</td><td class="font-semibold">{{ month.count }}</td>
              </tr>
              <template v-if="expandedMonth === month.key">
                <tr v-for="row in month.rows" :key="row.day" class="bg-slate-50 text-xs dark:bg-slate-950/60">
                  <th scope="row" class="py-2 pl-3 text-left font-normal"><time :datetime="row.day">{{ row.day.slice(8) }}.{{ row.day.slice(5, 7) }}</time></th>
                  <td>{{ row.direct }}</td><td>{{ row.similar }}</td><td>{{ row.direct + row.similar }}</td>
                </tr>
              </template>
            </tbody>
            <tfoot class="font-semibold"><tr><th scope="row" class="py-2 text-left">{{ year }}</th><td>{{ annual.direct }}</td><td>{{ annual.similar }}</td><td>{{ annual.count }}</td></tr></tfoot>
          </table>
        </div>
      </div>
      <p v-else class="kitlane-hint">Пока нет ошибочных звонков в статистике.</p>
    </div>
  </details>
</template>
