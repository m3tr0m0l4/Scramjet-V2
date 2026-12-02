# Scramjet V2

A minimal, standalone Scramjet 2.1.0 integration for Node.js and Chromium. It is a separate application, not an upgrade of Scramjet-App. No existing deployment or repository is touched.

**Status:** implementation and dependency-free tests completed; upstream dependency installation, actual proxy startup and real-site browser validation remain blocked in the authoring environment. Do not treat this as deployment-verified or WASM Arcade-compatible yet.

## Architecture and versions

- Scramjet `2.1.0`, controller `0.1.0`, libcurl transport `2.0.6`, Wisp JS `0.4.1`. The last two match the upstream v2.1.0 workspace catalog. The controller is the release's companion package. No BareMux, runtime registry downloads, Scramjet utils plugins, or bundling framework.
- Node 22 (use the current supported 22.x patch release) serves only the explicit shell and browser runtime assets, and passes WebSocket upgrades on `/wisp/` to Wisp.
- A classic service worker at `/sw.js` delegates matched requests to the v2 controller. The browser waits for a controlling worker and the controller handshake before creating one reusable iframe. The v2.1.0 worker includes revive logic; we do not add an unconditional keepalive from earlier alpha-era examples.
- COOP/COEP headers permit cross-origin isolation and the worker/WASM requirements. The engine handles rewritten browser APIs; WebGL, workers, module imports, storage and site-specific behavior require testing.
- The address bar defaults to HTTPS for bare domains and DuckDuckGo for search terms. It validates explicit URLs and rejects unsupported schemes, embedded credentials and duplicate `url` query parameters. It does not yet synchronize to links clicked inside the frame. Reset starts a fresh shell.

