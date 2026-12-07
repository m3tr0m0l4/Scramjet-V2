"""Small real-browser regression probe for known-good destinations."""
import json
from urllib.parse import quote
from playwright.sync_api import sync_playwright

targets = {"example": "https://example.org/", "iana": "https://www.iana.org/domains/example"}
bases = {"local": "http://127.0.0.1:8080", "production": "https://scramjet-v2-a21w.onrender.com"}
out = []
with sync_playwright() as pw:
    for browser_name in ("chromium", "firefox"):
        browser = getattr(pw, browser_name).launch()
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
                    page.locator("#proxy-frame").wait_for(state="visible", timeout=30000)
                    frame = page.locator("#proxy-frame").content_frame
                    frame.locator("body").wait_for(timeout=30000)
                    row.update(status="PASS", shell_status=response.status if response else None, navigation_complete=True, title=frame.locator("title").text_content(), text=frame.locator("body").inner_text()[:300], page_errors=errors)
                except Exception as exc:
                    row.update(status="FAIL", error=str(exc)[:500], page_errors=errors)
                out.append(row)
                print(row, flush=True)
                page.close()
        browser.close()
with open("diagnostics/browser-regression.json", "w", encoding="utf-8") as handle:
    json.dump(out, handle, indent=2)
