# Документация MVN

Выберите строку под текущую задачу и читайте только связанные разделы.
Этот указатель не требует загрузки всей документации. Обязательные общие
ограничения находятся в [AGENTS.md](../AGENTS.md).

## Разработка и продуктовые контракты

| Задача | Точка входа |
| --- | --- |
| API для витрины, Manager, бота, MCP и границы интеграции поставщиков | [Указатель API по потребителю](api/README.md) |
| Многошаговая агентская работа, повторяющиеся сбои, делегирование и улучшение инструкций | [Агентский процесс](agent-workflow.md) |
| Локальный запуск, тесты, импорт, нормализация, лиды, генерация API-клиента | [Рабочие процедуры разработки](development-workflow.md) |
| ChatGPT, быстрые обращения и личные поручения | [Первый выпуск коннектора Kitlane](chatgpt-connector.md) |
| ChatGPT: подбор кондиционеров, текст для клиента, черновики КП и счетов | [Контракт подбора](chatgpt-catalog-selection.md) |
| Самостоятельная почта, черновики, вложения и согласованная отправка через MCP | [Почтовый модуль Kitlane](mail-workspace.md) |
| Платформенное AI-подключение ZAPRO.SU | [Ключ, доступ и проверка моделей](platform-ai-zaprosu.md) |
| DeepSeek и управление ключом AI | [Настройки, перенос и границы партнёрского доступа](deepseek-connection.md) |
| Jev и параллельная проверка писем/тендеров | [Подключение, ограничения расхода и отчёт](jev-shadow-checks.md) |
| Ветки, коммит, PR, проверка CI, merge | [Git-процесс](git-workflow.md) |
| Правила Manager, источники CRM-данных, доменные роутеры | [Процессы и поддержка](process.md) |
| Редактирование товаров, групповые действия, статистика удобства | [Управление каталогом](catalog-management-workspace.md) |
| Подбор оборудования, рабочая область каталога | [Решение по каталогу](adr/catalog-decision-workspace.md) |
| Подбор комплектных систем: исправление классификации и мощности | [Адресный план исправления](catalog-decision-selection-repair.md) |
| Проверка источников оставшихся 217 позиций подбора | [Исходный аудит](catalog-decision-source-audit-1190.md), [согласованная сверка с прайсами и применение](catalog-decision-price-review-1190.md) |
| Конфигуратор мультисплитов | [Аудит, правила совместимости и MVP](multi-split-configurator-mvp.md) |
| Библиотека характеристик | [Таксономия](catalog/feature-taxonomy-guide.md), [универсальные характеристики](catalog/universal-feature-library-v1.md) |
| Материалы брендов/серий, совместимые аксессуары, форматы фич | [Наследование и источники каталога](catalog/series-knowledge-and-accessories.md) |
| Парсеры и импорт | [Добавление парсера](adding-parser.md), разделы импорта/нормализации в [рабочих процедурах](development-workflow.md) |
| Товарные подборки, инвалидация кэша | [Подборки](product-collections.md), [ревизии каталога](catalog-cache-invalidation.md) |
| Уведомления Яндекса об изменениях каталога | [IndexNow](indexnow.md) |
| Гарантия оборудования и её публичное представление | [Политики гарантии](warranty-policies.md), [публичный контракт](public-product-warranty.md) |
| Оборудование и обслуживание | [Обслуживание](equipment-maintenance.md), [продажа с монтажом в два этапа](b2c-two-stage-installation.md) |
| Монтаж и новая сетка цен | [Памятка для менеджера](installation-grid-manager-guide.md), [статус выпуска 25 сентября](installation-grid-release-2026-09-25.md), [технический контракт #955](installation-estimate-contract.md), [процедура применения](installation-grid-rollout.md) |
| Совместимость читателей денег услуг при поэтапном релизе | [Порядок выпуска](order-service-money-reader-compatibility.md) |
| Карточка заказа и автосохранение | [Рабочая область заказа](order-workspace-usability.md), [автосохранение](manager-order-autosave.md), [декомпозиция](order-domain-refactor.md) |
| Клиенты, канбан/таблица заказов и входящие | [Аудит и доработка рабочих страниц](manager-working-pages-usability.md) |
| Карточка клиента, контакты и распознавание реквизитов | [Рабочая область клиента](customer-workspace.md) |
| Входящие: прочтение, разбор, автоархив тендеров и условия документов | [Согласованный контракт и макет](incoming-triage-workspace.md) |
| Тендерный модуль: партнёрские профили, разбор ТЗ и стоимость обработки | [План тендерного модуля](tender-module-plan.md) |
| Генерация документов и шаблоны | [Архитектура](document-module-architecture.md), [план перехода по открытым договорам](open-contract-document-rollout.md), [DOCX-шаблоны](native-document-template-bundles.md), [плейсхолдеры](document-placeholders.md) |
| ТН-2 и ТТН-1 | [Исследование форм и подготовленные макеты](waybill-template-research.md) |
| Ремонт и акты дефекта | [Сценарии ремонта](repair-workflow-v1.md), [акт дефекта V3](bot-defect-act-v3.md) |
| Медиа и приватные вложения | [R2/S3](media-storage-r2.md), [вложения сервиса](service-attachments.md) |
| Владение каталогом, CDN-пути и SVG | [Публикация медиа каталога](catalog-media-publication.md) |
| Telegram и граница API | [Граница бота](bot-service-boundary.md), [выделение сервиса](bot-service-extraction.md) |
| Публичная витрина | [Граница отдельного репозитория](web-service-extraction.md); UI, сборка и деплой — в `mvnby/mvn-web` |
| Контекст витрины, tenant и цены | [Подписанный контекст](storefront-context-contract.md), [tenant scope](tenant-scope-rollout.md), [предложения](tenant-offer-contract.md), [селектор Manager](manager-storefront-selector-contract.md) |
| Подключение витрины и общий каталог | [Onboarding](storefront-onboarding.md), [системные grants](shared-catalog-grant.md) |
| Настройки партнёра и копирование услуг | [Настройки сайта](partner-site-settings.md) |
| Фид Яндекс Бизнеса | [Контракт и проверка фида](yandex-business-feed.md) |

## Эксплуатация

До операций с продовыми данными прочитайте [ограничения и команды](production-data-operations.md),
затем процедуру нужной операции. Наличие примера команды не разрешает её выполнение.
Сверяйте текущий релиз, топологию и свежий план; старый отчёт не заменяет эти проверки.

| Задача | Процедура |
| --- | --- |
| Релиз API, HA, Patroni, PITR | [Деплой](deployment.md), [HA](api-ha-runbook.md), [quorum](postgres-quorum-runbook.md) |
| Денежная граница сметы и заказа | [Preflight и порядок включения копеек](service-estimate-money-rollout.md) |
| Мониторинг и инфраструктурная безопасность | [VPS monitoring](api-vps-monitoring.md), [security](infrastructure-security-runbook.md) |
| Пользователи, роли и делегирование каталога | [Пользователи и доступ](users-and-access.md) |
| Кабинет монтажника, назначения и сумма к получению | [Первый выпуск кабинета](installer-workspace.md) |
| Получение клиентских денег и передача компании | [Учёт денег у монтажников](worker-money.md) |
| Начисления, выплаты и взаимозачёт с монтажниками | [Расчёты с монтажниками](worker-pay.md) |
| Выдача доступа tenant-менеджеру | [Provisioning](tenant-manager-provisioning.md) |
| Read-only демо tenant | [Reviewed fixture и проверка](tenant-demo-setup.md) |
| Закрытый учебный кабинет | [Подготовка данных и уроков](tenant-training-setup.md) |
| Исправление URL медиа | [Аудит и reviewed execute](product-media-url-backfill.md) |
| OAuth и ключи интеграций | [Google OAuth](google-oauth-token-runbook.md), [ключи интеграций](integration-credential-keyring-runbook.md), [подпись витрины](storefront-signing-keyring-runbook.md) |
| Communications rollout | [Профили и canary](communications-installation-estimate-rollout.md), [Telegram canary](communications-telegram-canary.md) |
| Orsha canary / legacy-owner cutover | [Orsha](orsha-storefront-canary.md), [legacy owner](legacy-owner-cutover.md); применять только к соответствующему сценарию |

## Планы, исследования и история

Эти документы читаются при работе над соответствующим решением, а не при каждой
правке. План может содержать как завершённые, так и будущие этапы; факт выпуска
проверяется по текущему коду и релизу.

- [Разделение сервисов](service-decomposition-roadmap.md) и
  [white-label platform](white-label-platform-plan.md) — архитектурное направление.
- [API reliability](api-reliability-plan.md) и
  [single-VPS migration](api-vps-migration-runbook.md) — контекст вариантов и
  конкретной миграции; для текущей HA-топологии начинать с HA/quorum runbooks выше.
- [Глобальный аудит от 12 июля 2026](global-system-audit-2026-07-12.md) — снимок на
  указанную дату, а не список гарантированно актуальных дефектов.
- [Аудит проекта от 13 ноября 2026](project-audit-2026-11-13.md) — проверенные
  исправления, измерения запросов, результаты проверок и оставшиеся риски.
- [Аудит Kitlane от 12 декабря 2026](project-audit-2026-12-12.md) — стоимость
  чтения, границы Manager, владение ресурсами и проверка конкурентных изменений.
- [Аудит данных оборудования](catalog-decision-equipment-data-audit.md) — выводы
  по описанным выборкам и датам; перед исправлением данных повторить проверку.
- [Исправление фильтра формы блока](catalog-indoor-filter-repair.md) — проверенный
  срез и порядок адресного обновления служебных характеристик.
- [Сверка с прайсом MDV](catalog-mdv-price-audit.md) — подтверждённые ошибки
  формы блока и Wi-Fi, границы обновления и план для производства.
- [Единый источник Wi-Fi](catalog-wifi-source-of-truth.md) — подтверждённые
  статусы MDV, вывод старых продуктовых тегов и порядок применения.
- [Визуальная библиотека услуг](service-card-visual-library.md) — материалы для
  соответствующей задачи по контенту.
