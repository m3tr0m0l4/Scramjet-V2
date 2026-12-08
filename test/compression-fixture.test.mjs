import { test } from 'node:test';
import assert from 'node:assert/strict';
import { get } from 'node:http';
import { once } from 'node:events';
import { createHash } from 'node:crypto';
import { gunzipSync, brotliDecompressSync } from 'node:zlib';
import { createCompressionServer, metadata, payload, resources, resourcePayloads } from './fixtures/compression-server.mjs';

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

test('JSON and binary fixture streams preserve all encoded and decoded bytes', async () => {
  const events = [];
  const server = createCompressionServer({logger: event => events.push(event)});
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  try {
    for (const [endpoint, resource] of Object.entries(resources)) {
      const result = await new Promise((resolve, reject) => {
        get(`http://127.0.0.1:${server.address().port}/__scramjet_diagnostic_v2/${endpoint}`, response => {
          const chunks = [];
          response.on('error', reject);
          response.on('data', chunk => chunks.push(chunk));
          response.on('end', () => resolve({bytes: Buffer.concat(chunks), complete: response.complete, headers: response.headers, status: response.statusCode}));
        }).on('error', reject);
      });
      const expected = metadata.resources[endpoint];
      assert.equal(result.status, 200);
      assert.equal(result.complete, true);
      assert.equal(result.bytes.length, expected.encodedLength);
      assert.equal(createHash('sha256').update(result.bytes).digest('hex'), expected.encodedSha256);
      const decoded = resource.encoding === 'gzip' ? gunzipSync(result.bytes) : resource.encoding === 'br' ? brotliDecompressSync(result.bytes) : result.bytes;
      assert.equal(decoded.length, expected.decodedLength);
      assert.equal(createHash('sha256').update(decoded).digest('hex'), expected.decodedSha256);
      assert.deepEqual(decoded, resourcePayloads[endpoint.startsWith('data.json') ? 'data.json' : 'data.bin']);
      assert.equal(result.headers['content-encoding'] ?? null, resource.encoding === 'plain' ? null : resource.encoding);
      assert.equal(result.headers['content-length'], String(expected.encodedLength));
    }
  } finally {
    await new Promise(resolve => server.close(resolve));
  }
  assert.equal(events.filter(x => x.event === 'finish').length, 6);
  assert.equal(events.filter(x => x.event === 'close' && x.premature).length, 0);
});
