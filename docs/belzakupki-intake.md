# Belzakupki → Kitlane incoming leads

Belzakupki is an independent service. Kitlane consumes its tenant/profile-scoped
HTTP API, without database access or embedding its scraping/OCR dependencies.

## Direct push intake (#849, first release slice)

`POST /api/integrations/tenders/leads` accepts **one native opportunity** from
the same source contract as the existing pull feed. It uses a separate inbound
Bearer key, not a Manager token or the outbound `BELZAKUPKI_INTEGRATION_KEY`.
The endpoint is disabled by default; this release does not configure or activate
the external publisher. Existing scheduled import settings remain authoritative.

```dotenv
BELZAKUPKI_LEAD_PUSH_ENABLED=false
BELZAKUPKI_LEAD_PUSH_API_KEY=
```

Activation requires a protected dedicated key on both API nodes and the existing
`BELZAKUPKI_IMPORT_TENANT_SLUG` / `BELZAKUPKI_IMPORT_STOREFRONT_SLUG` destination.
The destination must be the active system tenant and its active default
storefront, outside demo read-only mode. The request cannot choose a destination.
App-role/readiness fencing and the PostgreSQL writable-primary check also apply.
Disabling the flag and redeploying stops push intake without deleting orders or
changing pull configuration. No migration is added by this slice.

Example source shape (IDs must come from the producer, never be synthesized):

```json
{
  "id": 123,
  "profile": {"id": 7, "name": "HVAC"},
  "score": 0.91,
  "relevance_status": "confirmed",
  "eligible": true,
  "reason": "Air conditioning equipment",
  "updated_at": "2026-10-09T10:00:00+00:00",
  "tender": {
    "source": "goszakupki",
    "external_id": "source-tender-id",
    "title": "Air conditioning equipment procurement",
    "customer_name": "Source buyer",
    "url": "https://example.org/tenders/source-tender-id",
    "deadline_at": "2026-11-01T10:00:00+00:00"
  }
}
```

The typed schema rejects unknown fields, non-positive or string IDs,
non-boolean eligibility, naive timestamps, non-finite numbers and unsafe source
URLs. Source URLs must be HTTP(S), without credentials or whitespace. Serialized
validated source evidence is limited to 64 KiB; this is a model validation bound,
not a raw HTTP transport-size limit. Optional fields and their limits are in
[OpenAPI](../openapi.json).

A successful `200` returns `order_id` (nullable), `outcome` (`created`, `updated`,
`unchanged` or `skipped`), `source` and `external_id`. Creation follows the same
eligibility, deadline and `rules_only` rules as pull. Nonactionable new records
are skipped; existing records receive source updates without reopening workflow.
The canonical procurement URL, when explicitly supplied and validated, identifies
one order across mirrors within the configured tenant/storefront. Otherwise the
native source/external ID identifies it, including concurrent pull/push and
multiple profile matches. Manager fields and
reviewed enrichment remain authoritative. Older match updates are ignored;
an older different profile can be recorded without replacing newer tender data.

Both transports take the same checkpoint lock before upsert. Push may initialize
the shared checkpoint but never advances an existing pull cursor or its timestamp.
It performs no source HTTP request, customer creation, qualification, pricing,
document generation or messaging. Existing optional shadow observation remains
best effort after commit. Logs contain outcome/failure codes, not source text or
credentials. Default request-validation errors may echo offending input values;
the producer must put credentials only in the Authorization header.

Missing/wrong credentials return `401` (`invalid_integration_credentials`) when
the intake is configured. Disabled/incomplete configuration or an unwritable
database returns `503` (`tender_intake_unavailable`); unavailable destination
returns `403` (`tender_intake_scope_denied`); invalid source payload returns `422`.
The outer HA fence may instead return `503` with `api_write_fenced` before routing.
Retry a transient failure with the same native opportunity; do not invent a new
match ID. Wiring the producer and integration settings/status are subsequent
slices of #849; this endpoint alone does not complete the full integration.

