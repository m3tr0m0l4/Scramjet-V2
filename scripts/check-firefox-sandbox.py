"""Record normal Firefox launch and the minimal managed-runner workaround."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

rows = []
with sync_playwright() as pw:
    for mode in ('normal', 'content_only_workaround'):
        env = {k: v for k, v in os.environ.items() if k not in (
            'MOZ_DISABLE_CONTENT_SANDBOX', 'MOZ_DISABLE_RDD_SANDBOX', 'MOZ_DISABLE_GMP_SANDBOX')}
        if mode != 'normal':
            env['MOZ_DISABLE_CONTENT_SANDBOX'] = '1'
        row = {'mode': mode, 'overrides': {k: v for k, v in env.items() if k.startswith('MOZ_DISABLE_')}}
        browser = None
        try:
            browser = pw.firefox.launch(env=env)
            page = browser.new_page()
            page.goto('data:text/html,<title>sandbox test</title>')
            assert page.title() == 'sandbox test'
            row['status'] = 'PASS'
        except Exception as exc:
            row.update(status='FAIL', error=str(exc))
        finally:
            if browser:
                browser.close()
        rows.append(row)
Path('diagnostics/firefox-sandbox.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')
print(json.dumps(rows, indent=2))
