import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'node:http';
import { once } from 'node:events';
import { createHash } from 'node:crypto';
import { gunzipSync, brotliDecompressSync } from 'node:zlib';
import { createCompressionServer, metadata, payload } from './fixtures/compression-server.mjs';

test('compression fixture preserves encoded bytes and decoded payload', async () => {
  const events = [];
  const server = createCompressionServer({logger: event => events.push(event)});
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  try {
    for (const encoding of ['plain', 'gzip', 'br']) {
      const response = await new Promise((resolve, reject) => {
        const url = `http://127.0.0.1:${server.address().port}/${encoding}`;
        get(url, result => {
          const chunks = [];
          result.on('data', chunk => chunks.push(chunk));
          result.on('end', () => resolve({headers: result.headers, bytes: Buffer.concat(chunks)}));
        }).on('error', reject);
      });
      const expected = metadata[encoding];
      assert.equal(response.bytes.length, expected.encodedLength);
      assert.equal(createHash('sha256').update(response.bytes).digest('hex'), expected.encodedSha256);
      const decoded = encoding === 'plain' ? response.bytes : encoding === 'gzip' ? gunzipSync(response.bytes) : brotliDecompressSync(response.bytes);
      assert.deepEqual(decoded, payload);
      assert.equal(response.headers['content-length'], String(expected.encodedLength));
      assert.equal(response.headers['x-compression-fixture'], encoding);
      assert.equal(response.headers['content-encoding'] ?? null, encoding === 'plain' ? null : encoding);
    }
  } finally {
    await new Promise(resolve => server.close(resolve));
  }
  assert.ok(events.filter(event => event.event === 'finish').length >= 3);
});
