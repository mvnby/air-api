# Vue 3 + TypeScript + Vite

This template should help get you started developing with Vue 3 and TypeScript in Vite. The template uses Vue 3 `<script setup>` SFCs, check out the [script setup docs](https://v3.vuejs.org/api/sfc-script-setup.html#sfc-script-setup) to learn more.

Learn more about the recommended Project Setup and IDE Support in the [Vue Docs TypeScript Guide](https://vuejs.org/guide/typescript/overview.html#project-setup).

## KitLane presentation tokens

`src/styles/kitlane-tokens.css` is the shared source for brand shades, semantic
surface/text colors and the font stack. Use `brand-*` utilities for primary
buttons, selected tabs, focus, links and decorative accents; Tailwind maps them
to these tokens, including opacity modifiers and dark variants. Do not introduce
new hard-coded teal accents or redefine the Tailwind `teal` color globally.

Keep success, payment, warning and workflow status colors semantic. Existing
workflow stages may intentionally retain teal. For handwritten CSS, prefer
`--kitlane-accent-text` for foregrounds and `--kitlane-accent` for filled actions;
text colors must remain readable in both themes. The customer view's scoped
presentation rules live in `src/styles/customers.css`.

## Дизайн-гайд Manager

Живые примеры кнопок, иконок, input, select и textarea в обеих темах:
`npm run dev`, затем [открыть каталог локально](http://localhost:5173/manager/design-guide.html).
Каталог открывается без API и авторизации, использует синтетические данные и не
входит в production-сборку Manager. Кнопки в нём не меняют данные.

### Публичная галерея

Отдельная статическая сборка: `npm run build:design-guide`. Для просмотра
раздайте `dist-design-guide/` как обычные статические файлы. Сборка не копирует
публичные файлы или настройки Manager. В галерее используйте общие классы,
токены и компоненты из приложения и только вымышленные примеры.

Для автоматической публикации администратор репозитория один раз выбирает
**Settings → Pages → Build and deployment → Source → GitHub Actions**.
Workflow `Kitlane Design Guide` выкладывает только статическую сборку после
изменений Manager в `main`; адрес страницы указан в результате workflow.
Обновление галереи не меняет рабочую админку. Изменения общих компонентов
видны в местах, которые их уже используют, после штатного выпуска Manager.

### Три уровня

1. **Токены.** [kitlane-tokens.css](src/styles/kitlane-tokens.css) задаёт
   цвет, обводку, радиусы, фокус, размеры и интервалы. Не копируйте эти
   значения в стилях отдельных форм. Цвета ошибки и успеха различаются
   между темами, но сообщение всегда остаётся текстовым.
2. **Базовые элементы.** [kitlane-controls.css](src/styles/kitlane-controls.css)
   даёт опциональные классы для нативных полей, кнопок, ссылок и подписей.
   Обычный вариант предназначен для самостоятельных форм, компактный —
   для повторяющихся строк. Минимум: 44 px для обычного, 36 px для
   компактного на desktop и 44 px на узком экране или с сенсорным указателем.
3. **Составные блоки.** [PersonalOfferOptionFields.vue](src/components/personal-offers/PersonalOfferOptionFields.vue)
   собирает компактные цену и пояснение для «Подбор → Подготовить предложение».
   [PersonalOfferRoomEditor.vue](src/components/personal-offers/PersonalOfferRoomEditor.vue)
   отвечает за состав строки, перестановку и удаление. Для даты или
   измерения используйте [DateTimeField.vue](src/components/ui/DateTimeField.vue)
   и [MeasurementUnitInput.vue](src/components/ui/MeasurementUnitInput.vue),
   не копируйте их логику в новое поле.

### Правила применения

| Элемент | Классы | Правило |
| --- | --- | --- |
| Поле | `.kitlane-field`, `.kitlane-label`, `.kitlane-control` | Используйте видимый label и нативный тип контрола. Placeholder показывает пример, не заменяет label. |
| Плотность | `.kitlane-field--compact`, `.kitlane-control--compact`, `.kitlane-button--compact` | Применяйте целиком к строке, а не только к её полю. Не зажимайте пояснение в одну фиксированную строку. |
| Подсказка | `.kitlane-hint` и `aria-describedby` на поле | Ставьте пояснение после поля; при ошибке объясните, как исправить ввод. |
| Ошибка и успех | `aria-invalid="true"` на поле; `data-state="error"` или `data-state="success"` на подсказке | Успех можно отметить также `data-state="success"` на поле. Отображайте его только после проверки. |
| Фокус и недоступность | `:focus-visible`, нативный `disabled` | Не отключайте кольцо и не меняйте порядок Tab. Причину недоступности указывайте рядом, а не только в tooltip. |
| Кнопка | `.kitlane-button`, `.kitlane-button--primary`, `.kitlane-button--danger` | Одно главное действие в группе. Отмена нейтральная. Danger только для разрушительных действий; цвет дополняет явную подпись. |
| Ссылка | `.kitlane-link` | Переход — `<a href>`. Локальное действие, например открытие пояснения, — `<button type="button">`, даже если выглядит как ссылка. |

В новых и затронутых формах сначала используйте существующие классы и
компоненты. Старые `.field-input`, `.field-label` и `.btn-mini` пока остаются
для совместимости. Не мигрируйте весь Manager в одном изменении. Перед
переносом очередной формы проверьте светлую и тёмную темы, управление Tab,
заполнение, ошибку и отмену на широком и узком экране.

### Словарь иконок действий

Используйте установленный `lucide-vue-next`, не рисуйте новые значки для этих
действий. Один значок сохраняет один смысл независимо от раздела.

| Lucide | Действие | Роль кнопки |
| --- | --- | --- |
| `Plus` | Добавить или создать | Основная, если это главное действие группы; иначе нейтральная |
| `Pencil` | Редактировать, переименовать | Нейтральная |
| `Trash2` | Удалить | Опасная; не использовать для перемещения в архив |
| `Archive` | Перенести в архив, сохранив запись | Нейтральная, если перенос обратим |
| `Check` | Применить или подтвердить | Основная, если это главное действие группы |
| `Copy` | Создать копию | Нейтральная; не заменять значком добавления |
| `MoreHorizontal` | Открыть дополнительные действия | Нейтральная кнопка меню; показывать состояние через `aria-expanded` |

- Используйте 16 px для значка рядом с текстом в компактном действии, 20 px —
  в обычном действии или в кнопке без текста. Размер значка не заменяет размер
  кнопки: для квадратной кнопки используйте `.kitlane-button` и
  `aspect-square`, при необходимости `.kitlane-button--compact`. Цель для
  нажатия: не менее 36 × 36 px для компактного десктопного варианта и 44 × 44 px
  для обычного, узкого или сенсорного варианта.
- Для главного и неоднозначного действия оставляйте видимую подпись. Если
  подписи нет, используйте нативный `<button type="button">` и `aria-label`
  с действием и объектом, например «Удалить позицию № 2». `title`
  может дополнить, но не заменить доступное название.
- Внутри кнопки скрывайте декоративный SVG от вспомогательных технологий
  через `aria-hidden="true"` и не ставьте его в порядок фокуса. Сохраняйте
  общий видимый фокус кнопки; цвет не должен быть единственной подсказкой.
