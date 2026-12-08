"""Regression checks for blank-frame rejection and completed destinations."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from playwright.sync_api import sync_playwright, TimeoutError
from browser_diagnostics import wait_destination, launch_browser

rows = []
with sync_playwright() as pw:
    for name in ('chromium', 'firefox'):
        browser = launch_browser(pw, name)
        page = browser.new_page()
        for label, html in [('about_blank', '<iframe id="proxy-frame"></iframe>'),
                            ('empty_srcdoc', '<iframe id="proxy-frame" srcdoc="<html><body></body></html>"></iframe>')]:
            page.set_content(html)
            try:
                wait_destination(page, 'https://example.org/', timeout=500)
                raise AssertionError(label + ' incorrectly accepted')
            except TimeoutError:
                rows.append({'browser': name, 'case': label, 'status': 'PASS', 'navigation_complete': False})
        page.goto('http://127.0.0.1:8080/?url=https%3A%2F%2Fexample.org%2F')
        page.frame_locator('#proxy-frame').locator('body').filter(has_text='documentation').wait_for(timeout=60000)
        _, nav = wait_destination(page, 'https://example.org/')
        rows.append({'browser': name, 'case': 'completed_example', 'status': 'PASS', 'navigation_complete': True, 'navigation': nav})
        # A real HTTP empty document with the correct encoded destination and
        # completed load must also fail, even without about:blank/srcdoc.
        context = browser.new_context(service_workers='block')
        empty = context.new_page()
        empty.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html', body=(
            '<iframe id="proxy-frame" src="/~/sj/test-empty/https%3A%2F%2Fexample.org%2F"></iframe>'
            if route.request.url.endswith('/guard') else '<html><body></body></html>')))
        empty.goto('http://127.0.0.1:8080/guard', wait_until='load')
        try:
            wait_destination(empty, 'https://example.org/', timeout=500)
            raise AssertionError('empty HTTP destination incorrectly accepted')
        except TimeoutError:
            rows.append({'browser': name, 'case': 'empty_http_destination', 'status': 'PASS', 'navigation_complete': False})
        context.close()
        browser.close()
Path('diagnostics/navigation-guard-regression.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')
print('PASS:', len(rows), 'diagnostic navigation guard checks')
