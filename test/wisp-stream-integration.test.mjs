import { test } from 'node:test';
import assert from 'node:assert/strict';
import net from 'node:net';
import { once } from 'node:events';
import { createHash } from 'node:crypto';
import { createRequire } from 'node:module';
import { setTimeout as delay } from 'node:timers/promises';
import { server as wisp } from '@mercuryworkshop/wisp-js/server';
import { createApp } from '../src/server.mjs';
import { createTcpSocketClass } from '../src/wisp-tcp.mjs';
const {lookup_ip}=await import(new URL('../server/net.mjs',import.meta.resolve('@mercuryworkshop/wisp-js/server')));
const {WebSocket,WebSocketServer}=createRequire(import.meta.resolve('@mercuryworkshop/wisp-js/server'))('ws');
const packet=(type,id,payload=Buffer.alloc(0))=>{const head=Buffer.alloc(5);head[0]=type;head.writeUInt32LE(id,1);return Buffer.concat([head,payload]);};
const connectPacket=host=>packet(1,1,Buffer.concat([Buffer.from([1,80,0]),Buffer.from(host)]));

async function harness({Socket,timeoutMs=500,slow=false,dns=async()=> '93.184.215.14'}) {
  Object.assign(wisp.options,{allow_private_ips:false,allow_loopback_ips:false,allow_direct_ip:false,allow_udp_streams:false,
    port_whitelist:[80,443],stream_limit_total:100,stream_limit_per_host:20,dns_method:dns});
  const events=[],active=new Set(),connections=[],clients=[];
  const TCPSocket=createTcpSocketClass({lookup:lookup_ip,isAddressAllowed:ip=>ip==='93.184.215.14',Socket,timeoutMs,
    log:e=>events.push(e),onCreate:s=>active.add(s),onDispose:s=>active.delete(s)});
  const sockets=new WebSocketServer({noServer:true});
  const app=createApp({assets:new Map(),routeUpgrade(req,socket,head){
    sockets.handleUpgrade(req,socket,head,ws=>{
      const connection=new wisp.ServerConnection(ws,'/wisp/',{wisp_version:1,TCPSocket});connections.push(connection);
      if(slow){const send=connection.ws.send.bind(connection.ws);connection.ws.send=async data=>{if(data.type===2)await delay(10);return send(data);};}
      connection.setup().then(()=>connection.run()).catch(()=>{});
    });
  }});
  app.listen(0,'127.0.0.1');await once(app,'listening');
  const origin='http://127.0.0.1:'+app.address().port;
  return {events,active,connections,async open(){
    const ws=new WebSocket(origin.replace('http:','ws:')+'/wisp/',{origin});clients.push(ws);
    await once(ws,'message');return ws;
  },async close(){for(const ws of clients)ws.terminate();app.closeTunnels();await new Promise(r=>app.close(r));await new Promise(r=>sockets.close(r));}};
}

test('real Wisp framing drains binary bytes across a slow consumer and immediate peer EOF', {timeout:5000},async()=>{
  const expected=Buffer.from(Array.from({length:256*1024},(_,i)=>i%256));
  const fixture=net.createServer(socket=>socket.end(expected));fixture.listen(0,'127.0.0.1');await once(fixture,'listening');
  // Only this test transport maps the vetted public fixture address to a local
  // server. Production has no equivalent mapping or private-IP escape option.
  class FixtureSocket extends net.Socket {
    connect(options){assert.equal(options.host,'93.184.215.14');assert.equal(options.port,80);return super.connect({host:'127.0.0.1',port:fixture.address().port});}
  }
  const h=await harness({Socket:FixtureSocket,slow:true});
  try {
    for(let run=0;run<3;run++) {
      const ws=await h.open();const chunks=[];
      const done=new Promise((resolve,reject)=>ws.on('message',bytes=>{
        if(bytes.readUInt32LE(1)!==1)return;
        if(bytes[0]===2)chunks.push(bytes.subarray(5));
        if(bytes[0]===4){try{assert.equal(bytes[5],2);resolve();}catch(e){reject(e);}}
      }));
      ws.send(connectPacket('binary-fixture.invalid'));await done;
      const actual=Buffer.concat(chunks);assert.deepEqual(actual,expected);
      assert.equal(createHash('sha256').update(actual).digest('hex'),createHash('sha256').update(expected).digest('hex'));
      ws.terminate();
    }
  } finally {await h.close();await new Promise(r=>fixture.close(r));}
});

test('a blackholed connect produces a bounded Wisp NetworkError instead of an indefinite pending request',{timeout:2000},async()=>{
  class Blackhole extends net.Socket {connect(){return this;}}
  const h=await harness({Socket:Blackhole,timeoutMs:30});
  try {
    const ws=await h.open();const close=once(ws,'message');ws.send(connectPacket('blackhole-fixture.invalid'));
    const [bytes]=await close;assert.equal(bytes[0],4);assert.equal(bytes[5],3);
    assert.ok(h.events.some(e=>e.event==='connect.failed' && e.code==='ETIMEDOUT'));
    await delay(1);assert.equal(h.active.size,0);
  } finally {await h.close();}
});

test('closing a Wisp session while DNS is pending cannot resurrect a later connection',{timeout:2000},async()=>{
  let resolveDNS,dials=0;
  class NoDial extends net.Socket {connect(){dials++;throw new Error('late dial');}}
  const h=await harness({Socket:NoDial,dns:()=>new Promise(resolve=>{resolveDNS=resolve;})});
  try {
    const ws=await h.open();ws.send(connectPacket('cancel-fixture.invalid'));
    while(!resolveDNS)await delay(1);
    const closed=once(ws,'close');ws.terminate();await closed;await delay(10);
    resolveDNS('93.184.215.14');await delay(20);
    assert.equal(dials,0);assert.equal(h.active.size,0);
  } finally {await h.close();}
});
