import { test } from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import { createTcpSocketClass, createDnsLookup } from '../src/wisp-tcp.mjs';

class FakeSocket extends EventEmitter {
  static instances=[];
  constructor(){super();this.destroyed=false;FakeSocket.instances.push(this);}
  setNoDelay(){} connect(options){this.options=options;} pause(){this.paused=true;} resume(){this.paused=false;}
  write(_data,callback){this.callback=callback;}
  destroy(){if(this.destroyed)return;this.destroyed=true;queueMicrotask(()=>this.emit('close',false));}
}
function harness(extra={}) {
  FakeSocket.instances=[];
  const events=[];
  const Managed=createTcpSocketClass({lookup:async()=> '93.184.215.14',isAddressAllowed:ip=>ip==='93.184.215.14',
    Socket:FakeSocket,timeoutMs:50,log:event=>events.push(event),...extra});
  return {stream:new Managed('example.org',443),events,Managed};
}
async function connected(extra) {
  const h=harness(extra);
  const pending=h.stream.connect();
  await delay(1);
  const socket=FakeSocket.instances[0];
  socket.emit('connect');await pending;
  return {...h,socket};
}
test('silent TCP connection has a deadline and destroys the socket',async()=>{
  const h=harness();
  await assert.rejects(h.stream.connect(),{code:'ETIMEDOUT'});
  assert.equal(FakeSocket.instances[0].destroyed,true);
  assert.ok(h.events.some(e=>e.event==='connect.failed' && e.phase==='tcp'));
});
test('closing during DNS rejects promptly and cannot open a late socket',async()=>{
  let resolve;
  const h=harness({lookup:()=>new Promise(r=>{resolve=r;})});
  const pending=h.stream.connect();
  await delay(1);
  await h.stream.close();
  await assert.rejects(pending,{code:'ECANCELED'});
  resolve('93.184.215.14');await delay(1);
  assert.equal(FakeSocket.instances.length,0);
});
test('closing during connect settles the connection promise',async()=>{
  const h=harness();const pending=h.stream.connect();await delay(1);
  await h.stream.close();await assert.rejects(pending,{code:'ECANCELED'});
  assert.equal(FakeSocket.instances[0].destroyed,true);
});
test('native connection errors retain their error code',async()=>{
  const h=harness();const pending=h.stream.connect();await delay(1);
  FakeSocket.instances[0].emit('error',Object.assign(new Error('refused'),{code:'ECONNREFUSED'}));
  await assert.rejects(pending,{code:'ECONNREFUSED'});
});
test('a pre-connect close cannot leave an unresolved connect',async()=>{
  const h=harness();const pending=h.stream.connect();await delay(1);
  FakeSocket.instances[0].emit('close',false);
  await assert.rejects(pending,{code:'ECONNRESET'});
});
test('EOF drains every queued byte and remains observable on later reads',async()=>{
  const {stream,socket}=await connected();
  socket.emit('data',Buffer.from([0,1,2]));socket.emit('data',Buffer.from([253,254,255]));
  socket.emit('end');socket.emit('close',false);
  assert.deepEqual(await stream.recv(),Buffer.from([0,1,2]));
  assert.deepEqual(await stream.recv(),Buffer.from([253,254,255]));
  assert.equal(await stream.recv(),null);assert.equal(await stream.recv(),null);
  await stream.close();
});
test('buffer backpressure pauses and resumes the native socket',async()=>{
  const {stream,socket}=await connected();stream.maxQueue=2;
  socket.emit('data',Buffer.from('a'));socket.emit('data',Buffer.from('b'));
  assert.equal(socket.paused,true);await stream.recv();assert.equal(socket.paused,false);await stream.close();
});
test('closing releases pending reads and writes without silent write success',async()=>{
  const {stream}=await connected();const read=stream.recv();const write=stream.send(Buffer.from('data'));
  await stream.close();await assert.rejects(write,{code:'ECANCELED'});assert.equal(await read,null);
});
test('socket callbacks after cancellation do not produce a connection or write',async()=>{
  const {stream,socket}=await connected();const write=stream.send(Buffer.from('data'));await stream.close();
  await assert.rejects(write,{code:'ECANCELED'});socket.callback();assert.equal(stream.sent,0);
});
test('invalid, private or rebinding DNS results are rejected before connect',async()=>{
  for(const address of ['127.0.0.1','10.0.0.1','::1','fc00::1','::ffff:127.0.0.1','not-an-address']) {
    const h=harness({lookup:async()=>address});await assert.rejects(h.stream.connect(),{code:'EACCES'});
    assert.equal(FakeSocket.instances.length,0);
  }
});
test('IP literals and non-web ports remain blocked',async()=>{
  const {Managed}=harness();
  for(const [host,port] of [['127.0.0.1',443],['93.184.215.14',443],['example.org',22]]) {
    await assert.rejects(new Managed(host,port).connect(),{code:'EACCES'});
  }
  assert.equal(FakeSocket.instances.length,0);
});
test('native connect is pinned to the validated address without another lookup',async()=>{
  const {stream,socket}=await connected();
  assert.deepEqual(socket.options,{host:'93.184.215.14',port:443,family:4});await stream.close();
});
test('system DNS lookup is bounded and logs error stage',async()=>{
  const events=[];
  const lookup=createDnsLookup({lookup:()=>new Promise(()=>{}),timeoutMs:20,log:e=>events.push(e)});
  await assert.rejects(lookup('example.org'),{code:'ETIMEDOUT'});
  assert.equal(events.at(-1).event,'dns.system.failed');
});
test('system DNS retains IPv4-first behavior and selected address',async()=>{
  const lookup=createDnsLookup({lookup:async(host,options)=>{assert.equal(host,'example.org');assert.equal(options.order,'ipv4first');return {address:'93.184.215.14',family:4};}});
  assert.equal(await lookup('example.org'),'93.184.215.14');
});
