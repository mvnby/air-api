<script setup lang="ts">
import { Download, RefreshCw, RotateCcw } from 'lucide-vue-next';
import { useBankOperations } from '../../composables/useBankOperations';
import MoneyAmount from '../money/MoneyAmount.vue';
import DateTimeField from '../ui/DateTimeField.vue';
import KitlaneActionButton from '../ui/KitlaneActionButton.vue';
import BankExpenseChips from './BankExpenseChips.vue';

const props = defineProps<{ active: boolean; revision: number }>();
const {
  filters, page, pages, result, loading, exporting, error, exportError, rangeError, currencyError,
  categories, saving, categoryErrors, toggleCategory, refresh, reset, exportCsv,
} = useBankOperations(props);

const bankTime = new Intl.DateTimeFormat('ru-BY', {
  timeZone: 'Europe/Minsk', day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit',
});

function operationTime(value: string) {
  // A timestamp without an offset already represents bank-local wall time.
  const local = /^(\d{4})-(\d\d)-(\d\d)[T ](\d\d:\d\d)(?::\d\d(?:\.\d+)?)?$/.exec(value);
  if (local) return `${local[3]}.${local[2]}.${local[1]}, ${local[4]}`;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : bankTime.format(date);
}

// Preserve the server's decimal digits even for totals above Number.MAX_SAFE_INTEGER.
function money(value: string | null, currency: string | null) {
  if (!value || !/^-?\d+(?:\.\d+)?$/.test(value)) return { value: null };
  const [whole, fraction = ''] = value.split('.');
  const grouped = whole!.replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0');
  return { value: Number(value), currency: currency || 'без валюты', formattedValue: `${grouped},${fraction.padEnd(2, '0')}` };
}
</script>

