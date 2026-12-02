import { createApp } from '../src/server.mjs';
import { fileURLToPath } from 'node:url';
const assets = new Map([
  ['/scram/scramjet.js', 'core.js'], ['/controller/controller.api.js', 'controller.js'],
  ['/controller/controller.sw.js', 'controller.sw.js'], ['/libcurl/index.mjs', 'libcurl.mjs'],
].map(([url, name]) => [url, fileURLToPath(new URL(`./fixtures/${name}`, import.meta.url))]));
const server = createApp({ assets, routeUpgrade(_req, socket) { socket.destroy(); } });
server.listen(0, '127.0.0.1', () => console.log(`http://127.0.0.1:${server.address().port}`));
