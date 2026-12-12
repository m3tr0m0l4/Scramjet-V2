// One-shot, fixed-target HTTPS connectivity comparison. No proxy, credentials,
// redirect following, retries, or changes to destination access controls.
import https from 'node:https';
import dns from 'node:dns';
import { performance } from 'node:perf_hooks';

const targets = [
  ['iana', 'https://www.iana.org/domains/reserved'],
  ['reddit', 'https://www.reddit.com/r/privacy/comments/mzpb84/startpage_vs_duckduckgo/'],
  ['duckduckgo', 'https://duckduckgo.com/'],
  ['startpage', 'https://www.startpage.com/'],
];

function probe([name, target]) {
  return new Promise(resolve => {
    const started = performance.now();
    const elapsed = () => Math.round(performance.now() - started);
    const row = { target: name, dns_ms: null, tcp_ms: null, tls_ms: null, http_ms: null };
    let phase = 'dns', done = false, request, response;
    let preview = Buffer.alloc(0);
    const finish = (error) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      if (error) row.error = { phase, code: error.code ?? error.name };
      row.elapsed_ms = elapsed();
      // Only retain a boolean, never the body, cookies or request contents.
      row.reddit_security_message = name === 'reddit' &&
        /blocked by network security/i.test(preview.toString('utf8'));
      preview = Buffer.alloc(0);
      response?.destroy();
      request?.destroy();
      resolve(row);
    };
    const timer = setTimeout(() => finish(Object.assign(new Error('deadline'), { code: 'ETIMEDOUT' })), 12000);
    try {
      request = https.get(target, {
        agent: false,
        autoSelectFamily: false,
        lookup(host, options, callback) {
          const begin = performance.now();
          dns.lookup(host, { ...options, order: 'ipv4first' }, (error, address, family) => {
            if (done) return;
            row.dns_ms = Math.round(performance.now() - begin);
            if (!error) {
              row.address = address;
              row.family = family;
              phase = 'tcp';
            }
            callback(error, address, family);
          });
        },
        rejectUnauthorized: true,
        headers: {
          'User-Agent': 'ScramjetV2-ConnectivityDiagnostic/1.0',
          'Accept': 'text/html',
          'Accept-Encoding': 'identity',
        },
      }, res => {
        response = res;
        phase = 'http-body';
        row.http_ms = elapsed();
        row.status = res.statusCode;
        row.server = res.headers.server ?? null;
        row.retry_after = res.headers['retry-after'] ?? null;
        row.content_type = res.headers['content-type'] ?? null;
        row.content_encoding = res.headers['content-encoding'] ?? 'identity';
        if (res.headers.location) {
          try { row.redirect_host = new URL(res.headers.location, target).hostname; }
          catch { row.redirect_host = '<invalid>'; }
        }
        res.on('data', chunk => {
          const remaining = 65536 - preview.length;
          preview = Buffer.concat([preview, chunk.subarray(0, remaining)]);
          if (preview.length >= 65536) { row.body_sample_capped = true; finish(); }
        });
        res.once('end', () => finish());
        res.once('error', finish);
      });
      request.once('socket', socket => {
        socket.once('connect', () => { row.tcp_ms = elapsed(); phase = 'tls'; });
        socket.once('secureConnect', () => {
          row.tls_ms = elapsed();
          row.tls_authorized = socket.authorized;
          phase = 'http-headers';
        });
      });
      request.once('error', finish);
    } catch (error) { finish(error); }
  });
}

if (process.argv.includes('--serve')) {
  // Start the existing service normally, with unchanged runtime and policies.
  await import('../src/index.mjs');
}
console.log('[network-probe] ' + JSON.stringify({
  event: 'begin', revision: process.env.RENDER_GIT_COMMIT ?? null,
  render: process.env.RENDER === 'true', node: process.version,
  timing: 'tcp_ms, tls_ms and http_ms are cumulative; dns_ms is lookup duration'
}));
for (const target of targets) {
  console.log('[network-probe] ' + JSON.stringify(await probe(target)));
}
console.log('[network-probe] complete');
