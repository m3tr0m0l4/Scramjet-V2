// Run on the affected server. No configuration changes, HTTP searches or TLS bypass.
import dns from 'node:dns/promises';
import net from 'node:net';
import tls from 'node:tls';
const {is_ip_blocked}=await import(new URL('../server/filter.mjs',import.meta.resolve('@mercuryworkshop/wisp-js/server')));
const report={utc:new Date().toISOString(),node:process.version,platform:process.platform,results:[]};
const errorInfo=error=>({code:error.code ?? error.name,message:error.message});
async function bounded(task,ms,phase) {
  let timer;
  try {return await Promise.race([task,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Object.assign(new Error(phase+' deadline exceeded'),{code:'ETIMEDOUT',phase})),ms);})]);}
  finally {clearTimeout(timer);}
}
async function attempt(host,addresses,mode) {
  const started=performance.now();
  const row={host,mode};
  let socket;
  try {
    if(mode==='wisp_first_address') {
      row.selected=addresses[0];
      socket=net.connect({host:addresses[0].address,port:443});
      await bounded(new Promise((resolve,reject)=>{socket.once('connect',resolve);socket.once('error',reject);}),5000,'tcp');
      row.tcp_connected_ms=Math.round(performance.now()-started);
      socket=tls.connect({socket,servername:host,rejectUnauthorized:true});
    } else {
      socket=tls.connect({host,port:443,servername:host,rejectUnauthorized:true,autoSelectFamily:true,
        lookup(_host,options,callback) {if(options.all) callback(null,addresses); else callback(null,addresses[0].address,addresses[0].family);}});
      socket.on('connect',()=>{row.tcp_connected_ms=Math.round(performance.now()-started);});
    }
    await bounded(new Promise((resolve,reject)=>{socket.once('secureConnect',resolve);socket.once('error',reject);}),7000,'tls');
    row.authorized=socket.authorized;
    row.remote_address=socket.remoteAddress;
    row.tls=socket.getProtocol();
    row.status='PASS';
  } catch(error) {row.status='FAIL';row.error=errorInfo(error);}
  finally {socket?.destroy();row.elapsed_ms=Math.round(performance.now()-started);}
  return row;
}
for(const host of ['duckduckgo.com','www.iana.org']) {
  for(let repeat=1;repeat<=2;repeat++) {
    const record={host,repeat};
    const started=performance.now();
    try {
      record.addresses=await bounded(dns.lookup(host,{all:true,order:'ipv4first'}),5000,'dns');
      record.dns_ms=Math.round(performance.now()-started);
      if(!record.addresses.length || record.addresses.some(({address})=>is_ip_blocked(address))) throw Object.assign(new Error('DNS address set rejected by existing Wisp private/loopback policy'),{code:'EACCES'});
      record.attempts=[];
      for(const mode of ['wisp_first_address','native_address_selection']) record.attempts.push(await attempt(host,record.addresses,mode));
    } catch(error) {record.error=errorInfo(error);}
    report.results.push(record);
    console.error(JSON.stringify({event:'server_network_probe',...record}));
  }
}
console.log(JSON.stringify(report,null,2));
