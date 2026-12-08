# Secondary fetch investigation after 08d05e4

Reliability follow-up: [duckduckgo-series-report.md](./duckduckgo-series-report.md) records a later 36-workflow series that reproduced production DuckDuckGo stalls and a Firefox reload defect. The successful compression findings below do not establish search reliability.

Run: 2026-12-08 UTC (December 7 in America/Los_Angeles). Base commit: `08d05e4`, branch `investigate/duckduckgo-compatibility`.

## The 149-byte HTTP 500 is reproduced and explained

The complete UTF-8 response body is:

```text
Internal Service Worker Error: Error: attempted to fetch from same origin - this means the site has obtained a reference to the real origin, aborting
```

Length: **149 bytes**; SHA-256: `269788a1c5c3aca5c37d74b37e8606eb8824f47e7c89c5a9a0007694f293b279`. This matches every historical secondary-fetch error in `diagnostics/compression.json`.

The old Playwright expression `frame.evaluate("async () => fetch(location.href) ...")` runs injected JavaScript that has not passed through Scramjet's JavaScript rewriter. Its `location.href` exposes the physical application URL, such as `http://127.0.0.1:8080/~/sj/<session>/<controller>/https%3A...`. The hooked fetch then treats that physical proxy URL as a destination. The installed Scramjet 2.1.0 fetch handler explicitly rejects a decoded destination whose origin equals the proxy origin. This is the intended same-origin security guard, before a destination connection is attempted.

By contrast, `document.URL` and the served fixture script's rewritten `location.href` expose the public destination URL. An explicitly supplied destination URL, an injected `fetch('./data.json')`, and ordinary destination-relative fetches in the served script all succeed. The results identify a probe-construction defect; they do not establish a Scramjet relative-fetch rewriting defect. The security guard remains unchanged.

The corrected compression probe passes the explicit destination URL into `evaluate`, records the actual HTTP status and complete error body, and fails the case unless the secondary response is HTTP 200, reaches stream EOF, and has the exact expected decoded length and SHA-256. A navigation payload match can no longer hide a secondary-fetch failure. Shell document responses are excluded from destination response-body observations.

## Deterministic fetch methodology

The fixture adds six non-HTML resources: deterministic UTF-8 JSON and a binary payload containing every byte value, each served as identity, gzip, and Brotli. The fixture publishes encoded and decoded hashes in `/meta`. A served `fixture-fetch.js` defines `fixtureFetches()`, which issues ordinary `fetch('./data.json')` and `fetch('./data.bin')` requests, including their compressed variants, and reads each stream to EOF. This script passes through Scramjet's normal rewriting path. Playwright calls the fixture function and receives its measured lengths/hashes; it does not inject replacement destination-fetch code.

Each browser runs directly, through local Scramjet, and through production Scramjet. The probe also reproduces the old injected expression and compares it with the explicit public target and relative JSON URL. Request URLs, response headers, error bodies, stream completion, console failures, socket traffic, and expected/received hashes are saved in [fetch-integrity.json](./fetch-integrity.json).

The fixture ran on local port 8095 and was published through a temporary Cloudflare quick tunnel at:

`https://patrol-path-ward-adapted.trycloudflare.com/__scramjet_diagnostic_v2/`

This destination uses a public hostname and port 443. Application source, Wisp destination restrictions, private/loopback/direct-IP restrictions, and origin checks were not changed. No DuckDuckGo challenge or access restriction was bypassed. Preliminary localtunnel runs were unsuitable because of transport instability and were replaced with the controlled tunnel for the committed evidence.

## Actual results

| Test | Chromium | Firefox |
| --- | --- | --- |
| Ordinary JSON/binary relative fetches | 18/18 exact decoded hashes | 18/18 exact decoded hashes |
| Old injected proxy `location.href` | Local + production: expected 149-byte 500 | Local + production: expected 149-byte 500 |
| Explicit destination + relative JSON controls | All HTTP 200 | All HTTP 200 |
| Corrected HTML navigation cases | 9/9 pass | 9/9 pass |
| Corrected proxied HTML secondary streams | 6/6 HTTP 200, exact full-document hashes | 6/6 HTTP 200, exact full-document hashes |
| Known-good local/production regression navigations | 4/4 pass | 4/4 pass |
| about:blank, empty srcdoc, empty HTTP document rejection + completed destination acceptance | 4/4 pass | 4/4 pass |

The JSON response is 4,076 decoded bytes, SHA-256 `d7f82b4936bcb07de63d06f198f25fc10d8a3ef9675c1c19adda7e5a5a25dea1`. The binary response is 65,536 decoded bytes, SHA-256 `7daca2095d0438260fa849183dfc67faa459fdf4936e1bc91eec6b281b27e4c2`. All 36 ordinary fetches match these independent expectations. Their integrity checks are independent of HTML rewriting and browser DOM serialization.

The corrected HTML secondary streams are 65,753 bytes, SHA-256 `cd8599776507e75a99a01682ecdee12d490d3e77c981f79a455ccb82ef52416b`. The navigation DOM payload is checked separately because Scramjet rewrites navigation HTML. See [compression-fetch-followup.json](./compression-fetch-followup.json).

### Encoded headers and stream completion

The Node fixture regression verifies exact raw identity/gzip/Brotli bytes, their headers, automatic decompression expectations, and complete responses at the origin. The separate HTTPS wire probe reads raw encoded bytes without automatic `fetch()` decompression. [compression-wire.json](./compression-wire.json) records all nine responses: decoded integrity passes for all nine; identity and gzip encoded representations match exactly; the public tunnel path normalizes the three Brotli representations to identity before Scramjet. The fixture sets `Cache-Control: no-store, no-transform`, but the external observations still show this normalization. Encoded preservation is reported separately from decoded integrity.

