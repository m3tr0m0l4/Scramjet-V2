// Scramjet 2.1.0 owns install, activate, and its controller RPC handshake.
importScripts('/controller/controller.sw.js');
self.addEventListener('fetch', event => {
  if ($scramjetController.shouldRoute(event)) {
    event.respondWith($scramjetController.route(event));
  }
});
