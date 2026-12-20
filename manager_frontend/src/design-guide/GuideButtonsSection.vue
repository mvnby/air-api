<script setup lang="ts">
import { ArrowRight, Check, Pencil, Plus, Trash2 } from 'lucide-vue-next'
import { onMounted, onUnmounted, ref } from 'vue'
import type { DashboardView } from '../api'
import OrdersViewToggle from '../components/orders/OrdersViewToggle.vue'
import KitlaneActionButton from '../components/ui/KitlaneActionButton.vue'

const orderView = ref<DashboardView>('kanban')
const sampleOrders = [
  { id: 1, stage: 'Переговоры' },
  { id: 2, stage: 'Работы' },
]

const densities = [
  { id: 'normal', label: 'Обычная', use: 'В отдельной форме или диалоге.' },
  { id: 'compact', label: 'Компактная', use: 'В панели, таблице или повторяющейся строке.' },
] as const
const comparison = ref<HTMLElement | null>(null)
const dimensions = ref<Record<string, string>>({})
const lastAction = ref<{ id: string; label: string }>()

function demonstrate(id: string, label: string) {
  lastAction.value = { id, label }
}
let observer: ResizeObserver | undefined

function measure() {
  const values: Record<string, string> = {}
  comparison.value?.querySelectorAll<HTMLButtonElement>('button[data-guide-size]').forEach((button) => {
    const key = button.dataset.guideSize
    if (!key) return
    const { width, height } = button.getBoundingClientRect()
    if (width > 0 && height > 0) values[key] = Math.round(width) + ' × ' + Math.round(height) + ' px'
  })
  dimensions.value = values
}

onMounted(() => {
  measure()
  if (typeof ResizeObserver === 'undefined') return
  observer = new ResizeObserver(measure)
  comparison.value?.querySelectorAll('button[data-guide-size]').forEach((button) => observer?.observe(button))
})
onUnmounted(() => observer?.disconnect())
</script>

