"""Compare real browser navigation using identical assets and backend-independent checks."""
import argparse
import json
import statistics
import time
from pathlib import Path
from urllib.parse import quote
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('baseline')
parser.add_argument('candidate')
parser.add_argument('--runs', type=int, default=5)
parser.add_argument('--target', default='https://www.iana.org/domains/reserved')
parser.add_argument('--expected', default='IANA-managed Reserved Domains')
parser.add_argument('--out', default='artifacts/performance.json')
args = parser.parse_args()
assert 1 <= args.runs <= 10
records = []
origins = {'baseline': args.baseline.rstrip('/'), 'candidate': args.candidate.rstrip('/')}
out = Path(args.out)
out.parent.mkdir(parents=True, exist_ok=True)

def save():
    summary = {}
    for name in origins:
        summary[name] = {}
        for mode in ('cold', 'warm'):
            subset = [r for r in records if r['variant'] == name and r['mode'] == mode]
            valid = [r for r in subset if r['result'] == 'PASS']
            summary[name][mode] = {'attempted': len(subset), 'success': len(valid)}
            for key in ('ready_ms', 'content_ms', 'runtime_transfer_bytes'):
                summary[name][mode][key] = statistics.median(r[key] for r in valid) if valid else None
    out.write_text(json.dumps({'target': args.target, 'records': records, 'median': summary}, indent=2))
    return summary

with sync_playwright() as p:
    browser = p.chromium.launch()
    for index in range(args.runs):
        order = list(origins) if index % 2 == 0 else list(reversed(origins))
        for name in order:
            context = browser.new_context()
            try:
                for mode in ('cold', 'warm'):
                    page = context.new_page()
                    record = {'variant': name, 'mode': mode, 'run': index+1}
                    errors = []
                    sockets = []
                    page.on('pageerror', lambda e: errors.append(str(e)))
                    page.on('websocket', lambda s: sockets.append(s.url))
                    try:
                        start = time.perf_counter()
                        response = page.goto(origins[name] + '/?url=' + quote(args.target, safe=''), wait_until='domcontentloaded', timeout=20000)
                        assert response and response.ok, 'Shell request failed'
                        expect(page.locator('#go')).to_be_enabled(timeout=20000)
                        ready = (time.perf_counter() - start) * 1000
                        page.frame_locator('#proxy-frame').get_by_text(args.expected, exact=False).first.wait_for(state='visible', timeout=20000)
                        content = (time.perf_counter() - start) * 1000
                        assert page.evaluate('crossOriginIsolated'), 'Missing isolation'
                        entries = page.evaluate(r"""() => performance.getEntriesByType('resource')
                            .filter(e => /\/(scram|controller|libcurl)\//.test(new URL(e.name).pathname))
                            .map(e => e.transferSize)""")
                        record.update(result='PASS', ready_ms=round(ready,1), content_ms=round(content,1),
                                      runtime_transfer_bytes=sum(entries))
                    except Exception as exc:
                        record.update(result='FAIL', error=str(exc)[:1200])
                    finally:
                        # Worker-owned WebSockets may not surface on the page event.
                        record['wisp_socket_observed'] = any('/wisp/' in s for s in sockets)
                        record['page_errors'] = errors[:10]
                        records.append(record)
                        print(json.dumps(record), flush=True)
                        save()
                        page.close()
            finally:
                context.close()
    browser.close()
print(json.dumps(save(), indent=2))
if any(r['result'] != 'PASS' for r in records):
    raise SystemExit('One or more benchmark trials failed; see saved results')
