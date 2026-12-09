<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

const densities = [
  { id: 'normal', label: 'Обычное', use: 'В отдельной форме или на первом шаге.' },
  { id: 'compact', label: 'Компактное', use: 'В строках, карточках и таблицах.' },
] as const
const comparison = ref<HTMLElement | null>(null)
const sizing = ref<Record<string, { height: string; font: string; inset: string; gap: string }>>({})
const demoPrice = ref('-10')
const priceValid = computed(() => {
  const value = demoPrice.value.trim()
  const number = Number(value.replace(',', '.'))
  return /^\d+(?:[.,]\d+)?$/.test(value) && Number.isFinite(number) && number > 0
})
let observer: ResizeObserver | undefined

function measure() {
  const values: typeof sizing.value = {}
  comparison.value?.querySelectorAll<HTMLInputElement>('input[data-guide-field-size]').forEach((input) => {
    const key = input.dataset.guideFieldSize
    const row = input.closest('.kitlane-field')
    const { height } = input.getBoundingClientRect()
    if (!key || !row || height <= 0) return
    const inputStyle = getComputedStyle(input)
    values[key] = {
      height: height.toFixed(0),
      font: parseFloat(inputStyle.fontSize).toString(),
      inset: parseFloat(inputStyle.paddingLeft).toString(),
      gap: parseFloat(getComputedStyle(row).rowGap).toLocaleString('ru-RU'),
    }
  })
  sizing.value = values
}

onMounted(() => {
  measure()
  if (typeof ResizeObserver === 'undefined') return
  observer = new ResizeObserver(measure)
  comparison.value?.querySelectorAll('input[data-guide-field-size]').forEach((input) => observer?.observe(input))
})
onUnmounted(() => observer?.disconnect())
</script>

<template>
  <section class="fields-section" aria-labelledby="density">
    <header>
      <span>02 / ПОЛЯ</span>
      <h2 id="density">Поля ввода</h2>
      <p>Один контрол, два размера. Подпись и подсказка остаются рядом, но не становятся частью самого поля.</p>
    </header>

    <div class="fields-panel">
      <h3>1. Сравните одинаковые поля</h3>
      <div ref="comparison" class="field-comparison">
        <article v-for="example in densities" :key="example.id" class="field-card">
          <h4>{{ example.label }}</h4>
          <div class="kitlane-field field-structure" :class="{ 'kitlane-field--compact': example.id === 'compact' }">
            <label class="kitlane-label" :for="'title-' + example.id">Позиция</label>
            <input :id="'title-' + example.id" type="text" value="Зал" class="kitlane-control" :class="{ 'kitlane-control--compact': example.id === 'compact' }" :data-guide-field-size="example.id" :aria-describedby="'hint-title-' + example.id" />
            <p :id="'hint-title-' + example.id" class="kitlane-hint">Название для документа.</p>
          </div>
          <dl v-if="sizing[example.id]" class="field-metrics" :data-guide-field-dimension="example.id">
            <div><dt>Высота поля</dt><dd>{{ sizing[example.id]?.height }} px</dd></div>
            <div><dt>Шрифт ввода</dt><dd>{{ sizing[example.id]?.font }} px</dd></div>
            <div><dt>Отступ сбоку</dt><dd>{{ sizing[example.id]?.inset }} px</dd></div>
            <div><dt>Шаг в группе</dt><dd>{{ sizing[example.id]?.gap }} px</dd></div>
          </dl>
          <p>{{ example.use }}</p>
        </article>
      </div>
      <p>Пунктир обводит группу «подпись → поле → подсказка». Цифры показывают текущие размеры. На широком экране с точным основным указателем минимумы 44 и 36 px. При ширине до 1023 px или грубом основном указателе обе плотности сохраняют минимум 44 px и шрифт ввода 16 px. У компактного поля остаются меньше отступы и промежутки в группе; многострочное поле может быть выше.</p>
      <p>На телефоне экономим место всей строкой: не показываем необязательное пояснение, пока оно не понадобится. <a class="kitlane-link" href="#selection">Попробуйте на реальной строке из «Подбора».</a></p>
    </div>

    <div class="fields-panel">
      <h3>2. Выберите контрол под данные</h3>
      <div class="field-examples">
        <div class="kitlane-field field-card">
          <label class="kitlane-label" for="guide-field-quantity">Количество, шт.</label>
          <input id="guide-field-quantity" type="number" inputmode="numeric" min="1" value="2" class="kitlane-control" aria-describedby="hint-field-quantity" />
          <p id="hint-field-quantity" class="kitlane-hint">Счётчик от 1: как в количестве товара в «Предложении». Здесь демонстрационный пример.</p>
        </div>
        <div class="kitlane-field field-card">
          <label class="kitlane-label" for="type-normal">Тип позиции</label>
          <select id="type-normal" class="kitlane-control" aria-describedby="hint-field-type"><option>Товар</option><option>Услуга</option></select>
          <p id="hint-field-type" class="kitlane-hint">Выбор из небольшого заранее известного списка.</p>
        </div>
        <div class="kitlane-field field-card">
          <label class="kitlane-label" for="note-normal">Пояснение</label>
          <textarea id="note-normal" class="kitlane-control" rows="2" placeholder="Например, доставка включена" aria-describedby="hint-field-note" />
          <p id="hint-field-note" class="kitlane-hint">Для нескольких строк. Подпись видна и после ввода.</p>
        </div>
      </div>
      <p>Цена в «Подборе» использует текстовый ввод с десятичной клавиатурой (<code>type="text"</code>, <code>inputmode="decimal"</code>): <a class="kitlane-link" href="#selection">рабочий компонент на пробных данных</a>. Это не правило для всех полей цены в Manager.</p>
    </div>
  </section>

  <section class="fields-section" aria-labelledby="states">
    <header>
      <span>03 / СОСТОЯНИЯ</span>
      <h2 id="states">Подсказка отвечает на вопрос «что дальше?»</h2>
      <p>Перейдите по Tab из обычного поля в поле с ошибкой, чтобы увидеть кольцо фокуса. Недоступное поле пропускается.</p>
    </header>
    <div class="fields-panel field-examples">
      <div class="kitlane-field field-card">
        <label class="kitlane-label" for="state-normal">Наименование</label>
        <input id="state-normal" type="text" class="kitlane-control" aria-describedby="hint-normal" />
        <p id="hint-normal" class="kitlane-hint">Укажите внутреннее название.</p>
      </div>
      <div class="kitlane-field field-card">
        <label class="kitlane-label" for="state-error">Цена, BYN</label>
        <input id="state-error" v-model="demoPrice" type="text" inputmode="decimal" class="kitlane-control" :aria-invalid="priceValid ? undefined : 'true'" :data-state="priceValid ? 'success' : 'error'" aria-describedby="hint-error" />
        <p id="hint-error" class="kitlane-hint" :data-state="priceValid ? 'success' : 'error'" aria-live="polite">{{ priceValid ? 'Цена прошла проверку.' : 'Введите цену больше нуля.' }}</p>
      </div>
      <div class="kitlane-field field-card">
        <label class="kitlane-label" for="state-success">Проверено</label>
        <input id="state-success" type="text" value="1290" class="kitlane-control" data-state="success" aria-describedby="hint-success" readonly />
        <p id="hint-success" class="kitlane-hint" data-state="success">Цена прошла проверку. В этом примере результат только для чтения.</p>
      </div>
      <div class="kitlane-field field-card">
        <label class="kitlane-label" for="state-disabled">Недоступно</label>
        <input id="state-disabled" type="text" value="Базовый тариф" class="kitlane-control" aria-describedby="hint-disabled" disabled />
        <p id="hint-disabled" class="kitlane-hint">Тариф нельзя менять после выпуска счёта.</p>
      </div>
      <p class="fields-full">Ошибка остаётся под полем и объясняет, как исправить ввод. В примере цена проверяется только на положительное число; рабочие условия продажи не меняются.</p>
    </div>
  </section>
