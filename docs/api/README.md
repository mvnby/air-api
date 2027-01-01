# API Kitlane: с чего начать

Этот указатель разделяет контракты по потребителю. Наличие пути в Swagger UI
не означает, что его можно вызывать с любым токеном или использовать как
внешний партнёрский API. Для интеграции сначала выберите строку ниже, затем
проверьте конкретную операцию в схеме и профильном контракте.

| Потребитель | Поверхность | Доступ и основной контракт |
| --- | --- | --- |
| Публичная витрина `mvnby/mvn-web` | Прежде всего `/api/v1/*`: каталог, контент, обращения, заказ | Контекст витрины задаёт доверенный серверный запрос; условия подписи и пять исключений описаны в [контракте витрины](../storefront-context-contract.md#protected-public-surfaces). Это не произвольный API для записи от имени tenant. |
| Google Merchant Center | Публичный GET без подписи и выбора витрины. Только [товары MVN.by](../google-merchant.md). |
| Manager UI и авторизованный сотрудник | `/api/manager/*`, вход через `/login/*` | JWT/cookie, живое членство в tenant, роль и права конкретной операции; см. [авторизацию](authentication.md#manager). |
| Кабинет монтажника | `/api/installer/*`, общий вход через `/login/*` | Реальное членство выбранной компании/сайта, явное назначение для карточки работы, личная финансовая история. См. [контракт кабинета](../installer-workspace.md), [деньги клиентов](../worker-money.md) и [вознаграждения](../worker-pay.md). |
| Сервис штатного Telegram-бота | `/api/internal/bot/v1/*` | Выделенный `BOT_API_TOKEN`, затем проверка сотрудника в бизнес-операциях; см. [границу бота](../bot-service-boundary.md#ownership). Это не пользовательский или партнёрский токен. |
| Личное подключение ChatGPT | `/api/connector/mcp` и `/api/connector/oauth/*` | Отдельный OAuth grant с точным MCP resource и scopes; см. [подключение](../chatgpt-connector.md#адрес-и-доступ), [заказ на работы и черновик договора](../chatgpt-connector.md#из-чата-в-заказ-на-работы), [аудит первого выпуска](../chatgpt-connector-handoff.md#что-выпущено-и-можно-подключать). |
| Владелец системной компании в Manager | `/api/manager/mail/messages/{message_id}/invitations/*` | Доступ к письму и подтверждённой процедуре, [разбор оригиналов](../belzakupki-intake.md#invitations-in-incoming-mail) по команде. |
| Проработка тендера в Manager | `/api/manager/orders/{order_id}/source-study`, `source-draft`, `source-evidence-jobs` | Владелец платформы в системной компании и выбранной витрине. [Хранение отчёта, повтор и подтверждение](../belzakupki-intake.md#saved-tender-studies). |
| Сервис Белзакупки, прямой приём | `POST /api/integrations/tenders/leads` | Отдельный серверный Bearer key и фиксированная активная компания/витрина; выключен по умолчанию. Нативный формат, повторы и границы — в [контракте приёма](../belzakupki-intake.md#direct-push-intake-849-first-release-slice). |
| Внешний поставщик | Публичного supplier API сейчас нет | `/api/manager/suppliers` и связанные пути обслуживают внутреннюю платформу. Требования к возможной интеграции — [ниже](#граница-будущей-интеграции-поставщика). |

Проверенный код регистрации поверхностей —
[app_routing.py](../../core/app_routing.py), компоновщики
[api.py](../../routers/api.py) и [manager.py](../../routers/manager.py).
Пути `/api/health` и `/api/ready` служат проверкам приложения; они не дают
доступа к бизнес-данным.

## Навигация по доменам

Эта карта помогает найти код и профильный контракт, когда нужно изменить API.
Указанные пути — ориентиры для поиска в схеме, а не полный список методов;
доступ по-прежнему определяется таблицей потребителей выше и правами операции.

| Область | Путь для поиска | Владелец контракта и документация |
| --- | --- | --- |
| Назначенные монтажнику работы | `/api/installer/*`, `/api/manager/orders/*/installer-workspace` | [installer_workspace.py](../../routers/installer_workspace.py), [manager_installer_workspace.py](../../routers/manager_installer_workspace.py), [границы кабинета](../installer-workspace.md) |
| Клиентские деньги у монтажников | `/api/installer/money*`, `/api/installer/works/*/collections`, `/api/manager/worker-money*` | [worker_money.py](../../routers/worker_money.py), [получение и передача компании](../worker-money.md) |
| Оплата труда монтажников | `/api/installer/pay`, `/api/manager/worker-pay*`, `/api/manager/orders/*/worker-pay*` | [worker_pay.py](../../routers/worker_pay.py), [начисления, выплаты и зачёты](../worker-pay.md) |
| Google Merchant | `GET /api/v1/feeds/google-merchant.xml` | [Маршрут](../../routers/api_google_merchant.py), [правила экспорта](../google-merchant.md) |
| Публичный каталог и характеристики | `GET /api/v1/products`, `GET /api/v1/catalog/sitemap`, `GET /api/v1/filters/config`, `/api/v1/specs/*` | [api_products.py](../../routers/api_products.py), [схемы товаров](../../schemas.py), [таксономия](../catalog/feature-taxonomy-guide.md), [код модели и номинальный класс](../catalog/public-product-identity.md) |
| Управление каталогом и характеристиками | `/api/manager/catalog-management/*`, `/api/manager/products/*`, `/api/manager/features/*` | [manager_catalog_management.py](../../routers/manager_catalog_management.py), [manager_features.py](../../routers/manager_features.py), [рабочая область](../catalog-management-workspace.md) |
| Контент и подборки | `/api/v1/content/*`, `/api/manager/product-collections/*` | [api_content.py](../../routers/api_content.py), [manager_product_collections.py](../../routers/manager_product_collections.py), [контракт подборок](../product-collections.md) |
| Медиа и галерея | `/api/manager/media/assets/*`, `/api/manager/gallery/*` | [manager_media_library.py](../../routers/manager_media_library.py), [manager_media_gallery.py](../../routers/manager_media_gallery.py), [публикация медиа](../catalog-media-publication.md) |
| Даты и примеры монтажа | [Публикация на mvn.by](#даты-и-примеры-монтажа-на-mvnby), [публичная витрина](../../routers/api_content.py), [управление в Kitlane](../../routers/manager_storefront_settings.py) |
| Услуги и цены монтажа | `/api/v1/service-pricing/*`, `/api/manager/installation-rates/*`, `/api/manager/service-catalog/*` | [api_service_pricing.py](../../routers/api_service_pricing.py), [manager_installation_rates.py](../../routers/manager_installation_rates.py), [контракт сметы](../installation-estimate-contract.md) |
| Себестоимость материалов | `/api/manager/installation-materials/*` | [маршруты](../../routers/manager_installation_materials.py), [справочник и расчёт](../installation-grid-manager-guide.md#себестоимость-материалов) |
| Поставки и данные поставщиков | `/api/manager/suppliers/*`, `/api/manager/supplier-sources/*`, `/api/manager/supplier-offers/*` | [manager_supply.py](../../routers/manager_supply.py), [manager_supplier_mapping.py](../../routers/manager_supplier_mapping.py), [схемы привязок](../../schemas_supplier_mapping.py); это внутренние маршруты, см. [границу ниже](#граница-будущей-интеграции-поставщика) |
| Клиенты и реквизиты | `/api/manager/customers/*` | [manager_customers.py](../../routers/manager_customers.py), [рабочая область клиента](../customer-workspace.md) |
| Обращения и входящие | `/api/v1/leads/*`, `/api/manager/leads/*`, `/api/manager/incoming/*` | [api_leads.py](../../routers/api_leads.py), [manager_leads.py](../../routers/manager_leads.py), [manager_incoming.py](../../routers/manager_incoming.py), [сценарий входящих](../incoming-triage-workspace.md) |
| Заказы | `POST /api/v1/orders`, `/api/manager/orders/*` | [api_orders.py](../../routers/api_orders.py), [manager_orders.py](../../routers/manager_orders.py), [рабочая область заказа](../order-workspace-usability.md) |
| Физическое оборудование заказа | `/api/manager/orders/{order_id}/equipment-identities` | [маршруты](../../routers/manager_order_equipment_identity.py), [общая схема Manager/MCP](../../schemas_order_equipment_identity.py), [сохранение и повторное использование](../chatgpt-connector.md#оборудование-заказа-и-редакции-заказ-акта) |
| Маршрут выезда из Витебска | `POST /api/manager/orders/{order_id}/travel-route` | [маршрут и условия подключения](#маршрут-выезда-из-витебска) |
| Документы заказа и шаблоны | `/api/manager/orders/{order_id}/documents`, `/api/manager/document-system/*` | [manager_docs.py](../../routers/manager_docs.py), [модуль документов](../../modules/documents/api/router.py), [архитектура](../document-module-architecture.md) |
| Журнал банка и выгрузка для бухгалтерии | `/api/manager/mail/bank-operations`, `/export`, `/import-archive`, `/{operation_key}/expense-category` | [Системная почта](../mail-workspace.md#журнал-банковских-операций), [категории расходов](../mail-workspace.md#категории-расходов), [маршруты](../../routers/manager_bank_operations.py) |
| Приглашения на Госзакупки | `/api/manager/mail/messages/{message_id}/invitations/{procedure}`, `/documents/*`, `/evidence-jobs*` | [Маршруты](../../routers/manager_mail_tender.py), [разбор из письма](../belzakupki-intake.md#invitations-in-incoming-mail), [доступ агентов](../chatgpt-connector.md#приглашение-на-госзакупки-из-письма) |
| Самостоятельная почта и почтовые черновики | `/api/manager/mail/messages`, `/api/manager/mail/drafts/*`, `/api/manager/mail/sync` | [manager_mail_workspace.py](../../routers/manager_mail_workspace.py), [manager_incoming_mail.py](../../routers/manager_incoming_mail.py), [почтовый контракт](../mail-workspace.md); доступ компании/аккаунта, точная версия, отдельное подтверждение Manager и приватные файлы. MCP использует отдельные mail scopes. |
| Поручения и календарь | `/api/manager/personal-tasks/*`, `GET /api/manager/calendar/events` | [manager_personal_tasks.py](../../routers/manager_personal_tasks.py), [manager_calendar.py](../../routers/manager_calendar.py), [контракт первого MCP-выпуска](../chatgpt-connector-handoff.md#что-выпущено-и-можно-подключать) |
| Личные записи звонков | `/api/manager/call-recordings/*` | [manager_call_recordings.py](../../routers/manager_call_recordings.py), [записи звонков](../call-recordings.md); отдельный Drive OAuth с чтением по умолчанию и явным разрешением для корзины, личный staff/tenant/storefront scope, выключенный по умолчанию pipeline и явное adoption |
| Настройки и доступ | `/api/manager/settings/*`, `/api/manager/storefront-settings/*`, `GET /api/manager/me` | [manager_settings.py](../../routers/manager_settings.py), [manager_storefront_settings.py](../../routers/manager_storefront_settings.py), [manager_auth.py](../../routers/manager_auth.py), [доступ](authentication.md#manager) |

## Маршрут выезда из Витебска

В заказе MVN нажмите «Рассчитать маршрут из Витебска» рядом с объектом. Manager использует адрес объекта, а для тендера с пустой карточкой берёт единственный адрес из ТЗ или выбирает совпадение с адресом в названии закупки. Ответ содержит километраж и время туда, обратно и за всю поездку от центра Витебска до центра населённого пункта. Ссылка передаёт адрес объекта в Google Maps для проверки конечной точки.

Если населённый пункт из адреса не определился, в блоке маршрута появится поле «Населённый пункт». Введённое значение используется для повторного расчёта в текущем заказе. При необходимости добавьте район или область через запятую.

Для расчёта в карточке настройте серверный `ORDER_ROUTE_ORS_API_KEY` на обоих API-узлах. Ключ создаётся в [HeiGIT Account](https://account.heigit.org/). openrouteservice получает координаты из Pelias, рассчитывает путь по данным OpenStreetMap и оценивает время по дорожной сети.

Поддерживаются населённые пункты Беларуси. По нажатию Manager передаёт провайдеру название населённого пункта, выделенные район и область, затем координаты двух центров. Результат отображается в карточке как предварительная оценка без сохранения данных маршрута и начисления оплаты. Ошибки адреса и маршрута возвращают `422`, отсутствие подключения или лимит провайдера — `503`, ограничение запросов Manager — `429`, при сбое провайдера — `502`.

## Где смотреть актуальный контракт

- В запущенном локальном API: `http://localhost:8000/docs` и
  `http://localhost:8000/openapi.json`. На сервере используйте его собственный
  origin и сверяйте версию запущенного релиза. Сохранённый [openapi.json](../../openapi.json)
  обновляется вместе с изменениями HTTP-схемы по
  [процедуре разработки](../development-workflow.md#verification-by-change).
- HTTP-маршруты и Pydantic response/request models задают фактические поля.
  OpenAPI перечисляет их для FastAPI-маршрутов, но не описывает всю проверку
  запроса во внешнем middleware. Например, подписанные заголовки витрины
  намеренно отсутствуют в схеме: их контракт —
  [storefront-context-contract.md](../storefront-context-contract.md#required-signed-headers).
- MCP монтируется как отдельный ASGI-маршрут при `CONNECTOR_ENABLED=true`,
  поэтому `/api/connector/mcp` отсутствует в OpenAPI. Список и входные/выходные
  схемы инструментов клиент получает через MCP `tools/list`; текущий исходный
  каталог — [connector_mcp_tools.py](../../services/connector_mcp_tools.py).
  [Handoff](../chatgpt-connector-handoff.md#что-выпущено-и-можно-подключать)
  описывает границы первого выпуска.
- Схема называется `Kitlane / MVN HTTP API`; существующее `info.version=0.1.0`
  оставлено как метаданные схемы. Это не обещание версии всего бизнес-контракта.
  Префикс `v1` есть у публичной витрины и внутреннего бота; Manager не имеет версии в URL. Совместимость изменений
  проверяйте по конкретному клиенту и релизу, а не по общему полю `info.version`.

Для поиска нужной операции без вывода всего большого OpenAPI запустите локальный
API и выполните:

```bash
curl -fsS http://localhost:8000/openapi.json | python3 -c 'import json,sys; p=json.load(sys.stdin); print("\n".join(sorted(x for x in p["paths"] if x.startswith("/api/v1/products"))))'
```

Проверка каталога только читает локальные данные. Она предполагает запущенный
API и локальную базу по [инструкции разработки](../development-workflow.md#environment-and-app):

```bash
curl -fsS http://localhost:8000/api/health
curl -fsS 'http://localhost:8000/api/v1/products?page=1&limit=5'
curl -fsS http://localhost:8000/api/v1/filters/config
```

`localhost` разрешён в стандартной конфигурации. Если окружение требует
подпись всех запросов витрины, последние два вызова получат `401`; следуйте
[серверному контракту подписи](../storefront-context-contract.md#resolution-and-compatibility),
не переносите ключ подписи в браузер или этот документ.

## Как читать ответы и делать повторы

У семейств API разные правила. Для `page`, `limit`, фильтров, ошибок,
`Idempotency-Key`, `Retry-After` и версий записей откройте
[соглашения HTTP](conventions.md). Для схемы входа и сроков действия токенов —
[авторизацию](authentication.md). Перед вызовом мутации найдите именно её
request/response, права и исключения: универсального правила повторять все
`POST` или единого формата ошибок для всей платформы нет.

## Как поддерживать контракт при развитии API

[Инвентаризация и критерии готовности](documentation-coverage.md) фиксируют
точный перечень HTTP-операций и завершённые этапы проверки по областям.
Непустой `description` сам по себе не означает полноту контракта.

- Для новой или изменённой операции описывайте назначение, права и область
  данных, ограничения параметров, ошибки и безопасный повтор рядом с маршрутом
  и его моделями. Автоматического summary из имени Python-функции недостаточно
  для партнёрской интеграции.
- Обновляйте [перечень операций](operation-inventory.json) после проверки кода:
  у каждой операции должны быть description и ссылка на этап проверки.
  Unit-проверка обнаруживает потерю описания, новую/удалённую операцию и смену
  operation ID; правильность смысла остаётся предметом ревью.
- При изменении HTTP-схемы обновляйте OpenAPI и сгенерированный Manager-клиент
  по [процедуре проверки](../development-workflow.md#verification-by-change).
  При изменении бизнес-смысла или авторизации обновляйте профильный контракт
  даже тогда, когда форма JSON осталась прежней.
- Новую поверхность добавляйте в матрицу потребителей и карту областей выше.
  Поля и типы храните в схемах, подробные правила — в одном профильном документе;
  этот указатель связывает их и не дублирует все операции.

## Граница будущей интеграции поставщика

Внутренние маршруты [manager_supply.py](../../routers/manager_supply.py) и
[manager_supplier_mapping.py](../../routers/manager_supplier_mapping.py)
позволяют сотрудникам вести поставщиков, источники, предложения и привязки.
Их операции перечислены среди глобальных платформенных разрешений в
[manager_permission_policy.py](../../routers/manager_permission_policy.py).
Ни Manager JWT, ни токен бота, ни личный OAuth grant ChatGPT не являются
учётными данными поставщика. Доступ к этим маршрутам не следует выдавать
внешнему партнёру.

Перед прототипом отдельного supplier-контракта используйте
[границы и решения интеграции](supplier-integration-boundary.md): там перечислены
существующие возможности, ограничения и вопросы, которые нужно закрыть до
выдачи доступа. Документ не определяет реализованный партнёрский протокол.

## Даты и примеры монтажа на mvn.by

Владелец или администратор основной витрины открывает «Настройки → Монтаж на mvn.by».
В календаре можно отметить дни с завтрашнего до тридцатого дня включительно по Минску.
Сохранение делает выбор доступным сайту. Любой активный замер, монтаж или этап работ
в этой витрине скрывает весь день. При освобождении выбранный день снова появится.
Снимите отметку и сохраните, чтобы закрыть его независимо от календаря.
Пожелание клиента приходит в тексте обращения и не создаёт запись в календаре.

Для уже размещённого фото выберите пример, укажите номер успешно закрытого заказа
и нажмите «Проверить акт». Подходит один действующий выпущенный одноэтапный акт
монтажа для физлица без допсоглашений. Стоимость включает строки услуг из снимка
акта в BYN, без оборудования. Перед сохранением проверьте соответствие фото,
подписание акта и согласие клиента на публикацию даты, стоимости и фото.
«Убрать цену» и сохранение снимают публикацию суммы и даты, сама фотография
управляется отдельно в репозитории витрины.

- GET и PUT `/api/manager/storefront-settings/installation-showcase` читают и заменяют
  выбор целиком с проверкой версии. После 409 обновите данные и повторите выбор.
  GET `/api/manager/storefront-settings/installation-showcase/orders/{order_id}`
  возвращает сведения для предварительной проверки акта.
- GET `/api/v1/content/installation-showcase` возвращает `dates` и `cases`.
  В примере только ключ фото, дата акта и стоимость работ. Изменение акта или
  потеря права на показ скрывает сумму при следующем чтении. Ответ нельзя кэшировать.
  До первой публикации, при выключенном монтаже и на других витринах списки пусты.
