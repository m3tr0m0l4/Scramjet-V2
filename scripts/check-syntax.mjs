import {readdir} from 'node:fs/promises';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
async function walk(dir) {
  for (const entry of await readdir(dir,{withFileTypes:true})) {
    const path=join(dir,entry.name);
    if(entry.isDirectory()) await walk(path);
    else if(/\.(?:m?js)$/.test(entry.name)){
      const result=spawnSync(process.execPath,['--check',path],{stdio:'inherit'});
      if(result.error || result.status!==0) throw result.error || Error('Syntax check failed: '+path);
    }
  }
}
for(const dir of ['src','public','scripts','test']) await walk(dir);
console.log('All repository JavaScript syntax checks passed');
