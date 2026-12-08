// Minimal isolated service-worker control, without Scramjet or external requests.
import { createServer } from 'node:http';
const mode=process.argv[2] ?? 'none';
if (!['none','noop','forward'].includes(mode)) throw new Error('unknown worker mode');
const server=createServer((req,res)=>{
  res.setHeader('Cross-Origin-Opener-Policy','same-origin');
  res.setHeader('Cross-Origin-Embedder-Policy','require-corp');
  res.setHeader('Cache-Control','no-store');
  if (req.url==='/sw.js') {
    res.setHeader('Content-Type','text/javascript');
    res.end("self.addEventListener('install',e=>e.waitUntil(self.skipWaiting())); self.addEventListener('activate',e=>e.waitUntil(self.clients.claim()));" +
      (mode==='noop' ? "self.addEventListener('fetch',e=>{});" : mode==='forward' ? "self.addEventListener('fetch',e=>e.respondWith(fetch(e.request)));" : ''));
  } else {
    res.setHeader('Content-Type','text/html');
    res.end('<!doctype html><title>Worker reload control</title><p>Minimal worker control</p><iframe></iframe>');
  }
});
server.listen(0,'127.0.0.1',()=>console.log('http://127.0.0.1:'+server.address().port));
