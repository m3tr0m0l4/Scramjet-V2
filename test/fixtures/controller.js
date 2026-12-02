// Test double for application wiring, not for rewriting or network transport.
self.$scramjetController = {
  Controller: class {
    constructor(options) {
      if (!options.serviceworker || options.transport.wisp !== `ws://${location.host}/wisp/`) throw new Error('Invalid wiring');
    }
    async wait() {}
    createFrame(element) {
      return { go(url) { element.src = '/~/sj/test/' + encodeURIComponent(url); } };
    }
  }
};
