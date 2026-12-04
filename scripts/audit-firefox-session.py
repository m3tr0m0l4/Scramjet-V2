"""Compare Firefox session behavior locally and on the current deployment."""
import argparse
import json
from pathlib import Path
from urllib.parse import quote
from playwright.sync_api import sync_playwright, expect

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('local')
parser.add_argument('live')
parser.add_argument('--out',default='diagnostics/firefox-session.json')
args=parser.parse_args()
out=Path(args.out)
out.parent.mkdir(parents=True,exist_ok=True)
records=[]
def save(record):
    records.append(record)
    print(json.dumps(record),flush=True)
    out.write_text(json.dumps(records,indent=2))
with sync_playwright() as p:
    browser=p.firefox.launch()
    for label,base in [('local',args.local),('live',args.live)]:
        ctx=browser.new_context()
        page=ctx.new_page()
        events=[]
        page.on('console',lambda msg:events.append({'console':msg.type,'text':msg.text[:500]}) if msg.type in ('error','warning') else None)
        page.on('pageerror',lambda error:events.append({'error':str(error)[:500]}))
        page.on('requestfailed',lambda req:events.append({'request_failed':req.url[:350],'reason':req.failure}))
        page.on('response',lambda res:events.append({'http':res.status,'url':res.url[:350]}) if res.status>=400 else None)
        record={'deployment':label,'case':'runtime identity'}
        try:
            response=ctx.request.get(base+'/sw.js',timeout=90000)
            record.update(http=response.status,recovery_patch='scramjet-session-recover' in response.text())
        except Exception as error: record['error']=str(error)[:1000]
        save(record)
        for case,target,expected in [
            ('initial','https://www.iana.org/domains/reserved','IANA-managed Reserved Domains'),
            ('same_tab_navigation','https://www.wikipedia.org/','Wikipedia'),
            ('after_idle','https://www.iana.org/domains/reserved','IANA-managed Reserved Domains'),
            ('after_worker_update','https://www.wikipedia.org/','Wikipedia'),
        ]:
            record={'deployment':label,'case':case,'result':'FAIL'}
            events.clear()
            try:
                if case=='initial':
                    page.goto(base+'/?url='+quote(target,safe=''),wait_until='domcontentloaded',timeout=90000)
                    expect(page.locator('#go')).to_be_enabled(timeout=30000)
                    record['environment']=page.evaluate('''() => ({userAgent:navigator.userAgent, isolated:crossOriginIsolated, controlled:!!navigator.serviceWorker.controller, transferableStreams: (()=>{try{let c=new MessageChannel();const stream=new ReadableStream();c.port1.postMessage(stream,[stream]);c.port1.close();c.port2.close();return true}catch{return false}})()})''')
                else:
                    if case=='after_idle':
                        page.wait_for_timeout(45000)
                    if case=='after_worker_update':
                        page.evaluate('''async () => {
                            const previous=navigator.serviceWorker.controller;
                            const changed=new Promise((resolve,reject)=>{
                                const t=setTimeout(()=>reject(Error('controllerchange timeout')),20000);
                                navigator.serviceWorker.addEventListener('controllerchange',function listener(){
                                    if(navigator.serviceWorker.controller && navigator.serviceWorker.controller!==previous){
                                        clearTimeout(t);navigator.serviceWorker.removeEventListener('controllerchange',listener);resolve();
                                    }
                                })
                            });
                            await navigator.serviceWorker.register('/sw.js?firefox-audit=1',{scope:'/',updateViaCache:'none'});
                            await changed;
                        }''')
                    page.locator('#address').fill(target)
                    page.locator('#go').click(timeout=10000)
                expect(page.frame_locator('#proxy-frame').locator('body')).to_contain_text(expected,timeout=30000)
                record['result']='PASS'
            except Exception as error: record['error']=str(error)[:1500]
            finally:
                try:
                    record['status']=page.locator('#status').inner_text(timeout=3000)
                    record['load_time']=page.locator('#load-time').inner_text(timeout=3000)
                    record['frame']=page.frame_locator('#proxy-frame').locator('body').evaluate('''el=>({text:el.innerText.slice(0,700),responseStatus:performance.getEntriesByType('navigation')[0]?.responseStatus})''',timeout=3000)
                except Exception as error:record['observation_error']=str(error)[:500]
                record['events']=events[:30]
                save(record)
        ctx.close()
    browser.close()
