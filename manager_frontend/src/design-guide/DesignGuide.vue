<script setup lang="ts">
import { Archive, Check, Copy, MoreHorizontal, Pencil, Plus, Trash2 } from 'lucide-vue-next'
import { reactive, ref } from 'vue'
import KitlaneActionButton from '../components/ui/KitlaneActionButton.vue'
import PersonalOfferOptionFields from '../components/personal-offers/PersonalOfferOptionFields.vue'
import type { DraftOption } from '../services/personal-offers'

const dark = ref(false)
const lastAction = ref('')
const lastIconAction = ref('')
const draft = reactive<DraftOption>({ product_id: 1, price_byn: '1290', note: null })
const density = [
  { id: 'normal', title: 'Обычные поля', usage: 'Самостоятельная форма или первый шаг.' },
  { id: 'compact', title: 'Компактные поля', usage: 'Повторяющиеся строки, таблицы и карточки.' },
] as const
const states = [
  { id: 'normal', label: 'Обычное', text: 'Укажите внутреннее название.' },
  { id: 'error', label: 'Ошибка', value: '-10', text: 'Введите цену больше нуля.' },
  { id: 'success', label: 'Проверено', value: '1290', text: 'Цена прошла проверку.' },
  { id: 'disabled', label: 'Недоступно', value: 'Действующий тариф', text: 'Тариф нельзя менять после выпуска счёта.' },
] as const
const iconActions = [
  { icon: Plus, name: 'Plus', label: 'Добавить позицию', role: 'primary', usage: 'Добавление, не копирование.' },
  { icon: Pencil, name: 'Pencil', label: 'Редактировать позицию', role: 'neutral', usage: 'Изменение существующей позиции.' },
  { icon: Trash2, name: 'Trash2', label: 'Удалить позицию', role: 'danger', usage: 'Удаление, не перенос в архив.' },
  { icon: Archive, name: 'Archive', label: 'Перенести позицию в архив', role: 'neutral', usage: 'Убрать из активных, сохранив запись.' },
  { icon: Check, name: 'Check', label: 'Применить изменения', role: 'primary', usage: 'Явное применение или подтверждение.' },
  { icon: Copy, name: 'Copy', label: 'Создать копию позиции', role: 'neutral', usage: 'Копирование существующей позиции.' },
  { icon: MoreHorizontal, name: 'MoreHorizontal', label: 'Другие действия с позицией', role: 'neutral', usage: 'Открытие меню, не отдельное действие.' },
] as const
</script>

