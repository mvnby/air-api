# Storefront service extraction — completed

The public Astro + Vue storefront for `mvn.by` and partner storefronts built
on the same platform are owned by the private
[`mvnby/mvn-web`](https://github.com/mvnby/mvn-web) repository. Partner storefronts
use their configured tenant/storefront context; do not assume the main MVN
catalog or customer scope. This is an ownership boundary, not a statement that
any particular partner storefront is live.

`mvnby/air-api` owns catalog data, public API contracts, orders, leads,
authentication and catalog-revision state. `mvn-web` owns storefront source,
tests, static/SSR builds, image tooling, release workflows and public smoke
checks. The services communicate only over HTTPS through `INTERNAL_API_URL`
and `PUBLIC_API_URL`; the storefront has no database access.

The API dispatches catalog-revision verification to `mvn-web` and accepts the
existing signed callback at `/api/system/rebuild-web/complete`. Production
storefront releases are built and deployed only from `mvn-web`; this repository
contains no fallback publisher or embedded storefront source.

## Shared code, separate storefront releases

- Keep the shared storefront code in one repository. Reuse components across
  profiles; keep branding, hostname, and configuration specific to the storefront.
- Treat catalog-data updates and frontend releases as different operations. The
  existing MVN runtime catalog-sync workflow verifies that a catalog revision is
  visible in SSR; it is not a frontend image build or deploy.
- Scope partner-only data changes and any resulting sync to the intended
  tenant/storefront. A shared-catalog change may legitimately affect multiple
  storefronts. Do not assume that the current sync workflow provides an independent
  release pipeline for every tenant.
- Release a frontend image to the intended storefront profile only. A shared
  code change can be rolled out to several profiles deliberately; a partner-only
  update must not implicitly deploy MVN or another partner's storefront.
  Verify the target profile and hostname in release checks.

For storefront development or operational procedures, use the documentation in
the `mvn-web` repository. API changes that affect public clients still require
backward-compatible HTTP contracts and an explicit storefront compatibility
check.