<template>
  <div class="space-y-4">
    <form class="journal-panel grid grid-cols-2 items-start gap-3 p-4 lg:grid-cols-[1fr_1fr_0.85fr_1.15fr]" aria-label="Фильтры журнала" @submit.prevent="refresh(1)">
      <DateTimeField id="bank-start" v-model="filters.dateFrom" class="col-span-2 min-[390px]:col-span-1" type="date" label="С даты" />
      <DateTimeField id="bank-end" v-model="filters.dateTo" class="col-span-2 min-[390px]:col-span-1" type="date" label="По дату включительно" :error="rangeError" />
      <label class="kitlane-field">
        <span class="kitlane-label">Направление</span>
        <select v-model="filters.direction" class="kitlane-control">
          <option value="">Все</option>
          <option value="income">Приход</option>
          <option value="expense">Расход</option>
        </select>
      </label>
      <label class="kitlane-field">
        <span class="kitlane-label">Валюта</span>
        <input
          v-model="filters.currency" class="kitlane-control" type="text" list="bank-currencies" maxlength="3"
          placeholder="Все валюты" autocomplete="off" :aria-invalid="!!currencyError"
          :aria-describedby="currencyError ? 'bank-currency-error' : undefined"
        />
        <datalist id="bank-currencies">
          <option v-for="code in ['BYN', 'USD', 'EUR', 'RUB', 'CNY']" :key="code" :value="code" />
        </datalist>
        <span v-if="currencyError" id="bank-currency-error" class="kitlane-hint" data-state="error">{{ currencyError }}</span>
      </label>
      <label class="kitlane-field col-span-2 lg:col-span-1">
        <span class="kitlane-label">Категория расхода</span>
        <select v-model="filters.category" class="kitlane-control">
          <option value="">Все категории</option>
          <option value="uncategorized">Без категории</option>
          <option v-for="category in categories" :key="category.code" :value="category.code">{{ category.label }}</option>
        </select>
      </label>
      <label class="kitlane-field col-span-2">
        <span class="kitlane-label">Поиск по контрагенту, УНП, счёту, назначению или номеру платежа</span>
        <input v-model="filters.q" type="search" class="kitlane-control" maxlength="200" placeholder="Например, аренда" />
      </label>
      <KitlaneActionButton class="col-span-2 self-end lg:col-span-1" @click="reset">
        <RotateCcw :size="20" aria-hidden="true" />Сбросить фильтры
      </KitlaneActionButton>
    </form>

    <p v-if="loading && !result" role="status" class="flex items-center justify-center gap-2 py-12 text-[var(--kitlane-muted)]">
      <RefreshCw :size="20" aria-hidden="true" class="animate-spin" />Загружаем операции…
    </p>
    <div v-else-if="error" role="alert" class="journal-panel flex flex-wrap items-center justify-between gap-3 p-4">
      <p class="kitlane-hint" data-state="error">{{ error }}</p>
      <KitlaneActionButton @click="refresh()">Повторить</KitlaneActionButton>
    </div>
    <p v-else-if="result && !result.total && filters.category === 'uncategorized'" class="journal-panel p-8 text-center" role="status">
      В этой выборке не осталось расходов без категории.
    </p>
    <p v-else-if="result && !result.total" class="journal-panel p-8 text-center" role="status">
      Операций не найдено. Измените фильтры или проверьте почту и архив.
    </p>
    <template v-else-if="result">
      <div class="grid gap-4" :class="{ 'xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]': result.top_recipients.length }">
        <section class="journal-panel p-4" aria-labelledby="bank-totals">
          <h2 id="bank-totals" class="text-base font-semibold">Итоги по всей выборке</h2>
          <p v-if="result.excluded_count" class="mt-1 text-sm text-amber-800 dark:text-amber-300">
            Исключено из итогов — {{ result.excluded_count }}. Это аннулированные операции и записи с ошибкой разбора.
          </p>
          <p v-if="!result.totals.length" class="mt-2 text-sm text-[var(--kitlane-muted)]">Нет операций для расчёта.</p>
          <div v-for="row in result.totals" :key="JSON.stringify([row.account, row.currency])" class="journal-row">
            <p class="mb-2 break-all text-sm font-medium">{{ row.account || 'Счёт не указан' }} · {{ row.currency }}</p>
            <dl class="flex flex-wrap gap-x-6 gap-y-2 text-sm">
              <div><dt>Приход</dt><dd class="text-emerald-700 dark:text-emerald-300"><MoneyAmount v-bind="money(row.income, row.currency)" /></dd></div>
              <div><dt>Расход</dt><dd><MoneyAmount v-bind="money(row.expense, row.currency)" /></dd></div>
              <div><dt>Разница</dt><dd><MoneyAmount v-bind="money(row.net, row.currency)" /></dd></div>
            </dl>
          </div>
          <section v-if="result.category_totals.length" class="journal-row" aria-labelledby="bank-category-totals">
            <h3 id="bank-category-totals" class="font-semibold">Расходы по категориям</h3>
            <ul class="mt-2 space-y-1.5 text-sm">
              <li v-for="row in result.category_totals" :key="row.currency + ':' + row.category" class="flex flex-wrap justify-between gap-x-3">
                <span>
                  {{ categories.find(option => option.code === row.category)?.label ?? 'Без категории' }}
                  <span class="secondary">· {{ row.count }}</span>
                </span>
                <MoneyAmount class="font-semibold" v-bind="money(row.amount, row.currency)" />
              </li>
            </ul>
          </section>
        </section>

        <section v-if="result.top_recipients.length" class="journal-panel p-4" aria-labelledby="bank-recipients">
          <h2 id="bank-recipients" class="text-base font-semibold">Крупнейшие получатели</h2>
          <ol>
            <li v-for="row in result.top_recipients" :key="JSON.stringify([row.counterparty, row.counterparty_unp, row.currency])" class="journal-row flex flex-wrap items-start justify-between gap-2 text-sm">
              <div>
                <p class="font-medium">{{ row.counterparty }}</p>
                <p class="text-xs text-[var(--kitlane-muted)]">
                  <span v-if="row.counterparty_unp">УНП {{ row.counterparty_unp }} · </span>Операций — {{ row.count }}
                </p>
              </div>
              <MoneyAmount class="font-semibold" v-bind="money(row.amount, row.currency)" />
            </li>
          </ol>
        </section>
      </div>

      <section class="journal-panel" aria-labelledby="bank-entries">
        <header class="flex flex-wrap items-center justify-between gap-3 p-4">
          <div>
            <h2 id="bank-entries" class="font-semibold">Операций за период — {{ result.total }}</h2>
            <p class="kitlane-hint">Дата и время указаны по Минску.</p>
            <p v-if="result.category_totals.length" class="kitlane-hint">
              Выберите категорию под расходом. Повторное нажатие снимет выбор.
            </p>
          </div>
          <KitlaneActionButton :disabled="exporting || !!saving.size || loading" @click="exportCsv">
            <Download :size="20" aria-hidden="true" />{{ exporting ? 'Готовим CSV…' : 'Вся выборка в CSV для Excel' }}
          </KitlaneActionButton>
        </header>
        <p v-if="exportError" role="alert" class="kitlane-hint px-4 pb-3" data-state="error">{{ exportError }}</p>

        <table class="w-full table-fixed text-left text-sm">
          <caption class="sr-only">Журнал банковских операций</caption>
          <thead class="bg-[var(--kitlane-bg)] text-xs text-[var(--kitlane-muted)]">
            <tr>
              <th scope="col" class="w-44">Дата и номер</th>
              <th scope="col" class="w-1/4">Контрагент</th>
              <th scope="col">Назначение и наш счёт</th>
              <th scope="col" class="w-56 text-right">Сумма и направление</th>
            </tr>
          </thead>
          <tbody v-for="item in result.items" :key="item.key">
            <tr class="operation">
              <td>
                <time :datetime="item.occurred_at">{{ operationTime(item.occurred_at) }}</time>
                <p v-if="item.document_number" class="secondary">Платёж № {{ item.document_number }}</p>
                <p v-if="item.direction === 'income' && item.matched_order_id" class="font-medium">Заказ #{{ item.matched_order_id }}</p>
              </td>
              <td>
                <p class="font-semibold">{{ item.counterparty || 'Контрагент не указан' }}</p>
                <p v-if="item.counterparty_unp" class="secondary">УНП {{ item.counterparty_unp }}</p>
                <p v-if="item.counterparty_account" class="secondary">Счёт контрагента {{ item.counterparty_account }}</p>
              </td>
              <td>
                <p class="whitespace-pre-line">{{ item.purpose || 'Назначение не указано' }}</p>
                <p class="secondary">{{ item.account ? 'Наш счёт ' + item.account : 'Наш счёт не указан' }}</p>
                <p v-if="item.status !== 'posted'" class="mt-1 font-medium text-amber-800 dark:text-amber-300">
                  {{ item.status === 'void' ? 'Аннулирована' : 'Ошибка разбора' }} · вне итогов
                  <span v-if="item.parse_error" class="block text-xs">{{ item.parse_error }}</span>
                </p>
              </td>
              <td class="text-right">
                <MoneyAmount class="font-semibold" v-bind="money(item.amount, item.currency)" />
                <p :class="item.direction === 'income' ? 'text-emerald-700 dark:text-emerald-300' : 'text-[var(--kitlane-muted)]'">
                  {{ item.direction === 'income' ? 'Приход' : 'Расход' }}
                </p>
                <p v-if="item.balance_after != null" class="secondary">Остаток <MoneyAmount v-bind="money(item.balance_after, item.currency)" /></p>
              </td>
            </tr>
            <tr v-if="item.direction === 'expense' && item.status === 'posted'" class="categories">
              <td colspan="4">
                <BankExpenseChips
                  :options="categories" :selected="item.expense_category" :saving="saving.get(item.key)"
                  :disabled="exporting" :error="categoryErrors.get(item.key)"
                  :label="'Категория расхода · ' + operationTime(item.occurred_at) + ' · ' + (item.counterparty || item.key)"
                  @toggle="toggleCategory(item, $event)"
                />
              </td>
            </tr>
          </tbody>
        </table>
        <nav v-if="pages > 1" aria-label="Страницы журнала" class="flex flex-wrap items-center justify-center gap-3 border-t border-[var(--kitlane-border)] p-3 text-sm">
          <KitlaneActionButton :disabled="page <= 1 || exporting" @click="refresh(page - 1)">Назад</KitlaneActionButton>
          <span aria-current="page">{{ page }} / {{ pages }}</span>
          <KitlaneActionButton :disabled="page >= pages || exporting" @click="refresh(page + 1)">Вперёд</KitlaneActionButton>
        </nav>
      </section>
    </template>
  </div>
</template>

<style scoped>
.journal-panel {
  min-width: 0;
  background: var(--kitlane-surface);
  border: 1px solid var(--kitlane-border);
  border-radius: var(--kitlane-card-radius);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.journal-row { margin-top: .75rem; }
.journal-row + .journal-row { border-top: 1px solid var(--kitlane-border); padding-top: .75rem; }
dt, .secondary { color: var(--kitlane-muted); font-size: .8125rem; }
dd { font-size: 1.125rem; font-weight: 600; }
th, td { padding: .875rem 1rem; vertical-align: top; }
.operation { border-top: 1px solid var(--kitlane-border); }
.categories td { padding-top: 0; }
@media (max-width: 1199px) {
  thead { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
  table, tbody { display: block; }
  .operation { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: .75rem; padding: 1rem; }
  .operation td { padding: 0; }
  .operation td:nth-child(2), .operation td:nth-child(3) { grid-column: 1/-1; }
  .operation td:last-child { grid-column: 2; grid-row: 1; }
  .categories, .categories td { display: block; }
}
</style>
