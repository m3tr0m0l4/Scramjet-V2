// Exercise the installed Wisp server, not a mocked upgrade handler.
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import { createApp } from '../src/server.mjs';
import { loadRuntime } from '../src/runtime.mjs';

const require = createRequire(import.meta.url);
const wispRequire = createRequire(require.resolve('@mercuryworkshop/wisp-js/server'));
const WebSocket = wispRequire('ws');
const origin = 'https://scramjet-test.example';
const server = createApp({...await loadRuntime(), publicOrigin: origin});
let client;
try {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const base = 'ws://127.0.0.1:' + server.address().port;
  client = new WebSocket(base + '/wisp/', {origin, handshakeTimeout: 5000});
  const packet = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('Wisp initial packet timed out')), 8000);
    client.once('message', data => {clearTimeout(timer); resolve(data);});
    client.once('error', error => {clearTimeout(timer); reject(error);});
    client.once('close', () => {clearTimeout(timer); reject(new Error('Wisp closed before initial packet'));});
  });
  assert.equal(packet[0], 0x03, 'Wisp v1 CONTINUE packet type');
  assert.equal(packet.readUInt32LE(1), 0, 'Initial packet stream ID');
  assert.ok(packet.readUInt32LE(5) > 0, 'Positive initial buffer capacity');
  console.log('Real Wisp WebSocket upgrade and protocol greeting passed');
  const bad = new WebSocket(base + '/wisp/', {origin:'https://different.example', handshakeTimeout:5000});
  await new Promise((resolve, reject) => {
    bad.on('error', error => /403/.test(error.message) ? resolve() : reject(error));
    bad.once('open', () => {bad.terminate(); reject(new Error('Unexpected cross-origin upgrade'));});
  });
  console.log('Cross-origin upgrade rejected as expected');
} finally {
  client?.terminate();
  server.closeTunnels();
  await new Promise(resolve => server.close(resolve));
}
