import { loadRuntime } from '../src/runtime.mjs';
import { mkdir, copyFile, rm } from 'node:fs/promises';
import { join, dirname } from 'node:path';

const root = process.argv[2] || 'native-assets';
const { assets } = await loadRuntime();
const shell = ['index.html','app.js','navigation.js','style.css','sw.js',
  'webgpu-test.html','webgpu-test.js','webgpu-probe.js','webgpu-worker.js'];
for (const file of shell) assets.set('/' + file, join('public',file));
for (const [url,file] of assets) {
  const target = join(root,url.slice(1));
  await mkdir(dirname(target), {recursive:true});
  await copyFile(file,target);
  for (const ext of ['.br','.gz']) {
    await copyFile(file+ext,target+ext).catch(async error => {
      if (error.code !== 'ENOENT') throw error;
      await rm(target+ext,{force:true});
    });
  }
}
console.log('Staged ' + assets.size + ' browser assets in ' + root);