## Runtime configuration

The active-primary scheduler imports at most one page per interval. Standby
scheduler fencing remains unchanged. Configure protected `.env` on **both** API
nodes so the selected primary can own the same import after failover:

```dotenv
BELZAKUPKI_IMPORT_ENABLED=true
BELZAKUPKI_TENDER_MARKET_ENABLED=true
BELZAKUPKI_API_BASE_URL=https://belzakupki.internal
BELZAKUPKI_CONNECT_IP=10.77.0.1
BELZAKUPKI_CA_DER_BASE64=<base64-of-private-ca-public-certificate>
BELZAKUPKI_INTEGRATION_KEY=<protected-service-key>
BELZAKUPKI_IMPORT_TENANT_SLUG=mvn
BELZAKUPKI_IMPORT_STOREFRONT_SLUG=main
BELZAKUPKI_IMPORT_INTERVAL_MINUTES=5
BELZAKUPKI_IMPORT_PAGE_SIZE=100
BELZAKUPKI_IMPORT_INCLUDE_RULES_ONLY=false
BELZAKUPKI_IMPORT_TIMEOUT_SECONDS=10
```

### Private collector transport

Both API nodes connect to the Belarus WireGuard IP directly. Only the collector
client overrides the socket destination, preserving the original HTTP Host
and TLS server name for routing and certificate verification. No public DNS
record, host file change or domain renewal is needed. The collector still
fetches procurement sites from Belarus regardless of the active Kitlane node.

On the shared Belarus host keep this site alongside the existing Caddy sites.
The allowed peers are the Netherlands WireGuard peer and the observed local
Docker gateway after NAT. Recheck both if networking changes. Match the TCP
peer, never a forwarded header. The collector still authenticates every feed,
detail and document request.

```caddyfile
belzakupki.internal {
    tls internal
    @intake {
        remote_ip 10.77.0.2 172.18.0.1
        method GET
        path /healthz /api/v1/opportunities /api/v1/tenders/* /api/v1/tender-market/publications /api/v1/tender-market/tenders/* /api/v1/invitations/tenders/goszakupki_by/*
    }
    handle @intake {
        reverse_proxy api:8000
    }
    handle {
        respond 403
    }
}
```

- Back up the shared Caddyfile under the deployment locks. Validate the candidate
  and reload Caddy, preserving the bind-mounted file inode. Compare the loaded
  configuration with the file and recheck the public API. Preserve the Caddy
  data volume across releases and restarts.
- Read only the **public root certificate** from Caddy over trusted SSH.
  Compare its SHA-256 fingerprint on the host and at provisioning. Set
  `BELZAKUPKI_CA_DER_BASE64` to the single-line output of this command on both
  nodes. Never distribute a key or pin the short-lived server certificate.

```bash
docker exec belzakupki-caddy-1 cat /data/caddy/pki/authorities/local/root.crt \
  | openssl x509 -outform DER | openssl base64 -A
```

- Stage the URL, IP and public CA in the protected environment under each project's
  `.deploy.lock` and use the normal Patroni app rollout. This CA is only
  trusted by the collector clients. They verify the hostname and ignore
  proxy settings. Public HTTPS deployments leave the IP and CA settings empty.
- Check from each API container that `/healthz` returns 200, anonymous
  opportunities return 401 and both authenticated feeds return 200. Verify
  unrelated paths, POST and an external request with spoofed forwarding
  headers return 403. Keep credentials and opaque cursors out of logs.
- When invitation lookup is enabled, verify the exact Goszakupki route
  from each node. A GET without a key returns 401. POST and a different
  invitation source return 403. From the primary, verify a known public
  number and one of its listed originals with the collector client. A 403
  before the request reaches the collector can mean that the private Caddy
  allowlist lacks the invitation path. Keep the existing method and peer
  restrictions and do not forward all of `/api/v1/*`.
