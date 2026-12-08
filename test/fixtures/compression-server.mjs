import { createServer } from 'node:http';
import { brotliCompressSync, gzipSync } from 'node:zlib';
import { createHash } from 'node:crypto';
import { pathToFileURL } from 'node:url';

export const fixtureText = 'scramjet compression fixture v1\\n' + '0123456789abcdef'.repeat(4096);
export const payload = Buffer.from('<!doctype html><html><head><meta charset="utf-8"><title>Compression fixture</title></head><body><pre id="fixture-payload">' + fixtureText + '</pre></body></html>', 'utf8');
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

export function createCompressionServer({ logger = () => {} } = {}) {
  return createServer((req, res) => {
    const name = new URL(req.url, 'http://fixture').pathname.slice(1) || 'plain';
    if (name === 'meta') {
      const body = JSON.stringify(metadata);
      res.writeHead(200, {'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body), 'Cache-Control': 'no-store'});
      res.end(body);
      return;
    }
    if (!Object.hasOwn(variants, name)) {
      res.writeHead(404, {'Content-Type': 'text/plain', 'Content-Length': 9});
      res.end('not found');
      return;
    }
    const bytes = variants[name];
    const encoding = name === 'plain' ? null : name === 'gzip' ? 'gzip' : 'br';
    const headers = {
      'Content-Type': 'text/html; charset=utf-8',
      'Content-Length': bytes.length,
      'Cache-Control': 'no-store',
      'X-Compression-Fixture': name,
    };
    if (encoding) headers['Content-Encoding'] = encoding;
    let sent = 0;
    res.on('finish', () => logger({path: req.url, encoding: name, expectedBytes: bytes.length, sentBytes: sent, complete: sent === bytes.length, event: 'finish'}));
    res.on('close', () => logger({path: req.url, encoding: name, expectedBytes: bytes.length, sentBytes: sent, complete: sent === bytes.length, event: 'close'}));
    res.writeHead(200, headers);
    if (req.method !== 'HEAD') { sent = bytes.length; res.end(bytes); } else res.end();
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const port = Number(process.env.PORT ?? process.argv[2] ?? 8090);
  const server = createCompressionServer({logger: event => console.log(JSON.stringify(event))});
  server.listen(port, '0.0.0.0', () => console.log(JSON.stringify({port: server.address().port, metadata})));
}
