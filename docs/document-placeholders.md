# Document Placeholders

## Native DOCX templates

The Manager document system is the primary path for new templates. A DOCX can
contain scalar placeholders such as `{{ document.official_full_number }}`, safe
conditional blocks such as `{{#if customer.organization_statutory_body}}`, and
repeatable table anchors such as `{{ lines }}`. The authoritative, current
catalog is available in **Settings → Documents → DOCX templates** and through
`GET /api/manager/document-system/placeholder-catalog`; do not maintain a
second hand-written field list in this file.

Product/service titles and client descriptions support `**bold**`, `*italic*`
and line breaks in the Manager preview and generated line tables. Native
`{{ line.title }}` runs and the standard Google Docs name column render this
emphasis; native PDF conversion retains the DOCX formatting. HTML, links and
unmatched emphasis markers remain literal text. Other placeholder values
keep their existing plain-text behavior. Previously issued files stay unchanged.

Templates are owned by one tenant and one seller legal entity. Uploading a
changed Word file creates an immutable draft version. Activating it retires the
previous active version without modifying documents that were already issued.

Contract template cards can be bound to one of the seven contract scenarios.
Invoice cards can be bound to either a payment request or an invoice-offer.
The order workspace then offers the matching template automatically, while an
unbound template remains a universal fallback.

Warranty months are frozen in the draft snapshot. Seller defaults prefill the
form; equipment defaults to 36 months when no value is configured. A value of
`0` explicitly means “do not include a contractual warranty block” (it does
not alter any mandatory statutory rights).

The native snapshot stores seller and customer party types independently.
Use the party conditions instead of writing one fixed preamble:

- `seller.individual_entrepreneur_self` / `customer.individual_entrepreneur_self`
- `seller.organization_statutory_body` / `customer.organization_statutory_body`
- `seller.signs_by_power_of_attorney` / `customer.signs_by_power_of_attorney`

Unknown customer signer position and authority basis remain empty strings in
customer records and new native snapshots. Native DOCX/PDF and legacy Google
outputs show handwriting lines with hints for applicable missing signing fields:
position for an organization, name and authority basis for a representative. Personal
signatures of individuals and entrepreneurs request no representative fields.
The position and name hints ask for the genitive case so the contract preamble
stays grammatical.
Known values are preserved. These output hints never become stored requisites.
Customer creation and OCR confirmation never infer “директора” or “Устава” from
missing, null, blank or an empty “действующий на основании” phrase. On update,
omitted fields preserve stored values; explicit null or blank input clears them.
Customer party type and signing mode still follow their existing rules.
Existing customer values and frozen/issued snapshots are not rewritten: an old
“директора” or “Устава” may be an explicitly confirmed fact.

### Party names in native documents

Contracts, invoices, proposals and work acts support five pairs:
**Продавец / Покупатель**, **Исполнитель / Заказчик**, **Подрядчик / Заказчик**,
**Продавец / Плательщик**, and **Исполнитель / Плательщик**.
In the order document form, acts and invoices default
to **Как в договоре**; an explicit selection overrides inheritance for that
new document only. Invoices may select a contract as their optional basis.

The selected basis takes precedence over order/template settings. New drafts
freeze the resolved pair in their snapshot, so later order changes do not alter
an issued document or its dependent act. Older native bases without this field
use their exact saved template revision when available; legacy customer
contracts use their stored party-role setting. Without a basis, the generator
uses order settings, a template override or an unambiguous pair found in its
text, then the contract scenario/default seller-buyer pair.

In template settings, **Названия сторон → По тексту шаблона** preserves automatic
recognition. An explicit pair sets the template fallback. Ordinary role words
in clauses, names and requisites keep their original spelling. New drafts check
literal party headings and declarations in the active branches against the
selected pair. Where both parties have formal quoted definitions, their quoted
references follow the selected pair and grammatical case. An unquoted use of
a changing defined term requires a compatible template or an explicit case
marker in a new template version. Selection readiness and draft creation check
before saving. Unmaterialized previews and issuance use the same projection.
Previously materialized copies and issued files retain their saved text.

For variable party names, use `{{ seller.role_nom }}` and
`{{ customer.role_nom }}`. The suffixes `gen`, `dat`, `acc`, `ins`, and `prep`
provide the other cases; `{{ document.role_type }}` exposes the frozen pair code.

