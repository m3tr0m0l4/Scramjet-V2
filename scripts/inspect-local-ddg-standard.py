import json
from urllib.parse import quote
from playwright.sync_api import sync_playwright

target = "https://duckduckgo.com/?q=" + quote("aerospace engineering")
rows = []
with sync_playwright() as pw:
    for name in ("chromium", "firefox"):
        browser = getattr(pw, name).launch()
        page = browser.new_page()
        console, errors = [], []
        page.on("console", lambda msg: console.append({"type": msg.type, "text": msg.text}))
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8080/?url=" + quote(target, safe=""), wait_until="domcontentloaded", timeout=90000)
        for delay in (5000, 15000, 30000):
            page.wait_for_timeout(delay)
            frames = []
            for frame in page.frames:
                try:
                    frames.append({"url": frame.url, "title": frame.title(), "html": frame.locator("body").inner_html(timeout=1000)[:1000]})
                except Exception as exc:
                    frames.append({"url": frame.url, "error": str(exc)[:300]})
            rows.append({"browser": name, "after_ms": delay, "shell_url": page.url, "status": page.locator("#status").inner_text(), "load_time": page.locator("#load-time").inner_text(), "frames": frames, "console": console[-50:], "errors": errors[-50:]})
        page.close()
        browser.close()
with open("diagnostics/local-ddg-standard.json", "w", encoding="utf-8") as handle:
    json.dump(rows, handle, indent=2)
