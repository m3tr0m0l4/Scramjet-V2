// Source reference: v2.1.0 packages/core/src/shared/rewriters/wasm.ts.
// wasm-bindgen's initSync accepts {module: BufferSource | WebAssembly.Module};
// passing bytes lets its existing initialized-module guard run BEFORE compiling.
// This changes only the verified call site, not the global WebAssembly API.
import { readFile, writeFile } from 'node:fs/promises';
import { Script } from 'node:vm';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';

export function optimizeSource(source) {
  const marker = 'rewriter wasm does not have wasm magic';
  const at = source.indexOf(marker);
  if (at === -1 || source.indexOf(marker,at+marker.length) !== -1)
    throw new Error('Unexpected Scramjet rewriter initialization marker');
  const window = source.slice(at,at+1500);
  const matches = [...window.matchAll(/module\s*:\s*new\s+WebAssembly\.Module\s*\(\s*([A-Za-z_$][\w$]*)\s*\)/g)];
  if (matches.length !== 1) throw new Error('Unexpected Scramjet 2.1.0 WASM initializer; review installed bundle');
  const match = matches[0];
  const start = at+match.index;
  return source.slice(0,start)+'module:'+match[1]+source.slice(start+match[0].length);
}
export async function optimizeRewriter(file) {
  if (process.env.SCRAMJET_OPTIMIZE_WASM === '0') {
    console.log('WASM initializer optimization disabled');
    return;
  }
  const source = await readFile(file,'utf8');
  // Only write after verifying both exact site and whole-bundle syntax.
  if (source.includes('/* scramjet-v2: wasm-init-fastpath */')) return;
  const patched = optimizeSource(source);
  new Script(patched,{filename:file});
  await writeFile(file,'/* scramjet-v2: wasm-init-fastpath */\n'+patched);
  console.log('Optimized Scramjet 2.1.0 WASM initializer; avoids eager repeated Module construction');
}
