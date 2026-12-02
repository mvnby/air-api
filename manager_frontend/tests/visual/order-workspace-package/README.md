# Order workspace production benchmark

`capture.cjs` serves a frozen production `dist` and a read-only synthetic API on
localhost. Usage telemetry is acknowledged in memory; business mutations are
rejected. It never accesses production or modifies a real order. Both ordinary
and repair fixtures use synthetic order ID 477 and one populated draft proposal.

Run from the repository root with these environment variables:

```sh
KITLANE_PLAYWRIGHT_MODULE=/absolute/path/to/playwright \
KITLANE_BENCH_DIST=/absolute/path/to/frozen/dist \
KITLANE_BENCH_LABEL=after \
KITLANE_BENCH_CACHE_POLICY=immutable \
KITLANE_BENCH_PAIRS=5 \
KITLANE_SCREENSHOTS=/absolute/path/to/results \
node manager_frontend/tests/visual/order-workspace-package/capture.cjs
```

Use the same fixture and browser version for both builds. The benchmark's
content security policy restricts font stylesheets and font files to local
assets. Current builds use bundled SVG icons.

To reproduce an older build that links the Material Icons Round stylesheet,
set `KITLANE_BENCH_ICON_FONT=/absolute/path/to/material-icons.woff2` to its
frozen WOFF2. For those builds the fixture replaces the original stylesheet
URL in the served HTML, serves both resources locally, and records the font's
SHA-256 in the results.

The fixed profile is Chromium at 384 × 850, mobile/touch enabled, CPU slowdown
4×, network latency 80 ms, download 200,000 bytes/s and upload 93,750 bytes/s.
Screenshots additionally show a 1440 × 850 viewport. Each pair creates a fresh
browser context for the cold run and reuses it with a new page for the warm run.
The cold run visits Documents and Work before warming the next page. Five pairs
provide five cold and five warm runs for each workflow. HTTP cache stays enabled;
the harness uses no browser request interception. Set `KITLANE_BENCH_CACHE_POLICY=no-store` for the published PR #1187
baseline and `immutable` for the candidate. This mirrors the separately verified
Manager JS/CSS response-header contract; it does not claim to measure production
routing or server compression. API responses and HTML use `no-store`. The frozen font for historical builds is cacheable. Each warm run also performs a full reload
with cache enabled and records readiness, build transfer bytes and cache hits.

`estimateVisibleMs` records the first observed visibility of the fixture service
text. Readiness additionally requires the proposal's
`+ Услуга` action to pass a Playwright trial click. Startup requests include all
requests before the initial network-idle boundary, after readiness. Documents
readiness requires the provider toggle and loaded empty document list. Work
readiness requires the enabled worker selector and loaded worker-pay empty state.
Each section is opened, left for Proposal, and opened again. The fixed sequence
is Documents first/repeat, then Work first/repeat. Work's first visit can reuse
shared chunks already loaded by Documents; this does not measure an isolated
Work-first navigation path. Times include the observable UI click and response,
with the same selectors in both builds.

JSON artifacts retain every run, the actually requested startup JavaScript
filenames, API paths/methods, cache flags and CDP encoded transfer sizes. The
reported JavaScript gzip size sums gzip level 9 sizes of unique JavaScript files
actually requested by Chromium before the initial idle boundary. It is distinct
from CDP transferred bytes, which also include response headers and become zero
for genuinely cached responses. Every response is checked for HTTP errors and
each page for uncaught JavaScript errors. Medians are reported separately for
each cache and workflow combination.

These are controlled browser comparisons with small synthetic API responses,
not measurements of production backend latency, real customer data or production
server compression/cache policy. The fixture's populated line intentionally
avoids optional product lookup and installation recommendation requests. Other
regression harnesses own editing, save errors and navigation acceptance.

The sibling `tests/visual/order-navigation/capture.cjs` blocks external network
requests. For historical screenshots, set `KITLANE_ICON_FONT` to the frozen
WOFF2. The harness answers the old stylesheet request and its fixture font
request from memory. Leave the variable unset when checking a current build.

For native 200% browser zoom checks, run that behavioral harness with
`KITLANE_NAV_CASES='nav labels' KITLANE_NATIVE_ZOOM=2`. It uses a temporary
extension in isolated profiles to call Chromium's `chrome.tabs.setZoom`, verifies
the returned zoom and CSS viewport, and removes each profile after closing it.
This is separate from the additional narrow CSS viewport reflow checks. Actual
text ranges must remain inside their own nonoverlapping button rectangles in
both themes and workflows; keyboard activation is checked at native zoom too.
