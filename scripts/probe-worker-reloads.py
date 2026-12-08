"""Bounded ordinary shell reloads with a known-good destination; no tracing."""
import json
import argparse
import sys
import time
from pathlib import Path
from urllib.parse import quote
sys.path.insert(0,str(Path(__file__).resolve().parent))
from playwright.sync_api import sync_playwright
from browser_diagnostics import launch_browser, wait_destination

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--paths',default='local,production')
p.add_argument('--contexts',type=int,default=1)
p.add_argument('--out',default='diagnostics/duckduckgo-series/worker-reload-controls.json')
p.add_argument('--require-ready',action='store_true')
args=p.parse_args()

rows=[]
with sync_playwright() as pw:
    for engine in ('firefox','chromium'):
        browser=launch_browser(pw,engine)
        cases=[('local','http://127.0.0.1:8080'),('production','https://scramjet-v2-a21w.onrender.com')]
        for context_number,(deployment,base) in enumerate([item for item in cases if item[0] in args.paths.split(',')] * args.contexts,1):
            context=browser.new_context()
            page=context.new_page()
            for step in range(3):
                row={'browser':engine,'deployment':deployment,'context_number':context_number,'step':step,'operation':'initial_known_good' if step==0 else 'ordinary_shell_reload', 'tracing':False}
                started=time.monotonic()
                errors=[]
                def console(message):
                    if message.type=='error': errors.append(message.text)
                page.on('console',console)
                try:
                    target=base+('/index.html?reload-control=1' if step==2 else '/') + ('?url='+quote('https://example.org/',safe='') if step==0 else '')
                    response=page.goto(target,wait_until='domcontentloaded',timeout=45000)
                    row['http_status']=response.status if response else None
                    page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled",timeout=35000)
                    if step>0:
                        page.locator('#address').fill('https://example.org/')
                        page.locator('#go').click()
                    _,row['destination']=wait_destination(page,'https://example.org/')
                    row['outcome']='READY'
                except Exception as error:
                    row.update(outcome='INITIALIZATION_FAILURE',error=str(error))
                row['state']=page.evaluate("""async () => ({
                  isolated:crossOriginIsolated, controller:navigator.serviceWorker.controller ? {url:navigator.serviceWorker.controller.scriptURL,state:navigator.serviceWorker.controller.state}:null,
                  registrations:(await navigator.serviceWorker.getRegistrations()).map(r=>({scope:r.scope,active:r.active?.state,waiting:r.waiting?.state,installing:r.installing?.state})),
                  status:document.querySelector('#status')?.innerText, go_disabled:document.querySelector('#go')?.disabled
                })""")
                row.update(elapsed_ms=round((time.monotonic()-started)*1000),console_errors=errors)
                page.remove_listener('console',console)
                rows.append(row)
                Path(args.out).write_text(json.dumps(rows,indent=2),encoding='utf-8')
                print(engine,deployment,step,row['outcome'],row['state']['controller'],flush=True)
                if row['outcome']!='READY': break
                page.wait_for_timeout(1000)
            context.close()
        browser.close()
if args.require_ready and any(row['outcome']!='READY' for row in rows): sys.exit(1)
