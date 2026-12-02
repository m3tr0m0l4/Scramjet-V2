"""Compare cold and warm proxy launches in a real browser (same public destination)."""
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
parser.add_argument('--target', default='https://example.com/')
parser.add_argument('--expected', default='Example Domain')
parser.add_argument('--out', default='artifacts/performance.json')
args = parser.parse_args()
assert args.runs > 0
records = []
origins = {'baseline': args.baseline.rstrip('/'), 'candidate': args.candidate.rstrip('/')}
with sync_playwright() as p:
    browser = p.chromium.launch()
    for index in range(args.runs):
        # Alternate test order to reduce timing bias. Use independent browser caches.
        order = list(origins) if index % 2 == 0 else list(reversed(origins))
        for name in order:
            context = browser.new_context()
            try:
                for mode in ('cold', 'warm'):
                    page = context.new_page()
                    try:
                        errors = []
                        sockets = []
                        page.on('pageerror', lambda e: errors.append(str(e)))
                        page.on('websocket', lambda s: sockets.append(s.url))
                        start = time.perf_counter()
                        page.goto(origins[name] + '/?url=' + quote(args.target, safe=''), wait_until='domcontentloaded', timeout=45000)
                        expect(page.locator('#go')).to_be_enabled(timeout=45000)
                        ready = (time.perf_counter() - start) * 1000
                        expect(page.frame_locator('#proxy-frame').locator('body')).to_contain_text(args.expected, timeout=45000)
                        content = (time.perf_counter() - start) * 1000
                        assert any('/wisp/' in s for s in sockets), 'No Wisp socket observed'
                        assert not errors, errors
                        assert page.evaluate('crossOriginIsolated')
                        entries = page.evaluate("""() => performance.getEntriesByType('resource')
                            .filter(e => /\/(scram|controller|libcurl)\//.test(new URL(e.name).pathname))
                            .map(e => ({path:new URL(e.name).pathname, encoded:e.encodedBodySize, decoded:e.decodedBodySize, transfer:e.transferSize}))""")
                        record = {'variant':name, 'mode':mode, 'run':index+1,
                                  'ready_ms':round(ready, 1), 'content_ms':round(content, 1),
                                  'runtime_transfer_bytes':sum(e['transfer'] for e in entries),
                                  'runtime_encoded_bytes':sum(e['encoded'] for e in entries),
                                  'runtime_decoded_bytes':sum(e['decoded'] for e in entries)}
                        records.append(record)
                        print(json.dumps(record), flush=True)
                    finally:
                        page.close()
            finally:
                context.close()
    browser.close()
summary = {}
for name in origins:
    summary[name] = {}
    for mode in ('cold', 'warm'):
        subset = [r for r in records if r['variant'] == name and r['mode'] == mode]
        summary[name][mode] = {k: statistics.median(r[k] for r in subset)
                                for k in ('ready_ms','content_ms','runtime_transfer_bytes','runtime_encoded_bytes','runtime_decoded_bytes')}
out = Path(args.out)
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps({'target':args.target, 'records':records, 'median':summary}, indent=2))
print(json.dumps(summary, indent=2))
