"""Distinguish Firefox/SW runner behavior from Scramjet lifecycle behavior."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from playwright.sync_api import sync_playwright
from browser_diagnostics import launch_browser

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--node',default='node')
p.add_argument('--mode',choices=('none','noop','forward'),default='none')
args=p.parse_args()
server=subprocess.Popen([args.node,'test/fixtures/worker-reload-server.mjs',args.mode],stdout=subprocess.PIPE,text=True)
rows=[]
try:
    base=server.stdout.readline().strip()
    assert base.startswith('http://127.0.0.1:')
    with sync_playwright() as pw:
        for engine in ('firefox','chromium'):
            browser=launch_browser(pw,engine)
            page=browser.new_page()
            for step in range(3):
                page.goto(base,wait_until='load')
                page.evaluate("async () => {await navigator.serviceWorker.register('/sw.js'); await navigator.serviceWorker.ready;}")
                try:
                    page.wait_for_function('() => !!navigator.serviceWorker.controller',timeout=10000)
                    outcome='CONTROLLED'
                except Exception:
                    outcome='NO_CONTROLLER'
                state=page.evaluate("""async () => ({isolated:crossOriginIsolated,controller:navigator.serviceWorker.controller?.state ?? null,
                  registrations:(await navigator.serviceWorker.getRegistrations()).map(r=>({scope:r.scope,active:r.active?.state}))})""")
                rows.append({'browser':engine,'step':step,'outcome':outcome,'state':state,'scramjet':False,'worker_fetch_mode':args.mode,'external_requests':False})
                print(engine,step,outcome,flush=True)
                if outcome!='CONTROLLED': break
            browser.close()
finally:
    server.terminate()
    server.wait(timeout=10)
Path('diagnostics/duckduckgo-series/minimal-worker-'+args.mode+'.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
