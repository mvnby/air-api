<script setup lang="ts">
import { ref } from 'vue'
import type { OrderProposalResponse } from '../client'
import OrderProposalToolbar from '../components/orders/OrderProposalToolbar.vue'
import KitlaneActionButton from '../components/ui/KitlaneActionButton.vue'

const initial = (): OrderProposalResponse[] => [
  { id: 1, order_id: 0, name: 'Основной вариант для демонстрационного помещения', status: 'draft', is_selected: true, total_amount: 1290,
    product_lines: [{ id: 1, product_title: 'Демонстрационный кондиционер', quantity: 1, price: 1290, is_installation_included: false, installation_price: 0, line_total: 1290 }] },
  { id: 2, order_id: 0, name: 'Альтернативный вариант', status: 'draft', is_selected: false, total_amount: 0 },
]
const exampleVersion = ref(0)
const proposals = ref(initial())
const activeId = ref(1)
const loading = ref(false)
const message = ref('Все действия работают только с синтетическими данными этого примера.')
const active = () => proposals.value.find(item => item.id === activeId.value)!
function status(value: string) {
  active().status = value
  message.value = `Статус примера: ${value}. Заказы не изменились.`
}
function select(proposal: OrderProposalResponse) {
  proposals.value.forEach(item => { item.is_selected = item.id === proposal.id })
  message.value = 'Активный вариант выбран только в примере.'
}
function create(copy = false) {
  const id = Math.max(0, ...proposals.value.map(item => item.id)) + 1
  proposals.value.push(copy ? { ...active(), id, name: `${active().name} — копия`, is_selected: false, status: 'draft' }
    : { id, order_id: 0, name: 'Новый демонстрационный вариант', status: 'draft', is_selected: false, total_amount: 0 })
  activeId.value = id
  message.value = copy ? 'Создана копия в примере. Исходный вариант сохранён.' : 'Добавлен пустой вариант в примере.'
}
function archive() {
  proposals.value = proposals.value.filter(item => item.id !== activeId.value)
  activeId.value = proposals.value[0]!.id
  message.value = 'Вариант убран из демонстрационного списка. Реальный архив не изменился.'
}
function reset() {
  exampleVersion.value += 1
  proposals.value = initial()
  activeId.value = 1
  loading.value = false
  message.value = 'Пример сброшен.'
}
</script>

<template>
  <section class="proposal-actions-guide" aria-labelledby="proposal-actions">
    <header>
      <span>07 / КОМПОЗИЦИЯ</span>
      <h2 id="proposal-actions">Действия предложения</h2>
      <p>Настоящий <code>OrderProposalToolbar</code> из заказа: выбор варианта, основное действие, дополнительные действия и ответ клиента. Все кнопки действий используют <code>KitlaneActionButton</code>. В раскрытом списке оформление <code>appearance="plain"</code> убирает рамку, сохраняя общие focus, hover и размеры.</p>
    </header>
    <div class="example">
      <OrderProposalToolbar :key="exampleVersion" :proposals="proposals" :active-proposal-id="activeId" :loading="loading"
        @open="activeId = $event.id" @select="select" @create="create()" @duplicate="create(true)"
        @rename="active().name = 'Переименованный демонстрационный вариант'; message = 'Название изменено только в примере.'"
        @archive="archive" @change-status="status" @send="message = 'В заказе откроется раздел документов. В примере переход не выполняется.'" />
      <p role="status">{{ message }}</p>
    </div>
    <div class="example-controls">
      <label><input v-model="loading" type="checkbox"> Показать состояние загрузки</label>
      <KitlaneActionButton density="compact" @click="reset">Сбросить пример панели</KitlaneActionButton>
    </div>
    <p class="note">Пройдите «Завершить подготовку» → в дополнительных действиях «Отметить отправленным» → «Зафиксировать ответ». «Перейти к документам» в заказе открывает раздел документов; здесь выводится пояснение. Архив — отдельное действие, не удаление. «Отклонено» сохраняет нейтральную кнопку с предупреждающим текстом. Tab проходит по нативным кнопкам; Enter и пробел активируют их, Escape закрывает раскрытые действия и возвращает фокус на «Действия с предложением». Смена варианта, статуса или включение загрузки закрывают раскрытые действия; сброс возвращает весь пример к исходному состоянию. На desktop компактные кнопки имеют минимум 36 px, на touch — 44 px.</p>
  </section>
</template>

<style scoped>
.proposal-actions-guide { margin: 1.6rem 0; }
header { margin-bottom: 0.75rem; }
header > span { color: var(--kitlane-accent-text); font-size: 0.75rem; font-weight: 750; letter-spacing: 0.08em; }
h2 { font-size: clamp(1.25rem, 3vw, 1.65rem); font-weight: 740; line-height: 1.2; }
header p, .note { margin-top: 0.5rem; color: var(--kitlane-muted); font-size: 0.85rem; overflow-wrap: anywhere; }
.example { min-width: 0; padding: 0.75rem; border: 1px solid var(--kitlane-border); border-radius: var(--kitlane-card-radius); background: var(--kitlane-surface); }
.example > p { margin-top: 0.75rem; font-size: 0.875rem; }
.example-controls { display: flex; flex-wrap: wrap; align-items: center; gap: 0.75rem; margin-top: 0.75rem; }
.example-controls label { display: flex; align-items: center; gap: 0.5rem; min-height: var(--kitlane-control-size); }
</style>