Handwriting hints replace placeholders only; they do not rewrite literal
preamble text. Use the party conditions above to include a representative phrase
only for the appropriate signing mode. A legacy Google template with a fixed
representative preamble still needs a suitable template for a personal signature.
Private templates are not rewritten by this change.

### Conditions and formatting

For a conditional phrase, keep both markers and the phrase in **one paragraph**:

```text
{{#if seller.individual_entrepreneur_self}}{{ seller.legal_name }}, “Исполнитель”{{/if seller.individual_entrepreneur_self}} и {{ customer.full_name }}, “Заказчик”.
```

Multiple and nested inline conditions are supported in body text, headers,
footers, and table-cell paragraphs. Their opening and closing markers must
balance within that paragraph. Format individual words directly in Word or the
Google Drive DOCX editor: generation preserves the surviving text's bold/italic
formatting, quotes, and paragraph settings. It does not insert paragraph breaks
between inline branches or automatically normalize spaces and punctuation.

For an optional **whole block**, continue placing each marker in its own
paragraph. For optional table rows, each marker must occupy its own entire row.
These block markers and excluded blocks are removed during generation. Inline
and block conditions can coexist, but an inline condition cannot close a block
condition or continue into another paragraph or cell.

Manager creates TN-2 from the goods and basis document for the selected issuer.
TTN-1 additionally supports optional vehicle, driver, carrier, trip sheet and
route details. They can be entered when creating the draft or added later.
Each issuer needs an active DOCX version for the selected waybill type.

The TTN-1 template can print `transport.car_model`, `transport.car_number`,
`transport.driver_name`, and `transport.carrier`. Existing custom TN-2
templates retain access to these four legacy placeholders. TTN-1 also supports
`transport.trip_sheet_number`, `transport.freight_payer`,
`transport.loading_point`, and `transport.unloading_point`. Each of
`transport.loading` and `transport.unloading` has fields `performer`, `method`,
`arrived_at`, `departed_at`, and `downtime`. For example,
`{{ transport.loading.arrived_at }}` prints the local arrival date and time.
Downtime is entered in minutes and printed in hours and minutes. Missing route
and operation facts print as empty fields. These are printable forms.

## Legacy Google templates

The sections below document the compatibility placeholders used by the legacy
Google Docs/Sheets generator. Legacy mode remains optional and separate from
the native versioned DOCX workflow.

## Object Address

Use `{{object_address}}` in document templates when the act or another document needs the work site address.

The value is resolved from the order address first, then from the selected customer branch address. If neither is filled, the generator inserts an empty string.

## Contract Party Roles

Templates for acts and invoices may keep normal Russian role words:

- `продавец`
- `покупатель`

For acts and invoices only, the generator can replace these words and their common case forms according to the selected role type:

- `seller_buyer`: no replacement
- `executor_customer`: продавец -> исполнитель, покупатель -> заказчик
- `contractor_customer`: продавец -> подрядчик, покупатель -> заказчик
- `seller_payer`: продавец -> продавец, покупатель -> плательщик
- `executor_payer`: продавец -> исполнитель, покупатель -> плательщик

The role type can come from the contract template default, the open customer contract, or the order override.

## Base Document

Closing document templates for acts, ТН-2 and ТТН-1 can use a neutral base document reference:

- `{{base_document_type}}`
- `{{base_document_number}}`
- `{{base_document_date}}`

When the selected base document is an invoice, `{{invoice_number}}` and `{{invoice_date}}` are also populated. When it is a one-time order contract, `{{contract_number}}` and `{{contract_date}}` use that document.

For B2C templates (`retail_receipt`, `service_act`) the base document is populated as the public offer:

- `{{offer_url}}`
- `{{base_document_type}}`
- `{{base_document_number}}`
- `{{base_document_date}}`
- `{{date_text}}`
- `{{date_day}}`
- `{{date_month}}`
- `{{date_year}}`

## B2C Documents

Product receipt templates can use:

- `{{receipt_product_lines}}`
- `{{receipt_product_qty}}`
- `{{receipt_product_price}}`
- `{{receipt_product_total}}`
- `{{receipt_service_lines}}`
- `{{receipt_service_qty}}`
- `{{receipt_service_price}}`
- `{{receipt_service_total}}`
- `{{receipt_total}}`
- `{{receipt_total_in_words}}`

Service act templates can use:

