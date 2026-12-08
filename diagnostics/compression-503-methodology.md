# Corrected compression and production diagnostics

Follow-up correction: [fetch-stream-investigation.md](./fetch-stream-investigation.md) supersedes the secondary-fetch and zero-frame interpretations below. Commit `08d05e4` only established navigation payload integrity; its twelve failed secondary streams were incorrectly excluded from the overall result. The follow-up captures the error bodies, fixes the injected URL, and verifies exact JSON/binary and secondary HTML streams.

Date: 2026-12-07 follow-up

## Methodology corrections

- Direct browser cases inspect the direct page only. `#proxy-frame`, shell status, and load-time are read only for proxied cases.
- Proxied cases wait for the iframe document to reach `readyState === "complete"`, require a navigation performance entry, and record the destination URL and response status. Body visibility alone is not treated as navigation completion.
- Compression evidence is split into destination payload integrity, encoded/header observations, and Playwright response-body/stream instrumentation. Scramjet HTML rewriting and legitimate decompression/header normalization are not reported as body corruption.
- The production probe records WebSocket open, sent-frame, received-frame, error, and close events, plus independent HTTP checks that do not use DuckDuckGo.

## Deterministic externally reachable fixture

`test/fixtures/compression-server.mjs` serves one deterministic HTML payload as plain, gzip, and Brotli. `/meta` publishes encoded lengths/hashes, full decoded-document lengths/hashes, and the expected fixture-text length/hash. The local Node test verifies encoded bytes and decompression independently.

For the end-to-end run, the fixture listened on local port 8092 and was exposed temporarily through localtunnel at `https://real-oranges-laugh.loca.lt/`. The tunnel reminder was acknowledged with the fixture query parameter; no Scramjet destination restriction was changed or bypassed. The URL is intentionally ephemeral.

## Raw results

- [compression.json](./compression.json): 18 direct/local/production cases (3 encodings × 3 deployments × 2 browsers). All 18 passed destination fixture-text length and SHA-256 checks, with completed navigation, in Chromium and Firefox.
- Direct decoded full-document checks passed for plain, gzip, and Brotli in both browsers: 65,711 bytes, SHA-256 `c56a13c6c8162d88c0d3ebe369327bd91e0db1603971935aa1312f9aef34df0a`.
- Through Scramjet, headers were classified separately as normalized/different: decompression removes or changes `Content-Encoding`/`Content-Length`, as expected. Playwright response-body observations differed because Scramjet rewrites the HTML document; they were retained as raw observations, not body-integrity failures.
- [browser-duckduckgo.json](./browser-duckduckgo.json): Firefox direct, local, and production standard searches each returned 10 results. HTML-engine DuckDuckGo cases returned destination responses without result rows. Chromium received destination responses but no result rows.
- [production-503.json](./production-503.json): independent production checks did not observe HTTP 503. Known-good Firefox destinations completed with Wisp traffic; Chromium opened Wisp sockets but did not complete those proxied navigations. The report includes socket frame counts and response/request failure telemetry.

## Conclusions

The corrected compression test does not show Scramjet compression corruption. The original `NS_ERROR_INVALID_CONTENT_ENCODING`/body mismatch signal was an instrumentation and interpretation problem: Playwright response-body bytes can represent a rewritten proxy document, and headers are legitimately normalized after decompression. The destination fixture payload itself arrived intact in both browsers and both deployments.

DuckDuckGo is not categorically incompatible with Scramjet. Firefox successfully completed the standard search through local and production Scramjet, matching the direct 10-result response. Chromium’s no-result behavior remains browser/destination-specific and is not evidence of proxy corruption.

The production 503 hypothesis remains unresolved for transient failures because none occurred during the independent run. The new telemetry distinguishes shell HTTP failures from Wisp lifecycle failures; Render-side logs would be needed to attribute a future 503 or premature close.

## Regression results

- `npm run test:compression-fixture`: PASS
- `npm test`: PASS (42/42)
- `npm run check`: PASS
- `npm run build`: PASS
- `scripts/browser-regression-probe.py`: 8/8 known-good local/production Chromium/Firefox navigations PASS.
- Python Playwright 1.57.0 and Chromium/Firefox browser binaries were installed in a temporary task-local Python environment. Firefox required only browser-process sandbox environment flags for this managed Windows runner; Scramjet security restrictions were unchanged.

## Unresolved issues

- Chromium does not produce DuckDuckGo result rows in tested direct or proxied cases.
- The production 503 cause cannot be assigned without an occurrence plus Render/Wisp server logs.
- Firefox font-loading errors should be interpreted from request/console data; the successful IANA navigation currently shows font responses without a corresponding destination failure.
