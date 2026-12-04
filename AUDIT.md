# Eight-pass optimization review

Base: `d5703e8122c6e39320260284e06b16b96866cd1f`. All project-authored source areas, test scripts, configuration, dependency declarations and prior diagnostics were reviewed; installed third-party packages were not exhaustively audited. Relevant upstream Scramjet v2.1.0 WASM initialization, JavaScript rewriting, HTML/script MIME handling and controller/service worker source were also inspected.

| Pass | Findings and changes | Verification |
| --- | --- | --- |
| 1 — Browser startup and navigation | Preserve independent boot tasks and frame reuse; avoid a full HTML text flatten for error detection; guard stale timeouts and surface HTTP errors. | Browser-shell regression tests, real navigation benchmark. |
| 2 — Rewriting hot path | v2.1.0 eagerly constructs a WASM Module before the wasm-bindgen initialization guard. Build-time patch passes the byte source instead; exact unique call site required; fail closed on mismatch. No global API monkeypatch, no raw-JS fallback added. | Patch unit tests; actual Chromium parsing and isolated module-construction microbenchmark; real browser tests. |
| 3 — Service worker and compatibility | Restrict interception to same-origin proxy paths; short bounded revive grace period; handle 4xx/5xx navigations and rejected controller requests without losing isolation. | Fixture 403/500/throw cases, real browser trials. |
| 4 — HTTP delivery | Node caches only allowlisted assets, deduplicates reads, precomputes encoding-specific ETags, supports 304, preloads before health readiness. Rust avoids two-item sort and preserves stale-session diagnostic. | Unit tests, compressed identity parity and local bounded asset benchmark. |
| 5 — Transport and native resource usage | Immediate failed address starts next checked candidate; at most four attempts, with IPv4 preference and stagger preserved. Native HTTP concurrency cap and accept-error backoff. | Rust unit tests, TLS/security tests. |
| 6 — Security and limits | Canonical Origin check, reject special local hostnames before DNS, maintain private/loopback/direct-IP/UDP/port restrictions; no destination cache or access-check bypass. | Origin and blocked-target tests. Not a full abuse-resistance audit. |
| 7 — Build/deployment | Cached Docker asset dependency layer, locked Rust builds, optional distinct native service, native CI on push/PR, no CI branch-writing permissions for new audits. | Docker build and final container integration. |
| 8 — Verification and profiling | Recursive JS syntax checking; reproducible npm lockfile; TLS/smoke target corrected to IANA; two-site real browser comparison against exact previous main; bounded local asset benchmark. | CI, native audit, eight-pass audit. |

The existing Node deployment and main site are unchanged. The new candidate is not yet merged. Rust does not fix the browser-side YouTube malformed eval, and the Ecosia dynamic script type failure is not yet reproduced. Correctly classified JSON-LD is already skipped by upstream; rewriting raw JSON indiscriminately or allowing unrewritten executable scripts is unsafe and not a fix. The direct-IP restriction remains intentional. Reddit and SDSU rejection are not proven rewrite failures. Upstream Wisp pending-stream queue behavior and authentication/egress enforcement remain unresolved for a public-facing service. No claim of speed gain until measurements are collected.

### Browser bundle parser correction

The initial audit failed at Node 22's `vm.Script` check because the unmodified published bundle contains the newer inline regular-expression modifier `(?i:...)`. The published initializer and its guard were inspected in the `rewriter-bundle-audit` branch. The replacement matched exactly. Browser compilation is now checked in Chromium, which is the actual execution environment. The complete build and browser suite must pass before deployment.

### 2026-12-04 validation update

The corrected build passed Node checks, browser-shell tests, native Rust integration and the actual native Docker runtime (including TLS 1.3 and restrictions). The first performance run aborted on the unmodified baseline because the rewriter microbenchmark assumed a particular helper name. It now checks generated source parity, syntax and actual module-construction counts; every trial is saved and a failed microbenchmark cannot skip asset or page-load measurements. No comparative speed claim is made from the failed run.
