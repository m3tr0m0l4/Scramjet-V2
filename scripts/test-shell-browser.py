"""Chromium shell tests with runtime doubles, not the actual proxy engine."""
import os
import re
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
        context = browser.new_context(color_scheme='light')
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(base)
        expect(page.locator('#status')).to_have_text('Ready', timeout=15000)
        assert page.evaluate('crossOriginIsolated && !!navigator.serviceWorker.controller')
        expect(page.locator('#load-time')).to_have_text('—')
        expect(page.locator('#themeToggle')).to_have_count(0)
        expect(page.locator('#welcome h2')).to_have_count(0)
        expect(page.locator('#welcome')).not_to_contain_text('enter a website or search above.')
        expect(page.locator('header a', has_text='Source')).to_have_count(0)
        expect(page.locator('#welcome')).not_to_contain_text('AGPL-3.0')
        expect(page.locator('body')).to_have_css('background-color', 'rgb(255, 255, 255)')
        page.emulate_media(color_scheme='dark')
        expect(page.locator('body')).to_have_css('background-color', 'rgb(11, 15, 20)')
        page.reload()
        expect(page.locator('body')).to_have_css('background-color', 'rgb(11, 15, 20)')
        page.emulate_media(color_scheme='light')
        expect(page.locator('body')).to_have_css('background-color', 'rgb(255, 255, 255)')
        expect(page.locator('#go')).to_be_enabled(timeout=15000)
        print('PASS: automatic theme changes, minimal shell, isolation and worker control')
        page.locator('#address').fill('example.com/path')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text('https://example.com/path')
        expect(page.locator('#load-time')).to_have_text(re.compile(r'^\d+ ms$'))
        print('PASS: manual URL and milliseconds')
        page.locator('#address').fill('aerospace engineering')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text('https://www.startpage.com/sp/search?query=aerospace%20engineering')
        expect(page.locator('#load-time')).to_have_text(re.compile(r'^\d+ ms$'))
        print('PASS: search')
        expect(page.locator('#search-engine option')).to_have_count(2)
        expect(page.locator('#search-engine')).to_have_value('startpage')
        page.locator('#search-engine').select_option('startpage')
        page.locator('#address').fill('café & tea')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text('https://www.startpage.com/sp/search?query=caf%C3%A9%20%26%20tea')
        page.locator('#search-engine').select_option('ecosia')
        page.locator('#address').fill('aerospace engineering')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text('https://www.ecosia.org/search?q=aerospace%20engineering')
        # Simulate lost in-memory registrations without changing the worker object.
        page.evaluate("""() => new Promise(resolve=>{
          const channel=new MessageChannel();
          channel.port1.onmessage=()=>resolve();
          navigator.serviceWorker.controller.postMessage({type:'fixture-drop'},[channel.port2]);
        })""")
        page.locator('#address').fill('https://recovered.example/')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text('https://recovered.example/',timeout=10000)
        print('PASS: missing controller registration recovered')
        page.locator('#address').fill('javascript:alert(1)')
        page.locator('#go').click()
        expect(page.locator('#status')).to_have_text('Only HTTP and HTTPS URLs are supported.')
        destination = 'https://wasmarcade.com/?q=%20#test'
        page.goto(base + '/?url=' + quote(destination, safe=''))
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text(destination)
        expect(page.locator('#address')).to_have_value(destination)
        expect(page.locator('#load-time')).to_have_text(re.compile(r'^\d+ ms$'))
        print('PASS: automatic launch and milliseconds')
        page.locator('#address').fill('https://error.example/')
        page.locator('#go').click()
        expect(page.locator('#load-time')).to_have_text('failed')
        expect(page.locator('#status')).to_have_attribute('data-error', 'true')
        print('PASS: failed response')
        page.locator('#address').fill('https://forbidden.example/')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_have_text('Forbidden')
        page.locator('#address').fill('https://throw.example/')
        page.locator('#go').click()
        expect(page.frame_locator('#proxy-frame').locator('body')).to_contain_text('Internal Service Worker Error')
        expect(page.locator('#load-time')).to_have_text('failed')
        print('PASS: isolated 403 and rejected transport response')
        page.goto(base + '/?url=javascript%3Aalert%281%29')
        expect(page.locator('#status')).to_have_attribute('data-error', 'true')
        expect(page.locator('#proxy-frame')).to_be_hidden()
        expect(page.locator('#go')).to_be_enabled()
        assert not errors, errors
        context.close()
        browser.close()
finally:
    process.terminate()
    process.wait(timeout=5)
