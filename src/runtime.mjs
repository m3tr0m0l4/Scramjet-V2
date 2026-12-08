import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { stat } from 'node:fs/promises';
import { lookup } from 'node:dns/promises';
import { randomUUID } from 'node:crypto';
import { createDnsLookup, createTcpSocketClass } from './wisp-tcp.mjs';

const require = createRequire(import.meta.url);

export async function loadRuntime() {
  const [{ scramjetPath }, { controllerPath }] = await Promise.all([
    import('@mercuryworkshop/scramjet/path'), import('@mercuryworkshop/scramjet-controller/path'),
  ]);
  const libcurlPath = dirname(require.resolve('@mercuryworkshop/libcurl-transport'));
  const { server: wisp } = await import('@mercuryworkshop/wisp-js/server');
  const upstreamNet = await import(new URL('../server/net.mjs', import.meta.resolve('@mercuryworkshop/wisp-js/server')));
  const ipaddr = createRequire(import.meta.resolve('@mercuryworkshop/wisp-js/server'))('ipaddr.js');
  const log = event => console.info(JSON.stringify({component:'wisp-network',utc:new Date().toISOString(),...event}));
  // Use the release's documented asset layout. Never import browser transport in Node.
  const assets = new Map([
    ['/scram/scramjet.js', join(scramjetPath, 'scramjet.js')],
    ['/scram/scramjet.wasm', join(scramjetPath, 'scramjet.wasm')],
    ['/controller/controller.api.js', join(controllerPath, 'controller.api.js')],
    ['/controller/controller.inject.js', join(controllerPath, 'controller.inject.js')],
    ['/controller/controller.sw.js', join(controllerPath, 'controller.sw.js')],
    ['/libcurl/index.mjs', join(libcurlPath, 'index.mjs')],
  ]);
  await Promise.all([...assets].map(async ([url, file]) => {
    const info = await stat(file).catch(() => null);
    if (!info?.isFile() || !info.size) throw new Error(`Missing runtime asset ${url}: ${file}`);
  }));
  if (typeof wisp.routeRequest !== 'function') throw new Error('Invalid Wisp server export');
  Object.assign(wisp.options, {
    // Wisp connects to one resolved address, without Happy Eyeballs.
    // Prefer IPv4 for dual-stack destinations on IPv4-oriented hosts such as Render.
    dns_result_order: 'ipv4first',
    dns_method: createDnsLookup({lookup,log}),
    allow_private_ips: false,
    allow_loopback_ips: false,
    allow_direct_ip: false,
    allow_udp_streams: false,
    port_whitelist: [80, 443],
    stream_limit_total: 100,
    stream_limit_per_host: 20,
    parse_real_ip: false,
  });
  log({event:'configuration',dns_timeout_ms:5000,tcp_connect_timeout_ms:10000,node:process.version,
    revision:/^[a-f0-9]{7,40}$/i.test(process.env.RENDER_GIT_COMMIT ?? '')?process.env.RENDER_GIT_COMMIT:undefined});
  return { assets, routeUpgrade: (req, socket, head) => {
    const connectionId=randomUUID();
    const active=new Set();
    const requestId=typeof req.headers['rndr-id']==='string' && /^[a-z0-9-]{1,128}$/i.test(req.headers['rndr-id'])?req.headers['rndr-id']:undefined;
    const connectionLog=event=>log({connection_id:connectionId,request_id:requestId,...event});
    const TCPSocket=createTcpSocketClass({lookup:upstreamNet.lookup_ip,
      isAddressAllowed(address) {
        try {return ipaddr.process(address).range()==='unicast';} catch {return false;}
      }, log:connectionLog,onCreate:stream=>active.add(stream),onDispose:stream=>active.delete(stream)});
    connectionLog({event:'wisp.upgrade'});
    socket.once('close',()=>{
      connectionLog({event:'wisp.closed',pending_sockets:active.size});
      for(const stream of [...active]) stream.close();
    });
    wisp.routeRequest(req,socket,head,{TCPSocket});
  } };
}
