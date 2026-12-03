import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const WebSocket = createRequire(require.resolve('@mercuryworkshop/wisp-js/server'))('ws');
const origin = new URL(process.argv[2] || 'http://127.0.0.1:8082').origin;
const base = origin.replace(/^http/, 'ws');
const health = await fetch(origin + '/healthz');
assert.equal((await health.json()).backend,'rust');
const shell = await fetch(origin + '/?url=https%3A%2F%2Fexample.com');
assert.equal(shell.headers.get('cross-origin-embedder-policy'),'require-corp');
assert.match(await shell.text(), /proxy-frame/);
for (const path of ['/package.json','/.env','/native/Cargo.toml','/scram/unknown']) {
  assert.equal((await fetch(origin+path)).status,404);
}
for (const [path,site,status] of [['/wisp/','https://wrong.example',403],['/other/',origin,404]]) {
  const ws = new WebSocket(base+path,{origin:site,handshakeTimeout:5000});
  await assert.rejects(once(ws,'open'),new RegExp(String(status)));
}
const ws = new WebSocket(base+'/wisp/',{origin,handshakeTimeout:5000});
const timer = setTimeout(()=>{ws.terminate();console.error('Native protocol checks timed out');process.exit(1)},20000);
try {
  const [greeting] = await once(ws,'message');
  assert.equal(greeting[0],3);
  assert.equal(greeting.readUInt32LE(1),0);
  assert.ok(greeting.readUInt32LE(5)>0);
  let id=0;
  for (const [host,port,type] of [['127.0.0.1',80,1],['169.254.169.254',80,1],['example.com',22,1],['example.com',443,2],['[::1]',80,1]]) {
    id++;
    const packet=Buffer.alloc(8);
    packet[0]=1; packet.writeUInt32LE(id,1);packet[5]=type;packet.writeUInt16LE(port,6);
    const next=once(ws,'message');
    ws.send(Buffer.concat([packet,Buffer.from(host)]));
    const [reply]=await next;
    assert.equal(reply[0],4,'blocked stream must close');
    assert.equal(reply.readUInt32LE(1),id);
    assert.equal(reply[5],0x48,'blocked-address close reason');
  }
  console.log('PASS: native origin/path, static routes, isolation, Wisp greeting, IP/port/UDP rejection');
} finally {clearTimeout(timer);ws.terminate();}
