import { createServer } from 'node:http';
import { stat } from 'node:fs/promises';
import { createReadStream } from 'node:fs';
import { pipeline } from 'node:stream/promises';
import { extname } from 'node:path';
import { fileURLToPath } from 'node:url';

const shell = new Map([
  ['/', 'index.html'], ['/index.html', 'index.html'], ['/app.js', 'app.js'],
  ['/navigation.js', 'navigation.js'], ['/webgpu-test.html', 'webgpu-test.html'],
  ['/webgpu-test.js', 'webgpu-test.js'], ['/webgpu-probe.js', 'webgpu-probe.js'], ['/webgpu-worker.js', 'webgpu-worker.js'], ['/style.css', 'style.css'], ['/sw.js', 'sw.js'],
].map(([url, file]) => [url, fileURLToPath(new URL(`../public/${file}`, import.meta.url))]));
const mime = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.wasm': 'application/wasm' };

// Select only prebuilt representations; never spend CPU compressing live traffic.
async function selectAsset(file, acceptEncoding = '') {
  const preferences = new Map();
  for (const entry of acceptEncoding.split(',')) {
    const [name, ...params] = entry.trim().toLowerCase().split(';');
    const quality = params.find(param => param.trim().startsWith('q='));
    const q = quality ? Number(quality.trim().slice(2)) : 1;
    if (name && Number.isFinite(q) && q >= 0 && q <= 1) preferences.set(name, q);
  }
  const candidates = ['br', 'gzip'].map(encoding => ({
    encoding, q: preferences.get(encoding) ?? preferences.get('*') ?? 0
  })).filter(item => item.q > 0).sort((a, b) => b.q - a.q);
  const identity = preferences.get('identity') ?? (preferences.get('*') === 0 ? 0 : 1);
  for (const {encoding, q} of candidates) {
    if (preferences.has('identity') && identity > q) continue;
    const compressed = file + (encoding === 'br' ? '.br' : '.gz');
    const info = await stat(compressed).catch(error => {
      if (error.code === 'ENOENT') return null;
      throw error;
    });
    if (info?.isFile()) return {file: compressed, info, encoding};
  }
  if (identity === 0) return null;
  return {file, info: await stat(file)};
}

export function parsePort(value = '8080') {
  if (!/^\d+$/.test(String(value)) || Number(value) > 65535 || Number(value) < 1) throw new Error('PORT must be an integer from 1 to 65535');
  return Number(value);
}

export function createApp({ assets, routeUpgrade, maxConnections = 100, publicOrigin = '' }) {
  if (!(assets instanceof Map) || typeof routeUpgrade !== 'function') throw new Error('Runtime is required');
  if (!Number.isSafeInteger(maxConnections) || maxConnections < 1) throw new Error('Invalid connection limit');
  const origin = publicOrigin ? new URL(publicOrigin) : null;
  if (origin && (!['http:', 'https:'].includes(origin.protocol) || origin.href !== origin.origin + '/')) throw new Error('PUBLIC_ORIGIN must be an HTTP(S) origin without a path');
  const sockets = new Set();
  const server = createServer(async (req, res) => {
    res.setHeader('Cross-Origin-Opener-Policy', 'same-origin');
    res.setHeader('Cross-Origin-Embedder-Policy', 'require-corp');
    res.setHeader('Cross-Origin-Resource-Policy', 'same-origin');
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'no-referrer');
    const respond = (status, type, body) => {
      res.writeHead(status, { 'Content-Type': type, 'Cache-Control': 'no-store' });
      res.end(req.method === 'HEAD' ? undefined : body);
    };
    try {
      if (!['GET', 'HEAD'].includes(req.method)) { res.setHeader('Allow', 'GET, HEAD'); return respond(405, 'text/plain', 'Method not allowed'); }
      const pathname = new URL(req.url, 'http://localhost').pathname;
      if (pathname === '/healthz') return respond(200, 'application/json', '{"status":"ok","scramjet":"2.1.0"}');
      if (pathname === '/wisp/') return respond(426, 'text/plain', 'WebSocket upgrade required');
      const file = shell.get(pathname) ?? assets.get(pathname);
      if (!file) return respond(404, 'text/plain; charset=utf-8', pathname.startsWith('/~/sj/') ? 'Proxy session unavailable. Reload the proxy home page and try again.' : 'Not found');
      const runtimeAsset = assets.has(pathname);
      if (runtimeAsset) res.setHeader('Vary', 'Accept-Encoding');
      const selected = runtimeAsset ? await selectAsset(file, req.headers['accept-encoding']) : {file, info: await stat(file)};
      if (!selected) return respond(406, 'text/plain', 'No acceptable content encoding');
      const {info, encoding} = selected;
      if (encoding) res.setHeader('Content-Encoding', encoding);
      if (pathname === '/sw.js') res.setHeader('Service-Worker-Allowed', '/');
      res.writeHead(200, {
        'Content-Type': mime[extname(file)] ?? 'application/octet-stream',
        'Content-Length': info.size,
        'Cache-Control': assets.has(pathname) && !pathname.endsWith('.sw.js') ? 'public, max-age=3600, must-revalidate' : 'no-cache',
      });
      if (req.method === 'HEAD') res.end();
      else await pipeline(createReadStream(selected.file), res);
    } catch (error) {
      if (error.code === 'ERR_STREAM_PREMATURE_CLOSE' || error.code === 'ECONNRESET') return;
      console.error('HTTP request failed:', error);
      if (!res.headersSent) respond(500, 'text/plain', 'Server could not load the requested resource');
      else res.destroy();
    }
  });
  // Render's upstream HTTP connection idle timeout can exceed Node's default 5s.
  server.keepAliveTimeout = 120_000;
  server.headersTimeout = 125_000;
  server.on('upgrade', (req, socket, head) => {
    const reject = (status) => {
      console.warn(`[wisp] upgrade rejected: ${status}; active=${sockets.size}`);
      socket.end(`HTTP/1.1 ${status}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
    };
    socket.on('error', error => console.warn('[wisp] socket error:', error.code ?? error.message));
    const beforeUpgrade = socket.bytesWritten;
    try {
      if (new URL(req.url, 'http://localhost').pathname !== '/wisp/') return reject('404 Not Found');
      // Browser cross-origin abuse guard; not authentication. Set PUBLIC_ORIGIN on a public deployment.
      let requestOrigin;
      try { requestOrigin = new URL(req.headers.origin ?? ''); } catch { return reject('403 Forbidden'); }
      if (!['http:', 'https:'].includes(requestOrigin.protocol) || (origin ? requestOrigin.origin !== origin.origin : requestOrigin.host !== req.headers.host)) return reject('403 Forbidden');
      if (sockets.size >= maxConnections) return reject('503 Service Unavailable');
      sockets.add(socket);
      console.info(`[wisp] upgrade dispatched; active=${sockets.size}; rssMiB=${Math.round(process.memoryUsage().rss / 1048576)}`);
      socket.once('close', () => {
        sockets.delete(socket);
        console.info(`[wisp] socket closed; active=${sockets.size}`);
      });
      req.url = '/wisp/';
      routeUpgrade(req, socket, head);
    } catch (error) {
      console.error('[wisp] upgrade failed:', error);
      if (!socket.destroyed && socket.writable && socket.bytesWritten === beforeUpgrade) reject('500 Internal Server Error');
      else socket.destroy();
    }
  });
  server.on('clientError', (_error, socket) => socket.destroy());
  server.closeTunnels = () => { for (const socket of sockets) socket.destroy(); };
  return server;
}
