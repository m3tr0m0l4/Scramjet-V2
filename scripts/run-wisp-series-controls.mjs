// Native Node TLS controls isolate Wisp/destination connectivity from rewriting.
import { spawnSync } from 'node:child_process';
import { writeFile } from 'node:fs/promises';
const rows=[];
for (const base of ['http://127.0.0.1:8080','https://scramjet-v2-a21w.onrender.com']) {
  for (const host of ['www.iana.org','duckduckgo.com']) {
    const args=['scripts/check-wisp-tls.mjs',base,host];
    if (host==='duckduckgo.com') args.push('--handshake-only');
    const started=performance.now();
    const result=spawnSync(process.execPath,args,{encoding:'utf8',timeout:35000,windowsHide:true});
    const row={base,host,mode:host==='duckduckgo.com'?'TLS handshake only; no search or HTTP request':'HTTPS known-good control',
      exit_code:result.status,elapsed_ms:Math.round(performance.now()-started),stdout:result.stdout,stderr:result.stderr,error:result.error?.message};
    rows.push(row);
    console.log(JSON.stringify(row));
  }
}
await writeFile(process.argv[2] ?? 'diagnostics/duckduckgo-series/wisp-tls-controls.json',JSON.stringify({utc:new Date().toISOString(),rows},null,2));
