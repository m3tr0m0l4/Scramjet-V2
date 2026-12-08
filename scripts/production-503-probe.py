"""Probe production shell, assets, Wisp upgrades, and known-good destinations."""
import argparse
import json
import time
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit, parse_qs
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_diagnostics import launch_browser, wait_destination, SocketTelemetry

parser = argparse.ArgumentParser()
parser.add_argument('base')
parser.add_argument('--out', default='diagnostics/production-503.json')
args = parser.parse_args()
base = args.base.rstrip('/')
rows = []

def independent_http_checks():
    checks = []
    for path in ('/healthz', '/', '/scram/scramjet.js', '/wisp/'):
        url = base + path
        try:
            response = urlopen(Request(url, headers={'Accept-Encoding': 'identity'}), timeout=30)
            checks.append({'url': url, 'status': response.status, 'content_length': response.headers.get('Content-Length')})
        except HTTPError as exc:
            checks.append({'url': url, 'status': exc.code, 'error': str(exc.reason)})
        except URLError as exc:
            checks.append({'url': url, 'status': None, 'error': str(exc.reason)})
    return checks

def visit(browser_name, target, label):
    with sync_playwright() as pw:
        browser = launch_browser(pw, browser_name)
        context = browser.new_context()
        page = context.new_page()
        responses, failures, console = [], [], []
        telemetry = SocketTelemetry(page)
        page.on('response', lambda r: responses.append({'url': r.url, 'status': r.status, 'resource': r.request.resource_type}))
        page.on('requestfailed', lambda r: failures.append({'url': r.url, 'failure': r.failure}))
        page.on('console', lambda m: console.append({'type': m.type, 'text': m.text}))
        started = time.monotonic()
        row = {'browser': browser_name, 'case': label, 'target': target}
        try:
            response = page.goto(target, wait_until='domcontentloaded', timeout=90000)
            row.update(status='PASS' if response and response.status == 200 else 'HTTP_FAILURE', response_status=response.status if response else None,
                       elapsed_ms=round((time.monotonic() - started) * 1000),
                       shell_status=page.locator('#status').inner_text(timeout=3000) if page.locator('#status').count() else None,
                       load_time=page.locator('#load-time').inner_text(timeout=3000) if page.locator('#load-time').count() else None)
            destination = parse_qs(urlsplit(target).query).get('url', [None])[0]
            if destination:
                try:
                    page.locator('#go').wait_for(state='visible', timeout=30000)
                    page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled", timeout=30000)
                    frame, destination_navigation = wait_destination(page, destination)
                    row.update(navigation_complete=True,
                               destination_navigation=destination_navigation,
                               frame_url=page.locator('#proxy-frame').get_attribute('src'),
                               frame_text=frame.locator('body').inner_text(timeout=3000)[:800])
                except Exception as exc:
                    row.update(status='NAVIGATION_FAILURE', navigation_complete=False, frame_error=str(exc)[:800])
            elif label == 'shell':
                page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled", timeout=30000)
                row['navigation_complete'] = None
                row['navigation_expected'] = False
        except Exception as exc:
            row.update(status='FAIL', error=str(exc)[:1200], elapsed_ms=round((time.monotonic() - started) * 1000))
        page.wait_for_timeout(500)
        if page.locator('#status').count():
            row['shell_status'] = page.locator('#status').inner_text(timeout=3000)
            row['load_time'] = page.locator('#load-time').inner_text(timeout=3000)
        row.update(responses=responses[:100], failures=failures[:100], websockets=telemetry.sockets,
                   console_errors=[x for x in console if x['type'] == 'error'][:20])
        row['elapsed_ms'] = round((time.monotonic() - started) * 1000)
        rows.append(row)
        context.close()
        browser.close()

for browser_name in ('chromium', 'firefox'):
    visit(browser_name, base + '/healthz', 'health')
    visit(browser_name, base + '/', 'shell')
    visit(browser_name, base + '/scram/scramjet.js', 'runtime_asset')
    for destination, label in (('https://example.org/', 'example'), ('https://www.iana.org/domains/reserved', 'iana')):
        visit(browser_name, base + '/?url=' + quote(destination, safe=''), label)

report = {'independent_http_checks': independent_http_checks(), 'browser_cases': rows}
with open(args.out, 'w', encoding='utf-8') as handle:
    json.dump(report, handle, indent=2)
print(json.dumps(report, indent=2))
sys.exit(0 if all(row['status'] == 'PASS' for row in rows) else 1)
