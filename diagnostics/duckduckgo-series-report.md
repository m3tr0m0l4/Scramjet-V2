# DuckDuckGo reliability: controlled session series

Date: December 7, 2026, 21:15-21:35 PST (December 8, 05:15-05:35 UTC). Baseline: `92d0945`, investigation branch `investigate/duckduckgo-compatibility`.

**The production DuckDuckGo problem remains unresolved.** This run reproduced production connection stalls, a Render startup HTTP 503, and a separate Firefox shell-reload defect. Only the independently reproduced reload defect was changed, with local regression evidence. Successful searches do not establish overall reliability.

The user's exact warning is **"Still loading. The destination or tunnel may be unavailable; try again or reset."** Production captures reproduced that warning. It is the application's 30-second navigation watchdog, not a destination HTTP response. In the matching captures the worker was active, the iframe remained blank, and the DuckDuckGo connection had not delivered a response. The browser used in the user's independent test was not specified. The separate reload fix below does not establish a fix for this reported production stall.

## Success rates before the change

These are complete search-workflow outcomes, including initialization failures:

| Browser | Direct | Local Scramjet | Production Scramjet |
| --- | ---: | ---: | ---: |
| Chromium | 0/6 (0%) | 0/6 (0%) | 0/6 (0%) |
| Firefox | 6/6 (100%) | 5/6 (83.3%) | 0/6 (0%) |

There were 36 planned/attempted workflows and 11 successes. Two workflows failed during Firefox shell initialization before search submission. The remaining failures comprise 12 completed destination error redirects and 11 production navigation stalls. The five submitted local Firefox searches all returned 10 results; its sixth workflow failed on shell reload. Every successful direct Firefox search also returned 10 results.

This small sequential sample is specific to this time window and network. It is not an estimate of long-term availability or evidence that the intermittent issue is resolved. Browser order and network time are confounded. Previous successful production observations are not pooled into these denominators.

## Method

Each browser/path used two fresh anonymous contexts, with queries `aerospace engineering`, `orbital mechanics`, then `aerospace engineering`:

1. Context A: launch directly into the first search while the proxy initializes; issue a second search through the same shell; navigate the shell to `/`, preserving browser storage, and attempt the third search.
2. Context B: initialize the fresh shell and wait until `go` is enabled before the first search; issue two consecutive searches in that same session.

Direct controls used two contexts with three ordinary destination navigations each; proxy cold/warm labels do not apply to direct access. Cold means fresh client/runtime/service-worker initialization, not a forced Render restart. The first production navigation happened to encounter Render hibernation wake-up, verified by its response headers. No production restart was requested.

There were no custom user agents, destination header changes, proxy/IP rotations, CAPTCHA interactions, or destination retries. Contexts were predetermined comparisons, not resets to evade a restriction. The runner would stop a path on an explicit challenge or HTTP 429. All 36 workflow slots were used. Search endpoints were not revisited after the series to make the post-fix figures look better.

The runner records request/response/redirect events, current and pending requests, parent-observed iframe state and timing, service-worker registrations/controller events, Chromium worker-version events, console/page errors, and Wisp packets. Wisp CONNECT host/port and CLOSE reason are decoded; encrypted DATA is represented by sizes only. Success requires a new document for the requested query, a completed nonempty destination navigation, and result links. An old document, about:blank, or an empty iframe never qualifies.

Raw [results.json](./duckduckgo-series/results.json), [comparison.json](./duckduckgo-series/comparison.json), and the per-context `*-events.json` files retain every attempt. Representative successful and failed Playwright archives are committed in [traces](./duckduckgo-series/traces/); `committed_trace` in each selected record identifies the archive. Every attempt's complete trace remains under the ignored `artifacts/duckduckgo-series/` directory in this workspace.

The initial live classifier required the query parameter even after a provider error redirect. That caused completed error-page navigations to be provisionally labelled timeouts. Saved evidence was reclassified offline using a tested, linked redirect-chain rule; the original live labels are retained. No searches were repeated. Consequently the failed Chromium captures include a roughly 35-second observation window even though their error pages loaded sooner. Samples labelled `requested_query_document_complete` deliberately differ from completion of an error redirect.

## Destination responses versus production stalls

### Direct and local Chromium: completed provider error response

