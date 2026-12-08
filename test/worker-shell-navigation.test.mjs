import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';

const source=await readFile(new URL('../public/sw.js',import.meta.url),'utf8');
function harness() {
  const listeners=new Map();
  const network=[], routed=[];
  const shell=new Response('shell',{headers:{'Cross-Origin-Opener-Policy':'same-origin',
    'Cross-Origin-Embedder-Policy':'require-corp','Cross-Origin-Resource-Policy':'same-origin'}});
  const proxied=new Response('destination');
  runInNewContext(source,{
    importScripts() {},URL,Headers,Response,console,setTimeout,
    self:{location:{origin:'https://proxy.example'},addEventListener(name,fn){listeners.set(name,fn);}},
    fetch(request){network.push(request); return Promise.resolve(shell);},
    $scramjetController:{shouldRoute(){return true;},async route(event){routed.push(event.request);return proxied;}},
  });
  function dispatch(url,destination='document') {
    const request={url,destination,method:'GET'};
    let response;
    listeners.get('fetch')({request,respondWith(value){assert.equal(response,undefined);response=value;}});
    return {request,response};
  }
  return {dispatch,network,routed,shell,proxied};
}

test('shell navigations forward exactly once and preserve original isolation response',async()=>{
  for (const path of ['/', '/?url=https%3A%2F%2Fexample.org', '/index.html?reload=1']) {
    const h=harness();
    const {request,response}=h.dispatch('https://proxy.example'+path);
    assert.equal(await response,h.shell);
    assert.deepEqual(h.network,[request]);
    assert.equal(h.routed.length,0);
    assert.equal((await response).headers.get('Cross-Origin-Opener-Policy'),'same-origin');
    assert.equal((await response).headers.get('Cross-Origin-Embedder-Policy'),'require-corp');
    assert.equal((await response).headers.get('Cross-Origin-Resource-Policy'),'same-origin');
  }
});

test('shell forwarding does not claim cross-origin, asset, or non-navigation fetches',()=>{
  for (const [url,destination] of [['https://destination.example/','document'],
    ['https://proxy.example/style.css','style'],['https://proxy.example/','']]) {
    const h=harness();
    assert.equal(h.dispatch(url,destination).response,undefined);
    assert.equal(h.network.length,0);
    assert.equal(h.routed.length,0);
  }
});

test('proxied destinations still use the controller route without a direct fetch',async()=>{
  const h=harness();
  const {request,response}=h.dispatch('https://proxy.example/~/sj/id/frame/https%3A%2F%2Fexample.org','iframe');
  assert.equal(await response,h.proxied);
  assert.deepEqual(h.routed,[request]);
  assert.equal(h.network.length,0);
});
