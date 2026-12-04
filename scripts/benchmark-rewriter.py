"""Measure real published Scramjet module construction and JavaScript rewrite cost.
No destination network requests: only the two local servers supply their browser assets.
"""
import argparse
import json
import statistics
from urllib.parse import urlsplit
from pathlib import Path
from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('baseline')
parser.add_argument('candidate')
parser.add_argument('--out', default='rewriter-results.json')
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
                  const sample = 'const x = window.location.href; function test(y){return document.title+y;} console.log(test(x)); import("./fixture.js");';
                  // Compare the actual generated source across builds, not a guessed
                  // helper name. The upstream random source tag is not semantic.
                  function describe(result) {
                    const js = typeof result.js === 'string' ? result.js : new TextDecoder().decode(result.js);
                    if (!js.length) throw Error('Empty rewritten JavaScript');
                    const normalized = result.tag ? js.split(result.tag).join('<source-tag>') : js;
                    new Function(js); // syntax check only; do not execute fixture
                    return {output:normalized, changed:js!==sample, errors:result.errors || []};
                  }
                  const before = globalThis.moduleConstructions;
                  let first = core.rewriteJsInner(sample,'fixture.js',context,meta,false);
                  const initial=describe(first);
                  const start = performance.now();
                  let last;
                  for(let i=0;i<100;i++){
                    last=core.rewriteJsInner(sample,'fixture.js',context,meta,false);
                  }
                  const elapsed=performance.now()-start;
                  const final=describe(last);
                  return {rewrites:101, module_constructions:globalThis.moduleConstructions-before,
                    warm_rewrite_ms:elapsed, initial, final};
                }""")
                result.update(variant='baseline' if index==0 else 'candidate',round=round_number+1)
                result['status']='PASS'
            except Exception as exc:
                result={'variant':'baseline' if index==0 else 'candidate','round':round_number+1,
                        'status':'FAIL','error':str(exc)}
            finally:
                records.append(result)
                print(json.dumps(result), flush=True)
                Path(args.out).write_text(json.dumps({'records':records},indent=2))
                page.close()
    browser.close()
valid=[r for r in records if r['status']=='PASS']
summary = {name: {k:statistics.median(r[k] for r in valid if r['variant']==name)
                  for k in ('module_constructions','warm_rewrite_ms')}
           for name in ('baseline','candidate') if any(r['variant']==name for r in valid)}
report={'records':records,'median':summary}
Path(args.out).write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
assert len(valid)==10, 'One or more real rewriter trials failed'
assert all(r['initial']['changed'] and r['final']['changed'] for r in valid), 'Fixture was not rewritten'
assert all(not r['initial']['errors'] and not r['final']['errors'] for r in valid), 'Rewriter diagnostics'
assert len({r['initial']['output'] for r in valid} | {r['final']['output'] for r in valid})==1, 'Generated code differs across builds'
assert all(r['module_constructions']==1 for r in valid if r['variant']=='candidate'), 'Patched initializer did not reuse module'
assert all(r['module_constructions']==101 for r in valid if r['variant']=='baseline'), 'Baseline module construction count unexpected'
