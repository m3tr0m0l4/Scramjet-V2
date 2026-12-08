"""Reclassify saved series evidence without issuing any network requests."""
import argparse
import json
import shutil
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from duckduckgo_series import classify, complete, summarize, CLOSE_REASONS

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('report')
args=p.parse_args()
path=Path(args.report)
report=json.loads(path.read_text(encoding='utf-8'))
previous={}
selected=set()
old_traces=set()
for row in report['records']:
    if row.get('skipped'): continue
    responses=[e for e in row['events'] if e['event']=='response']
    row['destination_document_request_seen']=any(e['event']=='request' and e['type']=='document' and 'duckduckgo.com' in e['url'] and '/?url=' not in e['url'] for e in row['events'])
    old=row.get('outcome')
    if row['deployment']=='direct':
        row['condition']='fresh_context' if row['sequence']==1 else 'consecutive_direct'
    prior=row.get('previous_time_origin',previous.get(row['context']))
    row['previous_time_origin']=prior
    if row.get('snapshot'):
        row['outcome']=classify(row['snapshot'],row['query'],prior,responses)
        if row.get('shell_http_status',200)>=400:
            row['shell_http_failure_seen']=True
            row['shell_recovered_to_http_200']=any(r['type']=='document' and r['status']==200 and '/~/sj/' not in r['url'] for r in responses)
            if not row['shell_recovered_to_http_200']:
                row['outcome']='SHELL_HTTP_FAILURE'
        row['navigation_complete']=complete(row['snapshot'],row['query'],prior,responses)
        previous[row['context']]=(row['snapshot'].get('document') or {}).get('time_origin')
    if row['outcome']!=old:
        row.setdefault('original_live_classification',old)
    for event in row['events']:
        if event['event']=='wisp_packet' and event.get('type')=='CLOSE':
            event['reason_name']=CLOSE_REASONS.get(event.get('reason'),'unmapped')
    for sample in row.get('samples',[]):
        if 'complete' in sample:
            sample['requested_query_document_complete']=sample.pop('complete')
    if row.get('committed_trace'):
        old_traces.add(Path(row.pop('committed_trace')).resolve())
    selection=(row['browser'],row['deployment'],'SUCCESS' if row['outcome']=='SUCCESS' else row['outcome'].lower())
    if selection not in selected:
        selected.add(selection)
        target=path.parent/'traces'/('-'.join(selection)+'.zip')
        shutil.copyfile(row['trace_artifact'],target)
        row['committed_trace']=str(target).replace('\\','/')
trace_root=(path.parent/'traces').resolve()
used={Path(r['committed_trace']).resolve() for r in report['records'] if r.get('committed_trace')}
for obsolete in old_traces-used:
    if obsolete.parent==trace_root and obsolete.is_file():
        obsolete.unlink()
for event_file in report.get('context_logs',[]):
    events=json.loads(Path(event_file).read_text(encoding='utf-8'))
    for e in events:
        if e['event']=='wisp_packet' and e.get('type')=='CLOSE':
            e['reason_name']=CLOSE_REASONS.get(e.get('reason'),'unmapped')
    Path(event_file).write_text(json.dumps(events,indent=2),encoding='utf-8')
report['classification_version']=2
report.setdefault('capture_end_utc',__import__('datetime').datetime.fromtimestamp(path.stat().st_mtime,__import__('datetime').timezone.utc).isoformat())
report['classification_note']='Offline review associates provider error redirects with their initiating request; original live labels retained where changed. No requests repeated.'
report['summary']=summarize(report['records'])
path.write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report['summary'],indent=2))
