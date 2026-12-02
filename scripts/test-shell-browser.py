"""Chromium shell tests with explicit runtime doubles. Does not test the proxy engine."""
import os
import subprocess
from pathlib import Path
from urllib.parse import quote
from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parents[1]
process = subprocess.Popen(['node', 'test/fixture-server.mjs'], cwd=root, stdout=subprocess.PIPE, text=True)
try:
    base = process.stdout.readline().strip()
    assert base.startswith('http://127.0.0.1:'), base
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH') or None, args=['--no-sandbox'] if os.getenv('CHROMIUM_NO_SANDBOX') == '1' else [])
        context = browser.new_context()
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(base)
        expect(page.locator('#status')).to_have_text('Ready', timeout=15000)
        assert page.evaluate('crossOriginIsolated && !!navigator.serviceWorker.controller')
        print('PASS: Chromium secure context, isolation, real service worker activation and control (runtime doubles)')
        page.locator('#address').fill('example.com/path')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text('https://example.com/path')
        print('PASS: manual URL reaches fixture worker')
        page.locator('#address').fill('aerospace engineering')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text('https://duckduckgo.com/?q=aerospace%20engineering')
        print('PASS: search target reaches fixture worker')
        page.locator('#address').fill('javascript:alert(1)')
        page.locator('#go').click()
        expect(page.locator('#status')).to_have_text('Only HTTP and HTTPS URLs are supported.')
        print('PASS: invalid interactive destination rejected')
        destination = 'https://wasmarcade.com/?q=%20#test'
        page.goto(base + '/?url=' + quote(destination, safe=''))
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text(destination)
        expect(page.locator('#address')).to_have_value(destination)
        print('PASS: automatic launch with encoded query and fragment')
        page.goto(base + '/?url=javascript%3Aalert%281%29')
        expect(page.locator('#status')).to_have_attribute('data-error', 'true')
        expect(page.locator('#proxy-frame')).to_be_hidden()
        expect(page.locator('#go')).to_be_enabled()
        print('PASS: invalid launch remains on usable shell')
        assert not errors, errors
        context.close()
        browser.close()
finally:
    process.terminate()
    process.wait(timeout=5)
