// Scramjet 2.1.0 owns install, activate and controller RPC.
// Never match a cross-origin URL by pathname alone.
importScripts('/controller/controller.sw.js');
const prefix = '/~/sj/';
const navigation = request => ['document','iframe'].includes(request.destination);
function unavailable(request, status, text) {
  const headers = {'Content-Type':'text/plain; charset=utf-8','Cache-Control':'no-store',
    'Cross-Origin-Embedder-Policy':'require-corp','Cross-Origin-Opener-Policy':'same-origin'};
  return new Response(request.method === 'HEAD' ? null : text, {status,headers});
}
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin || !url.pathname.startsWith(prefix)) return;
  event.respondWith((async () => {
    // The upstream worker announces a restart after 100 ms. Give the
    // controller a short opportunity to re-register before declaring failure.
    if (!$scramjetController.shouldRoute(event)) {
      for (let attempt=0; attempt<5 && !$scramjetController.shouldRoute(event); attempt++)
        await new Promise(resolve => setTimeout(resolve,100));
      if (!$scramjetController.shouldRoute(event))
        return unavailable(event.request,503,'Proxy session unavailable. Reset the proxy and try again.');
    }
    try {
      const response = await $scramjetController.route(event);
      if (response.status >= 400 && navigation(event.request)) {
        const headers = new Headers(response.headers);
        // Only add the missing isolation metadata on an error document;
        // do not change status, authentication challenges or destination data.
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
