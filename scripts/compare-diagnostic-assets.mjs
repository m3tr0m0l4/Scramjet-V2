// Read-only deployment comparison; does not send destination/provider requests.
import { createHash } from 'node:crypto';
import { writeFile } from 'node:fs/promises';
const bases = {local: process.argv[2] ?? 'http://127.0.0.1:8080', production: process.argv[3] ?? 'https://scramjet-v2-a21w.onrender.com'};
const rows = [];
for (const [deployment, base] of Object.entries(bases)) {
  for (const path of ['/healthz', '/app.js', '/sw.js', '/scram/scramjet.js', '/controller/controller.api.js']) {
    const started=performance.now();
    try {
      const response=await fetch(base+path, {signal:AbortSignal.timeout(30000)});
      const bytes=Buffer.from(await response.arrayBuffer());
      rows.push({deployment, path, status:response.status, elapsed_ms:Math.round(performance.now()-started),
        bytes:bytes.length, sha256:createHash('sha256').update(bytes).digest('hex'),
        normalized_text_sha256:createHash('sha256').update(bytes.toString('utf8').replace(/\r\n/g,'\n')).digest('hex'),
        etag:response.headers.get('etag')});
    } catch(error) { rows.push({deployment,path,error:String(error)}); }
  }
}
const comparisons=Object.keys(Object.groupBy(rows,row=>row.path)).map(path=>{
  const matching=rows.filter(row=>row.path===path);
  return {path, identical:matching.length===2 && matching.every(row=>row.status===200) && matching[0].sha256===matching[1].sha256,
    identical_after_line_ending_normalization:matching.length===2 && matching.every(row=>row.status===200) && matching[0].normalized_text_sha256===matching[1].normalized_text_sha256};
});
await writeFile(process.argv[4] ?? 'diagnostics/duckduckgo-series/deployment-assets.json', JSON.stringify({utc:new Date().toISOString(),rows,comparisons},null,2));
console.log(JSON.stringify(comparisons,null,2));
