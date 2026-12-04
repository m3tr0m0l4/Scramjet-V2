mod policy;

use anyhow::{Context, Result};
use base64::{engine::general_purpose::STANDARD, Engine};
use bytes::Bytes;
use http_body_util::Full;
use hyper::{
    body::Incoming, header, server::conn::http1, service::service_fn,
    Method, Request, Response, StatusCode,
};
use hyper_util::rt::{TokioIo, TokioTimer};
use sha1::{Digest, Sha1};
use std::{collections::HashMap, convert::Infallible, env, path::Path, sync::Arc, time::Duration};
use tokio::{io, net::TcpListener, sync::{Semaphore, OwnedSemaphorePermit}, task::JoinSet};
use tokio_util::compat::{FuturesAsyncReadCompatExt, FuturesAsyncWriteCompatExt};
use wisp_mux::{
    packet::CloseReason, stream::MuxStream, ws::{TokioWebsocketsTransport, TransportExt, TransportWrite}, ServerMux,
};
use tokio_websockets::{Limits, ServerBuilder};

type Body = Full<Bytes>;
type Resp = Response<Body>;
const RUNTIME: &[&str] = &[
    "/scram/scramjet.js", "/scram/scramjet.wasm",
    "/controller/controller.api.js", "/controller/controller.inject.js",
    "/controller/controller.sw.js", "/libcurl/index.mjs",
];
const SHELL: &[&str] = &[
    "/index.html","/app.js","/navigation.js","/style.css","/sw.js",
    "/webgpu-test.html","/webgpu-test.js","/webgpu-probe.js","/webgpu-worker.js",
];

