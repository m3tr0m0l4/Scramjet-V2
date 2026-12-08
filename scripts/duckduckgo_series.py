"""Bounded anonymous search series; captures evidence, never retries challenges."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import struct
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_diagnostics import launch_browser

RESULTS = "a[data-testid='result-title-a'], a.result__a, article h2 a"
HEADERS = {'location', 'content-type', 'content-encoding', 'content-length', 'server', 'via', 'retry-after', 'cache-control'}
CLOSE_REASONS = {1: 'Unknown', 2: 'Voluntary', 3: 'NetworkError', 4: 'IncompatibleExtensions',
                 0x41: 'InvalidInfo', 0x42: 'UnreachableHost', 0x43: 'NoResponse', 0x44: 'ConnRefused',
                 0x47: 'TransferTimeout', 0x48: 'HostBlocked', 0x49: 'ConnThrottled', 0x81: 'ClientError'}


def destination(url):
    parts = urlsplit(url)
    if parts.path.startswith('/~/sj/'):
        segments = parts.path.split('/', 5)
        if len(segments) == 6:
            return unquote(segments[5])
    return url


def ddg(url):
    host = urlsplit(destination(url)).hostname or ''
    return host == 'duckduckgo.com' or host.endswith('.duckduckgo.com')


def decode_packet(payload):
    if not isinstance(payload, bytes) or len(payload) < 5:
        return {'type': 'TEXT_OR_SHORT', 'bytes': len(payload)}
    kind, stream_id = struct.unpack_from('<BI', payload)
    row = {'type': {1: 'CONNECT', 2: 'DATA', 3: 'CONTINUE', 4: 'CLOSE', 5: 'INFO'}.get(kind, str(kind)),
           'stream_id': stream_id, 'bytes': len(payload)}
    if kind == 1 and len(payload) >= 8:
        row.update(stream_type=payload[5], port=struct.unpack_from('<H', payload, 6)[0], hostname=payload[8:].decode('utf-8', errors='replace').rstrip('\0'))
    elif kind == 4 and len(payload) >= 6:
        row.update(reason=payload[5], reason_name=CLOSE_REASONS.get(payload[5], 'unmapped'))
    elif kind == 3 and len(payload) >= 9:
        row['remaining'] = struct.unpack_from('<I', payload, 5)[0]
    return row


def redirected_error(snapshot, responses):
    url = destination((snapshot.get('document') or {}).get('url', ''))
    return bool(ddg(url) and urlsplit(url).path.startswith('/static-pages/home-error/')
                and any(r['type'] == 'document' and r['status'] in (301,302,303,307,308)
                        and 'home-error/' in unquote(r.get('headers',{}).get('location','')) for r in responses)
                and any(r['type'] == 'document' and destination(r['url']) == url for r in responses))


def complete(snapshot, query, previous_time_origin=None, responses=()):
    doc = snapshot.get('document') or {}
    href = destination(doc.get('url', ''))
    nav = doc.get('navigation') or {}
    return bool(ddg(href) and (parse_qs(urlsplit(href).query).get('q') == [query] or redirected_error(snapshot,responses))
                and doc.get('ready_state') == 'complete' and doc.get('text_length', 0) > 0
                and nav.get('responseEnd', 0) > 0 and nav.get('loadEventEnd', 0) > 0
                and doc.get('time_origin') != previous_time_origin)


def classify(snapshot, query, previous_time_origin, responses):
    doc = snapshot.get('document') or {}
    text = (doc.get('text') or '').lower()
    done = complete(snapshot, query, previous_time_origin, responses)
    if (snapshot.get('shell_status') or '').startswith('Proxy initialization failed:'):
        return 'PROXY_INITIALIZATION_FAILURE'
    current = ddg(doc.get('url', '')) and parse_qs(urlsplit(destination(doc.get('url', ''))).query).get('q') == [query] and doc.get('time_origin') != previous_time_origin
    if done and doc.get('result_count', 0) > 0:
        return 'SUCCESS'
    if done and redirected_error(snapshot,responses):
        return 'DESTINATION_ERROR_REDIRECT'
    if current and any(x in text for x in ('unfortunately, bots use duckduckgo too', 'please complete the following challenge', 'verify you are human')):
        return 'DESTINATION_CHALLENGE'
    if current and (text.startswith('proxy session unavailable.') or text.startswith('internal service worker error:')):
        return 'PROXY_ERROR_DOCUMENT'
    documents = [r for r in responses if r['type'] == 'document' and ddg(r['url'])]
    if current and documents and documents[-1]['status'] in (403, 418, 429):
        return 'DESTINATION_HTTP_RESTRICTION'
    if done:
        return 'COMPLETE_WITHOUT_RESULTS'
    return 'NAVIGATION_TIMEOUT'


SNAPSHOT = """({proxied, selector}) => {
  const result = {shell_url: location.href};
  if (proxied) {result.shell_status=document.querySelector('#status')?.innerText;
    result.load_time=document.querySelector('#load-time')?.innerText;
    result.go_disabled=document.querySelector('#go')?.disabled;}
  try {
    const f=proxied ? document.querySelector('#proxy-frame') : null;
    const w=proxied ? f?.contentWindow : window;
    const d=proxied ? f?.contentDocument : document;
    if (w && d) {const text=d.body?.innerText ?? '';
      result.document={url:w.location.href, document_url:d.URL, title:d.title, content_type:d.contentType,
        ready_state:d.readyState, time_origin:w.performance.timeOrigin,
        navigation:w.performance.getEntriesByType('navigation')[0]?.toJSON() ?? null,
        text_length:text.length, text:text.slice(0,5000),
        result_count:d.querySelectorAll(selector).length,
        result_titles:[...d.querySelectorAll(selector)].slice(0,3).map(x=>x.textContent),
        search_value:d.querySelector('input[name=q]')?.value};
    }
  } catch(e) {result.frame_error=String(e);}
  return result;
}"""


class Observer:
    def __init__(self, page, context, engine):
        self.page, self.context = page, context
        self.started = time.monotonic()
        self.events, self.pending, self.finished, self.sockets = [], {}, [], []
        self.phase = 'initialization'
        page.on('request', self.request)
        page.on('response', self.response)
        page.on('requestfinished', lambda r: self.end(r, None))
        page.on('requestfailed', lambda r: self.end(r, r.failure))
        page.on('console', lambda m: self.event('console', level=m.type, text=m.text[:2000]))
        page.on('pageerror', lambda e: self.event('page_error', text=str(e)[:2500]))
        page.on('framenavigated', lambda f: self.event('frame_navigation', url=f.url, main=f == page.main_frame))
        page.on('websocket', self.socket)
        context.on('serviceworker', lambda w: self.event('service_worker_created', url=w.url))
        page.add_init_script("""window.__seriesSWEvents=[];
          if (navigator.serviceWorker) {
            navigator.serviceWorker.addEventListener('controllerchange',()=>window.__seriesSWEvents.push({type:'controllerchange',at:performance.now(),url:navigator.serviceWorker.controller?.scriptURL,state:navigator.serviceWorker.controller?.state}));
            navigator.serviceWorker.addEventListener('message',e=>window.__seriesSWEvents.push({type:'message',messageType:e.data?.type,at:performance.now()}));
          }""")
        if engine == 'chromium':
            session = context.new_cdp_session(page)
            session.on('ServiceWorker.workerVersionUpdated', lambda e: self.event('cdp_worker_versions', versions=[{k:v for k,v in item.items() if k in ('versionId','registrationId','scriptURL','runningStatus','status','controlledClients')} for item in e['versions']]))
            session.send('ServiceWorker.enable')

    def now(self):
        return round((time.monotonic() - self.started) * 1000)

    def event(self, kind, **data):
        row = {'ms': self.now(), 'phase': self.phase, 'event': kind, **data}
        self.events.append(row)
        return row

    def request(self, request):
        row = self.event('request', url=request.url, method=request.method, type=request.resource_type,
                         redirected_from=request.redirected_from.url if request.redirected_from else None)
        self.pending[request] = row

    def response(self, response):
        self.event('response', url=response.url, type=response.request.resource_type,
                   status=response.status, headers={k:v for k,v in response.headers.items() if k in HEADERS},
                   from_service_worker=response.from_service_worker)

    def end(self, request, failure):
        pending = self.pending.pop(request, None)
        self.event('request_failed' if failure else 'request_finished', url=request.url,
                   type=request.resource_type, failure=failure,
                   duration_ms=self.now()-pending['ms'] if pending else None)
        if not failure and request.resource_type == 'document':
            self.finished.append(request)

    def socket(self, socket):
        row = {'id': len(self.sockets)+1, 'url': socket.url, 'created_ms': self.now(), 'frames_sent':0, 'frames_received':0, 'closed':False}
        self.sockets.append(row)
        self.event('websocket_created', **row)
        def packet(direction, payload):
            row['frames_'+direction] += 1
            self.event('wisp_packet', socket=row['id'], direction=direction, **decode_packet(payload))
        socket.on('framesent', lambda p: packet('sent', p))
        socket.on('framereceived', lambda p: packet('received', p))
        socket.on('socketerror', lambda e: self.event('websocket_error', socket=row['id'], error=str(e)))
        def closed():
            row.update(closed=True, closed_ms=self.now())
            self.event('websocket_closed', socket=row['id'])
        socket.on('close', closed)

    def sw(self):
        try:
            return self.page.evaluate("""async () => ({isolated:crossOriginIsolated,
              controller:navigator.serviceWorker?.controller ? {url:navigator.serviceWorker.controller.scriptURL,state:navigator.serviceWorker.controller.state}:null,
              registrations:navigator.serviceWorker ? (await navigator.serviceWorker.getRegistrations()).map(r=>({scope:r.scope,active:r.active?.state,waiting:r.waiting?.state,installing:r.installing?.state})):[],
              events:window.__seriesSWEvents ?? []})""")
        except Exception as e:
            return {'error': str(e)}


def summarize(records):
    groups = {}
    for row in records:
        if row.get('skipped'):
            continue
        key = row['browser'] + '/' + row['deployment']
        group = groups.setdefault(key, {'attempts':0, 'successes':0, 'outcomes':{}, 'by_condition':{}})
        group['attempts'] += 1
        group['successes'] += row['outcome'] == 'SUCCESS'
        group['outcomes'][row['outcome']] = group['outcomes'].get(row['outcome'],0)+1
        condition = group['by_condition'].setdefault(row['condition'], {'attempts':0,'successes':0})
        condition['attempts'] += 1
        condition['successes'] += row['outcome'] == 'SUCCESS'
    for group in groups.values():
        group['success_rate'] = group['successes']/group['attempts']
    return groups


def main():
    from playwright.sync_api import sync_playwright
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--local', default='http://127.0.0.1:8080')
    p.add_argument('--production', default='https://scramjet-v2-a21w.onrender.com')
    p.add_argument('--paths', default='direct,local,production')
    p.add_argument('--browsers', default='chromium,firefox')
    p.add_argument('--timeout-ms', type=int, default=35000)
    p.add_argument('--pause-ms', type=int, default=4000)
    p.add_argument('--out', default='diagnostics/duckduckgo-series')
    p.add_argument('--trace-dir', default='artifacts/duckduckgo-series')
    args=p.parse_args()
    out, trace_dir=Path(args.out), Path(args.trace_dir)
    out.mkdir(parents=True, exist_ok=True)
    trace_dir.mkdir(parents=True, exist_ok=True)
    (out/'traces').mkdir(exist_ok=True)
    revision=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    dirty=subprocess.run(['git','diff','--quiet'],capture_output=True).returncode != 0
    report={'utc':datetime.now(timezone.utc).isoformat(), 'base_commit':revision, 'tracked_worktree_changes':dirty, 'configuration':vars(args),
            'firefox_content_workaround':os.getenv('SCRAMJET_DIAGNOSTIC_FIREFOX_CONTENT_WORKAROUND') == '1',
            'records':[], 'context_logs':[], 'planned_searches':len(args.browsers.split(','))*len(args.paths.split(','))*6}
    selected=set()
    def save():
        report['summary']=summarize(report['records'])
        (out/'results.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    with sync_playwright() as pw:
        for engine in args.browsers.split(','):
            browser=launch_browser(pw, engine)
            for deployment in args.paths.split(','):
                base=None if deployment=='direct' else getattr(args,deployment)
                stop_reason=None
                for mode in ('cold_launch','warm_ready'):
                    context=browser.new_context()
                    context.tracing.start(screenshots=True, snapshots=True, sources=False)
                    page=context.new_page()
                    observer=Observer(page,context,engine)
                    context_id=f'{engine}-{deployment}-{mode}'
                    initialized=False
                    for index,query in enumerate(('aerospace engineering','orbital mechanics','aerospace engineering')):
                        condition=('fresh_'+mode if index==0 else 'existing_shell_reload' if mode=='cold_launch' and index==2 else 'consecutive_'+mode)
                        if base is None:
                            condition='fresh_context' if index==0 else 'consecutive_direct'
                        row={'id':context_id+f'-{index+1}', 'browser':engine,'deployment':deployment,'context':context_id,
                             'condition':condition,'sequence':index+1,'query':query}
                        if stop_reason:
                            row.update(skipped=True,reason=stop_reason)
                            report['records'].append(row); save(); continue
                        target='https://duckduckgo.com/?q='+quote(query,safe='')
                        observer.phase=row['id']
                        start_event=len(observer.events)
                        start_finished=len(observer.finished)
                        started=time.monotonic()
                        row['service_worker_before']=observer.sw()
                        previous=page.evaluate(SNAPSHOT,{'proxied':base is not None,'selector':RESULTS}).get('document') or {}
                        previous_origin=previous.get('time_origin')
                        row['previous_time_origin']=previous_origin
                        context.tracing.start_chunk(title=row['id'])
                        row['samples']=[]
                        try:
                            if base is None:
                                page.goto(target,wait_until='domcontentloaded',timeout=args.timeout_ms)
                            elif index==0 and mode=='cold_launch':
                                response=page.goto(base+'/?url='+quote(target,safe=''),wait_until='domcontentloaded',timeout=args.timeout_ms)
                                row['shell_http_status']=response.status if response else None
                            else:
                                if not initialized or (mode=='cold_launch' and index==2):
                                    observer.event('initialization_start',operation='shell_reload' if initialized else 'fresh_shell')
                                    response=page.goto(base+'/',wait_until='domcontentloaded',timeout=args.timeout_ms)
                                    row['shell_http_status']=response.status if response else None
                                page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled", timeout=35000)
                                row['initialization_ready_ms']=round((time.monotonic()-started)*1000)
                                page.locator('#address').fill(query)
                                page.locator('#go').click()
                            initialized=True
                            row['submitted_ms']=observer.now()
                            deadline=time.monotonic()+args.timeout_ms/1000
                            while True:
                                snapshot=page.evaluate(SNAPSHOT,{'proxied':base is not None,'selector':RESULTS})
                                relevant=[e for e in observer.events[start_event:] if e['event']=='response']
                                outcome=classify(snapshot,query,previous_origin,relevant)
                                row['samples'].append({'ms':observer.now(),'ready':(snapshot.get('document') or {}).get('ready_state'),
                                                      'url':(snapshot.get('document') or {}).get('url'),'result_count':(snapshot.get('document') or {}).get('result_count'),
                                                      'requested_query_document_complete':complete(snapshot,query,previous_origin),'pending':len(observer.pending)})
                                if outcome in ('SUCCESS','DESTINATION_CHALLENGE','DESTINATION_HTTP_RESTRICTION','DESTINATION_ERROR_REDIRECT','PROXY_ERROR_DOCUMENT') or time.monotonic()>=deadline:
                                    row.update(outcome=outcome,snapshot=snapshot,navigation_complete=complete(snapshot,query,previous_origin,relevant))
                                    break
                                page.wait_for_timeout(500)
                        except Exception as e:
                            row.update(outcome='BROWSER_OR_INITIALIZATION_ERROR',error=str(e),navigation_complete=False)
                            try: row['snapshot']=page.evaluate(SNAPSHOT,{'proxied':base is not None,'selector':RESULTS})
                            except Exception: pass
                        row['elapsed_ms']=round((time.monotonic()-started)*1000)
                        page.wait_for_timeout(500)
                        row['service_worker_after']=observer.sw()
                        row['pending_requests']=[{**item,'age_ms':observer.now()-item['ms']} for item in observer.pending.values()]
                        row['socket_snapshot']=json.loads(json.dumps(observer.sockets))
                        row['events']=observer.events[start_event:]
                        row['document_bodies']=[]
                        for request in observer.finished[start_finished:]:
                            if not ddg(request.url): continue
                            item={'url':request.url}
                            try:
                                body=request.response().body()
                                item.update(bytes=len(body),sha256=hashlib.sha256(body).hexdigest(),text_excerpt=body[:4000].decode('utf-8',errors='replace'))
                            except Exception as e: item['instrumentation_body_error']=str(e)
                            row['document_bodies'].append(item)
                        trace=trace_dir/(row['id']+'.zip')
                        context.tracing.stop_chunk(path=str(trace))
                        row['trace_artifact']=str(trace).replace('\\','/')
                        selection=(engine,deployment,row['outcome'])
                        if selection not in selected:
                            selected.add(selection)
                            committed=out/'traces'/('-'.join(selection)+'.zip')
                            shutil.copyfile(trace,committed)
                            row['committed_trace']=str(committed).replace('\\','/')
                        row['events']=json.loads(json.dumps(row['events']))
                        report['records'].append(row)
                        save()
                        print(row['id'],condition,row['outcome'],(row.get('snapshot',{}).get('document') or {}).get('result_count'),flush=True)
                        if row['outcome']=='DESTINATION_CHALLENGE' or any(e['event']=='response' and e['status']==429 for e in row['events']):
                            stop_reason='Explicit destination challenge or HTTP 429; remaining scheduled searches not attempted.'
                        page.wait_for_timeout(args.pause_ms)
                    observer.phase='intentional_context_close'
                    context.tracing.stop()
                    context.close()
                    log=out/(context_id+'-events.json')
                    log.write_text(json.dumps(observer.events,indent=2),encoding='utf-8')
                    report['context_logs'].append(str(log).replace('\\','/'))
                    save()
            browser.close()
    print(json.dumps(report['summary'],indent=2))


if __name__=='__main__':
    main()
