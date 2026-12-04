import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { stat } from 'node:fs/promises';

const require = createRequire(import.meta.url);

export async function loadRuntime() {
  const [{ scramjetPath }, { controllerPath }] = await Promise.all([
    import('@mercuryworkshop/scramjet/path'), import('@mercuryworkshop/scramjet-controller/path'),
  ]);
  const libcurlPath = dirname(require.resolve('@mercuryworkshop/libcurl-transport'));
  const { server: wisp } = await import('@mercuryworkshop/wisp-js/server');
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
    allow_private_ips: false,
    allow_loopback_ips: false,
    allow_direct_ip: false,
    allow_udp_streams: false,
    port_whitelist: [80, 443],
    stream_limit_total: 100,
    stream_limit_per_host: 20,
    parse_real_ip: false,
  });
  return { assets, routeUpgrade: (req, socket, head) => wisp.routeRequest(req, socket, head) };
}
