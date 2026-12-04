// Source reference: v2.1.0 packages/core/src/shared/rewriters/wasm.ts.
// wasm-bindgen's initSync accepts {module: BufferSource | WebAssembly.Module};
// passing bytes lets its existing initialized-module guard run BEFORE compiling.
// This changes only the verified call site, not the global WebAssembly API.
import { readFile, writeFile, rename, rm } from 'node:fs/promises';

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
  // Only change the verified call site. Chromium, not Node 22, parses this
  // browser bundle (it already uses inline regexp modifiers unsupported by Node 22).
  if (source.includes('/* scramjet-v2: wasm-init-fastpath */')) return;
  const patched = optimizeSource(source);
  if (!source.includes('using deprecated parameters for `initSync()`'))
    throw new Error('Unexpected wasm-bindgen initializer; review the installed bundle');
  const temp = file + '.optimization.tmp';
  try {
    await writeFile(temp,'/* scramjet-v2: wasm-init-fastpath */\n'+patched);
    await rename(temp,file);
  } finally { await rm(temp,{force:true}); }
  console.log('Optimized Scramjet 2.1.0 WASM initializer; avoids eager repeated Module construction');
}
