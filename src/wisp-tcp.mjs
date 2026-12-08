import net from 'node:net';

const failure=(code,message)=>Object.assign(new Error(message),{code});

// Wisp's socket adapter interface. Keep the same vetted, cached DNS address;
// never retry another destination or replay application bytes.
export function createTcpSocketClass({lookup,isAddressAllowed,log=()=>{},Socket=net.Socket,timeoutMs=10000,onCreate=()=>{},onDispose=()=>{}}) {
  if(typeof lookup!=='function' || typeof isAddressAllowed!=='function') throw new TypeError('DNS and address policy are required');
  if(!Number.isInteger(timeoutMs) || timeoutMs<10 || timeoutMs>60000) throw new RangeError('Invalid TCP connection deadline');
  let nextId=0;
  return class ManagedTCPSocket {
    constructor(hostname,port) {
      this.hostname=hostname; this.port=port; this.id=++nextId;
      this.socket=null; this.connected=false; this.cancelled=false; this.readEnded=false;
      this.queue=[]; this.readers=[]; this.writes=new Set(); this.paused=false;
      this.sent=0; this.received=0; this.maxQueue=128; this.started=performance.now();
      this.emit('stream.created'); onCreate(this);
    }
    emit(event,extra={}) {
      log({event,socket_id:this.id,hostname:/^[a-z0-9._:-]{1,253}$/i.test(this.hostname)?this.hostname:'<invalid-hostname>',
        port:this.port,elapsed_ms:Math.round(performance.now()-this.started),...extra});
    }
    connect() {
      if(this.cancelled) return Promise.reject(failure('ECANCELED','Wisp stream already closed'));
      if(this.connecting) return this.connecting;
      this.connecting=new Promise((resolve,reject)=>{
        let settled=false,phase='dns';
        const finish=error=>{
          if(settled) return;
          settled=true; clearTimeout(timer); this.rejectConnect=null;
          if(error) {this.emit('connect.failed',{phase,code:error.code ?? 'EUNKNOWN'}); reject(error);}
          else resolve();
        };
        this.rejectConnect=finish;
        const timer=setTimeout(()=>{
          const error=failure('ETIMEDOUT','Wisp '+phase+' connection deadline exceeded');
          finish(error); this.terminate(error,true);
        },timeoutMs);
        Promise.resolve().then(async()=>{
          if(this.cancelled) return;
          if(net.isIP(this.hostname) || ![80,443].includes(this.port)) throw failure('EACCES','Destination policy rejected stream');
          this.emit('dns.start');
          const address=await lookup(this.hostname);
          if(this.cancelled) return;
          if(!net.isIP(address) || !isAddressAllowed(address)) throw failure('EACCES','Resolved address rejected by destination policy');
          this.emit('dns.complete',{address,family:net.isIP(address)});
          phase='tcp';
          const socket=this.socket=new Socket();
          socket.setNoDelay(true);
          socket.once('connect',()=>{
            if(this.cancelled) {socket.destroy();return;}
            this.connected=true; this.emit('tcp.connected',{address,family:net.isIP(address)}); finish();
          });
          socket.on('data',data=>{
            if(this.cancelled || this.readEnded) return;
            if(this.received===0) this.emit('tcp.first_receive',{bytes:data.length});
            this.received+=data.length;
            if(this.readers.length) this.readers.shift()(data); else this.queue.push(data);
            this.pause();
          });
          socket.on('error',error=>{
            this.emit('tcp.error',{code:error.code ?? 'EUNKNOWN'});
            finish(error); this.terminate(error,false);
          });
          socket.once('end',()=>this.endReadable());
          socket.once('close',hadError=>{
            if(!this.connected) finish(failure('ECONNRESET','TCP closed before connection completed'));
            if(this.socket===socket) this.socket=null;
            this.endReadable(); this.rejectWrites(failure('EPIPE','TCP connection closed'));
            this.emit('tcp.closed',{had_error:hadError,sent_bytes:this.sent,received_bytes:this.received,queued_chunks:this.queue.length});
          });
          this.emit('tcp.connecting',{address,family:net.isIP(address)});
          socket.connect({host:address,port:this.port,family:net.isIP(address)});
        }).catch(error=>{finish(error);this.terminate(error,true);});
      });
      return this.connecting;
    }
    endReadable() {
      this.readEnded=true;
      // EOF must drain buffered data before returning null. Upstream's queue
      // close discards those bytes and a subsequent get can wait forever.
      if(!this.queue.length) while(this.readers.length) this.readers.shift()(null);
    }
    async recv() {
      if(this.queue.length) {const data=this.queue.shift();this.resume();return data;}
      if(this.readEnded || this.cancelled) return null;
      return new Promise(resolve=>this.readers.push(resolve));
    }
    async send(data) {
      if(this.cancelled || !this.socket || !this.connected || this.socket.destroyed) throw failure('EPIPE','TCP connection is not writable');
      const socket=this.socket;
      await new Promise((resolve,reject)=>{
        const pending={reject}; this.writes.add(pending);
        try {
          socket.write(data,error=>{
            if(!this.writes.delete(pending)) return;
            if(error) {reject(error);return;}
            if(this.sent===0) this.emit('tcp.first_send',{bytes:data.length});
            this.sent+=data.length; resolve();
          });
        } catch(error) {this.writes.delete(pending);reject(error);}
      });
    }
    rejectWrites(error) {for(const pending of this.writes) pending.reject(error);this.writes.clear();}
    terminate(error,discard) {
      this.cancelled=true;
      this.rejectConnect?.(error);
      this.rejectWrites(error);
      if(discard) this.queue=[];
      this.endReadable();
      this.socket?.destroy(); this.socket=null;
      if(!this.disposed) {this.disposed=true;onDispose(this);}
    }
    async close() {
      if(this.cancelled) return;
      this.emit('stream.cancel_or_close',{connected:this.connected,sent_bytes:this.sent,received_bytes:this.received});
      this.terminate(failure('ECANCELED','Wisp stream closed'),true);
    }
    pause() {
      if(this.socket && !this.paused && this.queue.length>=this.maxQueue) {this.socket.pause();this.paused=true;}
    }
    resume() {
      if(this.socket && this.paused && this.queue.length<this.maxQueue) {this.socket.resume();this.paused=false;}
    }
  };
}

export function createDnsLookup({lookup,log=()=>{},timeoutMs=5000}) {
  return async hostname=>{
    const started=performance.now();
    const host=/^[a-z0-9._-]{1,253}$/i.test(hostname)?hostname:'<invalid-hostname>';
    log({event:'dns.system.start',hostname:host});
    let timer;
    try {
      const result=await Promise.race([lookup(hostname,{order:'ipv4first'}),new Promise((_,reject)=>{
        timer=setTimeout(()=>reject(failure('ETIMEDOUT','System DNS deadline exceeded')),timeoutMs);
      })]);
      log({event:'dns.system.complete',hostname:host,address:result.address,family:result.family,elapsed_ms:Math.round(performance.now()-started)});
      return result.address;
    } catch(error) {
      log({event:'dns.system.failed',hostname:host,code:error.code ?? 'EUNKNOWN',elapsed_ms:Math.round(performance.now()-started)});
      throw error;
    } finally {clearTimeout(timer);}
  };
}