- On the active primary check for `BELZAKUPKI_IMPORT_DONE` through the end of
  a fresh sweep and a new `tender_market_checkpoint.completed_at`. Compare
  active publications and eligible matches against the scoped feeds. The first
  sweep and recovery after a 12-hour interruption request a signed 30-day
  history window. Only notices already collected upstream can be recovered.
  The archive shows matches and review candidates with known submission
  deadlines in the last 30 days. It does not create leads or expose CRM links.
- On failure restore the previous trusted private configuration or disable
  both scheduled imports until repaired. Preserve checkpoints and never
  revert to an abandoned domain. Re-provision the public root if the local
  CA is replaced.

### Контроль приёма

В разделе «Тендеры» Manager показывает последний успешный поиск каждой
площадки, время полного обхода рынка и для системной витрины время принятого
пакета входящих. После двух часов без обновлений успешный поиск помечается
устаревшим. Блокировку площадки видно отдельно, даже если API работает.

Ошибки приёма входящих и обновления рынка учитываются отдельно в
`tender_market_checkpoint.monitor`. После трёх ошибок подряд и при восстановлении
пишется `TENDER_FEED_TRANSITION`. Уведомления получает только привязанный
владелец платформы с включённым Telegram. Пустая корректная страница
считается успешной. Проверяйте доступность сервера отдельно, остановленный
планировщик сам сообщить о сбое не сможет.

Для сравнения правил возьмите сообщения `TENDER_PROFILE_SHADOW` одного
обхода от `first=1` до `terminal=1` при неизменной версии профилей.
`accepted_excluded` и `accepted_review` показывают, какие принятые совпадения
новые правила исключат или направят на проверку. `declined_match` показывает
дополнительные совпадения среди допустимых записей. Счётчики включают зеркала.
Сверка не меняет отбор, сделки и рассылки.

### Карточки тендеров в Telegram

«Можно рассмотреть» приходит со звуком. «На проверку» и «Мимо» приходят
без звука. В начале карточки виден предмет закупки. Заказчик, контакты
и место работ вынесены в отдельные поля. Ниже указаны срок по Минску,
подтверждённый объём и оценочный бюджет, когда эти сведения доступны.
Кнопки открывают Manager и площадку закупки при наличии проверенной ссылки.

Плановый импорт ищет вложения по сохранённым публикациям одной закупки.
Для PDF он читает оригинал и распознаёт сканированные страницы. Если части
документов нет или её текст нельзя надёжно извлечь, бот указывает причину в той же
карточке без нового сообщения. Перепроверка продолжается в течение двух суток
после первого импорта. При подтверждении подходящей закупки бот обновляет
карточку и один раз отправляет уведомление.

Для отдельной темы включите поддержку тем у бота в BotFather, создайте тему
«Тендеры» в личном чате и настройте JSON-объект `TELEGRAM_TENDER_TOPIC_IDS` в
окружении API на обоих узлах. Ключ — Telegram ID личного чата получателя,
значение — `message_thread_id` этой темы, например `{"123456789":42}`.
Пустой объект или недоступная тема возвращает доставку карточек в основной чат
с сохранением настроек звука.

The API key belongs to the configured source tenant. Belzakupki's optional
`INTEGRATION_PROFILE_IDS` allowlist restricts the first rollout to the existing
HVAC profile. Do not point the importer at another customer's source key or
change destination slugs to implicitly merge their data.

## Data and recovery contract

- New eligible, AI-confirmed tenders create `Order(status=new_lead)` and therefore
  appear in the existing Manager inbox. No Customer is invented. The customer
  name can be shown directly from the source metadata until staff qualifies it.
- The unique order fingerprint includes a provider namespace and either a
  validated canonical procurement URL or native source/external ID, under
  destination tenant/storefront scope. Multiple matching profiles and explicitly
  linked mirrors create one order; metadata retains every native source reference
  and match ID for scoped document access.
