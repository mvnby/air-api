<script setup lang="ts">
import { Archive, Check, Copy, MoreHorizontal, Pencil, Plus, Trash2 } from 'lucide-vue-next'
import { nextTick, ref } from 'vue'
import KitlaneActionButton from '../components/ui/KitlaneActionButton.vue'

const routine = [
  { icon: Plus, name: 'Plus', label: 'Добавить позицию', effect: 'В примере появилась новая строка.' },
  { icon: Pencil, name: 'Pencil', label: 'Редактировать позицию', effect: 'В примере открыт редактор существующей строки.' },
  { icon: Check, name: 'Check', label: 'Применить изменения', effect: 'В примере подтверждены изменения строки.' },
] as const

const routineEffect = ref('')
const draftCopies = ref(0)
const copyValue = ref('')
const contact = { address: 'ул. Демонстрационная, 1', phone: '+375 00 000-00-00' }
const inCollection = ref(true)
const inProposal = ref(true)
const inActive = ref(true)
const actionsOpen = ref(false)
const disclosureEffect = ref('')
const disclosureButton = ref<InstanceType<typeof KitlaneActionButton> | null>(null)

async function closeActions() {
  actionsOpen.value = false
  await nextTick()
  disclosureButton.value?.focus({ preventScroll: true })
}

function toggleActions() {
  if (actionsOpen.value) void closeActions()
  else actionsOpen.value = true
}

function onEscape(event: KeyboardEvent) {
  if (!actionsOpen.value) return
  event.preventDefault()
  event.stopPropagation()
  void closeActions()
}

function runDisclosureExample(action: 'copy' | 'archive') {
  if (action === 'copy') {
    disclosureEffect.value = 'Пример: создан новый вариант. Исходный сохранён.'
  } else {
    disclosureEffect.value = 'Пример: вариант перемещён в архив, запись сохранена.'
  }
  void closeActions()
}
</script>

<template>
  <section class="icons-section" aria-labelledby="icons">
    <header>
      <span>04 / ИКОНКИ</span>
      <h2 id="icons">Иконки: называем действие и результат</h2>
      <p>Один символ может работать с разными объектами. Подпись отвечает: «Что делаем и с чем?», а обратная связь показывает, что изменилось. Все действия ниже демонстрационные.</p>
    </header>

    <div class="icons-panel">
      <h3>1. Один Copy, два разных результата</h3>
      <div class="icons-grid icons-grid--pair">
        <article class="icon-card" aria-labelledby="guide-icon-variant">
          <h4 id="guide-icon-variant">Предложение · новый вариант</h4>
          <KitlaneActionButton density="compact" @click="draftCopies += 1"><Copy :size="16" aria-hidden="true" focusable="false" />Создать копию варианта</KitlaneActionButton>
          <p>В «Предложении» это новый отдельный вариант. Исходный остаётся на месте, буфер не используется.</p>
          <p class="icon-feedback" aria-live="polite">{{ draftCopies ? 'Исходный вариант сохранён. Новых тестовых вариантов: ' + draftCopies + '.' : 'В примере пока один исходный вариант.' }}</p>
        </article>
        <article class="icon-card" aria-labelledby="guide-icon-contact">
          <h4 id="guide-icon-contact">Заявка · адрес и телефон</h4>
          <ul class="icon-contact-list">
            <li><span>Скопировать адрес</span><KitlaneActionButton density="compact" class="aspect-square" aria-label="Скопировать адрес заявки" title="Скопировать адрес заявки" @click="copyValue = contact.address"><Copy :size="20" aria-hidden="true" focusable="false" /></KitlaneActionButton></li>
            <li><span>Скопировать телефон</span><KitlaneActionButton density="compact" class="aspect-square" aria-label="Скопировать телефон заявки" title="Скопировать телефон заявки" @click="copyValue = contact.phone"><Copy :size="20" aria-hidden="true" focusable="false" /></KitlaneActionButton></li>
          </ul>
          <p>Из карточки клиента и объекта копируется текст, а не создаётся заявка.</p>
          <p class="icon-feedback" aria-live="polite">{{ copyValue ? 'В буфер попало бы: ' + copyValue + '.' : 'Нажмите иконку, чтобы увидеть пример текста.' }} В этом демо буфер не меняется.</p>
        </article>
      </div>
    </div>

    <div class="icons-panel">
      <h3>2. Коллекция, строка и архив: три разных результата</h3>
      <div class="icons-grid">
        <article class="icon-card">
          <h4>Коллекция · убрать связь</h4>
          <KitlaneActionButton density="compact" variant="danger" @click="inCollection = false"><Trash2 :size="16" aria-hidden="true" focusable="false" />Убрать из коллекции</KitlaneActionButton>
          <p>Trash2 здесь убирает товар только из списка коллекции: в каталоге он остаётся.</p>
          <p class="icon-feedback" aria-live="polite">{{ inCollection ? 'В примере товар включён в коллекцию.' : 'Товар убран из тестовой коллекции. В каталоге остался.' }}</p>
        </article>
        <article class="icon-card">
          <h4>Предложение · удалить строку</h4>
          <KitlaneActionButton density="compact" variant="danger" @click="inProposal = false"><Trash2 :size="16" aria-hidden="true" focusable="false" />Удалить позицию предложения</KitlaneActionButton>
          <p>Trash2 здесь удаляет строку из предложения, не товар из каталога. Порядок сохранения зависит от рабочего сценария.</p>
          <p class="icon-feedback" aria-live="polite">{{ inProposal ? 'В примере позиция есть в предложении.' : 'Строка убрана из тестового предложения. Товар в каталоге не изменён.' }}</p>
        </article>
        <article class="icon-card">
          <h4>Предложение · убрать из активных</h4>
          <KitlaneActionButton density="compact" variant="danger" @click="inActive = false"><Archive :size="16" aria-hidden="true" focusable="false" />Перенести вариант в архив</KitlaneActionButton>
          <p>Archive меняет видимость в активном списке, не удаляет саму запись. Стиль и возможность возврата зависят от сценария.</p>
          <p class="icon-feedback" aria-live="polite">{{ inActive ? 'В примере вариант в активном списке.' : 'Вариант убран из тестового активного списка. Запись сохранена в архиве.' }}</p>
        </article>
      </div>
    </div>

    <div class="icons-panel">
      <h3>3. Быстрые действия со строкой</h3>
      <div class="icons-grid">
        <article v-for="example in routine" :key="example.name" class="icon-card icon-routine">
          <KitlaneActionButton class="aspect-square" density="compact" :variant="example.name === 'Pencil' ? 'neutral' : 'primary'" :aria-label="example.label" @click="routineEffect = example.effect">
            <component :is="example.icon" :size="20" aria-hidden="true" focusable="false" />
          </KitlaneActionButton>
          <div>
            <h4>{{ example.label }}</h4>
            <p><code>{{ example.name }}</code> · {{ example.effect }}</p>
            <p v-if="routineEffect === example.effect" class="icon-feedback" aria-hidden="true">Только пример, без сохранения.</p>
          </div>
        </article>
      </div>
      <p class="sr-only" aria-live="polite">{{ routineEffect ? routineEffect + ' Данные не сохраняются.' : '' }}</p>
      <p>Основное действие подписываем. Кнопка только с иконкой уместна в плотной строке; её доступное имя называет действие и объект. Значок сам по себе меньше кнопки: 16 px рядом с компактной подписью, 20 px без неё. Для квадратных кнопок сохраняем минимум 36 × 36 px на широком экране с точным основным указателем и 44 × 44 px на узком экране или с грубым основным указателем.</p>
    </div>

    <div class="icons-panel">
      <h3>4. Троеточие раскрывает группу</h3>
      <div class="icon-card disclosure-demo" @keydown.escape="onEscape">
        <div class="disclosure-heading">
          <h4>Вариант предложения</h4>
          <KitlaneActionButton ref="disclosureButton" density="compact" class="aspect-square" aria-label="Дополнительные действия с вариантом предложения" :aria-expanded="actionsOpen" aria-controls="guide-icon-disclosure" @click="toggleActions">
            <MoreHorizontal :size="20" aria-hidden="true" focusable="false" />
          </KitlaneActionButton>
        </div>
        <div v-show="actionsOpen" id="guide-icon-disclosure" role="group" aria-label="Действия с тестовым вариантом" class="disclosure-actions">
          <KitlaneActionButton density="compact" @click="runDisclosureExample('copy')"><Copy :size="16" aria-hidden="true" focusable="false" />Создать тестовую копию</KitlaneActionButton>
          <KitlaneActionButton density="compact" variant="danger" @click="runDisclosureExample('archive')"><Archive :size="16" aria-hidden="true" focusable="false" />Архивировать тестовый вариант</KitlaneActionButton>
        </div>
        <p class="icon-feedback" aria-live="polite">{{ disclosureEffect }}</p>
      </div>
      <p>Это обычные кнопки, не ARIA-меню. Enter или Пробел открывают группу, Tab переходит к действиям. Escape закрывает группу и возвращает фокус на троеточие. Выбор действия тоже возвращает фокус; в примере нет записи на сервер.</p>
    </div>
  </section>