<template>
  <section class="buttons-section" aria-labelledby="actions">
    <header class="buttons-heading">
      <span>01 / ДЕЙСТВИЯ</span>
      <h2 id="actions">Кнопки</h2>
      <p>Плотность, назначение и состояние выбираются отдельно. Примеры не меняют данные.</p>
    </header>

    <div class="buttons-panel">
      <h3>1. Плотность: сравните один и тот же текст</h3>
      <div ref="comparison" class="button-comparison">
        <div v-for="example in densities" :key="example.id" class="button-example">
          <h4>{{ example.label }}</h4>
          <div class="button-measure">
            <KitlaneActionButton :density="example.id" variant="primary" :data-guide-size="example.id" @click="demonstrate(example.id, 'Готово')">Готово</KitlaneActionButton>
          </div>
          <p class="button-dimension" :data-guide-dimension="example.id">{{ dimensions[example.id] || '…' }}</p>
          <p>{{ example.use }}</p>
          <p v-if="lastAction?.id === example.id" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
        </div>
      </div>
      <p>Рамка показывает границу самой кнопки, подпись показывает её текущую ширину × высоту в CSS-пикселях. На широком экране с точным основным указателем минимумы 44 и 36 px; при ширине до 1023 px или грубом основном указателе обе не ниже 44 px. Там компактность остаётся за счёт горизонтальных отступов, а не уменьшения высоты.</p>
    </div>

    <div class="buttons-panel">
      <h3>2. Назначение определяет оформление</h3>
      <ul class="button-examples">
        <li class="button-example">
          <KitlaneActionButton variant="primary" density="compact" @click="demonstrate('primary', 'Сохранить')">Сохранить</KitlaneActionButton>
          <p v-if="lastAction?.id === 'primary'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Основная · заливка</h4>
          <p>Главное действие группы. Например, завершить редактирование.</p>
        </li>
        <li class="button-example">
          <KitlaneActionButton density="compact" @click="demonstrate('neutral', 'Отмена')">Отмена</KitlaneActionButton>
          <p v-if="lastAction?.id === 'neutral'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Нейтральная · рамка</h4>
          <p>Второстепенное действие. Цвет поверхности, а не прозрачный фон.</p>
        </li>
        <li class="button-example">
          <KitlaneActionButton variant="danger" density="compact" @click="demonstrate('danger', 'Удалить')"><Trash2 :size="16" aria-hidden="true" focusable="false" />Удалить</KitlaneActionButton>
          <p v-if="lastAction?.id === 'danger'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Опасная · рамка</h4>
          <p>Необратимое удаление. Перенос в архив не называют удалением.</p>
        </li>
        <li class="button-example">
          <button type="button" class="kitlane-link kitlane-link--compact" @click="demonstrate('link', 'Раскрыть пояснение')">Раскрыть пояснение</button>
          <p v-if="lastAction?.id === 'link'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Действие-ссылка · без заливки и рамки</h4>
          <p>Уже используется в «Подборе». Это отдельный шаблон, не вариант KitlaneActionButton; главное действие так не оформляем.</p>
        </li>
      </ul>
      <p>Прозрачная кнопка с иконкой без рамки пока не является вариантом общего компонента. Здесь не предлагаем её как стандарт.</p>
      <p><strong>Где уже используется KitlaneActionButton:</strong> в фильтрах заказов для открытия, очистки поиска, сброса и закрытия. Само поле поиска и массовые действия остаются отдельными.</p>
    </div>

    <div class="buttons-panel">
      <h3>3. Текст и иконка</h3>
      <ul class="button-examples">
        <li class="button-example">
          <KitlaneActionButton density="compact" @click="demonstrate('text', 'Отмена')">Отмена</KitlaneActionButton>
          <p v-if="lastAction?.id === 'text'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Только текст</h4>
          <p>Там, где слово и так понятно.</p>
        </li>
        <li class="button-example">
          <KitlaneActionButton variant="primary" density="compact" @click="demonstrate('leading', 'Добавить товар')"><Plus :size="16" aria-hidden="true" focusable="false" />Добавить товар</KitlaneActionButton>
          <p v-if="lastAction?.id === 'leading'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Иконка слева</h4>
          <p>Знак усиливает смысл действия.</p>
        </li>
        <li class="button-example">
          <KitlaneActionButton density="compact" @click="demonstrate('trailing', 'К документам')">К документам<ArrowRight :size="16" aria-hidden="true" focusable="false" /></KitlaneActionButton>
          <p v-if="lastAction?.id === 'trailing'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Иконка справа</h4>
          <p>Стрелка показывает следующий шаг; подпись говорит, куда.</p>
        </li>
        <li class="button-example">
          <KitlaneActionButton density="compact" class="aspect-square" aria-label="Редактировать позицию № 2" @click="demonstrate('icon-only', 'Редактировать позицию № 2')"><Pencil :size="20" aria-hidden="true" focusable="false" /></KitlaneActionButton>
          <p v-if="lastAction?.id === 'icon-only'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Только иконка</h4>
          <p>В плотной строке. Доступное имя называет действие и объект.</p>
        </li>
      </ul>
    </div>

    <div class="buttons-panel">
      <h3>4. Состояние не меняет назначение</h3>
      <ul class="button-examples">
        <li class="button-example">
          <KitlaneActionButton density="compact" variant="primary" @click="demonstrate('default', 'Применить')"><Check :size="16" aria-hidden="true" focusable="false" />Применить</KitlaneActionButton>
          <p v-if="lastAction?.id === 'default'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Доступна</h4>
          <p>Обычное состояние до взаимодействия.</p>
        </li>
        <li class="button-example">
          <KitlaneActionButton density="compact" variant="primary" data-guide-focus @click="demonstrate('focus', 'Применить')"><Check :size="16" aria-hidden="true" focusable="false" />Применить</KitlaneActionButton>
          <p v-if="lastAction?.id === 'focus'" class="button-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          <h4>Фокус</h4>
          <p>Перейдите на эту кнопку через Tab: появится реальное кольцо фокуса. Enter или Пробел активируют кнопку.</p>
        </li>
        <li class="button-example">
          <KitlaneActionButton density="compact" variant="primary" disabled aria-describedby="guide-disabled-action-reason"><Check :size="16" aria-hidden="true" focusable="false" />Применить</KitlaneActionButton>
          <h4>Недоступна</h4>
          <p id="guide-disabled-action-reason">Пока нечего применять. Причина видна рядом; кнопка пропускается при Tab.</p>
        </li>
      </ul>
      <p role="status" class="sr-only">{{ lastAction ? 'Нажата кнопка: ' + lastAction.label + '. Тестовые данные не сохраняются.' : '' }}</p>
      <a class="kitlane-link" href="#selection">К примеру строки предложения</a>
    </div>

    <div id="order-view" class="buttons-panel">
      <h3>5. Переключение вида заказов</h3>
      <p>В «Заказах» откройте «Поиск и фильтры». Здесь тот же переключатель меняет вид двух демонстрационных заказов.</p>
      <OrdersViewToggle v-model="orderView" />
      <div v-if="orderView === 'kanban'" class="grid grid-cols-2 gap-2">
        <div v-for="order in sampleOrders" :key="order.id" class="button-example">
          <h4>{{ order.stage }}</h4>
          <span class="text-sm">Заказ № {{ order.id }}</span>
        </div>
      </div>
      <table v-else class="text-left text-sm" aria-label="Пример заказов">
        <thead><tr><th>Заказ</th><th>Этап</th></tr></thead>
        <tbody>
          <tr v-for="order in sampleOrders" :key="order.id">
            <td>№ {{ order.id }}</td><td>{{ order.stage }}</td>
          </tr>
        </tbody>
      </table>
      <p>Галочка и заливка показывают выбранный вид. У этой кнопки <code>aria-pressed="true"</code>. Перемещайтесь между кнопками клавишей Tab. Нажмите Enter или пробел, чтобы сменить вид.</p>
      <p>Вкладки переключают колонки мобильного канбана. Ссылка открывает другой заказ.</p>
    </div>
  </section>
</template>

<style scoped>
.buttons-section { display: grid; gap: 0.75rem; margin-block: 1.6rem; }
.buttons-heading > span { color: var(--kitlane-accent-text); font-size: 0.75rem; font-weight: 750; letter-spacing: 0.08em; }
h2 { font-size: clamp(1.25rem, 3vw, 1.65rem); font-weight: 740; line-height: 1.2; }
h3 { font-weight: 720; font-size: 1rem; }
h4 { font-weight: 680; font-size: 0.875rem; }
p { color: var(--kitlane-muted); font-size: 0.8125rem; }
.buttons-heading p { margin-top: 0.35rem; }
.buttons-panel { display: grid; gap: 0.75rem; min-width: 0; padding: 1rem; border: 1px solid var(--kitlane-border); border-radius: var(--kitlane-card-radius); background: var(--kitlane-surface); }
.button-comparison { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.625rem; }
.button-examples { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12.5rem), 1fr)); gap: 0.625rem; }
.button-example { display: grid; justify-items: start; align-content: start; gap: 0.375rem; min-width: 0; padding: 0.625rem; border-radius: var(--kitlane-control-radius); background: var(--kitlane-bg); overflow-wrap: anywhere; }
.button-measure { max-width: 100%; }
.button-dimension { color: var(--kitlane-accent-text); font-variant-numeric: tabular-nums; font-weight: 650; }
.button-feedback { color: var(--kitlane-control-success); font-weight: 650; }
</style>
