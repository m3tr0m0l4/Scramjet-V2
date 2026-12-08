// Deterministic local fault injection; never opens an outbound connection.
import net from 'node:net';
import { writeFile } from 'node:fs/promises';
const {NodeTCPSocket}=await import(new URL('../server/net.mjs',import.meta.resolve('@mercuryworkshop/wisp-js/server')));
const {options}=await import(new URL('../server/options.mjs',import.meta.resolve('@mercuryworkshop/wisp-js/server')));
const originalConnect=net.Socket.prototype.connect;
const originalDNS=options.dns_method;
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
let calls=0;
net.Socket.prototype.connect=function(){calls++;return this;};
options.dns_method=async()=> '93.184.215.14';
const observations=[];
try {
  const stalled=new NodeTCPSocket('stalled.invalid',443);
  let state='pending';
  stalled.connect().then(()=>{state='resolved';},()=>{state='rejected';});
  await delay(25);
  observations.push({case:'silent_connect',after_ms:25,state});
  const native=stalled.socket;
  await stalled.close();
  await delay(25);
  observations.push({case:'cancel_pending_connect',after_ms:25,state});
  native?.destroy();

  let resolveDNS;
  options.dns_method=()=>new Promise(resolve=>{resolveDNS=resolve;});
  const late=new NodeTCPSocket('late-dns.invalid',443);
  late.connect().catch(()=>{});
  await delay(1);
  await late.close();
  const before=calls;
  resolveDNS('93.184.215.14');
  await delay(10);
  observations.push({case:'cancel_during_dns',connect_called_after_cancel:calls>before});
  late.socket?.destroy();

  options.dns_method=async()=> '93.184.215.14';
  const completed=new NodeTCPSocket('drain.invalid',443);
  const ready=completed.connect();
  await delay(1);
  const readable=completed.socket;
  readable.emit('connect');
  await ready;
  readable.emit('data',Buffer.from('complete body'));
  readable.emit('close',false);
  let readState='pending',received;
  completed.recv().then(value=>{readState='resolved';received=value;});
  await delay(25);
  observations.push({case:'peer_close_with_queued_data',expected_bytes:13,received_bytes:received?.length ?? 0,read_state:readState});
  readable.destroy();
} finally {
  net.Socket.prototype.connect=originalConnect;
  options.dns_method=originalDNS;
}
await writeFile('diagnostics/network-root-cause/upstream-lifecycle-reproduction.json',JSON.stringify({no_network_connections:true,observations},null,2));
console.log(JSON.stringify(observations,null,2));
