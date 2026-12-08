"""Compare Firefox profile-backed reloads with the isolated-context control."""
import json
import argparse
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from playwright.sync_api import sync_playwright
from browser_diagnostics import wait_destination

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--profile',help='Existing anonymous temporary profile from this diagnostic run')
p.add_argument('--out',default='diagnostics/duckduckgo-series/firefox-persistent-reload.json')
args=p.parse_args()

env={k:v for k,v in os.environ.items() if k not in ('MOZ_DISABLE_CONTENT_SANDBOX','MOZ_DISABLE_RDD_SANDBOX','MOZ_DISABLE_GMP_SANDBOX')}
if os.getenv('SCRAMJET_DIAGNOSTIC_FIREFOX_CONTENT_WORKAROUND')=='1': env['MOZ_DISABLE_CONTENT_SANDBOX']='1'
profile=args.profile or tempfile.mkdtemp(prefix='scramjet-firefox-reload-')
rows=[]
with sync_playwright() as pw:
    context=pw.firefox.launch_persistent_context(profile,env=env)
    page=context.pages[0]
    for step in range(3):
        started=time.monotonic()
        row={'step':step,'context_type':'reused_temporary_persistent_profile' if args.profile else 'new_temporary_persistent_profile','tracing':False}
        try:
            page.goto('http://127.0.0.1:8080/'+('?url=https%3A%2F%2Fexample.org%2F' if step==0 else ''),wait_until='domcontentloaded',timeout=45000)
            page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled",timeout=35000)
            if step==0: _,row['destination']=wait_destination(page,'https://example.org/')
            row['outcome']='READY'
        except Exception as e: row.update(outcome='INITIALIZATION_FAILURE',error=str(e))
        row['state']=page.evaluate("""async () => ({isolated:crossOriginIsolated,
          controller:navigator.serviceWorker.controller ? {url:navigator.serviceWorker.controller.scriptURL,state:navigator.serviceWorker.controller.state}:null,
          active_registration:(await navigator.serviceWorker.getRegistration())?.active?.state,
          status:document.querySelector('#status')?.innerText,go_disabled:document.querySelector('#go')?.disabled})""")
        row['elapsed_ms']=round((time.monotonic()-started)*1000)
        rows.append(row)
        print(step,row['outcome'],row['state'],flush=True)
        if row['outcome']!='READY': break
    context.close()
Path(args.out).write_text(json.dumps(rows,indent=2),encoding='utf-8')
