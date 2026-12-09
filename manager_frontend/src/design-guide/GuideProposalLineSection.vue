<script setup lang="ts">
import { nextTick, reactive } from 'vue'
import { lineErrors } from '../components/orders/order-line-drafts'
import OrderLineEditorActions from '../components/orders/OrderLineEditorActions.vue'
import KitlaneActionButton from '../components/ui/KitlaneActionButton.vue'

const examples = [
  { id: 'product', kind: 'Товар', name: 'Кондиционер 3,5 кВт', quantity: '1', price: '1290' },
  { id: 'service', kind: 'Услуга', name: 'Стандартный монтаж', quantity: '1', price: '350' },
].map(example => reactive({
  ...example, draft: { name: example.name, quantity: example.quantity, price: example.price },
  accepted: { name: example.name, quantity: example.quantity, price: example.price },
  invalid: false, removed: false, adding: false, status: '',
}))
type Example = typeof examples[number]
const fieldId = (line: Example, field: string) => `proposal-${line.id}-${field}`
const isProduct = (line: Example) => line.id === 'product'
const priceHint = (line: Example) => isProduct(line)
  ? 'Введите целое число от 0, без копеек. Например, 1200.'
  : 'Введите сумму от 0: до двух цифр после запятой или точки. Например, 1200,50.'
const validPrice = (line: Example) => {
  const price = line.draft.price.trim().replace(',', '.')
  // Only parse decimal strings from the teaching field; use the actual editor's money validation.
  if (!(isProduct(line) ? /^\d+$/ : /^\d+(?:\.\d{1,2})?$/).test(price)) return false
  return !lineErrors({ quantity: 1, price: Number(price), cost: 0 }, 'Демо', isProduct(line)).price
}
const validQuantity = (value: string) => /^[1-9]\d*$/.test(value)
const invalidField = (line: Example) => !line.draft.name.trim() ? 'name'
  : !validPrice(line) ? 'price'
  : !validQuantity(line.draft.quantity) ? 'quantity' : null
const addLabel = (line: Example) => line.id === 'product' ? 'Добавить товар' : 'Добавить услугу'

async function focus(line: Example, field: string) {
  await nextTick()
  document.getElementById(fieldId(line, field))?.focus()
}

async function startAdd(line: Example) {
  line.draft = { name: '', price: '', quantity: '1' }
  line.invalid = false
  line.adding = true
  line.status = ''
  await focus(line, 'name')
}
async function apply(line: Example) {
  const invalid = invalidField(line)
  line.invalid = invalid !== null
  if (invalid) {
    line.status = ''
    await focus(line, invalid)
    return
  }
  const added = line.adding
  line.accepted = { ...line.draft, name: line.draft.name.trim(), price: line.draft.price.trim() }
  line.adding = false
  line.removed = false
  line.status = added ? 'Строка добавлена в пример. В заказ ничего не записано.'
    : 'Применено в примере. В заказ ничего не записано.'
}

async function cancel(line: Example) {
  if (line.adding) {
    line.adding = false
    line.invalid = false
    line.status = 'Добавление отменено. Строки в примере нет.'
    await focus(line, 'add')
    return
  }
  line.draft = { ...line.accepted }
  line.invalid = false
  line.status = 'Черновые изменения отменены.'
}

async function remove(line: Example) {
  line.removed = true
  line.status = 'Строка убрана из примера. Каталог и заказы не изменились.'
  await focus(line, 'add')
}

async function reset(line: Example) {
  const wasRemoved = line.removed
  line.draft = { name: line.name, quantity: line.quantity, price: line.price }
  line.accepted = { ...line.draft }
  line.invalid = false
  line.removed = false
  line.adding = false
  line.status = 'Пример сброшен.'
  if (wasRemoved) await focus(line, 'name')
}
</script>

