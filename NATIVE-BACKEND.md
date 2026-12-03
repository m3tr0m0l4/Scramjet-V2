# Experimental native Rust backend

The existing Node backend is unchanged. Do not point production at this branch until the tests and security review pass. The Rust candidate retains the identical Scramjet 2.1.0/controller/libcurl browser runtime, service worker, shell, origin and cross-origin isolation headers. Native Tokio + Hyper serves prebuilt runtime assets from shared byte buffers; the upstream Rust Wisp multiplexer handles framing and flow control, with TCP destinations resolved and checked before connecting. No TLS interception is added.

## Build and run

```sh
npm ci
npm run build
node scripts/stage-native-assets.mjs
cargo test --manifest-path native/Cargo.toml
cargo build --release --manifest-path native/Cargo.toml
PORT=8082 native/target/release/scramjet-native
```

For an isolated Docker deployment (not the current Render service), build using `Dockerfile.native`. The final image has no Node.js runtime. Set `PUBLIC_ORIGIN` to the exact HTTPS origin and `MAX_WISP_CONNECTIONS` as appropriate. The Rust implementation adds a global 512-stream limit configurable with `MAX_NATIVE_STREAMS`. It permits TCP only on 80/443, validates hostnames and resolved public IPs, rejects mixed private/public DNS answers, connects to the checked address, and retains per-session 100 and per-host 20 stream limits. It currently supports Wisp v1 only, consistent with the existing libcurl client. The Rust library is pinned to an inspected upstream git revision; the initial Cargo lockfile still needs to be generated and committed after CI resolves dependencies.

## Testing and limitations

CI builds and tests the native binary, compares it with Node using the same browser assets and network environment, checks TLS and origin/egress policy, and records the benchmark on this isolated branch. A local runner comparison does not establish Render performance or sustained throughput. No claim of production readiness. In particular, the upstream multiplexer has an unbounded pending stream channel, and a browser Origin check is not authentication. Review upstream queue behavior, add authentication and rate limiting/network egress controls, and load-test the candidate before public use. Runtime memory consumption is a trade-off for preloading assets. Rust does not accelerate the unchanged browser-side rewriting, GPU or destination network latency.

## Native tuning

Representation-specific ETags are calculated once at startup and support conditional GET/HEAD without retransmitting unchanged assets. Responses preserve cross-origin isolation and encoding negotiation. Native forwarding uses a bounded 16 KiB TCP read buffer and staggers at most four already-validated TCP connection attempts by 250 ms, preferring IPv4 and cancelling the rest on success. This is intended to reduce slow-address connection stalls, not make healthy TLS connections faster. DNS is still resolved and checked per stream; there is no shared destination cache or relaxed network policy. The tuning branch remains experimental until CI and the benchmark pass.