- Full scans deliberately replay rows. Unchanged fingerprints are skipped;
  changes, including rejected/expired states, update only provider-owned metadata.
  Staff comments, titles and workflow status are never overwritten or reopened.
- `rules_only` means the AI analysis was bypassed, not that it confirmed relevance.
  It is excluded by default. Enabling it is an explicit operational choice.
- A new `belzakupki_import_checkpoint` row stores the opaque cursor. Page writes
  and checkpoint advancement commit together. The checkpoint is locked before
  writes; a stale concurrent page cannot advance it. The terminal page resets
  to null so the next interval begins a fresh scan and sees older record updates.
- A page fetch retries a read timeout once before any page writes.
- A failed page leaves the cursor unchanged and is retried at the next interval.
  Logs use `BELZAKUPKI_IMPORT` / `BELZAKUPKI_IMPORT_FAILED` without the API key.
  These are current-state reconciliations, not a deletion/event archive.

## Cross-source procurement identity

Optional `tender.canonical_url` is validated independently of the producer.
Supported exact routes are Goszakupki
`/{marketing,etrade,request,single-source,single-source-reference,limited,auction,other,two-stage-first,two-stage-second}/view/<positive-id>`,
IceTrade `/tenders/all/view/<positive-id>`, and BUTB
`/auctions/viewinvitation.html?auction=<identifier>` on `zakupki.butb.by`.
Goszakupki's procedure kind and BUTB's auction parameter remain part of identity.
Homepages, documents, lookalike hosts and URL credentials are rejected. Titles,
buyer names and amounts never establish equality.

For example, IceTrade `1407896` explicitly links to
`https://goszakupki.by/limited/view/3836760` in its platform-access row. Both
arrivals should use one incoming order. Native source fields remain available;
the canonical link does not authorize access to another source's documents.

Previously imported orders are adopted lazily on replay, preserving manager
fields, reviewed enrichment and status. Existing historical duplicates are not
deleted or merged: intake reuses an existing candidate and records the other
order IDs as identity conflicts, preventing another incoming order. Conflicting
original references require review rather than silently changing identity.

Release this API consumer before enabling canonical export in the collector:
the previous strict push schema rejects unknown fields. No database migration or
backfill is required. Rollback the collector first if the consumer must return
to a version without `canonical_url` support. A normal full feed scan then
reconciles available source evidence through the existing checkpoint lock.

## Source documents in the inbox

The opportunities feed can report `tender.document_count` and
`tender.document_inventory_complete`. They describe the selected source at import
time. A null count means unknown. A positive count is a lower bound unless the
flag is true. Only a confirmed zero means the source reported no files. The
Manager inbox exposes these fields under `item.tender`. The source card exposes
them alongside `originals`. Neither the local `attachment_count` nor the saved
originals determine the number of files on a publication. Listing the inbox
does not fetch source details, download files or call an analysis provider.

## Saved tender studies

**Изучить документы** first reads `GET /api/manager/orders/{order_id}/source-study`.
Only the live platform owner in the system company and selected storefront
can see private evidence. The inbox includes a single batched summary query
for eligible orders. The source card exposes the same summary. Archived
orders must be restored before opening private work. Mail and connector
tools keep their separate authorization and data contracts.

On first use, `POST source-draft/prepare` saves a preview and inventory without
invoking AI. An incomplete list cannot establish that the publication has
no documents. `POST source-evidence-jobs` verifies one to eight selected IDs.
For larger sets, select the remaining files in another group. Earlier originals
may be hashed again to verify that the publication is still compatible.
Repeated reads, including polling after a reload or process restart, use
`GET source-study`. A superseded job ID can return 404. Read the current
state by order, including its last successful report and any failed attempt.

