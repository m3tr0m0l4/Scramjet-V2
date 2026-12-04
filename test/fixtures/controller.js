// Test double with actual worker registration state, no real transport.
self.$scramjetController = {
  Controller: class {
    constructor(options) {
      if (!options.serviceworker || options.transport.wisp !== 'ws://'+location.host+'/wisp/') throw new Error('Invalid wiring');
      this.serviceWorkerController=options.serviceworker;
      this.prefix='/~/sj/test/';
      this.setupMessagePort();
    }
    setupMessagePort() {
      this.serviceWorkerController.postMessage({type:'fixture-register',prefix:this.prefix});
    }
    async wait() {
      const deadline=Date.now()+3000;
      while(Date.now()<deadline){
        const worker=navigator.serviceWorker.controller;
        const channel=new MessageChannel();
        const ready=new Promise(resolve=>{
          const timer=setTimeout(()=>{channel.port1.close();resolve(false)},250);
          channel.port1.onmessage=e=>{clearTimeout(timer);channel.port1.close();resolve(e.data===true)};
        });
        worker.postMessage({type:'fixture-check'},[channel.port2]);
        if(await ready)return;
      }
      throw new Error('Fixture registration timed out');
    }
    createFrame(element) {
      return { go(url) { element.src = '/~/sj/test/' + encodeURIComponent(url); } };
    }
  }
};
