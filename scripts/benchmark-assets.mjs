// Local-only, bounded HTTP asset benchmark; does not generate destination traffic.
import assert from 'node:assert/strict';
import { performance } from 'node:perf_hooks';
const origins = process.argv.slice(2).map(value => new URL(value));
assert.equal(origins.length,2);
for (const origin of origins) assert.ok(['localhost','127.0.0.1'].includes(origin.hostname),'local origins only');
const paths=['/','/app.js','/scram/scramjet.js','/scram/scramjet.wasm','/libcurl/index.mjs'];
const results=[];
for (let round=0; round<5; round++) {
  for (const origin of round%2 ? [...origins].reverse():origins) {
    const start=performance.now();
    let bytes=0;
    for (let batch=0;batch<4;batch++) {
      const sizes=await Promise.all(paths.map(async path=>{
        const response=await fetch(new URL(path,origin),{headers:{'Accept-Encoding':'br, gzip'}});
        assert.equal(response.status,200);
        return (await response.arrayBuffer()).byteLength;
      }));
      bytes+=sizes.reduce((a,b)=>a+b,0);
    }
    results.push({origin:origin.origin,round:round+1,ms:Math.round((performance.now()-start)*10)/10,decodedBytes:bytes,requests:20});
  }
}
console.log(JSON.stringify({method:'Five alternating rounds, four batches of five parallel static requests; local client decodes content',results},null,2));
