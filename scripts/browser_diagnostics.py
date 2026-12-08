"""Shared diagnostic browser settings, navigation guards, and socket evidence."""
import os
import time
from urllib.parse import urlsplit


def launch_browser(pw, name):
    # Normal sandboxing is the default. Managed Windows runners may opt in to
    # the content-only workaround; never disable the RDD or GMP sandboxes.
    if name == 'firefox':
        env = {k: v for k, v in os.environ.items() if k not in (
            'MOZ_DISABLE_CONTENT_SANDBOX', 'MOZ_DISABLE_RDD_SANDBOX', 'MOZ_DISABLE_GMP_SANDBOX')}
        if os.getenv('SCRAMJET_DIAGNOSTIC_FIREFOX_CONTENT_WORKAROUND') == '1':
            env['MOZ_DISABLE_CONTENT_SANDBOX'] = '1'
        return pw.firefox.launch(env=env)
    return getattr(pw, name).launch()


def wait_destination(page, target, timeout=45000):
    """Observe the real iframe from its parent, outside rewritten page globals."""
    origin = '{0.scheme}://{0.netloc}'.format(urlsplit(target))
    page.wait_for_function("""origin => {
      const f = document.querySelector('#proxy-frame');
      const d = f?.contentDocument;
      if (!d || !f.contentWindow || d.readyState !== 'complete') return false;
      const href = f.contentWindow.location.href;
      if (!/^https?:/.test(href) || !href.includes('/~/sj/')) return false;
      if (!decodeURIComponent(href).includes(origin)) return false;
      if (!d.body?.innerText?.trim()) return false;
      // The entry's name getter is rewritten by Scramjet; native toJSON keeps
      // the physical navigation URL, matching the parent-observed location.
      const n = f.contentWindow.performance.getEntriesByType('navigation')[0]?.toJSON();
      return n && n.name === href && n.responseEnd > 0 && n.loadEventEnd > 0;
    }""", arg=origin, timeout=timeout, polling=100)
    observation = page.evaluate("""() => {
      const f = document.querySelector('#proxy-frame');
      const w = f.contentWindow;
      return {url: w.location.href, readyState: f.contentDocument.readyState,
        body_length: f.contentDocument.body.textContent.length,
        navigation: w.performance.getEntriesByType('navigation')[0].toJSON()};
    }""")
    frame = page.locator('#proxy-frame').element_handle().content_frame()
    return frame, observation


class SocketTelemetry:
    def __init__(self, page):
        self.started = time.monotonic()
        self.sockets = []
        page.on('websocket', self.opened)

    def elapsed(self):
        return round((time.monotonic() - self.started) * 1000)

    def opened(self, socket):
        row = {'url': socket.url, 'created_ms': self.elapsed(),
               'frames_sent': 0, 'frames_received': 0, 'bytes_sent': 0,
               'bytes_received': 0, 'closed': False}
        self.sockets.append(row)
        def frame(direction, payload):
            row['frames_' + direction] += 1
            row['bytes_' + direction] += len(payload.encode() if isinstance(payload, str) else payload)
            row['last_frame_ms'] = self.elapsed()
        socket.on('framesent', lambda payload: frame('sent', payload))
        socket.on('framereceived', lambda payload: frame('received', payload))
        socket.on('socketerror', lambda error: row.update(error=str(error), error_ms=self.elapsed()))
        socket.on('close', lambda: row.update(closed=True, closed_ms=self.elapsed()))