**Проверить изменения** runs `POST source-study/check` to compare the
publication, inventory and known original bytes without analysis. If the
source is unavailable, the existing report remains readable. A citation
download includes `expected_sha256`. A replacement under the same ID returns
409. When intentionally repeating analysis, submit a unique `request_id`
and `force=true`. Keep that ID on transport retry. An expired worker with an
unknown provider outcome requires explicit confirmation. No background replay
runs on deployment or model change.

PostgreSQL holds the latest successful evidence and current attempt per
company, storefront, order and publication identity, plus one versioned working
draft per scoped order. New successes supersede previous versions. Failed
refreshes retain the last good report. Draft saves replace the previous working
copy. Neither table has a time-based expiry. Physical deletion of the order
cascades to both tables. Document bodies and signed download URLs are excluded
from the inventory. Private work never populates public tender-market rows.
The additive migration needs no backfill. Roll back the application with both
tables intact. A schema downgrade deletes this private work.

## Manager review and source documents

**Проработать** and **В переговоры** share the same report. The owner opens
`GET source-draft`, preparing missing metadata on first use. Other authorized
managers retain the existing `GET source-preview` workflow. The collector uses
the integration key and intake profile to resolve the saved provider identity.

The preview is read-only. It combines collector fields and bounded extracted
document text, proposes customer type and contacts, and separates explicitly
identified service sites. The original document opens through an authenticated
Manager route; selected originals are copied to private order attachments only
after manager confirmation. When the primary GIAS publication has no attachments,
Manager checks the recorded native reference to the same procurement on Goszakupki.
The preview links to that publication and uses its attachments. Downloads and
confirmed original attachments retain the native Goszakupki document identity.

A manual edit triggers `PUT source-draft` with the last `expected_version`.
A competing edit returns 409. Save and close leave the CRM, personal read
state and attachments untouched. Only an explicit `POST source-draft/analyze`
fills additional fields from selected originals using AI. Resume an active
draft through GET. Verify manual edits before replacing them. The separate
`POST source-apply` command checks `expected_draft_version` under the order
lock before committing a decision. A stale version returns 409.

The review proposes a scenario from the procurement title or extracted scope.
A relocation of the same unit uses **Работы** and preserves the dismantling,
transfer and installation in the reviewed scope. A missing scenario or customer
appears next to the action. **В переговоры** confirms the reviewed data and
opens an editable proposal on the same order. The proposal starts without
pricing from the tender budget.