</template>

<style scoped>
.fields-section { display: grid; gap: 0.75rem; margin-block: 1.6rem; }
.fields-section header > span { color: var(--kitlane-accent-text); font-size: 0.75rem; font-weight: 750; letter-spacing: 0.08em; }
h2 { font-size: clamp(1.25rem, 3vw, 1.65rem); font-weight: 740; line-height: 1.2; }
h3 { font-weight: 720; font-size: 1rem; }
h4 { font-weight: 680; font-size: 0.875rem; }
p { color: var(--kitlane-muted); font-size: 0.8125rem; }
.fields-section header p { margin-top: 0.35rem; }
.fields-panel { display: grid; gap: 0.75rem; min-width: 0; padding: 1rem; border: 1px solid var(--kitlane-border); border-radius: var(--kitlane-card-radius); background: var(--kitlane-surface); }
.field-comparison { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.625rem; }
.field-examples { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); gap: 0.625rem; }
.field-card { align-content: start; min-width: 0; padding: 0.625rem; border-radius: var(--kitlane-control-radius); background: var(--kitlane-bg); overflow-wrap: anywhere; }
.field-comparison .field-card { display: grid; gap: 0.5rem; }
.field-structure { padding: 0.375rem; border: 1px dashed var(--kitlane-control-border); border-radius: var(--kitlane-control-radius); }
.field-metrics { display: grid; gap: 0.25rem; font-size: 0.75rem; }
.field-metrics > div { display: flex; flex-wrap: wrap; gap: 0.125rem 0.5rem; align-items: baseline; justify-content: space-between; }
.field-metrics dt { color: var(--kitlane-muted); }
.field-metrics dd { color: var(--kitlane-accent-text); font-variant-numeric: tabular-nums; font-weight: 650; white-space: nowrap; }
.fields-full { grid-column: 1 / -1; }
</style>
