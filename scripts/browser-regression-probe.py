"""Small real-browser regression probe for known-good destinations."""
import json
import sys
from pathlib import Path
from urllib.parse import quote
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_diagnostics import launch_browser, wait_destination

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

targets = {"example": "https://example.org/", "iana": "https://www.iana.org/domains/example"}
bases = {"local": "http://127.0.0.1:8080", "production": "https://scramjet-v2-a21w.onrender.com"}
out = []
with sync_playwright() as pw:
    for browser_name in ("chromium", "firefox"):
        browser = launch_browser(pw, browser_name)
        for label, base in bases.items():
            for name, target in targets.items():
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)[:300]))
                row = {"browser": browser_name, "deployment": label, "target": name}
                try:
                    response = page.goto(base + "/?url=" + quote(target, safe=""), wait_until="domcontentloaded", timeout=90000)
                    page.locator("#go").wait_for(state="visible", timeout=30000)
                    page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled", timeout=30000)
                    frame, row['destination_navigation'] = wait_destination(page, target)
                    row.update(status="PASS", shell_status=response.status if response else None, navigation_complete=True, title=frame.locator("title").text_content(), text=frame.locator("body").inner_text()[:300], page_errors=errors)
                except Exception as exc:
                    row.update(status="FAIL", error=str(exc)[:500], page_errors=errors)
                out.append(row)
                print({k: row.get(k) for k in ('browser', 'deployment', 'target', 'status', 'error')}, flush=True)
                page.close()
        browser.close()
with open("diagnostics/browser-regression.json", "w", encoding="utf-8") as handle:
    json.dump(out, handle, indent=2)
sys.exit(0 if all(row['status'] == 'PASS' for row in out) else 1)
