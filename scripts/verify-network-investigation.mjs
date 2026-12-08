// Save actual command results; browser probes run in a scratch cwd so earlier
// committed diagnostic evidence is never overwritten.
import { spawnSync } from 'node:child_process';
import { mkdir, readFile, writeFile, copyFile } from 'node:fs/promises';
import { resolve, dirname, join, delimiter } from 'node:path';
const root=resolve('.'), out=resolve('diagnostics/network-root-cause');
const scratch=resolve('artifacts/network-regression');
await mkdir(join(scratch,'diagnostics'),{recursive:true});
const rows=[];
const env={...process.env,PATH:dirname(process.execPath)+delimiter+process.env.PATH};
const python=process.env.SCRAMJET_DIAGNOSTIC_PYTHON;
if(!python)throw new Error('Set SCRAMJET_DIAGNOSTIC_PYTHON to the tested Playwright Python executable');
async function run(label,exe,args,cwd=root) {
  const started=performance.now();
  const result=spawnSync(exe,args,{cwd,env,encoding:'utf8',windowsHide:true,timeout:600000,maxBuffer:16*1024*1024});
  rows.push({label,executable:exe,args,cwd,exit_code:result.status,elapsed_ms:Math.round(performance.now()-started),
    stdout:result.stdout,stderr:result.stderr,error:result.error?.message});
  await writeFile(join(out,'regression-commands.json'),JSON.stringify({utc:new Date().toISOString(),node:process.version,
    firefox_content_sandbox_workaround:env.SCRAMJET_DIAGNOSTIC_FIREFOX_CONTENT_WORKAROUND==='1',rows},null,2));
  console.log(label,result.status===0?'PASS':'FAIL');
}
await run('runtime assets',process.execPath,['scripts/check-runtime.mjs']);
await run('JavaScript syntax',process.execPath,['scripts/check-syntax.mjs']);
await run('full Node regression suite',process.execPath,['--test','test/*.test.mjs']);
await run('real Wisp greeting and Origin policy',process.execPath,['scripts/check-wisp.mjs']);
for(const script of ['test-duckduckgo-series.py','test-shell-browser.py','test-diagnostic-browser.py','browser-regression-probe.py']) {
  await run(script,python,[resolve('scripts',script)],scratch);
}
for(const file of ['navigation-guard-regression.json','browser-regression.json']) {
  try {await copyFile(join(scratch,'diagnostics',file),join(out,file));}
  catch(error){if(error.code!=='ENOENT')throw error;}
}
if(rows.some(row=>row.exit_code!==0))process.exitCode=1;
