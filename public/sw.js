// Scramjet 2.1.0 owns install/activate and the controller's RPC protocol.
importScripts('/controller/controller.sw.js');
const prefix = '/~/sj/';
const recoveries = new Map();
const sleep = ms => new Promise(resolve => setTimeout(resolve,ms));
const navigation = request => ['document','iframe'].includes(request.destination);
function unavailable(request, status, text) {
  const headers = {'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store',
    'Cross-Origin-Embedder-Policy':'require-corp','Cross-Origin-Opener-Policy':'same-origin'};
  return new Response(request.method === 'HEAD' ? null : text, {status,headers});
}
function controllerPrefix(pathname) {
  const id = pathname.slice(prefix.length).split('/')[0];
  return /^[a-z0-9]{1,64}$/i.test(id) ? prefix+id+'/' : null;
}
async function askShells(key) {
  // Notify only the application shell, not arbitrary rewritten documents.
  for (const client of await self.clients.matchAll({type:'window'})) {
    const url = new URL(client.url);
    if (url.origin === self.location.origin && ['/', '/index.html'].includes(url.pathname)) {
      client.postMessage({type:'scramjet-session-recover',prefix:key});
    }
  }
}
async function recoverRoute(event,key) {
  if (recoveries.has(key)) return recoveries.get(key);
  const promise = (async () => {
    // Upstream sends a revive broadcast at startup. Let that complete first.
    // If its initial five-second guard swallowed the notification, explicitly
    // ask the owning shell to re-register its existing controller.
    const deadline = Date.now()+4000;
    let nextNotification=Date.now()+250;
    while (Date.now()<deadline) {
      if ($scramjetController.shouldRoute(event)) return true;
      if (Date.now()>=nextNotification) {
        await askShells(key);
        nextNotification=Date.now()+1000;
      }
      await sleep(50);
    }
    return $scramjetController.shouldRoute(event);
  })();
  recoveries.set(key,promise);
  try { return await promise; } finally { recoveries.delete(key); }
}
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  // Firefox can lose the controller when an isolated shell navigation falls
  // through a fetch listener without respondWith(). Keep the original network
  // response (including COOP/COEP) while explicitly handling shell documents.
  if (['/', '/index.html'].includes(url.pathname) && navigation(event.request)) {
    event.respondWith(fetch(event.request));
    return;
  }
  if (!url.pathname.startsWith(prefix)) return;
  event.respondWith((async () => {
    try {
      if (!$scramjetController.shouldRoute(event)) {
        const key=controllerPrefix(url.pathname);
        if (!key || !await recoverRoute(event,key))
          return unavailable(event.request,503,'Proxy session unavailable. Reset the proxy and try again.');
      }
      // Never retry a dispatched request, especially a POST or upload.
      const response = await $scramjetController.route(event);
      if (response.status >= 400 && navigation(event.request)) {
        const headers = new Headers(response.headers);
        headers.set('Cross-Origin-Embedder-Policy','require-corp');
        headers.set('Cross-Origin-Opener-Policy','same-origin');
        headers.set('Cache-Control','no-store');
        return new Response(response.body,{status:response.status,statusText:response.statusText,headers});
      }
      return response;
    } catch (error) {
      console.error('Proxy request failed:',error);
      return unavailable(event.request,502,'Internal Service Worker Error: proxy request failed.');
    }
  })());
});