<template>
  <div :class="{ dark }">
    <main class="guide">
      <header class="guide-intro">
        <div>
          <div class="guide-kicker"><span class="guide-mark" aria-hidden="true">K</span> KITLANE / MANAGER</div>
          <h1>Дизайн-гайд Kitlane</h1>
          <p>Один визуальный язык для форм Manager: от базовых элементов до строки предложения.</p>
        </div>
        <button type="button" class="kitlane-button kitlane-button--compact" :aria-pressed="dark" @click="dark = !dark">Тёмная тема</button>
      </header>

      <nav class="guide-nav" aria-label="Разделы гайда">
        <a class="kitlane-link" href="#actions">Кнопки</a>
        <a class="kitlane-link" href="#density">Поля</a>
        <a class="kitlane-link" href="#states">Состояния</a>
        <a class="kitlane-link" href="#icons">Иконки</a>
        <a class="kitlane-link" href="#selection">Пример формы</a>
      </nav>

      <section class="guide-section" aria-labelledby="actions">
        <header><span>01 / ДЕЙСТВИЯ</span><h2 id="actions">Кнопки</h2></header>
        <p class="guide-description guide-section-intro">Сравните одни и те же действия в двух плотностях. Нажатия в примере ничего не сохраняют.</p>
        <div class="guide-card guide-stack">
          <div v-for="example in density" :key="example.id" class="guide-buttons">
            <h3 class="guide-button-label">{{ example.id === 'compact' ? 'Компактные' : 'Обычные' }}</h3>
            <KitlaneActionButton variant="primary" :density="example.id === 'compact' ? 'compact' : 'normal'" @click="lastAction = 'Применить'"><Check :size="example.id === 'compact' ? 16 : 20" aria-hidden="true" focusable="false" />Применить</KitlaneActionButton>
            <KitlaneActionButton :density="example.id === 'compact' ? 'compact' : 'normal'" @click="lastAction = 'Отмена'">Отмена</KitlaneActionButton>
            <KitlaneActionButton variant="danger" :density="example.id === 'compact' ? 'compact' : 'normal'" @click="lastAction = 'Удалить'"><Trash2 :size="example.id === 'compact' ? 16 : 20" aria-hidden="true" focusable="false" />Удалить</KitlaneActionButton>
            <KitlaneActionButton :density="example.id === 'compact' ? 'compact' : 'normal'" disabled>Недоступно</KitlaneActionButton>
          </div>
          <p role="status" class="kitlane-hint" data-state="success">{{ lastAction ? 'Нажата кнопка: ' + lastAction + '. Тестовые данные не сохраняются.' : '' }}</p>

          <dl class="guide-grid guide-button-rules">
            <div>
              <dt>Что делает кнопка</dt>
              <dd>Заливка выделяет главное действие. Нейтральная кнопка подходит для отмены и второстепенных действий. Красная предупреждает об удалении, а не обозначает просто важную кнопку.</dd>
            </div>
            <div>
              <dt>Где есть место для компактности</dt>
              <dd>С мышью на широком экране: обычная кнопка от 44 px, компактная от 36 px. На узком или сенсорном экране обе от 44 px. Там экономим место за счёт коротких подписей и отступов, а не высоты нажатия.</dd>
            </div>
            <div>
              <dt>Где уже используется</dt>
              <dd>В фильтрах заказов: открыть, очистить, сбросить и закрыть. Поле поиска и массовые действия пока не переведены на этот компонент.</dd>
            </div>
          </dl>
          <a class="kitlane-link" href="#selection">Перейти к примеру строки предложения</a>
        </div>
      </section>

      <section class="guide-section" aria-labelledby="density">
        <header><span>02 / ПЛОТНОСТЬ</span><h2 id="density">Два размера, один принцип</h2></header>
        <div class="guide-grid">
          <div v-for="example in density" :key="example.id" class="guide-card">
            <h3>{{ example.title }}</h3>
            <p class="guide-description">{{ example.usage }}</p>
            <div class="kitlane-field" :class="{ 'kitlane-field--compact': example.id === 'compact' }">
              <label class="kitlane-label" :for="'title-' + example.id">Наименование</label>
              <input :id="'title-' + example.id" class="kitlane-control" :class="{ 'kitlane-control--compact': example.id === 'compact' }" placeholder="Например, монтаж" :aria-describedby="'hint-title-' + example.id" />
              <p :id="'hint-title-' + example.id" class="kitlane-hint">Название будет видно в документе.</p>
              <label class="kitlane-label" :for="'type-' + example.id">Тип позиции</label>
              <select :id="'type-' + example.id" class="kitlane-control" :class="{ 'kitlane-control--compact': example.id === 'compact' }"><option>Товар</option><option>Услуга</option></select>
              <label class="kitlane-label" :for="'note-' + example.id">Пояснение</label>
              <textarea :id="'note-' + example.id" class="kitlane-control" :class="{ 'kitlane-control--compact': example.id === 'compact' }" rows="2" placeholder="Например, доставка включена" />
            </div>
          </div>
        </div>
      </section>

      <section class="guide-section" aria-labelledby="states">
        <header><span>03 / СОСТОЯНИЯ</span><h2 id="states">Подсказка отвечает на вопрос «что дальше?»</h2></header>
        <div class="guide-grid guide-card">
          <div v-for="state in states" :key="state.id" class="kitlane-field">
            <label class="kitlane-label" :for="'state-' + state.id">{{ state.label }}</label>
            <input :id="'state-' + state.id" class="kitlane-control" :value="'value' in state ? state.value : undefined" :disabled="state.id === 'disabled'" :aria-invalid="state.id === 'error' ? 'true' : undefined" :data-state="state.id" :aria-describedby="'hint-' + state.id" />
            <p :id="'hint-' + state.id" class="kitlane-hint" :data-state="state.id">{{ state.text }}</p>
          </div>
          <p class="kitlane-hint guide-full">Нажмите Tab или кликните по полю, чтобы проверить кольцо фокуса.</p>
        </div>
      </section>

      <section class="guide-section" aria-labelledby="icons">
        <header><span>04 / ИКОНКИ</span><h2 id="icons">Одна иконка для одного смысла</h2></header>
        <div class="guide-card guide-stack">
          <p class="guide-description">Для главного действия по умолчанию показываем текст. В плотной строке допустима кнопка без текста, но с доступным названием действия и объекта.</p>
          <ul class="guide-grid">
            <li v-for="example in iconActions" :key="example.name" class="guide-icon-example">
              <button
                type="button"
                class="kitlane-button kitlane-button--compact aspect-square"
                :class="{
                  'kitlane-button--primary': example.role === 'primary',
                  'kitlane-button--danger': example.role === 'danger',
                }"
                :aria-label="example.label"
                @click="lastIconAction = example.label"
              >
                <component :is="example.icon" :size="20" aria-hidden="true" focusable="false" />
              </button>
              <div>
                <h3>{{ example.label }}</h3>
                <p class="guide-description"><code>{{ example.name }}</code> · {{ example.usage }}</p>
              </div>
            </li>
          </ul>
          <p class="guide-description">Значок: 16 px рядом с текстом в компактной кнопке, 20 px в обычной или без текста. Область нажатия: не менее 36 × 36 px для компактной кнопки на компьютере и 44 × 44 px на узком экране или с сенсорным указателем.</p>
          <p aria-live="polite" class="kitlane-hint">{{ lastIconAction ? 'Пример кнопки: ' + lastIconAction + '. Тестовые данные не сохраняются.' : '' }}</p>
        </div>
      </section>

      <section class="guide-section" aria-labelledby="selection">
        <header><span>05 / КОМПОЗИЦИЯ</span><h2 id="selection">Цена и пояснение в «Подборе»</h2></header>
        <div class="guide-card grid grid-cols-1 gap-3 lg:grid-cols-[auto_minmax(0,1.3fr)_minmax(0,1fr)]">
          <PersonalOfferOptionFields :option="draft" title="Инверторный кондиционер 3,5 кВт" :is-package="false" />
        </div>
        <p class="guide-description">Здесь работает тот же Vue-компонент, что в карточке варианта. Данные демонстрационные.</p>
      </section>
      <footer>Токены → базовые элементы → составные блоки. Переносим существующие экраны на общие правила постепенно.</footer>
    </main>
  </div>
