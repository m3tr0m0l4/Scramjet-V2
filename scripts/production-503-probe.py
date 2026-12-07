"""Probe production shell, assets, Wisp upgrades, and known-good destinations."""
import argparse
import json
import time
from urllib.parse import quote
from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument('base')
parser.add_argument('--out', default='diagnostics/production-503.json')
args = parser.parse_args()
base = args.base.rstrip('/')
rows = []

def visit(browser_name, target, label):
    with sync_playwright() as pw:
        browser = getattr(pw, browser_name).launch()
        context = browser.new_context()
        page = context.new_page()
        responses, failures, console = [], [], []
        page.on('response', lambda r: responses.append({'url': r.url, 'status': r.status, 'resource': r.request.resource_type}))
        page.on('requestfailed', lambda r: failures.append({'url': r.url, 'failure': r.failure}))
        page.on('console', lambda m: console.append({'type': m.type, 'text': m.text}))
        started = time.monotonic()
        row = {'browser': browser_name, 'case': label, 'target': target}
        try:
            response = page.goto(target, wait_until='domcontentloaded', timeout=90000)
            row.update(status='PASS', response_status=response.status if response else None,
                       elapsed_ms=round((time.monotonic() - started) * 1000),
                       shell_status=page.locator('#status').inner_text(timeout=3000) if page.locator('#status').count() else None,
                       load_time=page.locator('#load-time').inner_text(timeout=3000) if page.locator('#load-time').count() else None)
            if page.locator('#proxy-frame').count():
                try:
                    page.locator('#go').wait_for(state='visible', timeout=30000)
                    page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled", timeout=30000)
                    page.locator('#proxy-frame').wait_for(state='visible', timeout=30000)
                    frame = page.locator('#proxy-frame').content_frame
                    frame.locator('body').wait_for(state='visible', timeout=30000)
                    row.update(navigation_complete=True, frame_url=page.locator('#proxy-frame').get_attribute('src'),
                               frame_text=frame.locator('body').inner_text(timeout=3000)[:800])
                except Exception as exc:
                    row.update(navigation_complete=False, frame_error=str(exc)[:800])
        except Exception as exc:
            row.update(status='FAIL', error=str(exc)[:1200], elapsed_ms=round((time.monotonic() - started) * 1000))
        row.update(responses=responses[:100], failures=failures[:100], console_errors=[x for x in console if x['type'] == 'error'][:20])
        rows.append(row)
        context.close()
        browser.close()

for browser_name in ('chromium', 'firefox'):
    visit(browser_name, base + '/healthz', 'health')
    visit(browser_name, base + '/', 'shell')
    visit(browser_name, base + '/scram/scramjet.js', 'runtime_asset')
    for destination, label in (('https://example.org/', 'example'), ('https://www.iana.org/domains/reserved', 'iana')):
        visit(browser_name, base + '/?url=' + quote(destination, safe=''), label)

with open(args.out, 'w', encoding='utf-8') as handle:
    json.dump(rows, handle, indent=2)
print(json.dumps(rows, indent=2))
