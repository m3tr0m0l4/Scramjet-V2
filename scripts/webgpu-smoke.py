"""Compare native WebGPU against the same test routed through actual Scramjet."""
import argparse
import json
import os
from urllib.parse import quote, urlsplit
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('base', help='Proxy origin')
parser.add_argument('fixture', help='Public HTTPS origin serving the four public/webgpu-* files (can be the deployed proxy itself)')
parser.add_argument('--headed', action='store_true')
args = parser.parse_args()
base = args.base.rstrip('/')
fixture = args.fixture.rstrip('/') + '/webgpu-test.html'
if urlsplit(fixture).scheme != 'https': parser.error('Fixture must be publicly accessible over HTTPS')
results = {}
with sync_playwright() as p:
    browser = p.chromium.launch(headless=not args.headed, executable_path=os.getenv('CHROMIUM_PATH') or None)
    for case in ('direct', 'proxied'):
        page = browser.new_page()
        sockets = []
        def on_socket(ws):
            if '/wisp/' in ws.url: ws.on('framereceived', lambda _: sockets.append(ws.url))
        page.on('websocket', on_socket)
        try:
            page.goto(fixture if case == 'direct' else base + '/?url=' + quote(fixture, safe=''), wait_until='domcontentloaded', timeout=45000)
            if case == 'proxied':
                expect(page.locator('#go')).to_be_enabled(timeout=45000)
                target = page.frame_locator('#proxy-frame')
            else: target = page
            expect(target.locator('#result')).to_have_text('WEBGPU_PASS', timeout=75000)
            report = json.loads(target.locator('#details').inner_text())
            assert report['window']['value'] == report['worker']['value'] == 42
            assert report['window']['canvas'] is True
            if case == 'proxied': assert sockets, 'No Wisp frames received'
            results[case] = {'status': 'PASS', 'report': report}
        except Exception as exc:
            results[case] = {'status': 'FAIL', 'error': str(exc)}
        finally: page.close()
    browser.close()
print(json.dumps(results, indent=2))
raise SystemExit(0 if all(r['status'] == 'PASS' for r in results.values()) else 1)
