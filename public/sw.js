// Scramjet 2.1.0 owns install, activate, and its controller RPC handshake.
importScripts('/controller/controller.sw.js');
self.addEventListener('fetch', event => {
  if ($scramjetController.shouldRoute(event)) {
    event.respondWith((async () => {
      const response = await $scramjetController.route(event);
      // Upstream's error response can lack COEP, which makes an isolated iframe
      // show a generic Chromium error instead of the actual transport failure.
      if (response.status >= 500 && ['document', 'iframe'].includes(event.request.destination)) {
        const headers = new Headers(response.headers);
        headers.set('Cross-Origin-Embedder-Policy', 'require-corp');
        headers.set('Cross-Origin-Opener-Policy', 'same-origin');
        headers.set('Cache-Control', 'no-store');
        return new Response(response.body, {status: response.status, statusText: response.statusText, headers});
      }
      return response;
    })());
  }
});
