"""Compare Playwright-injected fetches with ordinary fixture-script fetches."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_diagnostics import launch_browser, wait_destination, SocketTelemetry

parser = argparse.ArgumentParser()
parser.add_argument('--fixture-base', required=True)
parser.add_argument('--fixture-query', default='')
parser.add_argument('--fixture-header', default='', help='Optional tunnel transport header, name=value')
parser.add_argument('--local', default='http://127.0.0.1:8080')
parser.add_argument('--production')
parser.add_argument('--out', default='diagnostics/fetch-integrity.json')
args = parser.parse_args()
fixture = args.fixture_base.rstrip('/')
query = ('?' + args.fixture_query) if args.fixture_query else ''
metadata = json.loads(urlopen(fixture + '/meta' + query, timeout=30).read())
report = {'utc': datetime.now(timezone.utc).isoformat(), 'metadata': metadata,
          'firefox_content_workaround': os.getenv('SCRAMJET_DIAGNOSTIC_FIREFOX_CONTENT_WORKAROUND') == '1',
          'cases': []}

STREAM = """async (input) => {
  const url = input === null ? location.href : input;
  const r = await fetch(url, {cache: 'no-store', signal: AbortSignal.timeout(20000)});
  const reader = r.body.getReader(); const chunks = []; let size = 0; let complete = false;
  while (true) { const p = await reader.read(); if (p.done) {complete = true; break;}
    chunks.push(p.value); size += p.value.length; }
  const bytes = new Uint8Array(size); let offset = 0;
  for (const c of chunks) {bytes.set(c, offset); offset += c.length;}
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return {input_url: url, page_location: location.href, document_url: document.URL,
    response_url: r.url, http_status: r.status, headers: Object.fromEntries(r.headers),
    stream_complete: complete, bytes: size,
    sha256: [...new Uint8Array(digest)].map(x => x.toString(16).padStart(2,'0')).join(''),
    error_body: r.ok ? null : new TextDecoder().decode(bytes)};
}"""

def save():
    Path(args.out).write_text(json.dumps(report, indent=2), encoding='utf-8')

with sync_playwright() as pw:
    for name in ('chromium', 'firefox'):
        browser = launch_browser(pw, name)
        for deployment, base in [('direct', None), ('local', args.local)] + ([('production', args.production)] if args.production else []):
            page = browser.new_page()
            if args.fixture_header:
                header, value = args.fixture_header.split('=', 1)
                page.set_extra_http_headers({header: value})
            row = {'browser': name, 'deployment': deployment, 'requests': [], 'failures': [], 'console_errors': []}
            report['cases'].append(row)
            telemetry = SocketTelemetry(page)
            page.on('request', lambda r: row['requests'].append({'url': r.url, 'type': r.resource_type}))
            page.on('requestfailed', lambda r: row['failures'].append({'url': r.url, 'failure': r.failure}))
            page.on('console', lambda m: row['console_errors'].append(m.text) if m.type == 'error' else None)
            try:
                target = fixture + '/plain' + query
                page.goto(target if base is None else base + '/?url=' + quote(target, safe=''), wait_until='load', timeout=90000)
                if base is None:
                    frame = page
                    row['destination_navigation'] = page.evaluate('() => ({url: location.href, readyState: document.readyState})')
                else:
                    frame, row['destination_navigation'] = wait_destination(page, target)
                row['navigation_complete'] = True
                # The old exact expression, plus a correct explicit destination
                # URL, distinguish injected physical globals from rewritten JS.
                row['injected_fetches'] = []
                for label, input_url in [('old_location_href', None), ('explicit_destination', target), ('relative_json', './data.json' + query)]:
                    try:
                        item = frame.evaluate(STREAM, input_url)
                        item['label'] = label
                    except Exception as exc:
                        item = {'label': label, 'error': str(exc)}
                    row['injected_fetches'].append(item)
                    save()
                    print(name, deployment, label, item.get('http_status', item.get('error')), flush=True)
                # fixtureFetches is defined in a served script and rewritten
                # normally by Scramjet, rather than injected by Playwright.
                row['ordinary_fetches'] = frame.evaluate('() => window.fixtureFetches()')
                for item in row['ordinary_fetches']:
                    expected = metadata['resources'][item['endpoint']]
                    item['expected'] = expected
                    item['integrity'] = 'PASS' if (item.get('http_status') == 200 and item.get('stream_complete') and item.get('bytes') == expected['decodedLength'] and item.get('sha256') == expected['decodedSha256']) else 'FAIL'
                old = row['injected_fetches'][0]
                row['legacy_probe_classification'] = ('DIRECT_DESTINATION_URL' if base is None else
                    'INVALID_INJECTED_PROXY_ORIGIN_URL' if old.get('http_status') == 500 and old.get('bytes') == 149 and old.get('sha256') == '269788a1c5c3aca5c37d74b37e8606eb8824f47e7c89c5a9a0007694f293b279' else 'UNEXPECTED_RESULT')
                row['status'] = 'PASS' if all(x['integrity'] == 'PASS' for x in row['ordinary_fetches']) and row['legacy_probe_classification'] != 'UNEXPECTED_RESULT' else 'FETCH_FAILURE'
            except Exception as exc:
                row.update(status='ERROR', error=str(exc), navigation_complete=False)
            # Let pending network events flush before closing this test context.
            page.wait_for_timeout(500)
            row['websockets'] = telemetry.sockets
            page.close()
            save()
            print(name, deployment, row['status'], flush=True)
        browser.close()
save()
sys.exit(0 if all(x['status'] == 'PASS' for x in report['cases']) else 1)
