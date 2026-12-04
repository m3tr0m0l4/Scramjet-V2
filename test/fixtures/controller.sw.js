// Test double: serve a deterministic response through the real browser SW lifecycle.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
let registered=false;
self.addEventListener('message',event=>{
  if(event.data?.type==='fixture-register') registered=true;
  if(event.data?.type==='fixture-drop'){registered=false;event.ports[0]?.postMessage(true);}
  if(event.data?.type==='fixture-check')event.ports[0]?.postMessage(registered);
});
self.$scramjetController = {
  shouldRoute(event) { return registered && new URL(event.request.url).pathname.startsWith('/~/sj/test/'); },
  route(event) {
    const url = decodeURIComponent(new URL(event.request.url).pathname.slice('/~/sj/test/'.length));
    if (url === 'https://forbidden.example/') return new Response('Forbidden', {status:403,headers:{'Content-Type':'text/plain'}});
    if (url === 'https://throw.example/') throw new Error('fixture transport error');
    if (url === 'https://error.example/') return new Response('Internal Service Worker Error: fixture failure', {status: 500, headers: {'Content-Type': 'text/plain', 'Cross-Origin-Embedder-Policy': 'require-corp'}});
    return new Response(url, { headers: { 'Content-Type': 'text/plain', 'Cross-Origin-Embedder-Policy': 'require-corp' } });
  }
};