- `{{equipment_primary}}`
- `{{equipment_list}}`
- `{{service_act_lines}}`
- `{{service_act_total}}`
- `{{service_act_total_in_words}}`

## Additional Conditions

Use `{{additional_conditions}}` in contract templates for order-specific terms. The value comes from the manager order document block.
Multiple filled lines are inserted with line breaks and without manual numbering. If the placeholder is placed in a numbered Google Docs paragraph, Google Docs continues the contract numbering for every line.

To hide the whole numbered paragraph when the field is empty, put the conditional block on its own numbered paragraph:

```text
6.5 Во всем остальном стороны руководствуются законодательством Республики Беларусь.
{{#if additional_conditions}}{{additional_conditions}}{{/if}}
7. Юридические адреса и реквизиты сторон.
```

In the Google Docs template the second line should be one numbered-list item after `6.5`. When conditions are filled, they become `6.6`, `6.7`, and so on. When conditions are empty, the whole line is removed and no empty numbered item remains.

## Финансирование и график договора B2B

В Manager откройте договор и раздел «Порядок оплаты». Плательщик берётся из
карточки заказчика. Источник финансирования выбирается отдельно. Набор условий
заполняет поля графика для проверки. Сверьте событие, доли и срок с проектом
договора. При отсутствии срока оставьте поле дней пустым. Для согласованного
своего источника выберите ручной ввод. Пояснение к этапу печатается вместе с ним.
Выбор бюджета не изменяет реквизиты. График сам по себе не подтверждает оплату.

Сохранённые условия доступны в `business_terms`. При создании и явном обновлении
состава используйте `POST /api/manager/document-system/orders/{order_id}/documents/payment-preview`
с тем же предложением, областью строк и окончательными условиями. Для черновика
передайте `document_id`. При `refresh_proposal=true` будут показаны текущие цены
вместо сохранённых. Устраните `error` и проверьте нулевой остаток `remaining`.
Версию `proposal_version` из этого ответа передайте в `expected_proposal_version`,
при PATCH также передайте `expected_revision` из параметров черновика.
Обычный PATCH без версии предложения сохраняет цены снимка. Заменяйте график
целиком с режимом. Для MCP см. [инструкцию](chatgpt-connector.md).

| Режим | Поля этапа и проверка |
| --- | --- |
| `percent` | Доля `share_percent`, всего 100%. Применяется и для прежних графиков без режима. |
| `fixed` | Сумма `amount` в BYN до копейки. При смене цены разницу исправляет оператор. |
| `category` | Один этап на каждую присутствующую категорию `equipment`, `materials`, `work`. Строки с неопределённым типом распределите через `line_ids` из предпросмотра. Версия учитывает категории. |

Расчёт использует итоговую цену строки после скидки и количество. Монтаж,
уже включённый в цену товара, второй раз не начисляется. Для раздельной оплаты
заведите товар и работы отдельными строками по согласованным ценам. Для ТН-2
оставьте товар, для акта выберите работы без товаров и то же основание.
Перед обновлением старого черновика на суммы или категории обновите состав.
Если есть правки Google Docs, пересборка требует отдельного подтверждения.

### Проверочная редакция DOCX

Для проверки на копии укажите контрольную сумму согласованного исходника
и точные фрагменты его текста. Если график уже выводится через поле, опустите
`--payment`. Пример для синтетической формы

```bash
python3 scripts/prepare_contract_payment_template.py source.docx review.docx \
  --expected-sha256 "$REVIEWED_SHA256" --funding 'собственные средства заказчика' \
  --payment 'полная предоплата до начала работ'
```

Скрипт создаёт новый локальный файл. Абзац источника использует
`{{ contract.funding_source }}` внутри условия `contract.has_funding_source`.
Для оплаты оставьте один блок `{{ payment.summary }}` или одну таблицу
`payment_schedule`. В таблицу включите `payment.due_event` с полным сроком,
долю для процентов или сумму для денежных графиков, категорию при распределении
по категориям и `payment.note` для пояснений. Уберите фиксированные фразы об оплате,
дубли и утверждения о полученном авансе. Автоматическая проверка распознаёт
известные конфликты. Сверьте весь DOCX и PDF, включая роли и гарантию, с
согласованным проектом. Загрузка и активация версии выполняются отдельно.
Прежние снимки и файлы выпуска не переписываются.
