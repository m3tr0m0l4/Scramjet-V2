"""Verify decoded compression bodies through Scramjet in Chromium and Firefox.

The fixture must be reachable by the browser and by the proxy destination. A
local fixture can be used for direct and server-level checks; loopback/private
destinations are intentionally rejected by Scramjet and are not bypassed.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urljoin, quote
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_diagnostics import launch_browser, wait_destination

parser = argparse.ArgumentParser()
parser.add_argument('--fixture-base', required=True, help='Publicly reachable fixture origin, ending in /')
parser.add_argument('--local', default='http://127.0.0.1:8080')
parser.add_argument('--production')
parser.add_argument('--fixture-query', default='', help='Optional query appended to each fixture request')
parser.add_argument('--fixture-header', default='', help='Optional name=value header for the fixture transport')
parser.add_argument('--out', default='diagnostics/compression.json')
args = parser.parse_args()

fixture = args.fixture_base.rstrip('/') + '/'
def fixture_url(endpoint):
    url = urljoin(fixture, endpoint)
    return url + ('&' if '?' in url else '?') + args.fixture_query if args.fixture_query else url

metadata = json.loads(urlopen(fixture_url('meta'), timeout=20).read())
bases = [('local', args.local)] + ([('production', args.production)] if args.production else [])
rows = []

def clipped(value, size=1200):
    return str(value)[:size]

with sync_playwright() as pw:
    for browser_name in ('chromium', 'firefox'):
        browser = launch_browser(pw, browser_name)
        for endpoint in ('plain', 'gzip', 'br'):
            target = fixture_url(endpoint)
            direct = browser.new_page()
            if args.fixture_header:
                name, value = args.fixture_header.split('=', 1)
                direct.set_extra_http_headers({name: value})
            direct_row = {'browser': browser_name, 'deployment': 'direct', 'encoding': endpoint, 'target': target}
            try:
                direct_response = []
                direct.on('response', lambda response: direct_response.append(response) if response.request.resource_type == 'document' else None)
                response = direct.goto(target, wait_until='domcontentloaded', timeout=30000)
                direct.wait_for_load_state('load', timeout=30000)
                body = direct.locator('body')
                body.wait_for(state='visible', timeout=10000)
                decoded_observation = None
                if direct_response:
                    try:
                        bytes_received = direct_response[-1].body()
                        decoded_observation = {'length': len(bytes_received), 'sha256': hashlib.sha256(bytes_received).hexdigest()}
                    except Exception as body_error:
                        direct_row['response_body_error'] = clipped(body_error)
                if decoded_observation is None:
                    text = body.locator('pre#fixture-payload').text_content()
                    decoded_observation = {'length': len(text.encode()), 'sha256': hashlib.sha256(text.encode()).hexdigest(), 'source': 'DOM payload fallback'}
                expected = metadata[endpoint]
                direct_row.update(status='PASS' if response and response.status == 200 and decoded_observation['length'] == expected['decodedLength'] and decoded_observation['sha256'] == expected['decodedSha256'] else 'FIXTURE_RESPONSE_MISMATCH',
                                  response_status=response.status if response else None,
                                  decoded_length=decoded_observation['length'], decoded_sha256=decoded_observation['sha256'],
                                  expected_decoded_length=expected['decodedLength'], expected_decoded_sha256=expected['decodedSha256'],
                                  navigation_complete=True)
            except Exception as exc:
                direct_row.update(status='FAIL', error=clipped(exc))
            finally:
                rows.append(direct_row)
                direct.close()
        for deployment, base in bases:
            for endpoint in ('plain', 'gzip', 'br'):
                target = fixture_url(endpoint)
                page = browser.new_page()
                if args.fixture_header:
                    name, value = args.fixture_header.split('=', 1)
                    page.set_extra_http_headers({name: value})
                row = {'browser': browser_name, 'deployment': deployment, 'encoding': endpoint, 'target': target}
                destination_responses = []
                def capture_destination(response):
                    if '/~/sj/' not in response.url or response.request.resource_type != 'document':
                        return
                    observation = {'headers': response.headers}
                    try:
                        body_bytes = response.body()
                        observation.update(body_length=len(body_bytes), body_sha256=hashlib.sha256(body_bytes).hexdigest())
                    except Exception as body_error:
                        observation['body_error'] = clipped(body_error)
                    destination_responses.append(observation)
                page.on('response', capture_destination)
                try:
                    shell = page.goto(base.rstrip('/') + '/?url=' + quote(target, safe=''), wait_until='domcontentloaded', timeout=90000)
                    page.locator('#go').wait_for(state='visible', timeout=30000)
                    page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled", timeout=30000)
                    frame, navigation = wait_destination(page, target)
                    text_content = frame.locator('body').text_content()
                    dom_length = len(text_content.encode())
                    dom_sha256 = hashlib.sha256(text_content.encode()).hexdigest()
                    row['destination_body'] = {'decoded_length': dom_length, 'decoded_sha256': dom_sha256}
                    fixture_text = frame.locator('pre#fixture-payload').text_content()
                    fixture_text_bytes = fixture_text.encode()
                    row['destination_fixture_text'] = {
                        'length': len(fixture_text_bytes),
                        'sha256': hashlib.sha256(fixture_text_bytes).hexdigest(),
                    }
                    try:
                        result = frame.evaluate("""async target => {
                      const response = await fetch(target, {cache: 'no-store', signal: AbortSignal.timeout(20000)});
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
                      return {http_status: response.status, input_url: target, stream_complete: true,
                        error_body: response.ok ? null : new TextDecoder().decode(merged),
                        headers: Object.fromEntries(response.headers), bytes,
                        sha256: [...new Uint8Array(digest)].map(x => x.toString(16).padStart(2, '0')).join('')};
                    }""", target)
                        row['stream_probe'] = {'status': 'PASS', **result}
                    except Exception as stream_error:
                        result = None
                        row['stream_probe'] = {'status': 'FAILED', 'error': clipped(stream_error)}
                    row.update(status='PASS', shell_status=shell.status if shell else None,
                               frame_text=clipped(frame.locator('body').inner_text()))
                    expected = metadata[endpoint]
                    row['destination_navigation'] = navigation
                    row['navigation_complete'] = True
                    row['stream_integrity'] = 'PASS' if (
                        result and result['http_status'] == 200 and result['stream_complete'] and
                        result['bytes'] == expected['decodedLength'] and result['sha256'] == expected['decodedSha256']
                    ) else 'FAIL'
                    row['destination_responses'] = destination_responses
                    response_body = destination_responses[-1] if destination_responses else None
                    observed_body_length = (response_body or {}).get('body_length')
                    observed_body_sha256 = (response_body or {}).get('body_sha256')
                    stream_body_length = (result or {}).get('bytes')
                    stream_body_sha256 = (result or {}).get('sha256')
                    body_source = 'response.body' if observed_body_length is not None else 'stream_probe' if stream_body_length is not None else 'dom'
                    body_length = observed_body_length if observed_body_length is not None else stream_body_length if stream_body_length is not None else dom_length
                    body_sha256 = observed_body_sha256 if observed_body_sha256 is not None else stream_body_sha256 if stream_body_sha256 is not None else dom_sha256
                    row['raw_response_observation'] = {
                        'source': body_source,
                        'received_decoded_length': body_length,
                        'received_decoded_sha256': body_sha256,
                        'expected_full_document_length': expected['decodedLength'],
                        'expected_full_document_sha256': expected['decodedSha256'],
                        'note': 'Scramjet may rewrite the HTML document; this observation is not used as decoded destination integrity.',
                    }
                    row['body_integrity'] = {
                        'status': 'PASS' if (
                            row['destination_fixture_text']['length'] == expected['fixtureTextLength'] and
                            row['destination_fixture_text']['sha256'] == expected['fixtureTextSha256']
                        ) else 'FAIL',
                        'source': 'destination DOM fixture payload',
                        'received_decoded_length': row['destination_fixture_text']['length'],
                        'expected_decoded_length': expected['fixtureTextLength'],
                        'received_decoded_sha256': row['destination_fixture_text']['sha256'],
                        'expected_decoded_sha256': expected['fixtureTextSha256'],
                    }
                    observed_headers = (result or {}).get('headers', {})
                    if not observed_headers and destination_responses:
                        observed_headers = destination_responses[-1].get('headers', {})
                    observed_encoding = observed_headers.get('content-encoding')
                    observed_length = observed_headers.get('content-length')
                    row['header_observation'] = {
                        'status': 'MATCH' if (
                        observed_encoding == (None if endpoint == 'plain' else endpoint) and
                        observed_length == str(expected['encodedLength'])
                        ) else 'NORMALIZED_OR_DIFFERENT',
                        'observed_content_encoding': observed_encoding,
                        'observed_content_length': observed_length,
                        'expected_content_encoding': None if endpoint == 'plain' else endpoint,
                        'expected_encoded_length': expected['encodedLength'],
                    }
                    if row['body_integrity']['status'] != 'PASS' or row['stream_integrity'] != 'PASS' or not row['navigation_complete']:
                        row['status'] = 'BODY_OR_NAVIGATION_FAILURE'
                except Exception as exc:
                    row.update(status='TRANSPORT_OR_NAVIGATION_FAILURE', error=clipped(exc))
                finally:
                    rows.append(row)
                    page.close()
        browser.close()

Path(args.out).write_text(json.dumps({'metadata': metadata, 'results': rows}, indent=2), encoding='utf-8')
print(json.dumps([{k: row.get(k) for k in ('browser', 'deployment', 'encoding', 'status', 'stream_integrity')} for row in rows], indent=2))
sys.exit(0 if all(row.get('status') == 'PASS' for row in rows) else 1)
