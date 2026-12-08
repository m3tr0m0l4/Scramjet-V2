"""Probe production shell, assets, Wisp upgrades, and known-good destinations."""
import argparse
import json
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from playwright.sync_api import sync_playwright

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
        browser = (pw.firefox.launch(env={'MOZ_DISABLE_CONTENT_SANDBOX': '1', 'MOZ_DISABLE_RDD_SANDBOX': '1', 'MOZ_DISABLE_GMP_SANDBOX': '1'})
                   if browser_name == 'firefox' else pw.chromium.launch())
        context = browser.new_context()
        page = context.new_page()
        responses, failures, console, sockets = [], [], [], []
        page.on('response', lambda r: responses.append({'url': r.url, 'status': r.status, 'resource': r.request.resource_type}))
        page.on('requestfailed', lambda r: failures.append({'url': r.url, 'failure': r.failure}))
        page.on('console', lambda m: console.append({'type': m.type, 'text': m.text}))
        def record_socket(socket):
            event = {'url': socket.url, 'opened_ms': round((time.monotonic() - started) * 1000), 'frames_sent': 0, 'frames_received': 0}
            sockets.append(event)
            socket.on('framesent', lambda _: event.__setitem__('frames_sent', event['frames_sent'] + 1))
            socket.on('framereceived', lambda _: event.__setitem__('frames_received', event['frames_received'] + 1))
            socket.on('socketerror', lambda error: event.update(socket_error=str(error)))
            socket.on('close', lambda: event.update(closed_ms=round((time.monotonic() - started) * 1000), closed=True))
        page.on('websocket', record_socket)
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
                    iframe = page.locator('#proxy-frame')
                    iframe.wait_for(state='visible', timeout=30000)
                    frame = iframe.element_handle().content_frame()
                    frame.locator('body').wait_for(state='visible', timeout=30000)
                    frame.wait_for_function("() => document.readyState === 'complete' && performance.getEntriesByType('navigation').length > 0", timeout=30000)
                    destination_navigation = frame.evaluate("""() => ({
                      url: location.href,
                      readyState: document.readyState,
                      navigation: performance.getEntriesByType('navigation')[0]?.toJSON?.() ?? null
                    })""")
                    row.update(navigation_complete=(destination_navigation['readyState'] == 'complete' and not destination_navigation['url'].startswith('about:blank') and (destination_navigation['navigation'] or {}).get('responseStatus', 0) >= 200),
                               destination_navigation=destination_navigation,
                               frame_url=page.locator('#proxy-frame').get_attribute('src'),
                               frame_text=frame.locator('body').inner_text(timeout=3000)[:800])
                except Exception as exc:
                    row.update(navigation_complete=False, frame_error=str(exc)[:800])
        except Exception as exc:
            row.update(status='FAIL', error=str(exc)[:1200], elapsed_ms=round((time.monotonic() - started) * 1000))
        row.update(responses=responses[:100], failures=failures[:100], websockets=sockets,
                   console_errors=[x for x in console if x['type'] == 'error'][:20])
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