**Проверить полноту и цитаты** in **Документы** downloads the selected originals from the same verified
publication. Manager shows per-file completeness and document quotes with page,
Word fragment, spreadsheet row or ZIP member. Missing PDFs, pages with low OCR
confidence, skipped archive members and analysis limits keep coverage partial.
RTF rows and paragraphs are read as text fragments. The combined analysis limit
reserves capacity for selected originals and members of their archives.
Provider failures can still return literal evidence extracted locally. The
verification runs in the background and uses system-company owner access.
See [saved tender studies](#saved-tender-studies) for recovery and lifetime.

Customer drafts carry source-backed requisites. The collector reads the buyer
UNP and address
from explicitly labelled rows, excluding platform operator details. The preview
checks the UNP against the existing public registry lookup; an outage leaves the
source draft reviewable with a warning. Documented branches remain separate
choices, with their own UNP and bank account. Existing customer fields are filled
only when missing and the reviewed party identity matches; staff values remain
authoritative. Contacts retain their purpose and supporting document text.
A matching customer already linked to the order takes precedence over other
UNP matches. Other matching cards produce a warning; historical orders are not
relinked or customers merged by source review.

The submission marker distinguishes an explicitly stated email destination from
submission through an electronic platform. A generic contact email, a deadline,
or the procurement amount does not establish a submission channel. Missing or
conflicting instructions show that the method needs clarification. Confirmation
stores the marker and contact evidence in order source metadata.

UNP input and OCR use the same numeric-field rules: known lookalikes such as
`З` → `3` are normalized, while unknown characters and identifiers longer than
nine digits are rejected. These replacements never apply to email or names.
Bank identifiers use their existing separate validation. AI input includes all
selected extracted texts up to a shared 180,000-character limit; exceeding the
limit fails explicitly rather than silently dropping later documents. A source
document with truncated text must be re-extracted or reviewed manually.

Applying reviewed data links an existing tenant customer or creates a customer
with the chosen party type, then saves source work details and distinct object
addresses. A new lead advances to negotiation only after a customer is linked
and a scenario is selected. The reviewed scenario updates the order workflow
and service type together. Previously entered order fields remain authoritative
unless the manager explicitly changes them; reopening review starts
from the saved reviewed enrichment. Repeated application reuses already attached
source documents and object addresses. This path has no automatic backfill:
existing orders such as #455 are enriched when a manager opens and confirms the
source review.

For **Продажа и монтаж**, applying reviewed objects also appends equipment to
the selected draft proposal when the full model has exactly one match in the
manager's scoped catalog, a current selling price and enough available stock
for the summed quantity across objects. Matching ignores case, whitespace and
equivalent dash characters; it never uses partial model names. The explicit
`(WF)` marker on an indoor/outdoor pair is accepted only when both canonical
component models match and the catalog confirms built-in Wi-Fi. The price and
cost come from the same storefront and supply projection as manual selection;
unknown cost produces a warning. Adding a line does not reserve stock.

Ambiguous, incomplete, unavailable or unpriced items remain for manual
selection, with a saved report in source review. Existing proposal lines keep
their quantity and price. A source provenance ledger survives importer refresh
and prevents repeated review from duplicating items or recreating equipment a
manager removed. Installation is added separately through
**Добавить стандартный монтаж** or the editable installation estimate.

Changing the scenario to **Продажа и монтаж** reuses confirmed saved equipment
even when a later source apply omits `objects`. Explicit `objects: []` clears the
reviewed list; `objects: null` suppresses equipment transfer for that apply.
Models with no known object address remain reviewable without inventing an
address or an installation allocation.

The collapsed source card reads saved reviewed evidence and already attached
originals locally. Expanded details show model quantities, original filenames,
literal installation facts and the complete reviewed request text on demand.
Files open through authenticated Manager attachment access. The card requires
an active attachment link to the scoped order and the same source identity.
Route lengths such as 5/8/10 metres are evidence to verify by room; they do not
silently become priced installation lines or a guessed equipment allocation.

**Добавить из заявки** loads a read-only preview through
`GET /api/manager/orders/{order_id}/source-equipment?proposal_id=...`.
`POST` to the same path appends only selected eligible products after verifying
the preview fingerprint, current stock, price and draft status under the order
lock. Manual lines keep their price and quantity. Removed equipment needs the
separate unchecked restoration choice; equipment previously added to another
proposal is labelled as a repeat addition. Each explicit command carries an
idempotency ID: retrying it cannot recreate a line removed after that command.
The editor saves pending changes before this action and awaits a fresh order
projection before allowing further edits. No stock reservation occurs.

Apply migration `e64f5a6b7c8d` through the normal reviewed deployment path before
starting this importer. Disabling `BELZAKUPKI_IMPORT_ENABLED` and redeploying
stops new intake without deleting orders/checkpoints. Rollback of application
code does not require dropping the additive checkpoint table.

## Shared-host deployment

Follow [the deployment guard](deployment.md) to enable the root-owned marker on
the Belarus host. The guard pauses only Belzakupki scheduler and worker during
Kitlane migration/deploy, preserves the existing stopped/running state, and
restores it on success or failure. It does not change Caddy, PostgreSQL, Redis,
or Belzakupki API routing. A busy worker must finish gracefully within the
configured wait or the deployment aborts; the guard never forces a job kill.

## Procurement stages and price enquiry history

Manager can explicitly associate an announced procurement with an earlier
price enquiry, including an archived enquiry or one already qualified into an
order. The two Orders retain their source IDs, proposals, documents, statuses
and archive history. The inbox and order workspace show navigation in both
directions. A manager can remove the association; its creation and removal are
audited on both records. Buyer names and similar titles never establish a link
automatically. An unmarked source can be explicitly marked as a price enquiry
when selecting it.

Business stages are price enquiry, price sent, announced/preparing, submitted
and completed. The current stage's deadline is optional and displayed in Minsk
time. Manual context is stored separately from importer metadata and used by
deadline sorting before pagination. The original publication and source dates
remain available. A linked price enquiry, an already submitted bid or a
completed procurement is excluded from automatic missed-deadline archiving.
Other incoming cards retain the existing 24-hour grace and restore policy.

`GET/PATCH /api/manager/orders/{order_id}/tender-workflow` reads or updates the
scoped context. The `/price-enquiries` child route lists bounded candidates;
`PUT/DELETE /price-enquiry` creates or removes an explicit association. Commands
lock both Orders in ascending ID order and preserve tenant/storefront boundaries.
Repeated association with the same target or repeated removal is safe; changing
the target requires removing the existing association first.

### Release scope and rollback

Acceptance covers explicit linking/unlinking, archived/qualified sources,
independent deadlines, importer preservation, scope isolation and the existing
document/email workflows. Platform submission, automatic matching, reminders
and AI qualification are outside this release.

The additive migrations `t1089chain01` and `t1089scan02` create independent
context/link and registration-certificate tables without backfilling Orders or
replacing business documents. Deploy through the normal migration/image gates.
Application rollback can leave the new tables in place. Do not downgrade/drop
them in production after use: that would discard manually saved history and
certificate metadata.

## Verification

Before activation, verify source API 401 without a key, a scoped successful page
with the protected key, and the actual destination tenant/storefront. Check the
source `/api/health` and `/api/ready`. After deployment inspect scheduled import
logs/checkpoint and confirm created orders through the existing inbox API.
A valid page with no eligible current tenders must create **zero** test or fake
leads. Idempotency, rollback, scope isolation and concurrency are covered in
`test_belzakupki_import_service.py` and `test_belzakupki_import_concurrency.py`.
Direct push contract, no-write gates, shared concurrency and checkpoint
preservation are covered in `test_belzakupki_intake_schema.py` and
`test_belzakupki_lead_push.py`. Release acceptance for this disabled slice reads
configuration/schema and runs public smoke checks; it inserts no production
test leads.

### Recovered GIAS documents

When the collector supplies a public Goszakupki inventory for a GIAS detail,
Kitlane checks the returned `documents_source_url` against the exact saved
procedure. Downloads stay on the scoped GIAS route. The order retains its
reviewed source when a second publication supplies a newer snapshot.
Manager approval for adding originals to an order remains unchanged.

### Invitations in incoming mail

Opening a saved message recognizes native Goszakupki links, auction numbers
such as `auc0003959649` and explicitly labelled six to eight digit Goszakupki
numbers. Only the displayed body, subject and canonical links from the HTML
body are used. Identical IMAP re-import can recover missing alternative links.
No external request runs while listing or opening mail.

The system owner selects a procedure returned in `tender_invitations`. Manager
uses `/api/manager/mail/messages/{message_id}/invitations/{procedure}` for
preview, `/documents/{document_id}` for private originals and `/evidence-jobs`
for explicit verification. A job belongs to that mailbox message, procedure
and storefront. It is process-local and may need restarting after deployment.
Manager selects up to eight documents for DeepSeek. No email text is submitted.
Check both coverage and cited findings. Extra files remain downloadable.

Enable `INTEGRATION_INVITATIONS_ENABLED=true` only for the trusted collector
integration. It can read public Goszakupki procedures outside matched profiles.
Only a unique indexed number or an exact verified link can resolve. A missing
or conflicting match requires clarification. A review creates no order and
sends no mail. The reply action opens an editable draft with the original
account and available thread headers. Normal approval and sending rules apply.
