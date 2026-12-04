import { loadRuntime } from '../src/runtime.mjs';
import { createReadStream, createWriteStream } from 'node:fs';
import { rename, stat, unlink } from 'node:fs/promises';
import { pipeline } from 'node:stream/promises';
import { createBrotliCompress, createGzip, constants } from 'node:zlib';
import { optimizeRewriter } from './optimize-rewriter.mjs';

const { assets } = await loadRuntime();
console.log(`Verified ${assets.size} installed runtime assets and Wisp server export.`);
await optimizeRewriter(assets.get('/scram/scramjet.js'));
// Compress immutable build inputs once, not every time a browser requests them.
// Sequential processing keeps build-time CPU/memory bounded.
for (const [url, file] of assets) {
  const original = (await stat(file)).size;
  for (const [suffix, encoder] of [
    ['.br', () => createBrotliCompress({params: {[constants.BROTLI_PARAM_QUALITY]: 5}})],
    ['.gz', () => createGzip({level: 6})]
  ]) {
    const temp = file + suffix + '.tmp';
    try {
      await pipeline(createReadStream(file), encoder(), createWriteStream(temp));
      const compressed = (await stat(temp)).size;
      if (compressed < original) {
        await rename(temp, file + suffix);
        console.log(`${url}${suffix}: ${original} -> ${compressed} bytes (${(100 * (1 - compressed / original)).toFixed(1)}% smaller)`);
      } else {
        await unlink(temp);
        await unlink(file + suffix).catch(error => {if (error.code !== 'ENOENT') throw error;});
      }
    } finally {
      await unlink(temp).catch(error => {if (error.code !== 'ENOENT') throw error;});
    }
  }
}
