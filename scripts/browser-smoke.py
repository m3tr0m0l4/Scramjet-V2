"""Run against the actual app, not the fixture. Captures site diagnostics without cookies or headers."""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote, urlsplit
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('base', help='Actual proxy origin, e.g. http://localhost:8080')
parser.add_argument('--headed', action='store_true')
parser.add_argument('--settle', type=int, default=20, help='Seconds to observe the page after visible content appears')
parser.add_argument('--out', default='artifacts/browser-smoke')
parser.add_argument('--fixture-url', help='Optional externally hosted browser-feature fixture')
args = parser.parse_args()
base = args.base.rstrip('/')
assert urlsplit(base).scheme in ('http', 'https') and not urlsplit(base).path, 'Supply an HTTP(S) origin'
out = Path(args.out)
out.mkdir(parents=True, exist_ok=True)
results = []

with sync_playwright() as p:
    browser = p.chromium.launch(headless=not args.headed, executable_path=os.getenv('CHROMIUM_PATH') or None)
    context = browser.new_context(viewport={'width': 1440, 'height': 900})
    cases = [
        ('html', 'https://www.iana.org/domains/reserved', 'IANA-managed Reserved Domains', False),
        ('search', 'aerospace engineering', 'aerospace', True),
        ('react', 'https://react.dev/', 'React', False),
        ('wasmarcade', 'https://wasmarcade.com/', None, False),
    ]
    if args.fixture_url:
        cases.append(('features', args.fixture_url, 'PROXY_FEATURES_PASS', False))
    for name, target, expected, search in cases:
        page = context.new_page()
        record = {'case': name, 'target': target, 'console': [], 'page_errors': [], 'failed_requests': [], 'http_errors': [], 'websockets': [], 'observations': []}
        def record_socket(ws):
            entry = {'url': ws.url, 'received_frames': 0, 'errors': []}
            record['websockets'].append(entry)
            ws.on('framereceived', lambda _: entry.update(received_frames=entry['received_frames'] + 1))
            ws.on('socketerror', lambda error: entry['errors'].append(str(error)))
        page.on('websocket', record_socket)
        page.on('console', lambda msg: record['console'].append({'type': msg.type, 'text': msg.text[:3000]}) if msg.type in ('warning', 'error') else None)
        page.on('pageerror', lambda error: record['page_errors'].append(str(error)))
        page.on('requestfailed', lambda req: record['failed_requests'].append({'url': req.url, 'failure': req.failure}))
        page.on('response', lambda res: record['http_errors'].append({'url': res.url, 'status': res.status}) if res.status >= 400 else None)
        try:
            page.goto(base + ('/' if search else '/?url=' + quote(target, safe='')), wait_until='domcontentloaded', timeout=45000)
            expect(page.locator('#go')).to_be_enabled(timeout=45000)
            assert page.evaluate('crossOriginIsolated && !!navigator.serviceWorker.controller')
            if search:
                page.locator('#address').fill(target)
                page.locator('#go').click()
            expect(page.locator('#proxy-frame')).to_be_visible(timeout=30000)
            frame = page.frame_locator('#proxy-frame')
            body = frame.locator('body')
            expect(body).to_be_visible(timeout=45000)
            if expected:
                expect(body).to_contain_text(re.compile(re.escape(expected), re.I), timeout=45000)
            else:
                # A visible body alone is not sufficient for an SPA. Observe text and painted elements.
                expect(body).not_to_have_text('', timeout=45000)
            def observe():
                return body.evaluate('''el => ({textLength: el.innerText.trim().length, text: el.innerText.trim().slice(0, 500), visibleElements: [...el.querySelectorAll('a,button,img,canvas,h1,h2')].filter(x => {const r=x.getBoundingClientRect();const s=getComputedStyle(x);return r.width>0 && r.height>0 && s.visibility!=="hidden" && s.display!=="none"}).length})''')
            record['observations'].append(observe())
            page.screenshot(path=str(out / f'{name}-initial.png'))
            # Keep Playwright events flowing while waiting; avoid a blocking Python sleep.
            end = time.monotonic() + max(0, args.settle)
            while time.monotonic() < end:
                page.wait_for_timeout(min(1000, max(1, int((end - time.monotonic()) * 1000))))
            final = observe()
            record['observations'].append(final)
            if expected:
                expect(body).to_contain_text(re.compile(re.escape(expected), re.I), timeout=5000)
            assert final['textLength'] > 0 and final['visibleElements'] > 0, 'Destination became blank or has no visible content'
            assert not re.search(r'Internal Service Worker Error|Proxy session unavailable', final['text']), 'Proxy error page'
            # Worker-owned sockets are not guaranteed to emit page-level events.
            # Verify the visible destination and actual proxied frame URL instead.
            assert any('/~/sj/' in f.url for f in page.frames if f != page.main_frame), 'No proxied frame URL'
            record['result'] = 'PASS' if expected else 'REVIEW: visible after delay; inspect screenshots and errors to confirm the actual homepage'
        except Exception as error:
            record['result'] = 'FAIL'
            record['error'] = str(error)
        finally:
            try:
                page.screenshot(path=str(out / f'{name}-final.png'), timeout=10000)
            except Exception:
                pass
            print(name, record['result'], flush=True)
            results.append(record)
            page.close()
            (out / 'results.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    context.close()
    browser.close()
print(f'Diagnostics: {out.resolve()}')
print('WASM Arcade requires manual screenshot and error review even if the nonblank heuristic succeeds.')
sys.exit(1 if any(r['result'] == 'FAIL' for r in results) else 0)
