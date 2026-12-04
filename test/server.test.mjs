import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createConnection } from 'node:net';
import { fileURLToPath } from 'node:url';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { gzipSync, brotliCompressSync } from 'node:zlib';
import { createApp, parsePort } from '../src/server.mjs';

const upgrades = [];
const assets = new Map([['/scram/scramjet.js', fileURLToPath(new URL('../public/navigation.js', import.meta.url))]]);
let server, base;
before(async () => {
  server = createApp({ assets, routeUpgrade(req, socket) {
    upgrades.push(req.url);
    socket.end('HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n');
  } });
  server.listen(0, '127.0.0.1'); await once(server, 'listening');
  base = `http://127.0.0.1:${server.address().port}`;
});
after(async () => {
  server.closeTunnels();
  // Test clients may keep connections alive for the production 120s timeout.
  await new Promise(resolve => {
    server.close(resolve);
    server.closeAllConnections();
  });
});

test('health and isolation headers', async () => {
  const res = await fetch(base + '/healthz');
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), { status: 'ok', scramjet: '2.1.0' });
  assert.equal(res.headers.get('cross-origin-opener-policy'), 'same-origin');
  assert.equal(res.headers.get('cross-origin-embedder-policy'), 'require-corp');
  assert.equal(res.headers.get('cache-control'), 'no-store');
});
test('shell and query parameter URL load the same page', async () => {
  const a = await fetch(base + '/'), b = await fetch(base + '/?url=https%3A%2F%2Fwasmarcade.com%2F');
  assert.equal(a.status, 200); assert.equal(b.status, 200);
  const html = await a.text(); assert.match(html, /proxy-frame/); assert.equal(await b.text(), html);
});
test('worker scope, MIME and cache', async () => {
  const res = await fetch(base + '/sw.js');
  assert.equal(res.status, 200); assert.equal(res.headers.get('service-worker-allowed'), '/');
  assert.match(res.headers.get('content-type'), /javascript/);
  assert.equal(res.headers.get('cache-control'), 'no-cache');
  assert.match(await res.text(), /shouldRoute/);
});
test('runtime asset and HEAD support', async () => {
  const res = await fetch(base + '/scram/scramjet.js', { method: 'HEAD' });
  assert.equal(res.status, 200); assert.ok(Number(res.headers.get('content-length')) > 0);
  assert.equal(await res.text(), ''); assert.match(res.headers.get('cache-control'), /max-age=3600/);
});
test('unknown paths do not leak filesystem', async () => {
  for (const p of ['/package.json', '/.env', '/%2e%2e/package.json', '/scram/unknown', '/~/sj/stale']) {
    const res = await fetch(base + p); assert.equal(res.status, 404);
  }
});
test('Wisp HTTP rejects without upgrade', async () => assert.equal((await fetch(base + '/wisp/')).status, 426));
test('unsupported method', async () => assert.equal((await fetch(base + '/', { method: 'POST' })).status, 405));
function upgrade(path, origin) {
  return new Promise((resolve, reject) => {
    const socket = createConnection(server.address().port, '127.0.0.1'); let data = '';
    socket.setTimeout(3000, () => socket.destroy(new Error('upgrade timeout')));
    socket.on('connect', () => socket.write(`GET ${path} HTTP/1.1\r\nHost: ${new URL(base).host}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nOrigin: ${origin}\r\n\r\n`));
    socket.on('data', chunk => data += chunk); socket.on('end', () => resolve(data)); socket.on('error', reject);
  });
}
test('Wisp upgrade dispatches only correct path and origin', async () => {
  assert.match(await upgrade('/wisp/?v=1', base), /200 OK/);
  assert.deepEqual(upgrades, ['/wisp/']);
  assert.match(await upgrade('/other', base), /404 Not Found/);
  assert.match(await upgrade('/wisp/', 'https://other.example'), /403 Forbidden/);
  assert.deepEqual(upgrades, ['/wisp/']);
});
test('PORT validation', () => {
  assert.equal(parsePort(), 8080); assert.equal(parsePort('10000'), 10000);
  for (const p of ['0','-1','65536','abc','4.5','1abc','']) assert.throws(() => parsePort(p));
});

test('WebGPU diagnostic files are served with isolation and correct MIME', async () => {
  for (const file of ['webgpu-test.html', 'webgpu-test.js', 'webgpu-probe.js', 'webgpu-worker.js']) {
    const res = await fetch(base + '/' + file);
    assert.equal(res.status, 200);
    assert.equal(res.headers.get('cross-origin-embedder-policy'), 'require-corp');
    assert.match(res.headers.get('content-type'), file.endsWith('.html') ? /text\/html/ : /javascript/);
    assert.ok((await res.text()).length > 0);
  }
});

test('precompressed runtime asset negotiates encoding, supports HEAD, and preserves exact content', async () => {
  const folder = await mkdtemp(join(tmpdir(), 'scramjet-compressed-'));
  const file = join(folder, 'runtime.js');
  const body = 'const test = "runtime asset";\n'.repeat(1000);
  let app;
  try {
    await writeFile(file, body);
    await writeFile(file + '.br', brotliCompressSync(body));
    await writeFile(file + '.gz', gzipSync(body));
    app = createApp({assets: new Map([['/runtime.js', file]]), routeUpgrade() {}});
    app.listen(0, '127.0.0.1'); await once(app, 'listening');
    const url = 'http://127.0.0.1:' + app.address().port + '/runtime.js';
    for (const [accept, expected] of [['br, gzip', 'br'], ['gzip, br;q=0', 'gzip'], ['br;q=0.1, gzip;q=1', 'gzip'], ['identity', null], ['*;q=0, identity;q=1', null]]) {
      const res = await fetch(url, {headers: {'Accept-Encoding': accept}});
      assert.equal(res.status, 200);
      assert.equal(res.headers.get('content-encoding'), expected);
      assert.match(res.headers.get('vary'), /Accept-Encoding/i);
      assert.equal(res.headers.get('cross-origin-embedder-policy'), 'require-corp');
      assert.equal(await res.text(), body);
    }
    const head = await fetch(url, {method: 'HEAD', headers: {'Accept-Encoding':'br'}});
    assert.equal(head.headers.get('content-encoding'), 'br');
    assert.equal(Number(head.headers.get('content-length')), brotliCompressSync(body).length);
    assert.equal(await head.text(), '');
    const br = await fetch(url,{headers:{'Accept-Encoding':'br'}});
    const tag = br.headers.get('etag');
    assert.ok(tag);
    await br.arrayBuffer();
    const conditional = await fetch(url,{headers:{'Accept-Encoding':'br','If-None-Match':'W/'+tag}});
    assert.equal(conditional.status,304);
    assert.equal(conditional.headers.get('etag'),tag);
    assert.equal(conditional.headers.get('cross-origin-embedder-policy'),'require-corp');
    assert.equal(await conditional.text(),'');
    const other = await fetch(url,{headers:{'Accept-Encoding':'identity','If-None-Match':tag}});
    assert.equal(other.status,200);
    assert.notEqual(other.headers.get('etag'),tag);
    assert.equal(await other.text(),body);
    const unacceptable = await fetch(url, {headers: {'Accept-Encoding':'*;q=0'}});
    assert.equal(unacceptable.status, 406);
  } finally {
    if (app) await new Promise(resolve => {app.close(resolve); app.closeAllConnections();});
    await rm(folder, {recursive:true, force:true});
  }
});
