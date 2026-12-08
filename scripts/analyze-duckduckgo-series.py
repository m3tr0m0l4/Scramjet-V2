"""Produce compact comparisons from captured search events; no network access."""
import argparse
import hashlib
import json
import zipfile
from collections import Counter
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('report')
args=p.parse_args()
path=Path(args.report)
report=json.loads(path.read_text(encoding='utf-8'))
attempts=[]
for row in report['records']:
    if row.get('skipped'): continue
    events=row['events']
    doc=row.get('snapshot',{}).get('document') or {}
    responses=[e for e in events if e['event']=='response']
    documents=[{'url':e['url'],'http_status':e['status'],'headers':e['headers']} for e in responses if e['type']=='document']
    packets=[e for e in events if e['event']=='wisp_packet']
    consoles=[e for e in events if e['event']=='console' and e['level']=='error']
    text=doc.get('text','')
    attempts.append({'id':row['id'],'browser':row['browser'],'deployment':row['deployment'], 'condition':row['condition'],
                     'outcome':row['outcome'],'elapsed_ms':row['elapsed_ms'], 'initialization_ready_ms':row.get('initialization_ready_ms'),
                     'navigation_complete':row['navigation_complete'],'result_count':doc.get('result_count'),
                     'documents':documents, 'visible_text_sha256':hashlib.sha256(text.encode()).hexdigest(),
                     'visible_text_is_complete':len(text)==doc.get('text_length'), 'visible_text_length':doc.get('text_length'),
                     'service_worker_before':row['service_worker_before'].get('controller'),
                     'service_worker_after':row['service_worker_after'].get('controller'),
                     'worker_recovery_messages':sum(e.get('messageType')=='scramjet-session-recover' for e in row['service_worker_after'].get('events',[])),
                     'pending_count':len(row['pending_requests']), 'pending_requests':row['pending_requests'],
                     'wisp_connects':[e for e in packets if e['type']=='CONNECT'],
                     'wisp_closes':[e for e in packets if e['type']=='CLOSE'],
                     'wisp_data_sent':sum(e['bytes']-5 for e in packets if e['type']=='DATA' and e['direction']=='sent'),
                     'wisp_data_received':sum(e['bytes']-5 for e in packets if e['type']=='DATA' and e['direction']=='received'),
                     'socket_errors':[e for e in events if e['event']=='websocket_error'],
                     'console_error_count':len(consoles), 'console_error_prefixes':dict(Counter(e['text'].splitlines()[0] for e in consoles)),
                     'page_errors':[e['text'] for e in events if e['event']=='page_error'],
                     'request_failures':[e for e in events if e['event']=='request_failed'],
                     'redirect_count':sum(e['status'] in (301,302,303,307,308) for e in responses if e['type']=='document')})
result={'summary':report['summary'],'attempts':attempts,
        'wisp_close_reasons':dict(Counter(e.get('reason_name') for row in attempts for e in row['wisp_closes'])),
        'total_pending_at_observation':sum(row['pending_count'] for row in attempts),
        'total_socket_errors':sum(len(row['socket_errors']) for row in attempts)}
errors={}
for row in report['records']:
    if not row.get('trace_artifact'): continue
    with zipfile.ZipFile(row['trace_artifact']) as archive:
        for name in archive.namelist():
            if not name.endswith('.network'): continue
            for line in archive.read(name).splitlines():
                item=json.loads(line).get('snapshot',{})
                response=item.get('response',{})
                if response.get('status',0)<400: continue
                key=(item.get('startedDateTime'),item.get('request',{}).get('url'),response['status'])
                if key in errors: continue
                headers={h['name'].lower():h['value'] for h in response.get('headers',[]) if h['name'].lower() in ('server','retry-after','x-render-routing','content-type','location')}
                observation={'utc':key[0],'url':key[1],'http_status':key[2],'headers':headers}
                body_name=response.get('content',{}).get('_sha1')
                if body_name:
                    body=archive.read('resources/'+body_name)
                    observation.update(body_bytes=len(body),body_sha256=hashlib.sha256(body).hexdigest())
                    mime=response.get('content',{}).get('mimeType','')
                    if mime.startswith('text/') or 'json' in mime:
                        observation['body_excerpt']=body[:3000].decode('utf-8',errors='replace')
                errors[key]=observation
result['trace_http_errors']=list(errors.values())
path.with_name('comparison.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if k not in ('attempts','trace_http_errors')},indent=2))
