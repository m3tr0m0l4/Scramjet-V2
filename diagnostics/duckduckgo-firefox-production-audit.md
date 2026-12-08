# DuckDuckGo and Firefox production audit

Date: 2026-12-07

## Scope

This audit compares direct DuckDuckGo access, the local Scramjet V2 server, and the Render production deployment. It also records Firefox session and font-loading behavior. The test did not alter destination requests, disable Scramjet security checks, or bypass DuckDuckGo challenges.

## Methodology

- Reviewed the diagnostic commits on `duckduckgo-diagnostics` and `firefox-session-audit`.
- Ran the browser probes in `scripts/browser-duckduckgo-probe.py` for Chromium and Firefox against:
  - direct `https://duckduckgo.com/?q=aerospace%20engineering`
  - direct `https://html.duckduckgo.com/html/?q=aerospace%20engineering`
  - local `http://127.0.0.1:8080`
  - production `https://scramjet-v2-a21w.onrender.com`
- Ran the known-good destination regression probe in `scripts/browser-regression-probe.py`.
- Ran the longer local standard-engine observation in `scripts/inspect-local-ddg-standard.py`.
- Started the current server with `npm.cmd start` and checked `/healthz`.
- Used Node HTTPS for machine-level direct and production checks because the Windows bundled `curl.exe` failed locally with Schannel `SEC_E_NO_CREDENTIALS` before making an HTTP request.

## Raw results

The complete raw browser captures are committed alongside this report:

- `diagnostics/browser-duckduckgo.json`
- `diagnostics/browser-regression.json`
- `diagnostics/local-ddg-standard.json`
- `diagnostics/duckduckgo.json` from the DuckDuckGo diagnostic branch
- The Firefox session raw capture remains available on the `firefox-session-audit` branch as `diagnostics/firefox-session.json`.

Observed result classes:

| Path | Standard endpoint | HTML endpoint |
| --- | --- | --- |
| Direct browser | DuckDuckGo 418/error page; no results | 403/error page or challenge |
| Local Scramjet | Same destination error page is relayed; no results | 403 is relayed; Firefox also rendered a successful HTML result in one run |
| Production Scramjet | Intermittent empty frame, 503 shell, or indefinite “Opening website…”; Firefox recorded invalid compressed-body telemetry | Destination 202/challenge response was observed in Firefox; other runs remained pending |

Known-good IANA/Wikipedia regression navigations passed locally and in production, including Firefox idle and worker-update checks.

Machine-level Node checks reached DuckDuckGo directly with HTTP 200 and 202 responses. Render `/healthz` took about 17 seconds on the first cold request and under 250 ms on subsequent warm requests.

Firefox font observations include aborted proxied Noto Sans and IBM Plex Mono requests, plus one Noto font `gvar: table overruns end of file` sanitizer error. The affected pages still passed navigation and recovery checks.

## Conclusions

1. DuckDuckGo destination-side restrictions are confirmed. Direct and local Scramjet requests receive the same restriction/error behavior, so this is not evidence of a Scramjet URL-rewriting incompatibility.
2. Production has an additional transport/delivery problem. Standard DuckDuckGo requests can establish the proxy session but fail to deliver a usable destination document. Firefox recorded `NS_ERROR_INVALID_CONTENT_ENCODING` for the proxied Brotli document, consistent with an incomplete or malformed compressed stream.
3. Render cold-start latency is a contributing factor to apparent timeouts, but it does not explain all failures because warm production requests can still stall while known-good destinations work.
4. Firefox font errors are reproducible as proxied resource abort/truncation symptoms, but they are non-fatal and do not explain the DuckDuckGo search failure.
5. Existing restrictions remain required: private, loopback, and direct-IP destinations stay blocked; UDP stays disabled; only ports 80 and 443 are allowed.

## Unresolved issues

- Production has no per-Wisp-stream destination telemetry, so the exact point of failure is not recorded.
- It is not yet known whether the invalid Brotli body is truncated by the destination, Wisp stream handling, Render’s WebSocket proxy, or Firefox’s response instrumentation.
- The production 503/empty-frame behavior needs correlation with Render service logs, Wisp upgrade/close events, destination response headers, received byte counts, and premature-close reasons.
- A direct Firefox control test for the same IANA font files would help separate destination font validity from proxy-stream truncation.

