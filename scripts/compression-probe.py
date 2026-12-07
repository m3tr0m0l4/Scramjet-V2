"""Verify decoded compression bodies through Scramjet in Chromium and Firefox.

The fixture must be reachable by the browser and by the proxy destination. A
local fixture can be used for direct and server-level checks; loopback/private
destinations are intentionally rejected by Scramjet and are not bypassed.
"""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin, quote, urlsplit
from urllib.request import urlopen
from playwright.sync_api import sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument('--fixture-base', required=True, help='Publicly reachable fixture origin, ending in /')
parser.add_argument('--local', default='http://127.0.0.1:8080')
parser.add_argument('--production')
parser.add_argument('--out', default='diagnostics/compression.json')
args = parser.parse_args()

fixture = args.fixture_base.rstrip('/') + '/'
metadata = json.loads(urlopen(urljoin(fixture, 'meta'), timeout=20).read())
bases = [('local', args.local)] + ([('production', args.production)] if args.production else [])
rows = []

def clipped(value, size=1200):
    return str(value)[:size]

with sync_playwright() as pw:
    for browser_name in ('chromium', 'firefox'):
        browser = getattr(pw, browser_name).launch()
        for endpoint in ('plain', 'gzip', 'br'):
            target = urljoin(fixture, endpoint)
            direct = browser.new_page()
            direct_row = {'browser': browser_name, 'deployment': 'direct', 'encoding': endpoint, 'target': target}
            try:
                response = direct.goto(target, wait_until='domcontentloaded', timeout=30000)
                body = direct.locator('body')
                body.wait_for(state='visible', timeout=10000)
                text = body.inner_text()
                direct_row.update(status='PASS', response_status=response.status if response else None,
                                  decoded_length=len(text.encode()), decoded_sha256=hashlib.sha256(text.encode()).hexdigest(),
                                  navigation_complete=True)
            except Exception as exc:
                direct_row.update(status='FAIL', error=clipped(exc))
            finally:
                rows.append(direct_row)
                direct.close()
        for deployment, base in bases:
            for endpoint in ('plain', 'gzip', 'br'):
                target = urljoin(fixture, endpoint)
                page = browser.new_page()
                row = {'browser': browser_name, 'deployment': deployment, 'encoding': endpoint, 'target': target}
                try:
                    shell = page.goto(base.rstrip('/') + '/?url=' + quote(target, safe=''), wait_until='domcontentloaded', timeout=90000)
                    page.locator('#go').wait_for(state='visible', timeout=30000)
                    page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled", timeout=30000)
                    page.locator('#proxy-frame').wait_for(state='visible', timeout=30000)
                    frame = page.locator('#proxy-frame').content_frame
                    frame.locator('body').wait_for(state='visible', timeout=30000)
                    result = frame.evaluate("""async () => {
                      const response = await fetch(location.href, {cache: 'no-store'});
                      const reader = response.body.getReader();
                      const chunks = [];
                      let bytes = 0;
                      for (;;) {
                        const part = await reader.read();
                        if (part.done) break;
                        chunks.push(part.value);
                        bytes += part.value.byteLength;
                      }
                      const merged = new Uint8Array(bytes);
                      let offset = 0;
                      for (const chunk of chunks) { merged.set(chunk, offset); offset += chunk.byteLength; }
                      const digest = await crypto.subtle.digest('SHA-256', merged);
                      return {status: response.status, headers: Object.fromEntries(response.headers), bytes,
                        sha256: [...new Uint8Array(digest)].map(x => x.toString(16).padStart(2, '0')).join('')};
                    }""")
                    row.update(status='PASS', shell_status=shell.status if shell else None, navigation_complete=True,
                               frame_text=clipped(frame.locator('body').inner_text()), stream=result)
                    expected = metadata[endpoint]
                    row['decoded_matches_expected'] = (result['bytes'] == expected['decodedLength'] and result['sha256'] == expected['decodedSha256'])
                    observed_encoding = result['headers'].get('content-encoding')
                    observed_length = result['headers'].get('content-length')
                    row['encoded_headers_match_expected'] = (
                        observed_encoding == (None if endpoint == 'plain' else endpoint) and
                        observed_length == str(expected['encodedLength'])
                    )
                    if not row['decoded_matches_expected'] or not row['encoded_headers_match_expected']:
                        row['status'] = 'BODY_MISMATCH'
                except Exception as exc:
                    row.update(status='TRANSPORT_OR_NAVIGATION_FAILURE', error=clipped(exc))
                finally:
                    rows.append(row)
                    page.close()
        browser.close()

Path(args.out).write_text(json.dumps({'metadata': metadata, 'results': rows}, indent=2), encoding='utf-8')
print(json.dumps(rows, indent=2))
