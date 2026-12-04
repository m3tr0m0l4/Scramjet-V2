// Only the server's explicit route allowlist is loaded. No destination data is cached.
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';

const tag = bytes => '"' + createHash('sha256').update(bytes).digest('hex') + '"';
const representation = (bytes, encoding) => ({bytes, encoding, etag:tag(bytes)});
async function optional(file, encoding) {
  try { return representation(await readFile(file), encoding); }
  catch (error) { if (error.code === 'ENOENT') return null; throw error; }
}
export async function readAsset(file, compressed) {
  const [plain, br, gzip] = await Promise.all([
    readFile(file).then(bytes => representation(bytes, null)),
    compressed ? optional(file+'.br','br') : null,
    compressed ? optional(file+'.gz','gzip') : null,
  ]);
  return {plain, br, gzip};
}
export function chooseAsset(asset, acceptEncoding = '') {
  const preferences = new Map();
  for (const entry of acceptEncoding.split(',')) {
    const [name, ...params] = entry.trim().toLowerCase().split(';');
    const quality = params.find(param => param.trim().startsWith('q='));
    const q = quality ? Number(quality.trim().slice(2)) : 1;
    if (name && Number.isFinite(q) && q >= 0 && q <= 1) preferences.set(name.trim(), q);
  }
  const star = preferences.get('*') ?? 0;
  const explicitIdentity = preferences.get('identity');
  const identity = explicitIdentity ?? (preferences.get('*') === 0 ? 0 : 1);
  const br = preferences.get('br') ?? star;
  const gzip = preferences.get('gzip') ?? star;
  const candidates = br >= gzip ? [[asset.br,br],[asset.gzip,gzip]] : [[asset.gzip,gzip],[asset.br,br]];
  for (const [rep,q] of candidates) {
    if (rep && q > 0 && (explicitIdentity === undefined || explicitIdentity <= q)) return rep;
  }
  return identity > 0 ? asset.plain : null;
}
export function matchesETag(header, etag) {
  return typeof header === 'string' && header.split(',').some(value => {
    const token = value.trim();
    return token === '*' || token.replace(/^W\//, '') === etag;
  });
}
