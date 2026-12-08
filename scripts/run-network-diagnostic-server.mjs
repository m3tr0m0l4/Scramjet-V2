// Capture application stdout/stderr as local diagnostic evidence.
import { spawn } from 'node:child_process';
import { createWriteStream } from 'node:fs';
const file=process.argv[2] ?? 'diagnostics/network-root-cause/managed-server.log';
const stream=createWriteStream(file,{flags:'a'});
const child=spawn(process.execPath,['src/index.mjs'],{stdio:['ignore','pipe','pipe'],windowsHide:true,env:process.env});
child.stdout.pipe(stream,{end:false});child.stderr.pipe(stream,{end:false});
child.stdout.pipe(process.stdout);child.stderr.pipe(process.stderr);
child.once('exit',code=>{stream.end();process.exitCode=code ?? 1;});
process.once('SIGINT',()=>child.kill('SIGINT'));
process.once('SIGTERM',()=>child.kill('SIGTERM'));