</template>

<style scoped>
.icons-section { display: grid; gap: 0.75rem; margin-block: 1.6rem; }
.icons-section header > span { color: var(--kitlane-accent-text); font-size: 0.75rem; font-weight: 750; letter-spacing: 0.08em; }
h2 { font-size: clamp(1.25rem, 3vw, 1.65rem); font-weight: 740; line-height: 1.2; }
h3 { font-weight: 720; font-size: 1rem; }
h4 { font-weight: 680; font-size: 0.875rem; }
p { color: var(--kitlane-muted); font-size: 0.8125rem; }
.icons-section header p { margin-top: 0.35rem; }
.icons-panel { display: grid; gap: 0.75rem; min-width: 0; padding: 1rem; border: 1px solid var(--kitlane-border); border-radius: var(--kitlane-card-radius); background: var(--kitlane-surface); }
.icons-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr)); gap: 0.625rem; }
.icons-grid--pair { grid-template-columns: repeat(auto-fit, minmax(min(100%, 17rem), 1fr)); }
.icon-card { display: grid; align-content: start; justify-items: start; gap: 0.45rem; min-width: 0; padding: 0.625rem; border-radius: var(--kitlane-control-radius); background: var(--kitlane-bg); overflow-wrap: anywhere; }
.icon-card :deep(button svg) { flex-shrink: 0; }
.icon-contact-list { display: grid; width: 100%; gap: 0.375rem; }
.icon-contact-list li { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; font-size: 0.875rem; }
.icon-feedback { color: var(--kitlane-accent-text); font-weight: 620; }
.icon-routine { grid-template-columns: auto minmax(0, 1fr); align-items: start; }
.disclosure-demo { justify-items: stretch; }
.disclosure-heading { display: flex; gap: 0.5rem; justify-content: space-between; align-items: center; }
.disclosure-actions { display: flex; flex-wrap: wrap; gap: 0.5rem; }
.disclosure-actions :deep(button) { max-width: 100%; text-align: left; }
</style>
