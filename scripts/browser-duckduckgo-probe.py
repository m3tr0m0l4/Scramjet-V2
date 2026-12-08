"""Cross-browser DuckDuckGo probe for direct, local, and production paths."""
import json
import sys
from pathlib import Path
from urllib.parse import quote
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

QUERY = "aerospace engineering"
DESTINATIONS = {
    "standard": "https://duckduckgo.com/?q=" + quote(QUERY),
    "html": "https://html.duckduckgo.com/html/?q=" + quote(QUERY),
}
BASES = {"local": "http://127.0.0.1:8080", "production": "https://scramjet-v2-a21w.onrender.com"}
OUT = Path("diagnostics/browser-duckduckgo.json")


def clipped(value, size=1600):
    return str(value)[:size]

def launch_browser(pw, browser_type):
    if browser_type == 'firefox':
        return pw.firefox.launch(env={'MOZ_DISABLE_CONTENT_SANDBOX': '1', 'MOZ_DISABLE_RDD_SANDBOX': '1', 'MOZ_DISABLE_GMP_SANDBOX': '1'})
    return pw.chromium.launch()


def run(browser, browser_type, label, base, kind, target):
    result = {"browser": browser_type, "deployment": label, "engine": kind, "target": target}
    context = browser.new_context()
    requests, responses, failures, errors, console = [], [], [], [], []
    workers, websockets = [], []
    context.on("serviceworker", lambda worker: workers.append(worker.url))
    page = context.new_page()
    page.on("console", lambda msg: console.append({"type": msg.type, "text": clipped(msg.text)}))
    page.on("pageerror", lambda error: errors.append(clipped(error)))
    page.on("request", lambda req: requests.append({"url": req.url, "method": req.method, "resource": req.resource_type}))
    page.on("requestfailed", lambda req: failures.append({"url": req.url, "failure": req.failure, "resource": req.resource_type}))
    page.on("websocket", lambda ws: (websockets.append({"url": ws.url}), ws.on("socketerror", lambda err: errors.append("websocket: " + clipped(err)))))
    def response_event(response):
        req = response.request
        if req.resource_type in ("document", "xhr", "fetch", "script"):
            item = {"url": response.url, "status": response.status, "resource": req.resource_type, "headers": {k: v for k, v in response.headers.items() if k.lower() in ("location", "content-type", "content-encoding", "server", "via")}}
            if req.resource_type == "document":
                try:
                    item["body"] = clipped(response.text())
                except Exception as exc:
                    item["body_error"] = clipped(exc)
            responses.append(item)
    page.on("response", response_event)
    nav = target if base is None else base + "/?url=" + quote(target, safe="")
    try:
        response = page.goto(nav, wait_until="domcontentloaded", timeout=90000)
        result["shell_response"] = response.status if response else None
        result["shell_url"] = page.url
        result["shell_title"] = page.title()
        if base is None:
            body = page.locator("body")
            body.wait_for(state="visible", timeout=10000)
            page.wait_for_function("() => document.readyState === 'complete'", timeout=30000)
            result["frame_text"] = clipped(body.inner_text(timeout=5000))
            result["result_count"] = page.locator("a[data-testid='result-title-a'], a.result__a, article h2 a").count()
            result["navigation_complete"] = True
            result["status"] = "PASS" if result["result_count"] else "DESTINATION_RESPONSE_WITHOUT_RESULTS"
        else:
            try:
                page.locator("#go").wait_for(state="visible", timeout=30000)
                page.locator("#go").wait_for(state="attached", timeout=30000)
                page.wait_for_function("() => document.querySelector('#go') && !document.querySelector('#go').disabled", timeout=30000)
                iframe = page.locator("#proxy-frame")
                iframe.wait_for(state="visible", timeout=30000)
                frame = iframe.element_handle().content_frame()
                frame.locator("body").wait_for(timeout=25000)
                frame.wait_for_function("() => document.readyState === 'complete' && performance.getEntriesByType('navigation').length > 0", timeout=30000)
                result["frame_url"] = page.locator("#proxy-frame").get_attribute("src")
                result["frame_text"] = clipped(frame.locator("body").inner_text(timeout=5000))
                result["result_count"] = frame.locator("a[data-testid='result-title-a'], a.result__a, article h2 a").count()
                result["navigation_complete"] = True
                result["status"] = "PASS" if result["result_count"] else "DESTINATION_RESPONSE_WITHOUT_RESULTS"
            except PlaywrightTimeout as exc:
                result["status"] = "NAVIGATION_TIMEOUT"
                result["error"] = clipped(exc)
                if base is None:
                    result["frame_text"] = clipped(page.locator("body").inner_text(timeout=5000))
                else:
                    try:
                        result["frame_text"] = clipped(page.locator("#proxy-frame").content_frame.locator("body").inner_text(timeout=1000))
                    except Exception:
                        result["frame_text"] = ""
        result["service_workers"] = list(dict.fromkeys(workers + [worker.url for worker in context.service_workers]))
        result["frame_count"] = len(page.frames)
        if base is not None:
            result["status_text"] = page.locator("#status").inner_text()
            result["load_time"] = page.locator("#load-time").inner_text()
    except Exception as exc:
        result["status"] = "NAVIGATION_ERROR"
        result["error"] = clipped(exc)
    result.update({"requests": requests[:250], "responses": responses[:250], "request_failures": failures[:100], "page_errors": errors[:100], "console_errors": [x for x in console if x["type"] == "error"], "websockets": websockets})
    context.close()
    return result


def main():
    OUT.parent.mkdir(exist_ok=True)
    records = []
    with sync_playwright() as pw:
        for browser_type in ("chromium", "firefox"):
            browser = launch_browser(pw, browser_type)
            for label, base in [("direct", None), *BASES.items()]:
                for kind, target in DESTINATIONS.items():
                    print(browser_type, label, kind, flush=True)
                    records.append(run(browser, browser_type, label, base, kind, target))
                    OUT.write_text(json.dumps(records, indent=2), encoding="utf-8")
            browser.close()
    print(json.dumps([{k: r.get(k) for k in ("browser", "deployment", "engine", "status", "result_count", "shell_response", "status_text", "load_time")} for r in records], indent=2))


if __name__ == "__main__":
    main()
