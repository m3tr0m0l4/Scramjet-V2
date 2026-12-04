"""Exercise actual engine, worker restart/update and real search results.
No credentials, no CAPTCHA interaction, no automatic provider retries."""
import argparse
import json
from pathlib import Path
from urllib.parse import quote, urlsplit
from playwright.sync_api import sync_playwright, expect

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('candidate')
p.add_argument('--live')
p.add_argument('--out', default='diagnostics/session-search.json')
args=p.parse_args()
out=Path(args.out)
out.parent.mkdir(parents=True,exist_ok=True)
records=[]
query='aerospace engineering'
iana='https://www.iana.org/domains/reserved'
wiki='https://www.wikipedia.org/'
def save(record):
    records.append(record)
    print(json.dumps(record),flush=True)
    out.write_text(json.dumps(records,indent=2))
def navigate(page,base,target=None):
    url=base.rstrip('/')+'/'
    if target: url+='?url='+quote(target,safe='')
    response=page.goto(url,wait_until='domcontentloaded',timeout=90000)
    assert response and response.ok, 'Shell response '+str(response.status if response else None)
    expect(page.locator('#go')).to_be_enabled(timeout=30000)
    assert page.evaluate('crossOriginIsolated && !!navigator.serviceWorker.controller')
def submit(page,value):
    page.locator('#address').fill(value)
    page.locator('#go').click()
def content(page,expected):
    expect(page.frame_locator('#proxy-frame').locator('body')).to_contain_text(expected,timeout=30000)
def observed(page):
    info={'status':page.locator('#status').inner_text(timeout=3000),
          'load_time':page.locator('#load-time').inner_text(timeout=3000)}
    try:
        frame=page.locator('#proxy-frame').content_frame
        info.update(frame.locator('body').evaluate("""el=>({
          responseStatus:performance.getEntriesByType('navigation')[0]?.responseStatus,
          text:el.innerText.slice(0,800), title:document.title,
          sessionUnavailable:el.innerText.startsWith('Proxy session unavailable.')
        })""",timeout=3000))
    except Exception as exc: info['frame_error']=str(exc)[:400]
    return info
with sync_playwright() as pw:
    browser=pw.chromium.launch()
    context=browser.new_context()
    page=context.new_page()
    record={'case':'candidate-worker-lifecycle','result':'FAIL','checks':[]}
    try:
        navigate(page,args.candidate,iana)
        content(page,'IANA-managed Reserved Domains')
        record['checks'].append('initial destination')
        cdp=context.new_cdp_session(page)
        cdp.send('ServiceWorker.enable')
        cdp.send('ServiceWorker.stopAllWorkers')
        submit(page,wiki)
        content(page,'Wikipedia')
        record['checks'].append('navigation after forced worker termination')
        # Changing the script URL triggers a genuine registration update,
        # while serving identical pinned worker code.
        page.evaluate("""async () => {
          const old=navigator.serviceWorker.controller;
          const replaced=new Promise((resolve,reject)=>{
            const timeout=setTimeout(()=>reject(Error('worker replacement timed out')),15000);
            navigator.serviceWorker.addEventListener('controllerchange',function changed(){
              if(navigator.serviceWorker.controller && navigator.serviceWorker.controller!==old){
                clearTimeout(timeout);
                navigator.serviceWorker.removeEventListener('controllerchange',changed);
                resolve();
              }
            });
          });
          await navigator.serviceWorker.register('/sw.js?lifecycle-test=1',{scope:'/',updateViaCache:'none'});
          await replaced;
        }""")
        submit(page,iana)
        content(page,'IANA-managed Reserved Domains')
        record['checks'].append('navigation after worker replacement')
        record['result']='PASS'
    except Exception as exc: record['error']=str(exc)[:1500]
    finally:
        try: record.update(observed(page))
        except Exception as exc: record['observation_error']=str(exc)[:400]
        save(record)
        context.close()
    providers=[
      ('duckduckgo','https://duckduckgo.com/?q=', 'a[data-testid="result-title-a"], a.result__a, article h2 a'),
      ('html','https://html.duckduckgo.com/html/?q=', 'a.result__a'),
      ('ecosia','https://www.ecosia.org/search?q=', 'a.result-title, a[data-test-id="result-link"], a[data-test-id="result-title"], a[data-testid="result-link"], article h2 a, a:has(h2)'),
    ]
    for label,base in [('candidate',args.candidate),('live',args.live)]:
        if not base: continue
        for engine,url,selector in providers:
            context=browser.new_context()
            page=context.new_page()
            record={'case':'search','deployment':label,'engine':engine,'result':'FAIL'}
            errors=[]
            statuses=[]
            page.on('pageerror',lambda error:errors.append(str(error)[:400]))
            page.on('response',lambda response:statuses.append({'status':response.status,'url':response.url[:400]}) if response.status>=400 and response.request.is_navigation_request() else None)
            try:
                navigate(page,base)
                if page.locator('#search-engine').count():
                    page.locator('#search-engine').select_option(engine)
                    submit(page,query)
                elif engine=='duckduckgo':
                    submit(page,query)
                else:
                    submit(page,url+quote(query,safe=''))
                results=page.frame_locator('#proxy-frame').locator(selector)
                results.first.wait_for(state='visible',timeout=20000)
                record['result_count']=results.count()
                record['first_results']=results.all_text_contents()[:3]
                assert record['result_count']>0
                record['result']='PASS'
            except Exception as exc: record['error']=str(exc)[:900]
            finally:
                try: record.update(observed(page))
                except Exception as exc: record['observation_error']=str(exc)[:400]
                record['page_errors']=errors[:10]
                record['navigation_errors']=statuses[:10]
                save(record)
                context.close()
    browser.close()
# Provider rejections are reported separately: external sites aren't under our control.
assert records[0]['result']=='PASS','Actual service-worker recovery failed'
