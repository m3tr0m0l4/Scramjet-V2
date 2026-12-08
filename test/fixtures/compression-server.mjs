import { createServer } from 'node:http';
import { brotliCompressSync, gzipSync } from 'node:zlib';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';
import { appendFileSync } from 'node:fs';

export const fixtureText = 'scramjet compression fixture v1\\n' + '0123456789abcdef'.repeat(4096);
export const payload = Buffer.from('<!doctype html><html><head><meta charset="utf-8"><title>Compression fixture</title><script src="./fixture-fetch.js"></script></head><body><pre id="fixture-payload">' + fixtureText + '</pre></body></html>', 'utf8');
export const variants = {
  plain: payload,
  gzip: gzipSync(payload),
  br: brotliCompressSync(payload),
};
export const metadata = Object.fromEntries(Object.entries(variants).map(([encoding, bytes]) => [encoding, {
  encodedLength: bytes.length,
  encodedSha256: createHash('sha256').update(bytes).digest('hex'),
  decodedLength: payload.length,
  decodedSha256: createHash('sha256').update(payload).digest('hex'),
  fixtureTextLength: Buffer.byteLength(fixtureText),
  fixtureTextSha256: createHash('sha256').update(fixtureText).digest('hex'),
}]));

export const resourcePayloads = {
  'data.json': Buffer.from(JSON.stringify({version: 1, message: 'Deterministic JSON: café ☃', values: Array.from({length: 1024}, (_, i) => i)})),
  'data.bin': Buffer.from(Array.from({length: 65536}, (_, i) => i % 256)),
};
export const resources = {};
metadata.resources = {};
for (const [name, decoded] of Object.entries(resourcePayloads)) {
  for (const encoding of ['plain', 'gzip', 'br']) {
    const endpoint = name + (encoding === 'plain' ? '' : '.' + encoding);
    const bytes = encoding === 'gzip' ? gzipSync(decoded) : encoding === 'br' ? brotliCompressSync(decoded) : decoded;
    resources[endpoint] = {bytes, encoding, contentType: name.endsWith('json') ? 'application/json; charset=utf-8' : 'application/octet-stream'};
    metadata.resources[endpoint] = {
      encodedLength: bytes.length, encodedSha256: createHash('sha256').update(bytes).digest('hex'),
      decodedLength: decoded.length, decodedSha256: createHash('sha256').update(decoded).digest('hex'),
    };
  }
}

// This function reaches the browser as ordinary served JavaScript, so Scramjet
// rewrites its location access and destination-relative fetches normally.
const fixtureScript = `window.fixtureFetches = async function () {
  const out = [];
  for (const endpoint of ${JSON.stringify(Object.keys(resources))}) {
    const input = './' + endpoint + location.search;
    try {
      const response = await fetch(input, {cache: 'no-store', signal: AbortSignal.timeout(20000)});
      const reader = response.body.getReader(); const chunks = []; let size = 0;
      for (;;) { const part = await reader.read(); if (part.done) break;
        chunks.push(part.value); size += part.value.byteLength; }
      const bytes = new Uint8Array(size); let offset = 0;
      for (const chunk of chunks) {bytes.set(chunk, offset); offset += chunk.length;}
      const hash = await crypto.subtle.digest('SHA-256', bytes);
      out.push({endpoint, input_url: input, page_location: location.href, response_url: response.url,
        http_status: response.status, headers: Object.fromEntries(response.headers), stream_complete: true,
        bytes: size, sha256: Array.from(new Uint8Array(hash), x => x.toString(16).padStart(2, '0')).join(''),
        error_body: response.ok ? null : new TextDecoder().decode(bytes)});
    } catch (error) {out.push({endpoint, error: String(error), stream_complete: false});}
  }
  return out;
};`;

export function createCompressionServer({ logger = () => {} } = {}) {
  return createServer((req, res) => {
    const name = new URL(req.url, 'http://fixture').pathname.replace(/^\/(?:__scramjet_diagnostic_v2\/)?/, '') || 'plain';
    if (name === 'meta') {
      const body = JSON.stringify(metadata);
      res.writeHead(200, {'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body), 'Cache-Control': 'no-store'});
      res.end(body);
      return;
    }
    if (name === 'fixture-fetch.js') {
      res.writeHead(200, {'Content-Type': 'text/javascript; charset=utf-8', 'Content-Length': Buffer.byteLength(fixtureScript), 'Cache-Control': 'no-store'});
      res.end(fixtureScript);
      return;
    }
    if (!Object.hasOwn(variants, name) && !Object.hasOwn(resources, name)) {
      res.writeHead(404, {'Content-Type': 'text/plain', 'Content-Length': 9});
      res.end('not found');
      return;
    }
    const resource = resources[name];
    const bytes = resource?.bytes ?? variants[name];
    const encoding = resource ? (resource.encoding === 'plain' ? null : resource.encoding) : name === 'plain' ? null : name;
    const headers = {
      'Content-Type': resource?.contentType ?? 'text/html; charset=utf-8',
      'Content-Length': bytes.length,
      'Cache-Control': 'no-store, no-transform',
      'X-Compression-Fixture': name,
    };
    if (encoding) headers['Content-Encoding'] = encoding;
    let sent = 0;
    let finished = false;
    res.on('finish', () => {finished = true; logger({path: req.url, encoding, expectedBytes: bytes.length, sentBytes: sent, complete: sent === bytes.length, event: 'finish'});});
    res.on('close', () => logger({path: req.url, encoding, expectedBytes: bytes.length, sentBytes: sent, complete: finished, premature: !finished, event: 'close'}));
    res.writeHead(200, headers);
    if (req.method !== 'HEAD') { sent = bytes.length; res.end(bytes); } else res.end();
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = Number(process.env.PORT ?? process.argv[2] ?? 8090);
  const server = createCompressionServer({logger: event => {
    const line = JSON.stringify(event);
    if (process.argv[3]) appendFileSync(process.argv[3], line + '\n');
    else console.log(line);
  }});
  server.listen(port, '0.0.0.0', () => console.log(JSON.stringify({port: server.address().port, metadata})));
}
