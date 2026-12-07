# Corrected compression and production 503 methodology

Date: 2026-12-07 follow-up

## Confirmed diagnostic defects corrected

- Direct browser probes no longer access `#proxy-frame`; that frame exists only for proxied shell navigations.
- Proxied probes wait for shell readiness, frame visibility, and a frame body before classifying a result.
- Pending navigation is reported as a navigation/transport timeout rather than as a destination response without results.
- Firefox `Response.text()`/`Network.getResponseBody` failures are retained as instrumentation observations. They are not treated as response corruption unless browser-side stream completion or hash validation also fails.

## Compression test

`test/fixtures/compression-server.mjs` provides one canonical payload through plain, gzip, and Brotli endpoints. It records encoded byte counts and SHA-256 values, while the browser probe reads the proxied response stream to completion and hashes the automatically decompressed bytes.

Run the browser test with a fixture origin reachable by the browser and by the proxy:

```text
node test/fixtures/compression-server.mjs 8090
python scripts/compression-probe.py --fixture-base https://<reachable-fixture>/ --local http://127.0.0.1:8080 --production https://scramjet-v2-a21w.onrender.com
```

Loopback and private fixture destinations are intentionally not bypassed. The fixture must therefore be externally reachable for an end-to-end Wisp test; the local Node test verifies the raw encoded representations independently.

## 503 test

`scripts/production-503-probe.py` checks production health, shell, runtime assets, and known-good IANA/example navigations without using DuckDuckGo. It records shell HTTP status separately from frame navigation completion, response headers/statuses, request failures, console errors, and elapsed time.

## Regression results

- `npm run test:compression-fixture`: PASS
- `npm test`: 42/42 PASS
- `npm run check`: PASS
- `npm run build`: PASS

The browser compression and production probes could not be executed from this Windows session because only the Microsoft Store Python shim is installed; the repository’s Playwright dependency is Python-based. The scripts are ready for the existing browser-enabled CI environment.

## Remaining questions

- The full browser fixture must be hosted on a public, non-private origin before local and Render Wisp paths can be compared for all three encodings.
- A matching decoded stream hash will establish that Firefox’s `NS_ERROR_INVALID_CONTENT_ENCODING` is a Playwright instrumentation artifact. A reader failure or hash mismatch will establish genuine truncation/corruption.
- Production 503 attribution still requires the independent probe output plus Render/Wisp upgrade and close logs.
