"""Compare real V1 and V2 deployments; measure time to visible destination content."""
import argparse
import json
import statistics
import time
from pathlib import Path
from urllib.parse import quote
from playwright.sync_api import sync_playwright

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--v1', default='https://scramjet-app-1dvz.onrender.com')
p.add_argument('--v2', default='https://scramjet-v2-a21w.onrender.com')
p.add_argument('--runs', type=int, default=3)
p.add_argument('--out', default='diagnostics/v1-v2-benchmark.json')
args = p.parse_args()
assert 1 <= args.runs <= 10
proxies = {'v1': (args.v1.rstrip('/'), '#sj-frame'), 'v2': (args.v2.rstrip('/'), '#proxy-frame')}
targets = [('wikipedia', 'https://www.wikipedia.org/', 'Wikipedia'),
           ('iana', 'https://www.iana.org/domains/reserved', 'IANA-managed Reserved Domains')]
records = []
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    # Warm the hosts first; cold below means cold browser cache, not host sleep.
    for version, (url, _) in proxies.items():
        context = browser.new_context()
        try:
            response = context.request.get(url + '/', timeout=90000)
            print('Warmup', version, response.status, flush=True)
        except Exception as exc:
            print('Warmup failed', version, str(exc)[:300], flush=True)
        finally:
            context.close()
    for label, target, expected in targets:
        for run in range(args.runs):
            order = list(proxies) if run % 2 == 0 else list(reversed(proxies))
            for version in order:
                url, selector = proxies[version]
                context = browser.new_context()
                page = context.new_page()
                try:
                    for mode in ('cold', 'warm'):
                        record = {'site': label, 'run': run + 1, 'version': version, 'mode': mode}
                        start = time.perf_counter()
                        try:
                            response = page.goto(url + '/?url=' + quote(target, safe=''), wait_until='domcontentloaded', timeout=45000)
                            if not response or response.status >= 400:
                                raise RuntimeError('Proxy shell HTTP ' + str(response.status if response else None))
                            page.frame_locator(selector).get_by_text(expected, exact=False).first.wait_for(state='visible', timeout=45000)
                            record.update(result='PASS', content_ms=round((time.perf_counter() - start)*1000, 1))
                            # Measure the same event in both versions; do not compare V2's separate UI timer.
                            try:
                                frame = page.locator(selector).content_frame
                                frame.locator('body').evaluate('(el) => el.ownerDocument.readyState')
                            except Exception:
                                pass
                            page.wait_for_timeout(500)
                        except Exception as exc:
                            record.update(result='FAIL', error=str(exc)[:700])
                        records.append(record)
                        print(json.dumps(record), flush=True)
                finally:
                    context.close()
    browser.close()

summary = {}
for label, _, _ in targets:
    for mode in ('cold', 'warm'):
        key = label + ':' + mode
        summary[key] = {}
        for version in proxies:
            subset = [r for r in records if r['site']==label and r['mode']==mode and r['version']==version]
            valid = [r['content_ms'] for r in subset if r['result']=='PASS']
            summary[key][version] = {'success':len(valid),'attempted':len(subset),
                                      'median_ms':round(statistics.median(valid),1) if valid else None}
        a, b = summary[key]['v1'], summary[key]['v2']
        if a['success']==b['success']==args.runs:
            summary[key]['v2_reduction_percent'] = round(100*(1-b['median_ms']/a['median_ms']),1)
out = Path(args.out)
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps({'proxies':proxies,'method':'Time from launch URL to visible destination text; cold/warm browser cache; warmed hosts.','summary':summary,'records':records},indent=2))
print(json.dumps(summary,indent=2))
