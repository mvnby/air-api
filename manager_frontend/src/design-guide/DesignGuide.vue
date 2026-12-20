<script setup lang="ts">
import { reactive, ref } from 'vue'
import OrdersBatchActions from '../components/orders/OrdersBatchActions.vue'
import GuideButtonsSection from './GuideButtonsSection.vue'
import GuideFieldsSection from './GuideFieldsSection.vue'
import GuideIconsSection from './GuideIconsSection.vue'
import GuideProposalActionsSection from './GuideProposalActionsSection.vue'
import GuideProposalLineSection from './GuideProposalLineSection.vue'
import PersonalOfferOptionFields from '../components/personal-offers/PersonalOfferOptionFields.vue'
import type { DraftOption } from '../services/personal-offers'

const dark = ref(false)
const batchState = ref('ready')
const batchCount = ref(0)
const batchMessage = ref('')
const draft = reactive<DraftOption>({ product_id: 1, price_byn: '1290', note: null })
</script>

<template>
  <div :class="{ dark }">
    <main class="guide">
      <header class="guide-intro">
        <div>
          <div class="guide-kicker"><span class="guide-mark" aria-hidden="true">K</span> KITLANE / MANAGER</div>
          <h1>Дизайн-гайд Kitlane</h1>
          <p>Один визуальный язык для форм Manager: от базовых элементов до действий с заказами.</p>
        </div>
        <button type="button" class="kitlane-button kitlane-button--compact" :aria-pressed="dark" @click="dark = !dark">Тёмная тема</button>
      </header>

      <nav class="guide-nav" aria-label="Разделы гайда">
        <a class="kitlane-link" href="#actions">Кнопки</a>
        <a class="kitlane-link" href="#density">Поля</a>
        <a class="kitlane-link" href="#states">Состояния</a>
        <a class="kitlane-link" href="#icons">Иконки</a>
        <a class="kitlane-link" href="#selection">Пример в Подборе</a>
        <a class="kitlane-link" href="#proposal-line">Строка предложения</a>
        <a class="kitlane-link" href="#proposal-actions">Действия предложения</a>
        <a class="kitlane-link" href="#order-batch">Массовые действия</a>
      </nav>

      <GuideButtonsSection />

      <GuideFieldsSection />

      <GuideIconsSection />

      <section class="guide-section" aria-labelledby="selection">
        <header><span>05 / КОМПОЗИЦИЯ</span><h2 id="selection">Цена и пояснение в «Подборе»</h2></header>
        <div class="guide-card grid grid-cols-1 gap-3 lg:grid-cols-[auto_minmax(0,1.3fr)_minmax(0,1fr)]">
          <PersonalOfferOptionFields :option="draft" title="Инверторный кондиционер 3,5 кВт" :is-package="false" />
        </div>
        <p class="guide-description">Здесь работает тот же Vue-компонент, что в карточке варианта. Нажмите «Добавить пояснение»: появится поле, и фокус перейдёт в него. Данные демонстрационные.</p>
      </section>
      <GuideProposalLineSection />
      <GuideProposalActionsSection />

      <section class="guide-section" aria-labelledby="order-batch">
        <header><span>08 / КОМПОЗИЦИЯ</span><h2 id="order-batch">Массовые действия в заказах</h2></header>
        <div class="guide-card grid gap-4">
          <label class="kitlane-field">
            <span class="kitlane-label">Состояние списка</span>
            <select v-model="batchState" class="kitlane-control" @change="batchMessage = ''">
              <option value="ready">Таблица · 3 заказа</option>
              <option value="empty">Нет результатов</option>
              <option value="loading">Загрузка списка</option>
              <option value="error">Ошибка загрузки</option>
              <option value="transfer">Передача файла</option>
              <option value="board">Канбан</option>
            </select>
          </label>
          <OrdersBatchActions :list-mode="batchState !== 'board'" :visible-count="batchState === 'empty' ? 0 : 3"
            :selected-count="batchCount" :loading="batchState === 'loading'" :load-failed="batchState === 'error'"
            :transfer-loading="batchState === 'transfer'"
            @select-all="batchCount = 3; batchMessage = ''" @clear-selection="batchCount = 0; batchMessage = 'Выбор снят.'"
            @export="batchMessage = 'Пример экспорта. Файл не скачивается.'"
            @import="batchMessage = 'Пример импорта. Файл не запрашивается.'" />
          <p class="kitlane-hint" role="status">{{ batchMessage || 'Попробуйте выбрать три заказа и переключить состояние списка. Выбор сохраняется в примере.' }}</p>
        </div>
        <p class="guide-description">В «Заказах» откройте «Поиск и фильтры» → «Таблица». Выбор без рамки действует на показанные строки. При пустом списке, загрузке или ошибке выбрать показанные нельзя. Передача файла блокирует только импорт и экспорт. В канбане выбор строк скрыт, а экспорт уже выбранных заказов доступен.</p>
        <p class="guide-description">В <code>OrdersBatchActions</code> компактные кнопки занимают от 36 px на широком экране с мышью. На узком экране или с сенсорным указателем их минимум — 44 px, как у обычного поля выше. Кнопки переносятся целиком.</p>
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
.guide-card { min-width: 0; padding: 1rem; border: 1px solid var(--kitlane-border); border-radius: var(--kitlane-card-radius); background: var(--kitlane-surface); }
.guide-nav { display: flex; flex-wrap: wrap; gap: 0.25rem 1rem; margin-block: 0.75rem; }
.guide-nav a { display: inline-flex; align-items: center; min-height: var(--kitlane-control-size); }
.guide-description { color: var(--kitlane-muted); font-size: 0.85rem; }
.guide-section > .guide-description { margin-top: 0.5rem; }
.guide footer { margin-top: 2rem; padding-top: 1rem; border-top: 1px solid var(--kitlane-border); color: var(--kitlane-muted); font-size: 0.85rem; }
</style>
