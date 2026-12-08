// Read encoded bytes without fetch()'s automatic decompression.
import { get } from 'node:https';
import { createHash } from 'node:crypto';
import { gunzipSync, brotliDecompressSync } from 'node:zlib';
import { writeFile } from 'node:fs/promises';

const base = process.argv[2]?.replace(/\/$/, '') + '/';
if (!process.argv[2]) throw new Error('Usage: node scripts/compression-wire-probe.mjs PUBLIC_FIXTURE_BASE [OUTPUT]');
const out = process.argv[3] ?? 'diagnostics/compression-wire.json';
const hash = bytes => createHash('sha256').update(bytes).digest('hex');
const read = endpoint => new Promise((resolve, reject) => {
  get(new URL(endpoint, base), {headers: {'Accept-Encoding': 'gzip, br'}}, response => {
    const chunks = [];
    response.on('error', reject);
    response.on('aborted', () => reject(new Error('response aborted before completion')));
    response.on('data', chunk => chunks.push(chunk));
    response.on('end', () => resolve({status: response.statusCode, headers: response.headers, complete: response.complete, bytes: Buffer.concat(chunks)}));
  }).on('error', reject).setTimeout(30000, function () { this.destroy(new Error('timeout')); });
});
const decode = response => response.headers['content-encoding'] === 'br' ? brotliDecompressSync(response.bytes) : response.headers['content-encoding'] === 'gzip' ? gunzipSync(response.bytes) : response.bytes;
const meta = JSON.parse(decode(await read('meta')));
const results = [];
for (const endpoint of ['plain', 'gzip', 'br', ...Object.keys(meta.resources)]) {
  const response = await read(endpoint);
  const expected = meta[endpoint] ?? meta.resources[endpoint];
  const decoded = decode(response);
  results.push({endpoint, status: response.status, headers: response.headers, stream_complete: response.complete,
    encoded_length: response.bytes.length, encoded_sha256: hash(response.bytes),
    decoded_length: decoded.length, decoded_sha256: hash(decoded), expected,
    encoded_preservation: response.bytes.length === expected.encodedLength && hash(response.bytes) === expected.encodedSha256 ? 'EXACT' : 'NORMALIZED_OR_DIFFERENT',
    integrity: response.status === 200 && response.complete && decoded.length === expected.decodedLength && hash(decoded) === expected.decodedSha256 ? 'PASS' : 'FAIL'});
}
await writeFile(out, JSON.stringify({utc: new Date().toISOString(), fixture: base, results}, null, 2));
console.log(JSON.stringify(results.map(({endpoint, integrity, encoded_preservation, encoded_length, decoded_length}) => ({endpoint, integrity, encoded_preservation, encoded_length, decoded_length})), null, 2));
if (results.some(row => row.integrity !== 'PASS')) process.exitCode = 1;
