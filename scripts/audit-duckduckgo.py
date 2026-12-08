"""Observe public DuckDuckGo search requests; no challenge solving or retries."""
import argparse
import json
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from playwright.sync_api import sync_playwright

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('local')
p.add_argument('live')
args=p.parse_args()
out=Path('diagnostics/duckduckgo.json')
out.parent.mkdir(parents=True,exist_ok=True)
records=[]
query='aerospace engineering'
def destination(url):
    parts=urlsplit(url)
    if parts.path.startswith('/~/sj/'):
        chunks=parts.path.split('/',5)
        if len(chunks)==6:
            parts=urlsplit(unquote(chunks[5]))
    # Avoid retaining search tokens, tracking identifiers or cookies.
    return parts.scheme+'://'+parts.netloc+parts.path
with sync_playwright() as pw:
    browser=pw.chromium.launch()
    for label,base in [('direct',None),('local',args.local),('live',args.live)]:
        for kind,target in [
            ('standard','https://duckduckgo.com/?q='+quote(query)),
            ('html','https://html.duckduckgo.com/html/?q='+quote(query))
        ]:
            ctx=browser.new_context()
            page=ctx.new_page()
            events=[]
            errors=[]
            def on_response(response):
                req=response.request
                dest=destination(response.url)
                if 'duckduckgo.com' in dest and req.resource_type in ('document','script','xhr','fetch'):
                    entry={'url':dest,'status':response.status,'type':req.resource_type,'method':req.method}
                    events.append(entry)
            page.on('response',on_response)
            page.on('requestfailed',lambda req:events.append({'url':destination(req.url),'failure':req.failure,'type':req.resource_type}))
            page.on('pageerror',lambda error:errors.append(str(error)[:500]))
            record={'deployment':label,'engine':kind,'result':'FAIL'}
            try:
                url=target if base is None else base+'/?url='+quote(target,safe='')
                response=page.goto(url,wait_until='domcontentloaded',timeout=90000)
                selector='a[data-testid="result-title-a"], a.result__a, article h2 a'
                if base is None:
                    page.locator('body').wait_for(state='visible',timeout=10000)
                    page.wait_for_function("() => document.readyState === 'complete'",timeout=30000)
                    frame=page
                else:
                    page.locator('#go').wait_for(state='visible',timeout=30000)
                    page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled",timeout=30000)
                    page.locator('#proxy-frame').wait_for(state='visible',timeout=30000)
                    frame=page.frame_locator('#proxy-frame')
                    frame.locator('body').wait_for(state='visible',timeout=30000)
                    page.wait_for_function("() => { const f=document.querySelector('#proxy-frame'); return f && f.contentDocument && f.contentDocument.readyState === 'complete'; }",timeout=30000)
                try:
                    frame.locator(selector).first.wait_for(state='visible',timeout=30000)
                    record['result']='PASS'
                    record['count']=frame.locator(selector).count()
                except Exception as exc:
                    record['error']=str(exc)[:400]
                record['body']=frame.locator('body').inner_text(timeout=5000)[:1200]
                record['navigation_complete']=True
                record['navigation_status']=response.status if response else None
                if base:
                    record['shell_status']=page.locator('#status').inner_text()
            except Exception as exc:
                record['error']=str(exc)[:500]
            finally:
                record['requests']=events[:200]
                record['page_errors']=errors[:20]
                records.append(record)
                out.write_text(json.dumps(records,indent=2))
                print(json.dumps({'deployment':label,'engine':kind,'result':record['result'],'body':record.get('body','')[:300],'request_count':len(events)}),flush=True)
                ctx.close()
    browser.close()
