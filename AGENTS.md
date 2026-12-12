# MVN / Kitlane agent guide

## Working contract

- Define the requested outcome and a check that proves it; use a short plan only
  for multi-step or risky work. A requested fix includes in-scope edits and tests;
  honor existing authorization. Analysis-only requests stop at findings.
- Inspect the branch and working tree; preserve unrelated work. Fix the cause,
  keep the change cohesive, and review the diff before publishing.
- After verified changes: commit, push, PR, green CI, then squash merge per
  [Git workflow](docs/git-workflow.md). Never push directly to `main`. For a
  merged change, verify CI and the release gate for the exact merge SHA. If it
  deploys, verify rollout and smoke checks; for the docs-only no-op, verify
  release was skipped rather than running production checks.

## Boundaries

- Backend: FastAPI + SQLModel. `routers/` handles HTTP, `services/` owns
  business logic, and `crud/` owns persistence; no direct DB business logic in routers.
  Keep blocking I/O off the async event loop.
- Internal product workflows belong in `manager_frontend/` + `routers/manager_*`.
  SQLAdmin is removed; never reintroduce legacy `/admin` workflows.
- Public storefront UI, assets, tests and deployment for `mvn.by` and partner
  storefronts built on the shared platform belong in `mvnby/mvn-web`. This
  repository owns the backend HTTP contracts and tenant/storefront boundaries;
  storefronts consume the API over HTTP, never through direct database access.
- Active staff Telegram runtime changes belong in `mvnby/mvn-telegram-bot`.
  This API owns business rules and the internal bot contract; its legacy polling
  runtime is for emergency rollback only. See the [bot service boundary](docs/bot-service-boundary.md).
- Reuse `services/spec_normalizer.py`; add spec definitions/aliases to
  `services/spec_registry.py`, from which the normalizer derives `KEY_MAP`.
- About 700 lines or mixed responsibilities is a signal to assess cohesion.
  Split when needed for this task; propose unrelated refactors separately.
- Manager list endpoints require `limit <= 100`.

## Manager Vue component reuse

- Apply this rule to all Vue component work in `manager_frontend/`, regardless
  of screen or domain. Product cards, search suggestions, forms, tables, and mail
  are examples, not limits on the rule.
- Before adding a component or rewriting its behavior, inspect existing
  components, composables, and call sites. Prefer reuse or a small backward-compatible
  extension; do not copy behavior merely because the layout or screen differs.
- Keep shared data contracts, normalization, and stateful behavior in reusable
  services or composables. Keep presentation separate: prefer reusable variants
  such as detailed, compact, or mini when only density changes; use slots or
  separate views over the same logic when markup differs substantially.
- Keep genuinely different domain rules, permissions, or screen actions explicit.
  Reuse the common part across those scenarios without forcing it into a
  universal component or adding flags for individual screens.
- For new or migrated form controls, follow the
  [Manager design guide](manager_frontend/README.md#дизайн-гайд-manager).
  Use the shared tokens, sizes and states instead of per-screen styling.
  Migrate existing controls when touching their flow, not as a blanket rewrite.
- Put regression tests for shared behavior at its common owner, and verify
  an affected consumer when wiring changes. In the PR, say what was reused
  or extended, why any new component or logic is necessary, and which
  existing scenarios were checked. Keep reuse changes scoped to the task.

## Read by task

Start with the procedure for your task. Follow related contracts and procedures
as needed using [docs/README.md](docs/README.md).

| Task | Required entry point |
| --- | --- |
| Multi-step planning, repeated failures, delegation or improving agent instructions | [Agent workflow](docs/agent-workflow.md), relevant section |
| Local setup, backend/Manager tests, imports/specs, leads or API client changes | [Development workflow](docs/development-workflow.md), relevant section |
| API consumers, authentication, MCP or planning supplier integration | [API guide](docs/api/README.md), then the relevant domain contract |
| Creating or updating catalog categories, brands, series or products | [Catalog documents](docs/catalog/series-knowledge-and-accessories.md#базовое-правило-заполнения-каталога) |
| Commit, PR, CI or merge | [Git workflow](docs/git-workflow.md) |
| Production data operation | [Production data operations](docs/production-data-operations.md), then the matching runbook |
| Deployment / HA / database topology | [Deployment](docs/deployment.md) / [API HA](docs/api-ha-runbook.md), relevant procedure; production data gates also apply to mutations |
| Bot contract or runtime ownership | [Bot service boundary](docs/bot-service-boundary.md) |
| Storefront ownership or deployment | [Web service extraction](docs/web-service-extraction.md); UI work continues in `mvn-web` |

Dated audits and rollout plans describe their recorded scope; verify current
code and live state before treating them as present-day facts or authorization.

## Quality and coordination

- Prioritize correctness and verified behavior. Honor explicit user choices.
  Keep the parent's model and reasoning effort for subagents by default.
  Never downgrade reasoning, omit relevant context or skip checks to save tokens.
- Trace changes through the owning code, contracts, consumers and tests. Start
  with scoped searches and follow dependencies, including generated artifacts
  when relevant. Leave unrelated worktrees, chats and build output alone.
- Keep tightly coupled steps together. The primary agent delegates independent
  investigations to parallel subagents when they improve coverage. For high-risk
  changes, ask a separate subagent to check the integrated diff for failure cases.
  Follow the [delegation procedure](docs/agent-workflow.md#delegation-and-effort).
- The primary agent resolves conflicting findings against source or tests and
  verifies the combined result. If subagents are unavailable, run the checks
  locally. Subagents return findings, changes and checks to the primary agent.
  Leave further delegation, commits and publication to the primary agent unless
  explicitly assigned.
- Batch independent checks. Revisit stale or incomplete evidence and diagnose
  repeated failures. Use bounded watchers for CI, deployment and agents, and
  report meaningful changes. Preserve all required gates.

## Verification and production gates

- Run checks appropriate to the changed behavior. Documentation-only edits need
  link/Markdown checks and review of moved instructions, not local application
  builds or database tests. The required CI gate still applies; see the
  [CI routes](docs/development-workflow.md#ci-routes).
- API route/operation ID/schema changes require OpenAPI and Manager client
  regeneration, a Manager build and changed generated artifacts in the commit;
  commands live in [verification](docs/development-workflow.md#verification-by-change).
- PostgreSQL tests require a separate physical DB per process/worker. Never use
  a production base URL; the base DB name must contain `test`. CI proves worker
  isolation before parallel suites; use [the test procedure](docs/development-workflow.md#backend-tests)
  before changing concurrency or starting broad local suites.
- Production runs from images, not a git checkout. Data operations start
  report-only/dry-run. Cleanup requires explicit authorization; do not execute
  backfills, provisioning or grants without the linked procedure's review gates.
- Tenant-scope backfill execution is retired after contract migration. Shared
  grants remain system-owned; an empty offer set never means share-all.
- Use operator SSH aliases `mvn-api-nl` (Netherlands API), `mvn-api-by`
  (Belarus API), and `mvn` (storefront host); see
  [SSH access](docs/deployment.md#ssh-access). Internal Patroni names, CLI node
  selectors and paths still use `mvn-api` and `zakup`.
- When an API deployment actually runs, it is successful only after `/api/health`,
  `/api/v1/products?limit=5` and `/api/v1/filters/config` smoke checks pass.