struct Asset {
    plain: Bytes, br: Option<Bytes>, gzip: Option<Bytes>,
    plain_tag: String, br_tag: Option<String>, gzip_tag: Option<String>,
    mime: &'static str, runtime: bool,
}
fn etag(data: &[u8]) -> String {
    // Non-security use: identify an exact HTTP representation.
    format!("\"{:x}\"", Sha1::digest(data))
}
impl Asset {
    fn new(plain: Bytes, br: Option<Bytes>, gzip: Option<Bytes>, mime: &'static str, runtime: bool) -> Self {
        Self {
            plain_tag: etag(&plain), br_tag: br.as_deref().map(etag), gzip_tag: gzip.as_deref().map(etag),
            plain, br, gzip, mime, runtime
        }
    }
    fn tag(&self, encoding: Option<&str>) -> &str {
        match encoding {
            Some("br") => self.br_tag.as_deref().expect("selected Brotli representation"),
            Some("gzip") => self.gzip_tag.as_deref().expect("selected gzip representation"),
            _ => &self.plain_tag
        }
    }
}
// GET/HEAD use weak comparison, including wildcard, as specified by HTTP.
fn not_modified(header: &str, tag: &str) -> bool {
    header.split(',').map(str::trim).any(|v| v == "*" || v.strip_prefix("W/").unwrap_or(v) == tag)
}
struct State {
    assets: HashMap<String, Asset>,
    public_origin: Option<String>,
    connections: Arc<Semaphore>,
    streams: Arc<Semaphore>,
    http_connections: Arc<Semaphore>,
}
fn mime(path: &str) -> &'static str {
    if path.ends_with(".html") { "text/html; charset=utf-8" }
    else if path.ends_with(".css") { "text/css; charset=utf-8" }
    else if path.ends_with(".wasm") { "application/wasm" }
    else { "text/javascript; charset=utf-8" }
}
async fn optional_file(path: &Path) -> Result<Option<Bytes>> {
    match tokio::fs::read(path).await {
        Ok(bytes) => Ok(Some(bytes.into())),
        Err(err) if err.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(err) => Err(err.into()),
    }
}
async fn assets(root: &Path) -> Result<HashMap<String, Asset>> {
    let mut result = HashMap::new();
    for path in SHELL.iter().chain(RUNTIME.iter()) {
        let file = root.join(path.trim_start_matches('/'));
        let plain = tokio::fs::read(&file).await.with_context(|| format!("missing asset {path}"))?;
        let runtime = RUNTIME.contains(path);
        let br = if runtime { optional_file(&root.join(format!("{}.br",path.trim_start_matches('/')))).await? } else { None };
        let gzip = if runtime { optional_file(&root.join(format!("{}.gz",path.trim_start_matches('/')))).await? } else { None };
        result.insert(path.to_string(), Asset::new(plain.into(), br, gzip, mime(path), runtime));
    }
    Ok(result)
}
fn quality(header: &str, coding: &str) -> Option<f32> {
    header.split(',').filter_map(|entry| {
        let mut fields = entry.trim().split(';');
        if !fields.next()?.trim().eq_ignore_ascii_case(coding) { return None; }
        let q = fields.find_map(|field| field.trim().strip_prefix("q="))
            .map(|value| value.parse::<f32>().ok().filter(|v| (0.0..=1.0).contains(v)).unwrap_or(0.0)).unwrap_or(1.0);
        Some(q)
    }).last()
}
fn representation<'a>(asset: &'a Asset, accept: &str) -> Option<(&'a Bytes, Option<&'static str>)> {
    let star = quality(accept,"*").unwrap_or(0.0);
    let br = quality(accept,"br").unwrap_or(star);
    let gzip = quality(accept,"gzip").unwrap_or(star);
    let explicit_identity = quality(accept,"identity");
    let identity = explicit_identity.unwrap_or(if quality(accept,"*") == Some(0.0) {0.0} else {1.0});
    let options = if br >= gzip {
        [(br,asset.br.as_ref(),"br"),(gzip,asset.gzip.as_ref(),"gzip")]
    } else {
        [(gzip,asset.gzip.as_ref(),"gzip"),(br,asset.br.as_ref(),"br")]
    };
    for (q, data, encoding) in options {
        if q > 0.0 && explicit_identity.is_none_or(|i| i <= q) {
            if let Some(data) = data { return Some((data,Some(encoding))); }
        }
    }
    (identity > 0.0).then_some((&asset.plain,None))
}
fn base(status: StatusCode, content: Bytes, head: bool, kind: &str, cache: &str) -> Resp {
    Response::builder().status(status)
        .header("Cross-Origin-Opener-Policy","same-origin")
        .header("Cross-Origin-Embedder-Policy","require-corp")
        .header("Cross-Origin-Resource-Policy","same-origin")
        .header("X-Content-Type-Options","nosniff")
        .header("Referrer-Policy","no-referrer")
        .header(header::CONTENT_TYPE,kind)
        .header(header::CACHE_CONTROL,cache)
        .header(header::CONTENT_LENGTH,content.len())
        .body(Full::new(if head { Bytes::new() } else { content })).unwrap()
}
fn text(status: StatusCode, message: &'static str, head: bool) -> Resp {
    base(status,Bytes::from_static(message.as_bytes()),head,"text/plain; charset=utf-8","no-store")
}
fn header_token(req: &Request<Incoming>, name: header::HeaderName, token: &str) -> bool {
    req.headers().get_all(name).iter().any(|v| v.to_str().ok().is_some_and(|s|
        s.split(',').any(|p|p.trim().eq_ignore_ascii_case(token))))
}
fn origin_allowed(req: &Request<Incoming>, expected: Option<&str>) -> bool {
    let Some(origin) = req.headers().get(header::ORIGIN).and_then(|v|v.to_str().ok()) else { return false; };
    if let Some(expected) = expected { return origin == expected; }
    let Some(host) = req.headers().get(header::HOST).and_then(|v|v.to_str().ok()) else {return false;};
    // Local development only; do not trust forwarded origin headers.
    origin == format!("http://{host}") || origin == format!("https://{host}")
}
async fn forward<W: TransportWrite>(host: String, port: u16, stream: MuxStream<W>,
                                     _global: OwnedSemaphorePermit, _per_host: OwnedSemaphorePermit) {
    let socket = match policy::connect(&host,port).await {
        Ok(socket) => socket,
        Err(reason) => { let _ = stream.close(reason).await; return; }
    };
    let closer = stream.get_close_handle();
    let (rx,tx) = stream.into_async_rw().into_split();
    let (tr,mut tw) = socket.into_split();
    // A moderately larger buffered read reduces copy/wake overhead for downloads.
    // Bound memory use: 16 KiB per admitted TCP stream.
    let mut tr = io::BufReader::with_capacity(16 * 1024,tr);
    let mut rx = rx.compat();
    let mut tx = tx.compat_write();
    // Either side ending closes the Wisp stream. The library handles framing
    // and flow control; TCP payloads are not decrypted or transformed here.
    let result = tokio::select! {
        x = tokio::io::copy(&mut rx,&mut tw) => x,
        x = tokio::io::copy_buf(&mut tr,&mut tx) => x,
    };
    let _ = closer.close(if result.is_ok() {CloseReason::Voluntary} else {CloseReason::Unexpected}).await;
}
async fn session(upgraded: hyper::upgrade::Upgraded, state: Arc<State>, _permit: OwnedSemaphorePermit) -> Result<()> {
    let socket = ServerBuilder::new()
        .limits(Limits::default().max_payload_len(Some(64 * 1024)))
        .serve(TokioIo::new(upgraded));
    let (read,write) = TokioWebsocketsTransport(socket).split_fast();
    let (mux,actor) = ServerMux::new(read,write,32,None).await?.with_no_required_extensions();
    // Run the multiplexer independently: stream.close() may await its actor.
    let mut actor = tokio::spawn(actor);
    let mut tasks = JoinSet::new();
    let mut hosts: HashMap<String,Arc<Semaphore>> = HashMap::new();
    let outcome: Result<()> = loop {
        tokio::select! {
            result = &mut actor => { break result.map_err(anyhow::Error::from).and_then(|r| r.map_err(anyhow::Error::from)); }
            _ = tasks.join_next(), if !tasks.is_empty() => {}
            next = mux.wait_for_stream() => {
                let Some((packet,stream)) = next else { break Ok(()); };
                let host = match policy::validate(&packet) {
                    Ok(host) => host,
                    Err(reason) => { let _ = stream.close(reason).await; continue; }
                };
                if tasks.len() >= 100 {
                    let _ = stream.close(CloseReason::ServerStreamThrottled).await;
                    continue;
                }
                let Ok(global) = state.streams.clone().try_acquire_owned() else {
                    let _ = stream.close(CloseReason::ServerStreamThrottled).await; continue;
                };
                hosts.retain(|_,sem|sem.available_permits() < 20);
                let per_host = hosts.entry(host.clone()).or_insert_with(||Arc::new(Semaphore::new(20))).clone();
                let Ok(per_host) = per_host.try_acquire_owned() else {
                    let _ = stream.close(CloseReason::ServerStreamThrottled).await; continue;
                };
                tasks.spawn(forward(host,packet.port,stream,global,per_host));
            }
        }
    };
    tasks.abort_all();
    actor.abort();
    while tasks.join_next().await.is_some() {}
    outcome
}
async fn route(mut req: Request<Incoming>, state: Arc<State>) -> Resp {
    let head = req.method() == Method::HEAD;
    let path = req.uri().path();
    if req.method() != Method::GET && !head {
        let mut res = text(StatusCode::METHOD_NOT_ALLOWED,"Method not allowed",head);
        res.headers_mut().insert(header::ALLOW,header::HeaderValue::from_static("GET, HEAD"));
        return res;
    }
    if path == "/healthz" {
        return base(StatusCode::OK,Bytes::from_static(br#"{"status":"ok","scramjet":"2.1.0","backend":"rust"}"#),head,"application/json","no-store");
    }
    if path == "/wisp/" {
        if head || !header_token(&req,header::UPGRADE,"websocket") || !header_token(&req,header::CONNECTION,"upgrade") {
            return text(StatusCode::UPGRADE_REQUIRED,"WebSocket upgrade required",head);
        }
        if !origin_allowed(&req,state.public_origin.as_deref()) {
            return text(StatusCode::FORBIDDEN,"Forbidden",head);
        }
        let key = req.headers().get(header::SEC_WEBSOCKET_KEY).and_then(|v|v.to_str().ok());
        let Some(key) = key.filter(|k| STANDARD.decode(k).is_ok_and(|d|d.len()==16)) else {
            return text(StatusCode::BAD_REQUEST,"Invalid WebSocket key",head);
        };
        if req.headers().get(header::SEC_WEBSOCKET_VERSION).and_then(|v|v.to_str().ok()) != Some("13") {
            return text(StatusCode::BAD_REQUEST,"Invalid WebSocket version",head);
        }
        let Ok(permit) = state.connections.clone().try_acquire_owned() else {
            return text(StatusCode::SERVICE_UNAVAILABLE,"Connection limit reached",head);
        };
        let mut digest = Sha1::new();
        digest.update(key.as_bytes());
        digest.update(b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11");
        let accept = STANDARD.encode(digest.finalize());
        let upgrade = hyper::upgrade::on(&mut req);
        tokio::spawn(async move {
            match upgrade.await {
                Ok(upgraded) => if let Err(err) = session(upgraded,state,permit).await { eprintln!("Wisp session ended: {err}"); },
                Err(err) => eprintln!("WebSocket upgrade failed: {err}"),
            }
        });
        return Response::builder().status(StatusCode::SWITCHING_PROTOCOLS)
            .header(header::CONNECTION,"Upgrade").header(header::UPGRADE,"websocket")
            .header(header::SEC_WEBSOCKET_ACCEPT,accept).body(Full::new(Bytes::new())).unwrap();
    }
    if header_token(&req,header::UPGRADE,"websocket") {
        return text(StatusCode::NOT_FOUND,"Not found",head);
    }
    let path = if path == "/" {"/index.html"} else {path};
    let Some(asset) = state.assets.get(path) else {
        return text(StatusCode::NOT_FOUND, if path.starts_with("/~/sj/") {
            "Proxy session unavailable. Reload the proxy home page and try again."
        } else {"Not found"},head);
    };
    let accept = req.headers().get(header::ACCEPT_ENCODING).and_then(|v|v.to_str().ok()).unwrap_or("");
    let chosen = if asset.runtime {representation(asset,accept)} else {Some((&asset.plain,None))};
    let Some((data,encoding)) = chosen else {
        return text(StatusCode::NOT_ACCEPTABLE,"No acceptable content encoding",head);
    };
    let tag = asset.tag(encoding);
    let unchanged = req.headers().get_all(header::IF_NONE_MATCH).iter()
        .any(|v| v.to_str().is_ok_and(|s| not_modified(s,tag)));
    let mut res = base(if unchanged {StatusCode::NOT_MODIFIED} else {StatusCode::OK},
        data.clone(),head || unchanged,asset.mime,
        if asset.runtime && !path.ends_with(".sw.js") {"public, max-age=3600, must-revalidate"} else {"no-cache"});
    res.headers_mut().insert(header::ETAG,header::HeaderValue::from_str(tag).expect("valid ETag"));
    if unchanged { res.headers_mut().remove(header::CONTENT_LENGTH); }
    if asset.runtime { res.headers_mut().insert(header::VARY,header::HeaderValue::from_static("Accept-Encoding")); }
    if let Some(encoding) = encoding { res.headers_mut().insert(header::CONTENT_ENCODING,header::HeaderValue::from_static(encoding)); }
    if path == "/sw.js" { res.headers_mut().insert("Service-Worker-Allowed",header::HeaderValue::from_static("/")); }
    res
}
fn positive_env(name: &str, default: usize, maximum: usize) -> Result<usize> {
    let value = env::var(name).unwrap_or_else(|_|default.to_string()).parse::<usize>()?;
    anyhow::ensure!((1..=maximum).contains(&value),"invalid {name}");
    Ok(value)
}
#[tokio::main]
async fn main() -> Result<()> {
    let port = positive_env("PORT",8080,65535)? as u16;
    let origin = env::var("PUBLIC_ORIGIN").ok().filter(|s|!s.is_empty()).map(|s| -> Result<String> {
        let url = url::Url::parse(&s)?;
        anyhow::ensure!(matches!(url.scheme(),"http"|"https") && url.username().is_empty() &&
            url.password().is_none() && url.path()=="/" && url.query().is_none() && url.fragment().is_none(),
            "PUBLIC_ORIGIN must be an HTTP(S) origin");
        Ok(url.origin().ascii_serialization())
    }).transpose()?;
    let root = env::var("NATIVE_ASSET_DIR").unwrap_or_else(|_|"native-assets".into());
    let state = Arc::new(State {
        assets: assets(Path::new(&root)).await?,
        public_origin: origin,
        connections: Arc::new(Semaphore::new(positive_env("MAX_WISP_CONNECTIONS",100,1000)?)),
        streams: Arc::new(Semaphore::new(positive_env("MAX_NATIVE_STREAMS",512,10000)?)),
        http_connections: Arc::new(Semaphore::new(positive_env("MAX_HTTP_CONNECTIONS",256,4096)?)),
    });
    let listener = TcpListener::bind(("0.0.0.0",port)).await?;
    println!("Scramjet 2.1.0 native Rust backend listening on {port}");
    loop {
        let (socket,_) = match listener.accept().await {
            Ok(connection) => connection,
            Err(err) => {
                eprintln!("Accept failed: {err}");
                tokio::time::sleep(Duration::from_millis(100)).await;
                continue;
            }
        };
        let Ok(http_permit) = state.http_connections.clone().try_acquire_owned() else {
            // Do not create an unbounded task for every idle HTTP connection.
            drop(socket);
            continue;
        };
        let state = state.clone();
        tokio::spawn(async move {
            let _http_permit = http_permit;
            let _ = socket.set_nodelay(true);
            if let Err(err) = http1::Builder::new().timer(TokioTimer::new()).header_read_timeout(Duration::from_secs(30))
                .serve_connection(TokioIo::new(socket),service_fn(move |req| {
                    let state = state.clone();
                    async move { Ok::<_,Infallible>(route(req,state).await) }
                })).with_upgrades().await {
                eprintln!("HTTP connection ended: {err}");
            }
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn content_encoding_selection() {
        let a = Asset::new(Bytes::from_static(b"plain"),Some(Bytes::from_static(b"br")),
            Some(Bytes::from_static(b"gzip")),"application/wasm",true);
        assert_eq!(representation(&a,"br,gzip").unwrap().1,Some("br"));
        assert_eq!(representation(&a,"gzip,br;q=0").unwrap().1,Some("gzip"));
        assert_eq!(representation(&a,"identity").unwrap().1,None);
        assert!(representation(&a,"*;q=0").is_none());
        assert_ne!(a.tag(Some("br")),a.tag(Some("gzip")));
        assert_ne!(a.tag(None),a.tag(Some("br")));
        assert!(not_modified(&format!("W/{}",a.tag(None)),a.tag(None)));
        assert!(not_modified(&format!("\"different\", {}",a.tag(None)),a.tag(None)));
        assert!(not_modified("*",a.tag(None)));
        assert!(!not_modified(a.tag(Some("br")),a.tag(None)));
    }
}