All six direct and all six local Chromium attempts received a DuckDuckGo HTTP 302 redirect to `/static-pages/home-error/418.html`, followed by HTTP 200 displaying **"Unexpected error. Please try again."** The `418` is part of the page URL, not the final HTTP status. Local requests were relayed through an activated worker with Wisp traffic and completed navigation; no destination document remained pending in these captures.

This establishes a destination-generated error path independently of Scramjet. It does not prove why DuckDuckGo selected that response. Some redirect responses advertise `Cache-Control: max-age=31536000`, but both fresh contexts failed as well, so stale session state alone does not explain the result.

The proxied error page additionally logged a `JSON.parse` exception absent from the direct control. That is a secondary compatibility observation after the destination had already redirected to its error page, not demonstrated as the cause of the search rejection. No speculative JavaScript fix was applied.

### Production: no destination HTTP response

All six Chromium production workflows stalled. Five Firefox production submissions also stalled; its remaining workflow failed on shell initialization after reload. The iframe stayed at about:blank with no valid destination timing entry. Active-worker state or WebSocket construction was never counted as completed navigation.

Wisp received its initial CONTINUE greeting and sent CONNECT to `duckduckgo.com:443`, followed by TLS DATA. No peer DATA or destination HTTP response was observed for those attempts. Chromium exposed a pending iframe-document request in every stalled case. Firefox did not expose equivalent pending requests consistently; its empty request list must not be read as stream completion. Neither a WebSocket error nor an explicit non-voluntary Wisp CLOSE was recorded. A CONNECT packet has no success acknowledgement, so these events alone cannot distinguish DNS/TCP establishment from TLS progress.

The initial production shell response was HTTP 503 with `x-render-routing: hibernate-pending-wake`, `Retry-After: 5`, and `server: cloudflare`. Render's wake page subsequently loaded the real HTTP 200 shell after approximately 17 seconds. That first workflow still stalled after initialization, and subsequent warm HTTP 200 shells stalled too. Cold-start latency therefore contributes to the initial experience but is insufficient to explain the later failures. Headers, body hash, and response body evidence are retained in the first Chromium production trace and `comparison.json`.

The independent controls are important:

- [production-controls.json](./duckduckgo-series/production-controls.json): example.org and IANA completed in both browsers (4/4 destination navigations), with Wisp traffic. Health, shell, runtime and non-upgrade Wisp HTTP checks returned expected 200/426 statuses.
- [wisp-tls-controls.json](./duckduckgo-series/wisp-tls-controls.json): native Node TLS through local Wisp reached DuckDuckGo and IANA. Through production Wisp, IANA TLS plus HTTP succeeded, but the DuckDuckGo TLS-only control timed out after 30 seconds. This sent no DuckDuckGo search or HTTP request and kept certificate verification enabled.
- [deployment-assets.json](./duckduckgo-series/deployment-assets.json): before the fix, local and production app/worker sources matched after CRLF/LF normalization; the Scramjet and controller runtime assets matched byte-for-byte.

The native TLS control reproduces the production DuckDuckGo failure without Scramjet's HTML/JavaScript rewriting or browser rendering. It narrows the problem to the production Wisp-to-DuckDuckGo connection/TLS path. It does **not** establish whether the cause is destination/IP policy, Render routing/egress, DNS, or host-specific Wisp connection handling. No destination HTTP rejection was received in production, so it would be incorrect to classify this as a proven DuckDuckGo HTTP restriction or to prescribe an access-control workaround. Server-side Render, TCP and DNS telemetry is still needed.

## Confirmed Firefox reload defect and limited fix

In the local Firefox sequence, two searches succeeded before navigating the shell to `/`. Initialization then failed with **"Service worker did not take control. Reload this page."** The registration remained activated, but `navigator.serviceWorker.controller` became null and `go` stayed disabled. The same failure occurred in the production Firefox reload workflow. This is distinct from a destination restriction or a missing Scramjet controller route: boot fails before controller construction and before that search is submitted.

The diagnosis was reproduced without DuckDuckGo:

| Control before the fix | Firefox | Chromium |
| --- | --- | --- |
| App with example.org, tracing disabled, local + production | First shell reload failed in both | Both shell reloads succeeded in both |
| Temporary persistent Firefox profile | First reload failed | Not applicable |
| Minimal isolated worker, no fetch listener | 2/2 reloads controlled | 2/2 controlled |
| Minimal isolated worker, no-op fetch listener | First reload lost controller | 2/2 controlled |
| Minimal isolated worker, explicit network forwarding | 2/2 reloads controlled | 2/2 controlled |

