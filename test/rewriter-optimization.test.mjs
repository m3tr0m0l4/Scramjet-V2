import {test} from 'node:test';
import assert from 'node:assert/strict';
import { optimizeSource } from '../scripts/optimize-rewriter.mjs';
import { runInNewContext } from 'node:vm';
test('rewrite initializer lets guard run before Module construction', () => {
  const fixture = 'let bytes = new Uint8Array([0,97,115,109,1,0,0,0]); let cached; function initSync({module}) {if(cached)return cached; cached=new WebAssembly.Module(module);return cached;} function init(){if(!bytes)throw Error("rewriter wasm does not have wasm magic");initSync({module:new WebAssembly.Module(bytes)});} init();init();';
  let calls=0;
  const Module = function(bytes) {calls++; return new WebAssembly.Module(bytes)};
  runInNewContext(optimizeSource(fixture),{WebAssembly:{Module}});
  assert.equal(calls,1);
});
test('unrecognized or ambiguous initializer fails instead of modifying arbitrary code',()=>{
  for(const input of ['other source','"rewriter wasm does not have wasm magic";new WebAssembly.Module(x);',
    '"rewriter wasm does not have wasm magic";({module:new WebAssembly.Module(a)},{module:new WebAssembly.Module(b)});'])
    assert.throws(()=>optimizeSource(input));
});