Primary references:
- [Scramjet v2.1.0 source](https://github.com/MercuryWorkshop/scramjet/tree/v2.1.0)
- [Release workspace version catalog](https://github.com/MercuryWorkshop/scramjet/blob/v2.1.0/pnpm-workspace.yaml)
- [Controller implementation](https://github.com/MercuryWorkshop/scramjet/blob/v2.1.0/packages/controller/src/index.ts)
- [Worker implementation](https://github.com/MercuryWorkshop/scramjet/blob/v2.1.0/packages/controller/src/sw.ts)
- [Official bootstrap client wiring](https://github.com/MercuryWorkshop/scramjet/blob/v2.1.0/packages/bootstrap/src/client.ts)
- [libcurl transport source](https://github.com/MercuryWorkshop/libcurl-transport/blob/main/src/main.ts)
- [Wisp JS](https://github.com/MercuryWorkshop/wisp-js)

## First install (lockfile not yet generated)

```sh
nvm use 22
npm install
npm run check
npm test
npm run build
npm start
```

The first `npm install` must run somewhere with access to npm. Commit the resulting `package-lock.json` before deploying. All direct dependencies are pinned; transitive dependencies are **not** reproducible until this lockfile is created. The deployment and CI deliberately require `npm ci` rather than silently resolving new dependencies on every deploy.

Then use `npm ci` for clean installs. `npm run build` checks that each published runtime asset exists and that the Wisp server exports the required entrypoint. No compile step is required because the engine and transport come prebuilt.

Visit `http://localhost:8080/` in Chromium. The service must be HTTPS or localhost to allow service workers. `PORT` defaults to 8080.

## Launch links

Use the same interface as Scramjet-App:

```
https://YOUR-PROXY/?url=https%3A%2F%2Fwasmarcade.com%2F
```

Use `encodeURIComponent(destination)` exactly once on the main site. The parameter is strict HTTP/HTTPS, not a search query. Invalid values display an error and leave the form available once initialization completes. Do not change Proxy Quick Links or Ports until the new service is verified and approved.

## Render deployment (after lockfile and tests)

Create a separate Node Web Service from `m3tr0m0l4/Scramjet-V2` on Render. Do not connect the old repository. The included `render.yaml` is an optional blueprint; review plan and region choices before provisioning. Manual setup:

- Runtime: Node 22.x; use the current supported patch release. `.node-version`, `.nvmrc` and `engines` express the intended major.
- Build command: `npm ci && npm run check && npm test && npm run build`
- Start command: `npm start`
- Health check: `/healthz` (HTTP process readiness, not end-to-end tunnel readiness).
- Render supplies `PORT`; the app binds `0.0.0.0`.
- `PUBLIC_ORIGIN`: set to the exact HTTPS origin, with no path, e.g. `https://YOUR-SERVICE.onrender.com`. This restricts browser WebSocket origins. Use the same canonical URL for launch links. Leave unset only for local development, where the host comparison is used.
- `MAX_WISP_CONNECTIONS`: optional maximum simultaneous upgraded sockets per instance, default 100.

Render terminates TLS, so the browser selects `wss://` automatically and HTTP and WebSocket traffic use the same port. Free instances can cold-start or stop; reconnect/reload may be needed. Render supports long-lived WebSockets but capacity and platform restarts still matter. See [Render WebSockets](https://render.com/docs/websocket). Vercel announced WebSocket public beta in June 2026, but functions remain subject to lifecycle and duration limits. This persistent Wisp server has not been ported to or tested on Vercel.

## Security and operational boundaries

This is an experimental web proxy, not a trusted browser isolation boundary. Use a dedicated origin, ideally a separate registrable domain from sensitive apps. Do not enter secrets or use privileged sessions in untrusted sites. The shell is not an authentication layer. Browser Origin checks can deter cross-site browser use but non-browser clients can forge them. Wisp options restrict private and loopback IPs, direct IP targets, UDP and non-web ports, and cap streams. These controls are configured from upstream's documented API but have not been verified against actual connections here. Custom ports and IP-literal sites are intentionally unsupported; WebRTC/UDP may fail. Before public exposure, verify destination restrictions including DNS rebinding/link-local addresses, add access control and rate limiting appropriate to intended users, enforce network egress restrictions, and monitor resource use. Do not expose private services through this host. Avoid credentials in URLs, logs and test artifacts.

## Testing

```sh
npm run check
npm test
npm run build
```

`npm test` tests URL handling, local HTTP serving, health/isolation headers, and WebSocket upgrade dispatch using a test handler; it does not run real Wisp or the rewriter. CI repeats these checks and tests the actual server startup after installing dependencies.

Optional browser tools require Python and Playwright:

```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-browser.txt
python -m playwright install chromium
python scripts/test-shell-browser.py
python scripts/browser-smoke.py http://localhost:8080 --headed
```

The first browser script uses explicitly labeled runtime doubles to verify the shell and real browser service worker lifecycle. The second runs against the actual proxy, captures console/request/WebSocket diagnostics and screenshots, and checks that HTML, DuckDuckGo, React and WASM Arcade do not become blank. It can also accept a separately hosted feature test page with `--fixture-url`. Results are local under `artifacts/`; inspect before sharing because proxied pages may expose sensitive content in their logs or screenshots. The runner intentionally marks WASM Arcade for human review rather than declaring success from nonblank HTML. See `TESTING.md` for the exact current verification status.

License: AGPL-3.0-only for this integration. Upstream Scramjet and libcurl use AGPL; Wisp JS uses LGPL. Review source-distribution and notice obligations, including network use, before deployment. The Source link in the shell points to the intended repository. Ensure it actually serves the exact corresponding source, including applicable notices and build materials, before deployment.

## WebGPU diagnostics

WebGPU executes on the visitor's GPU, not the Render server. HTTPS (or a trustworthy localhost origin) and a compatible Chromium GPU backend are required. The proxy retains COOP/COEP and the iframe's cross-origin-isolated permission; no browser security flags or fabricated GPU objects are needed. Upstream Scramjet 2.1.0 supplies isolation headers on rewritten documents and workers.

1. Visit `/webgpu-test.html` directly on the HTTPS deployment. This is a native browser baseline, not a proxy test.
2. Paste the full public HTTPS URL of that same diagnostic into the proxy address bar. The Wisp transport must be able to reach its public host. Alternatively, serve the four `public/webgpu-*` files from a separate public static HTTPS host.
3. A `WEBGPU_PASS` requires a real shader to return 42 in both a window and module worker and a canvas render pass to complete without validation errors. The report includes isolation state and fallback-adapter information where available.

Automated comparison (with a GPU-capable Chromium installation):

```sh
python scripts/webgpu-smoke.py https://YOUR-PROXY https://YOUR-FIXTURE-HOST --headed
```

Set `CHROMIUM_PATH` to use your system Chromium. A direct failure indicates a browser, driver or fixture problem; a direct pass followed by a proxied failure indicates a proxy/transport compatibility regression to investigate. WebGPU may be unavailable on some devices; a successful software adapter test does not establish hardware acceleration. Check `chrome://gpu` on the client. The diagnostic does not weaken Wisp's private-IP restrictions.

## Startup performance

The build generates Brotli and gzip variants of the installed browser runtime. Only explicit runtime asset routes negotiate these representations; destination content and Wisp traffic are unchanged. The shell preloads core, controller, WASM and transport resources and initializes the worker and independent dependencies in parallel. `npm run build` is required to produce compressed variants; without it identity serving remains supported.

Compare two running instances with `python scripts/benchmark-proxy.py http://localhost:8081 http://localhost:8082 --runs 5`. The benchmark measures time until the Go button is enabled, time until expected destination content is visible, and runtime resource transfer bytes in fresh and reused browser contexts. It is not a GPU or download-throughput benchmark; network and browser startup variability still apply.
