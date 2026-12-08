import { spawnSync } from 'node:child_process';
import { writeFile } from 'node:fs/promises';
const rows=[];
for(let repeat=1;repeat<=3;repeat++) {
  for(const host of ['duckduckgo.com','www.iana.org']) {
    const args=['scripts/check-wisp-tls.mjs','http://127.0.0.1:8080',host];
    if(host==='duckduckgo.com')args.push('--handshake-only');
    const started=performance.now();
    const run=spawnSync(process.execPath,args,{encoding:'utf8',timeout:35000,windowsHide:true});
    const row={repeat,host,elapsed_ms:Math.round(performance.now()-started),exit_code:run.status,stdout:run.stdout,stderr:run.stderr};
    rows.push(row);console.log(host,repeat,run.status===0?'PASS':'FAIL');
  }
}
await writeFile('diagnostics/network-root-cause/managed-native-repeats.json',JSON.stringify({utc:new Date().toISOString(),rows},null,2));
if(rows.some(r=>r.exit_code!==0))process.exitCode=1;