Consequently this run verifies the exact decoded payload for every origin variant but cannot prove that Brotli-encoded bytes reached Wisp unchanged through this particular tunnel. That is an explicit limit on end-to-end Brotli transport attribution, not evidence of Scramjet body corruption.

[fetch-fixture-v2-events.jsonl](./fetch-fixture-v2-events.jsonl) records origin finish/close events, expected encoded lengths, queued bytes, and whether a close occurred before finish. All recorded responses finish without a premature close. A server finish event alone does not prove delivery; the independently matching browser stream hashes and EOF observations provide that evidence for the tested responses.

Firefox's Playwright `Network.getResponseBody` still raises `NS_ERROR_INVALID_CONTENT_ENCODING` for rewritten navigation responses in this run, while the destination text and corrected fetch streams validate. For these recorded cases, the API body-read error is an instrumentation limitation, not an observed browser stream-integrity failure. This finding does not establish that every possible occurrence of that Firefox error is harmless.

## Chromium Wisp zero-frame observations

The old probes could read the initial iframe's empty document before the destination completed and close the context just after constructing the Wisp socket. Socket creation was also misleadingly labelled `opened_ms`; it does not itself establish handshake completion.

The shared guard now waits from the application shell for a nonblank HTTP(S) proxy document for the expected destination, nonempty rendered body text, complete ready state, matching physical navigation URL, response end, and load-event completion. It uses the navigation entry's native `toJSON()` URL: Scramjet rewrites its `name` getter. Tests deliberately reject about:blank, empty srcdoc, and an actual empty HTTP iframe whose URL otherwise matches. The shell-only case has no expected destination navigation and is reported accordingly.

The independent production rerun completes both Chromium destinations and observes actual Wisp frames:

| Production browser | Destination | Sent frames | Received frames |
| --- | --- | ---: | ---: |
| Chromium | example.org | 9 | 8 |
| Chromium | IANA | 23 | 57 |
| Firefox | example.org | 9 | 9 |
| Firefox | IANA | 23 | 129 |

The deterministic fetch runs also record nonzero Wisp traffic in both deployments and browsers. See [production-wisp-followup.json](./production-wisp-followup.json). This evidence supports premature sampling as the cause of the earlier zero-frame results, rather than a confirmed Chromium Wisp transport defect. Sockets remain open at the end of observation; no premature socket closure/error was recorded. The independent production HTTP checks returned 200 for health, shell and runtime, and the expected 426 for non-upgrade `/wisp/`. No production 503 was reproduced. IANA font responses returned 200 with no font-related console error in this rerun.

## Firefox sandbox settings

[firefox-sandbox.json](./firefox-sandbox.json) records an attempted normal launch with no sandbox overrides: creating a page fails with `Browser.new_page: Cannot read properties of undefined (reading '_page')` on this managed Windows runner. A content-sandbox-only workaround succeeds. The shared launcher now uses normal sandbox settings by default and removes the previous unconditional content/RDD/GMP overrides. This run explicitly opted in through `SCRAMJET_DIAGNOSTIC_FIREFOX_CONTENT_WORKAROUND=1`; RDD and GMP were restored. Full content sandbox operation remains an environment blocker, not an application defect.

## Regression and reproduction

- `npm.cmd test`: 43/43 pass, including raw JSON/binary compression fixture verification; repeated successfully under Node 22.23.5.
- `npm.cmd run check` and `npm.cmd run build`: pass under Node 26.14.0 and Node 22.23.5.
- `scripts/test-shell-browser.py`: all shell browser checks pass.
- `scripts/browser-regression-probe.py`: 8/8 pass; raw output in [browser-regression.json](./browser-regression.json).
- `scripts/test-diagnostic-browser.py`: 8/8 pass; raw output in [navigation-guard-regression.json](./navigation-guard-regression.json).
- Fetch, compression, and independent production probes completed successfully. Their scripts now return a failing exit code for failed integrity/navigation checks.

Python: temporary Python 3.12.10 with repository-pinned Playwright 1.57.0 and installed Chromium/Firefox binaries. The local end-to-end server used Node 26.14.0. Repository tests, syntax checks and build were also repeated successfully under the project's declared Node 22 (22.23.5).

```powershell
node test/fixtures/compression-server.mjs 8095 diagnostics/fetch-fixture-v2-events.jsonl
# In another terminal: cloudflared tunnel --url http://127.0.0.1:8095 --no-autoupdate
# Use the new public tunnel URL in place of PUBLIC below.
$env:SCRAMJET_DIAGNOSTIC_FIREFOX_CONTENT_WORKAROUND='1' # only if the normal sandbox test fails
python scripts/fetch-integrity-probe.py --fixture-base PUBLIC/__scramjet_diagnostic_v2 --production https://scramjet-v2-a21w.onrender.com
python scripts/compression-probe.py --fixture-base PUBLIC/__scramjet_diagnostic_v2/ --production https://scramjet-v2-a21w.onrender.com --out diagnostics/compression-fetch-followup.json
node scripts/compression-wire-probe.mjs PUBLIC/__scramjet_diagnostic_v2/
python scripts/production-503-probe.py https://scramjet-v2-a21w.onrender.com --out diagnostics/production-wisp-followup.json
```

Remaining limits: transient production 503s were not reproduced; public tunnel Brotli normalization prevents an exact encoded Brotli Wisp assertion; full Firefox content sandboxing fails in this runner. No product/runtime fix was justified by these results. All changes are confined to diagnostic tools, fixtures, tests, and evidence.