Raw controls: [worker-reload-controls.json](./duckduckgo-series/worker-reload-controls.json), [firefox-persistent-reload.json](./duckduckgo-series/firefox-persistent-reload.json), and `minimal-worker-{none,noop,forward}.json`. The minimal fixture contains no Scramjet and makes no external requests. It isolates a Firefox interaction with an isolated shell navigation falling through a fetch listener without `respondWith()`.

`public/sw.js` now explicitly forwards **same-origin document/iframe navigations to `/` and `/index.html`** using `event.respondWith(fetch(event.request))`. This preserves the original request and network response, including COOP/COEP/CORP, and performs no retry. Other paths, cross-origin requests, and proxied destination routing retain their existing handling. Destination restrictions, private/loopback/direct-IP filtering, port restrictions, and the proxy-origin security guard were not changed.

Local post-fix evidence is separate from the DuckDuckGo rates:

- [worker-reload-after-fix.json](./duckduckgo-series/worker-reload-after-fix.json): 12/12 known-good destination workflows completed across two fresh contexts per browser. This includes 4/4 Firefox and 4/4 Chromium shell reloads, followed by actual proxied example.org navigations; both shell aliases were exercised.
- [firefox-existing-profile-after-fix.json](./duckduckgo-series/firefox-existing-profile-after-fix.json): the exact anonymous temporary persistent profile that previously failed was reopened with the new worker; initialization and both reloads succeeded, retaining isolation and a controlling worker.

This verifies a specific reload fix locally. It was not deployed during the production measurements, and it does not repair or establish the cause of production DuckDuckGo TLS stalls. No post-fix DuckDuckGo success rate is claimed.

## Regression and remaining limits

- Node 22.23.5 repository tests: **46/46 pass**, including new tests proving exact shell forwarding, isolation-header preservation, unchanged proxy routing, and no interception of cross-origin/asset/non-navigation requests.
- JavaScript syntax and runtime build verification: pass.
- Offline diagnostic classification/protocol tests: **11/11 pass**, including old-document, error-redirect, initialization-failure, and Wisp-reason checks.
- Shell browser regression checks and diagnostic navigation guards: pass (8/8 guard checks).
- Native production DuckDuckGo TLS timeout is a captured finding, not a passing regression or a resolved issue.

The run used Python 3.12.10 and pinned Playwright 1.57.0. Normal Firefox sandbox settings remain the default in the shared launcher. This managed Windows runner still required the explicitly selected content-sandbox workaround; RDD/GMP sandbox overrides remain removed. Headed user-browser behavior and other Firefox builds have not been exhaustively tested.

Successful searches still recorded noncritical image/telemetry failures, and the independent IANA Firefox control recorded an aborted font request with a worker console error. They are retained in the evidence and were not silently treated as successful resource loads. Their relationship to other compatibility issues remains unproven; existing method/security restrictions were preserved.

The result is therefore a reproducible Firefox reload fix plus a documented, unresolved production connection failure. The six-attempt rates, sequential test order, headless browser environment, and absence of server-side production logs limit broader conclusions.

## Reproduction

```powershell
# Start the normal local server with the project's Node 22.
node src/index.mjs
# Only for the affected managed runner:
$env:SCRAMJET_DIAGNOSTIC_FIREFOX_CONTENT_WORKAROUND='1'
python scripts/duckduckgo_series.py --out artifacts/duckduckgo-series-rerun --trace-dir artifacts/duckduckgo-series-rerun-traces
python scripts/summarize-duckduckgo-series.py artifacts/duckduckgo-series-rerun/results.json
python scripts/analyze-duckduckgo-series.py artifacts/duckduckgo-series-rerun/results.json
python scripts/probe-worker-reloads.py --paths local --contexts 2 --require-ready --out artifacts/worker-reload-rerun.json
node scripts/run-wisp-series-controls.mjs artifacts/wisp-series-controls-rerun.json
python scripts/test-duckduckgo-series.py
```

Use a new output directory for any later search series so that this time window's evidence remains intact. The diagnostic TLS helper's optional hostname and `--handshake-only` mode do not change Wisp server restrictions.
