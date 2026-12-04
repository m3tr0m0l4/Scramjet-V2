"""Measure real published Scramjet module construction and JavaScript rewrite cost.
No destination network requests: only the two local servers supply their browser assets.
"""
import argparse
import json
import statistics
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('baseline')
parser.add_argument('candidate')
args = parser.parse_args()
origins = [args.baseline.rstrip('/'), args.candidate.rstrip('/')]
assert all(urlsplit(u).hostname in ('127.0.0.1','localhost') for u in origins)
records = []
with sync_playwright() as p:
    browser = p.chromium.launch()
    for round_number in range(5):
        for index in ([0,1] if round_number % 2 == 0 else [1,0]):
            origin = origins[index]
            page = browser.new_page()
            try:
                page.goto(origin+'/healthz', wait_until='domcontentloaded')
                page.evaluate("""() => {
                  globalThis.moduleConstructions=0;
                  const Original=WebAssembly.Module;
                  WebAssembly.Module=new Proxy(Original,{
                    construct(target,args,newTarget){
                      globalThis.moduleConstructions++;
                      return Reflect.construct(target,args,newTarget);
                    }
                  });
                }""")
                # Actual Chrome syntax parsing of the served bundle.
                page.add_script_tag(url=origin+'/scram/scramjet.js')
                result = page.evaluate(r"""async () => {
                  const core = globalThis.$scramjet;
                  if (!core || !core.rewriteJsInner || !core.setWasm) throw Error('Missing core exports');
                  const response = await fetch('/scram/scramjet.wasm');
                  if (!response.ok) throw Error('WASM fetch failed');
                  core.setWasm(await response.arrayBuffer());
                  const context = {config:core.defaultConfig,prefix:new URL('/~/sj/benchmark/',location.href),
                    interface:{codecEncode:encodeURIComponent,codecDecode:decodeURIComponent}};
                  const meta = {base:new URL('https://www.iana.org/domains/reserved'),origin:new URL('https://www.iana.org/domains/reserved')};
                  const sample = 'const x = window.location.href; function test(y){return document.title+y;} console.log(test(x));';
                  const before = globalThis.moduleConstructions;
                  let first = core.rewriteJsInner(sample,'fixture.js',context,meta,false);
                  if (typeof first.js !== 'string' || first.js === sample || !first.js.includes('$scramjet$')) throw Error('Expected rewritten JavaScript');
                  const start = performance.now();
                  for(let i=0;i<100;i++){
                    const next=core.rewriteJsInner(sample,'fixture.js',context,meta,false);
                    if(typeof next.js!=='string' || !next.js.includes('$scramjet$'))throw Error('Rewriter regression');
                  }
                  return {rewrites:101, module_constructions:globalThis.moduleConstructions-before,
                    warm_rewrite_ms:performance.now()-start};
                }""")
                result.update(variant='baseline' if index==0 else 'candidate',round=round_number+1)
                records.append(result)
                print(json.dumps(result), flush=True)
            finally:
                page.close()
    browser.close()
summary = {name: {k:statistics.median(r[k] for r in records if r['variant']==name)
                  for k in ('module_constructions','warm_rewrite_ms')}
           for name in ('baseline','candidate')}
print(json.dumps({'records':records,'median':summary},indent=2))
assert all(r['module_constructions']==1 for r in records if r['variant']=='candidate'), 'Patched initializer did not reuse module'