<template>
  <section class="proposal-guide" aria-labelledby="proposal-line">
    <header>
      <span>06 / КОМПОЗИЦИЯ</span>
      <h2 id="proposal-line">Строка предложения</h2>
      <p>Поля с общими стилями и один блок действий для товара и услуги. Блок <code>OrderLineEditorActions</code> используется в обоих редакторах предложения. Здесь он показан в потоке формы, без мобильного закрепления. Чтобы попробовать добавление, сперва уберите любую тестовую строку.</p>
    </header>
    <div class="examples">
      <article v-for="line in examples" :key="line.id" :aria-labelledby="fieldId(line, 'heading')" class="example">
        <h3 :id="fieldId(line, 'heading')">{{ line.kind }}</h3>
        <form v-if="!line.removed || line.adding" novalidate @submit.prevent="apply(line)">
          <div class="fields">
            <div class="kitlane-field kitlane-field--compact">
              <label class="kitlane-label" :for="fieldId(line, 'name')">Наименование</label>
              <input :id="fieldId(line, 'name')" v-model="line.draft.name" class="kitlane-control kitlane-control--compact" type="text" required
                :aria-invalid="line.invalid && !line.draft.name.trim() ? 'true' : undefined"
                :aria-describedby="line.invalid && !line.draft.name.trim() ? fieldId(line, 'name-error') : undefined">
              <p v-if="line.invalid && !line.draft.name.trim()" :id="fieldId(line, 'name-error')" class="kitlane-hint" data-state="error">Введите название строки.</p>
            </div>
            <div class="kitlane-field kitlane-field--compact">
              <label class="kitlane-label" :for="fieldId(line, 'price')">Цена, BYN</label>
              <input :id="fieldId(line, 'price')" v-model="line.draft.price" class="kitlane-control kitlane-control--compact" type="text" :inputmode="isProduct(line) ? 'numeric' : 'decimal'" required
                :aria-invalid="line.invalid && !validPrice(line) ? 'true' : undefined"
                :aria-describedby="fieldId(line, 'price-hint')">
              <p :id="fieldId(line, 'price-hint')" class="kitlane-hint" :data-state="line.invalid && !validPrice(line) ? 'error' : undefined">{{ priceHint(line) }}</p>
            </div>
            <div class="kitlane-field kitlane-field--compact">
              <label class="kitlane-label" :for="fieldId(line, 'quantity')">Количество</label>
              <input :id="fieldId(line, 'quantity')" v-model="line.draft.quantity" class="kitlane-control kitlane-control--compact" type="text" inputmode="numeric" required
                :aria-invalid="line.invalid && !validQuantity(line.draft.quantity) ? 'true' : undefined"
                :aria-describedby="fieldId(line, 'quantity-hint')">
              <p :id="fieldId(line, 'quantity-hint')" class="kitlane-hint" :data-state="line.invalid && !validQuantity(line.draft.quantity) ? 'error' : undefined">Введите целое число от 1.</p>
            </div>
          </div>
          <OrderLineEditorActions in-flow :add="line.adding" :commit-label="line.adding ? addLabel(line) : 'Применить'"
            :remove-label="line.adding ? undefined : `Удалить строку: ${line.kind.toLowerCase()}`"
            @commit="apply(line)" @cancel="cancel(line)" @remove="remove(line)" />
        </form>
        <div class="result">
          <p v-if="!line.removed">Результат примера: <strong>{{ line.accepted.name }}, {{ line.accepted.quantity }} шт. · {{ line.accepted.price }} BYN за шт.</strong></p>
          <KitlaneActionButton v-if="line.removed && !line.adding" :id="fieldId(line, 'add')" density="compact" @click="startAdd(line)">{{ addLabel(line) }}</KitlaneActionButton>
          <p role="status">{{ line.status }}</p>
          <KitlaneActionButton :id="fieldId(line, 'reset')" density="compact" @click="reset(line)">Сбросить пример</KitlaneActionButton>
        </div>
      </article>
    </div>
    <p class="note">Цена условная: здесь нет расчёта стоимости, сохранения заказа или удаления товара из каталога. Обновление страницы вернёт исходные данные.</p>
  </section>
</template>

<style scoped>
.proposal-guide { margin: 1.6rem 0; }
header { margin-bottom: 0.75rem; }
header > span { color: var(--kitlane-accent-text); font-size: 0.75rem; font-weight: 750; letter-spacing: 0.08em; }
h2 { font-size: clamp(1.25rem, 3vw, 1.65rem); font-weight: 740; line-height: 1.2; }
header p, .note { margin-top: 0.5rem; color: var(--kitlane-muted); font-size: 0.85rem; overflow-wrap: anywhere; }
.examples { display: grid; gap: 0.75rem; align-items: start; }
@media (min-width: 760px) { .examples { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.example { min-width: 0; border: 1px solid var(--kitlane-border); border-radius: var(--kitlane-card-radius); background: var(--kitlane-surface); }
h3 { padding: 0.75rem 0.75rem 0; font-weight: 700; }
.fields, .result { display: grid; gap: 0.5rem; padding: 0.75rem; }
.result { justify-items: start; overflow-wrap: anywhere; }
.result > p { font-size: 0.875rem; }
.result > [role="status"]:empty { position: absolute; }
</style>