</template>

<style scoped>
.guide {
  max-width: 100%;
  min-height: 100vh;
  padding: clamp(1.25rem, 4vw, 4rem) max(1.25rem, calc((100% - 1040px) / 2));
  color: var(--kitlane-text);
  background: var(--kitlane-bg);
  color-scheme: light;
}
.dark .guide { color-scheme: dark; }
.guide-intro { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 1rem; padding-bottom: 1.5rem; border-bottom: 1px solid var(--kitlane-border); }
.guide-kicker { display: flex; align-items: center; gap: 0.625rem; color: var(--kitlane-accent-text); font-size: 0.78rem; font-weight: 750; letter-spacing: 0.105em; }
.guide-mark { display: grid; width: 1.75rem; height: 1.75rem; place-items: center; border-radius: 0.45rem; color: white; background: var(--kitlane-accent); font-size: 0.9rem; letter-spacing: normal; }
h1 { margin-top: 0.35rem; font-size: clamp(1.9rem, 5vw, 3.25rem); font-weight: 760; letter-spacing: -0.035em; line-height: 1.15; }
.guide-intro p { margin-top: 0.625rem; color: var(--kitlane-muted); }
.guide-section { margin: 1.6rem 0; }
.guide-section header { margin-bottom: 0.65rem; }
.guide-section header > span { color: var(--kitlane-accent-text); font-size: 0.75rem; font-weight: 750; letter-spacing: 0.08em; }
h2 { font-size: clamp(1.25rem, 3vw, 1.65rem); font-weight: 740; line-height: 1.2; }
h3 { font-weight: 720; }
.guide-card { min-width: 0; padding: 1rem; border: 1px solid var(--kitlane-border); border-radius: var(--kitlane-card-radius); background: var(--kitlane-surface); }
.guide-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr)); gap: 0.75rem 1rem; }
.guide-grid > * { min-width: 0; }
.guide-full { grid-column: 1 / -1; }
.guide-stack { display: grid; gap: 0.65rem; }
.guide-buttons { display: flex; flex-wrap: wrap; align-items: center; gap: 0.45rem; }
.guide-nav { display: flex; flex-wrap: wrap; gap: 0.25rem 1rem; margin-block: 0.75rem; }
.guide-nav a { display: inline-flex; align-items: center; min-height: var(--kitlane-control-size); }
.guide-section-intro { margin-bottom: 0.75rem; }
.guide-button-label { flex: 0 0 100%; }
.guide-button-rules { padding-top: 0.65rem; border-top: 1px solid var(--kitlane-border); }
.guide-button-rules dt { font-weight: 720; }
.guide-button-rules dd { margin-top: 0.25rem; color: var(--kitlane-muted); font-size: 0.875rem; }
.guide-icon-example { display: flex; align-items: flex-start; gap: 0.65rem; }
.guide-icon-example > button { flex-shrink: 0; }
.guide-icon-example h3 { font-size: 0.875rem; }
.guide-description { color: var(--kitlane-muted); font-size: 0.85rem; }
.guide-card > .guide-description + .kitlane-field { margin-top: 0.55rem; }
.guide-section > .guide-description { margin-top: 0.5rem; }
.guide footer { margin-top: 2rem; padding-top: 1rem; border-top: 1px solid var(--kitlane-border); color: var(--kitlane-muted); font-size: 0.85rem; }
</style>
