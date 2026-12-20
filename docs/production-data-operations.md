# Production data operations

Read this guide before production data operations and the matching operation
runbook before executing it. Start with read-only reports; the execution gates
below remain mandatory. Deployment and HA procedures are in
[deployment](deployment.md) and [API HA](api-ha-runbook.md).

Production server intentionally runs from Docker images only (no git checkout in `/opt/air-api`).

1. Trigger path:
   - Backend deploy pulls immutable GHCR API images. Active Telegram polling is deployed separately; see [bot service boundary](bot-service-boundary.md).
   - Optional post-deploy ops run via `scripts/ops_post_deploy.sh`.
2. Safe defaults:
   - `OPS_MODE=report_only`
   - `RUN_NORMALIZE_LEGACY=false`
   - `RUN_BACKFILL_BRAND_SERIES=false`
   - `RUN_SAFE_BRAND_CLEANUP=false`
   - `RUN_CLEANUP_LEGACY_LINKS=false`
   - `RUN_REPORT_LEGACY_LINKS=true`
   - `DRY_RUN=true`
3. Manual commands on prod:
   - System bank mail journal: use the [Manager archive preview and confirmation](mail-workspace.md#проверка-и-добавление-архива). Check counts before indexing saved notices. No payment replay or mailbox changes.
   - Report only:
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/report_legacy_tag_links.py`
   - Report CRM branch candidates (orders grouped by customer/address):
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/report_customer_branch_candidates.py --min-orders 2 --only-candidates`
   - CRM branch backfill dry-run (safe default):
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/backfill_customer_branches.py --min-orders 2`
   - CRM branch backfill execute (manual-only):
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/backfill_customer_branches.py --min-orders 2 --execute`
   - CRM branch backfill for one customer (recommended first run):
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/backfill_customer_branches.py --customer-id 123 --execute`
   - Tenant-scope historical report (primary-only):
     - Lead/Order: `python3 scripts/backfill_lead_order_tenant_scope.py --limit 1`
     - Customer/OCR: `python3 scripts/backfill_customer_tenant_scope.py --limit 1`
     - The production contract is complete. Both commands should report no
       candidates and `contract_ready=true`; do not execute them unless the
       schema was deliberately rolled back to the expand phase.
   - Shared catalog grant report (read-only plan):
     `python3 scripts/manage_shared_catalog_grant.py plan --manifest config/shared_catalog_grants/polotsk.json --desired-status active`
   - Shared catalog grant execution is manual-only: review the plan and run only
     its emitted, expiring `reviewed_execute_command`; repeat fresh plans until
     `complete=true`.
   - Tenant staff production plan/execute:
     use the manual `Provision Tenant Manager` GitHub workflow from an exact
     reviewed `main` SHA. Review its sanitized plan artifact, then execute with
     `apply=true`, the exact `plan_digest`, and the temporary protected
     `TENANT_MANAGER_ONE_TIME_PASSWORD` environment secret. Delete that secret
     immediately after the run; see [tenant manager provisioning](tenant-manager-provisioning.md).
   - Tenant demo fixture plan (read-only default):
     `python3 scripts/setup_tenant_demo.py plan --tenant-id 35 --storefront-id 36`
   - Installation grid reset (read-only discovery default):
     `python3 scripts/manage_installation_grid_rollout.py plan`. Review the exact
     all-tenant price and coverage report, deployed web/legacy/Manager guards,
     then use only a fresh signed plan's emitted command on the primary; see
     [installation grid rollout](installation-grid-rollout.md).
   - Tenant demo execution is primary-only and manual-only. Require an empty
     target CRM and two positive-price allowed offers, review the exact expiring
     plan, and run only its emitted command under the production deploy lock;
     see [tenant demo setup](tenant-demo-setup.md).
   - Product media URL audit/plan (read-only default):
     `python3 scripts/manage_product_media_url_backfill.py plan --manifest config/product_media_url_backfills/polotsk-presentation-v3.json`
   - Indoor form filter repair: start with the read-only plan, then use its
     exact digest on the verified primary; see [indoor form repair](catalog-indoor-filter-repair.md).
   - Complete-system selection kind/capacity repair: review the exact 34-row
     plan, legacy manual-kind decision and blocked TCL source conflict; use
     [selection repair](catalog-decision-selection-repair.md) before execution.
   - Confirmed MDV Wi-Fi correction: use the separate read-only plan and its
     exact digest; see [Wi-Fi repair](catalog-indoor-filter-repair.md#подтверждённые-исправления-wi-fi).
   - TCL mixed-series Wi-Fi feature correction: use the exact read-only plan
     and digest; see [TCL feature repair](catalog-indoor-filter-repair.md#встроенный-wi-fi-у-смешанных-серий-tcl).
   - Biocond MDV price catalog correction: use the exact read-only plan and
     digest after inspecting the [MDV price audit](catalog-mdv-price-audit.md).
   - Biocond MHI price and catalog onboarding: review the fresh sheet, both
     model codes, catalog duplicates and exact plan digest in the
     [MHI onboarding runbook](biocond-mhi-onboarding.md).
   - Source-reviewed MDV/TCL/MHI specifications, series and features: use the
     exact expiring plan from the [Biocond source repair](catalog-biocond-source-repair.md).
   - Source-reviewed electrical supply for semicommercial models: use the exact
     82-product expiring plan from the [power supply repair](catalog-power-supply-repair.md).
   - User-confirmed MDV Wi-Fi statuses and legacy tag retirement: run the two
     separate exact plans in order; see [Wi-Fi source of truth](catalog-wifi-source-of-truth.md).
   - Product media URL execution is primary-only and manual-only. Resolve every
     manifest blocker, review the exact source hashes/locations, and run only
     the fresh plan's expiring `reviewed_execute_command`; see
     [product media URL backfill](product-media-url-backfill.md).
   - Brand logo CDN plan (read-only default):
     `python3 scripts/manage_brand_logo_cdn_backfill.py plan`
   - Reviewed feature media publication (read-only default): use the exact
     guarded manifest and expiring digest from
     [feature media publication](feature-media-publication.md).
   - Brand logo execution is primary-only and accepts only the expiring token
     printed by a fresh ready plan. It is limited to the six exact reviewed
     legacy logo URLs and records SVG/WEBP files in the media library.
   - Normalize:
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/normalize_legacy.py`
   - Backfill brand/series:
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/backfill_brand_series.py`
   - Backfill + safe brand cleanup:
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/backfill_brand_series.py --safe-brand-cleanup`
   - Cleanup dry-run:
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/cleanup_legacy_tag_links.py`
   - Cleanup execute (manual-only):
     - `docker compose -f /opt/air-api/docker-compose.prod.yml exec -T app python3 scripts/cleanup_legacy_tag_links.py --execute`
4. Policy:
   - Cleanup is manual and explicit only.
   - CRM branch backfill is manual-only and starts from dry-run.
   - Tenant-scope backfill execution is retired after the contract migration.
     The retained scripts are report-only unless an expand-schema rollback was
     explicitly reviewed.
   - Shared catalog grants are system-owned. Empty onboarding offers never mean
     share-all, and tenant managers cannot run grant sync or edit inherited
     prices.
   - Tenant staff production provisioning must resolve exactly one healthy
     Patroni primary, use the exact pinned active immutable app container, share
     the `production-release` concurrency group and per-project `.deploy.lock`,
     and accept the password over stdin only. Never add arbitrary SSH commands
     or dynamic secret-name inputs to this workflow.
   - Product media URL repair never widens storefront allowlists and never
     mutates supplier/cost/price data. External sources require an explicit
     rights review and exact host boundary.
   - Post-deploy smoke-check must pass (`/api/health`, `/api/v1/products?limit=5`, `/api/v1/filters/config`) before considering deploy successful.

## Notes

- `docker-compose.yml` service names are `app`, `db`, `web`, `bot` (not `mvn-app`).
- Production SSH access uses `mvn-api-nl` for the Netherlands API node,
  `mvn-api-by` for the Belarus API node (formerly `zakup`), and `mvn` for the
  storefront host; see [SSH access](deployment.md#ssh-access).
  Internal Patroni member names, CLI node selectors, GitHub variables, paths and
  compose directories still use `mvn-api` and `zakup`; changing operator SSH
  aliases does not rename those identifiers or determine the current primary.
- `scripts/normalize_legacy.py` uses shared normalization logic from `services/spec_normalizer.py`; keep both in sync.
- Legacy SQLAdmin was removed; manager app (`manager_frontend/`, Vue) is the internal admin UI.
- Manager list endpoints enforce pagination limits (`limit <= 100`); keep frontend requests within this bound.
