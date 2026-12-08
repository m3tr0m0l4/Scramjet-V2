// Real TLS and HTTP through Wisp v1. Optional args: origin, hostname,
// --handshake-only. The default remains the IANA HTTPS regression test.
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import { Duplex } from 'node:stream';
import { connect } from 'node:tls';
import { createApp } from '../src/server.mjs';
import { loadRuntime } from '../src/runtime.mjs';

const require = createRequire(import.meta.url);
const WebSocket = createRequire(require.resolve('@mercuryworkshop/wisp-js/server'))('ws');
const target = process.argv[3] ?? 'www.iana.org';
const handshakeOnly = process.argv.includes('--handshake-only');
const probeDeadline=Number(process.env.SCRAMJET_TLS_PROBE_DEADLINE_MS ?? 30000);
if(!Number.isInteger(probeDeadline) || probeDeadline<1000 || probeDeadline>180000) throw new Error('Invalid probe deadline');
let server, ws, tunnel, tls;
const deadline = setTimeout(() => {
  console.error('Wisp TLS test timed out');
  ws?.terminate();
  tls?.destroy();
  server?.closeTunnels();
  process.exit(1);
}, probeDeadline);
function packet(type, id, payload = Buffer.alloc(0)) {
  const header = Buffer.alloc(5);
  header[0] = type;
  header.writeUInt32LE(id, 1);
  return Buffer.concat([header, payload]);
}
try {
  let origin = process.argv[2];
  if (!origin) {
    server = createApp({...await loadRuntime()});
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    origin = 'http://127.0.0.1:' + server.address().port;
  }
  origin = new URL(origin).origin;
  const url = new URL('/wisp/', origin);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  ws = new WebSocket(url, {origin, handshakeTimeout: 15000});
  const [greeting] = await once(ws, 'message');
  assert.equal(greeting[0], 3, 'Expected initial Wisp CONTINUE');
  assert.equal(greeting.readUInt32LE(1), 0);
  assert.ok(greeting.readUInt32LE(5) > 0);
  console.log('Wisp greeting received');
  tunnel = new Duplex({
    read() {},
    write(chunk, _encoding, callback) { ws.send(packet(2, 1, Buffer.from(chunk)), callback); },
    final(callback) { if (ws.readyState === WebSocket.OPEN) ws.send(packet(4, 1, Buffer.from([2])), callback); else callback(); }
  });
  ws.on('message', data => {
    if (data.length < 5 || data.readUInt32LE(1) !== 1) return;
    if (data[0] === 2) tunnel.push(data.subarray(5));
    if (data[0] === 4) {
      console.log('Wisp stream closed, reason 0x' + data[5]?.toString(16));
      tunnel.push(null);
    }
  });
  ws.on('close', () => tunnel.push(null));
  ws.on('error', error => tunnel.destroy(error));
  const destination = Buffer.alloc(3);
  destination[0] = 1; destination.writeUInt16LE(443, 1);
  ws.send(packet(1, 1, Buffer.concat([destination, Buffer.from(target)])));
  tls = connect({socket: tunnel, servername: target, rejectUnauthorized: true});
  await once(tls, 'secureConnect');
  assert.ok(tls.authorized);
  console.log('Verified destination TLS: ' + tls.getProtocol());
  if (handshakeOnly) {
    console.log('PASS: verified TLS handshake via real Wisp tunnel to ' + target);
  } else {
    const chunks = [];
    tls.on('data', chunk => chunks.push(chunk));
    tls.write('GET /domains/reserved HTTP/1.1\r\nHost: www.iana.org\r\nConnection: close\r\n\r\n');
    await once(tls, 'end');
    const response = Buffer.concat(chunks).toString('utf8');
    assert.match(response, /^HTTP\/1\.[01] 200\b/);
    assert.match(response, /IANA-managed Reserved Domains/i);
    console.log('PASS: HTTPS IANA reserved domains via real Wisp tunnel');
  }
} finally {
  clearTimeout(deadline);
  tls?.destroy();
  tunnel?.destroy();
  ws?.terminate();
  if (server) {
    server.closeTunnels();
    await new Promise(resolve => server.close(resolve));
  }
}
