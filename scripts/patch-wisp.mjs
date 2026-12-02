// Wisp 0.4.1 npm release has a per-host stream-limit crash fixed upstream.
// Retain the configured limits instead of disabling the faulty check.
import { createRequire } from 'node:module';
import { dirname, resolve } from 'node:path';
import { readFile, writeFile } from 'node:fs/promises';
const require = createRequire(import.meta.url);
// Walk from the resolved entrypoint to the actual package root (exports layouts vary).
let root = dirname(require.resolve('@mercuryworkshop/wisp-js/server'));
let pkg;
while (true) {
  try {
    const candidate = JSON.parse(await readFile(resolve(root, 'package.json'), 'utf8'));
    if (candidate.name === '@mercuryworkshop/wisp-js') {
      pkg = candidate;
      break;
    }
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  const parent = dirname(root);
  if (parent === root) throw new Error('Could not locate installed Wisp package root');
  root = parent;
}
if (pkg.name !== '@mercuryworkshop/wisp-js' || pkg.version !== '0.4.1') {
  throw new Error('Review Wisp compatibility patch for the installed version');
}
const path = resolve(root, 'src/server/filter.mjs');
const source = await readFile(path, 'utf8');
const old = 'for (let stream of connection.streams) {';
const fixed = 'for (let stream of Object.values(connection.streams)) {';
if (source.includes(fixed) && !source.includes(old)) {
  console.log('Wisp stream-limit patch already applied');
} else {
  if (source.split(old).length !== 2 || source.includes(fixed)) throw new Error('Unexpected Wisp filter source; review patch');
  await writeFile(path, source.replace(old, fixed));
  console.log('Patched Wisp 0.4.1 per-host stream-limit crash');
}
