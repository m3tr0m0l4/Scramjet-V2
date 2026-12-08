import { test } from 'node:test';
import assert from 'node:assert/strict';
import net from 'node:net';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import { server as wisp } from '@mercuryworkshop/wisp-js/server';
import { loadRuntime } from '../src/runtime.mjs';
import { createApp } from '../src/server.mjs';
const WebSocket=createRequire(import.meta.resolve('@mercuryworkshop/wisp-js/server'))('ws');

test('actual runtime Wisp rejects private/mapped/ULA DNS, IP literals, UDP and non-web ports',{timeout:5000},async()=>{
  const originalConnect=net.Socket.prototype.connect;
  let forbiddenDials=0;
  // A failing security assertion must not accidentally probe the local network.
  net.Socket.prototype.connect=function(options,...rest){
    if(options?.port===443 && options?.host){forbiddenDials++;throw new Error('forbidden test dial');}
    return originalConnect.call(this,options,...rest);
  };
  const runtime=await loadRuntime();const app=createApp(runtime);app.listen(0,'127.0.0.1');await once(app,'listening');
  const origin='http://127.0.0.1:'+app.address().port;
  const cases=['127.0.0.1','10.0.0.1','169.254.1.1','::1','fc00::1','fe80::1','::ffff:127.0.0.1','64:ff9b::7f00:1'].map((ip,i)=>({host:'blocked-'+i+'.invalid',ip,type:1,port:443}));
  cases.push({host:'93.184.215.14',ip:'93.184.215.14',type:1,port:443},
    {host:'blocked-port.invalid',ip:'93.184.215.14',type:1,port:22},
    {host:'blocked-udp.invalid',ip:'93.184.215.14',type:2,port:443});
  try {
    for(const item of cases) {
      wisp.options.dns_method=async()=>item.ip;
      const ws=new WebSocket(origin.replace('http:','ws:')+'/wisp/',{origin});
      try {
        await once(ws,'message');
        const message=once(ws,'message');
        const body=Buffer.alloc(8);body[0]=1;body.writeUInt32LE(1,1);body[5]=item.type;body.writeUInt16LE(item.port,6);
        ws.send(Buffer.concat([body,Buffer.from(item.host)]));
        const [response]=await message;assert.equal(response[0],4);assert.ok([3,0x48].includes(response[5]));
      } finally {ws.terminate();}
    }
    assert.equal(forbiddenDials,0);
  } finally {net.Socket.prototype.connect=originalConnect;app.closeTunnels();await new Promise(r=>app.close(r));}
});
