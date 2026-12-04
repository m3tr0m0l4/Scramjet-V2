# Compatibility and verification report

Date: 2026-12-02. Authoring environment: Node 22.16.0, npm 10.9.2, Chromium 144.0.7559.96, Python Playwright 1.57.0.

| Check | Result | Evidence / limitation |
| --- | --- | --- |
| JavaScript syntax | PASS | `npm run check` exited 0. |
| Node unit and HTTP integration tests | PASS (36/36) | `npm test` exited 0. A real local Node HTTP listener served the shell and headers; upgrade dispatch used an injected test handler, not Wisp. |
| URL and query parameter parsing | PASS | Unit tests cover HTTP(S), bare domains, DuckDuckGo encoding, reserved characters, duplicate launch parameters and unsupported schemes. |
| Server startup with actual dependencies | BLOCKED | `npm start` produced `ERR_MODULE_NOT_FOUND` for Scramjet. |
| Lockfile generation | BLOCKED | `npm install --package-lock-only --ignore-scripts --fetch-retries=0 --fetch-timeout=5000` returned `EAI_AGAIN` for registry.npmjs.org. No lockfile was created or fabricated. |
| Runtime asset check | BLOCKED | `npm run build` failed on missing Scramjet package. |
| Chromium shell test (runtime doubles) | BLOCKED | Browser launched but `page.goto` returned `net::ERR_BLOCKED_BY_ADMINISTRATOR` for the localhost HTTP server. No browser assertions ran. |
| Service worker registration/activation | NOT VERIFIED | Worker integration was reviewed against v2.1.0 source; browser policy blocked execution. |
| Actual Wisp connection, TCP streams, SSRF restrictions | NOT VERIFIED | Only dispatcher and HTTP rejection tests passed. |
| Real HTML, DuckDuckGo, React, WebSocket sites | NOT VERIFIED | Dependencies and browser unavailable. |
| WASM, dynamic import, WebGL, browser storage | NOT VERIFIED | Requires real browser tests. |
| WASM Arcade post-initialization | NOT VERIFIED | No live regression run or new console trace was obtained. |
| Render deployment | NOT DEPLOYED | Config provided; `npm ci` requires the missing lockfile. |
| GitHub | NOT COMMITTED | Target repository returned 404; the connector can read/write existing repos but has no create-repository operation. Terminal Git access failed DNS. Existing repositories were read only. |

## WASM Arcade investigation

The v1 console symptoms in the project brief (React 460, assignment to an undefined module value, advertising script errors) are a starting point, not a confirmed diagnosis. React's [official error decoder](https://react.dev/errors/460) describes a Suspense interruption caused by `use` escaping its normal control flow; an exception being intercepted or mishandled is one possibility. It is not by itself proof of an ad-script failure or a Scramjet rewrite bug. No matching confirmed upstream WASM Arcade fix was identified in the public issue search. The v2 migration may help but has not been demonstrated.

Run the actual proxy locally with npm access, then use:

```sh
python scripts/browser-smoke.py http://localhost:8080 --headed --settle 30
```

The runner saves the initial and final screenshots, console and page errors, failed requests, HTTP errors, Wisp frame counts and DOM observations. For WASM Arcade it deliberately reports REVIEW, not PASS, if it remains nonblank. Verify the screenshots show the actual homepage (not an error, challenge or loading screen); exercise a game, inspect dynamic import failures and compare direct navigation in the same Chromium version. Retest after 60 seconds idle and after a service worker restart. Compare clean profiles with extensions disabled. If the issue persists, reduce the first failing module to a minimal reproduction; compare the direct and rewritten response, inspect module resolution and Suspense flow, and investigate ad-script failures independently. Do not disable or alter site scripts by default.

## Remaining acceptance criteria

1. Generate and commit the actual npm lockfile. Run `npm ci`, syntax checks, unit tests and runtime asset verification from a fresh checkout.
2. Start the real application and confirm health, worker control, cross-origin isolation, Wisp connection and real HTML navigation. Validate that a cold/restarted worker recovers and no stale frame routes remain.
3. Run the actual browser smoke tests. Verify direct and proxied dynamic ES modules, `WebAssembly.instantiateStreaming`, WebGL context creation, localStorage/IndexedDB, browser workers, and a controlled WSS echo endpoint. Test both HTTP and HTTPS launch URLs and repeat navigation within the same frame.
4. Verify the network restrictions in a controlled environment: private, loopback, link-local and DNS-rebinding destinations should be denied; unsupported ports and direct IPs should not connect. Add appropriate access control and egress policy before public use.
5. Deploy the new service only, validate health and WSS through Render TLS, repeat the browser tests, and review resource usage and source availability. Integrate with the main website only after explicit approval.

## WebGPU regression coverage

Added a native/proxied diagnostic for `navigator.gpu`, adapter/device creation, WGSL compute dispatch and numeric readback, canvas rendering and a dedicated module worker. The HTTP test covers all four diagnostic assets and their MIME/isolation headers. Updated local results: 37/37 Node tests passed; all JS syntax checks and Python compilation of the WebGPU smoke runner passed. Actual direct and proxied WebGPU execution remain unverified (Chromium navigation policy and unavailable npm dependencies). Do not interpret the HTTP test as GPU execution.

## Historical report note

The table above describes the original authoring environment, not the current deployment. Subsequent GitHub Actions runs produced both lockfiles, passed actual Node and Rust TLS tests, and completed IANA/Wikipedia comparisons. See `AUDIT.md` for the new candidate and its acceptance gates; the historic local failures do not establish a present regression.
