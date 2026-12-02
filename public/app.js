import { launchDestination, resolveAddress } from './navigation.js';

const form = document.querySelector('#address-form');
const address = document.querySelector('#address');
const go = document.querySelector('#go');
const status = document.querySelector('#status');
const welcome = document.querySelector('#welcome');
const iframe = document.querySelector('#proxy-frame');
let frame;
let navigationTimer;
let navigating = false;

function say(message, error = false) {
  status.textContent = message;
  status.dataset.error = String(error);
}
function withTimeout(promise, message, ms = 30000) {
  let timer;
  return Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(message)), ms); })]).finally(() => clearTimeout(timer));
}
function loadScript(src) {
  return withTimeout(new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = src;
    script.onload = resolve;
    script.onerror = () => reject(new Error(`Unable to load ${src}`));
    document.head.append(script);
  }), `Timed out loading ${src}`);
}
async function activeWorker() {
  if (!isSecureContext || !navigator.serviceWorker) throw new Error('Service workers require HTTPS or localhost.');
  if (!crossOriginIsolated) throw new Error('Cross-origin isolation is unavailable. Check the COOP and COEP response headers.');
  const sw = navigator.serviceWorker;
  await withTimeout(sw.register('/sw.js', { scope: '/', type: 'classic', updateViaCache: 'none' }), 'Service worker registration timed out.');
  await withTimeout(sw.ready, 'Service worker did not activate.');
  if (sw.controller) return sw.controller;
  let onChange;
  try {
    return await withTimeout(new Promise(resolve => {
      onChange = () => { if (sw.controller) resolve(sw.controller); };
      sw.addEventListener('controllerchange', onChange);
      onChange();
    }), 'Service worker did not take control. Reload this page.');
  } finally { if (onChange) sw.removeEventListener('controllerchange', onChange); }
}
function navigate(url) {
  if (!frame) throw new Error('Proxy is not ready. Reload the page.');
  clearTimeout(navigationTimer);
  address.value = url;
  say('Opening website...');
  frame.go(url);
  welcome.hidden = true;
  iframe.hidden = false;
  navigating = true;
  navigationTimer = setTimeout(() => say('Still loading. The destination or tunnel may be unavailable; try again or reset.', true), 30000);
}
iframe.addEventListener('load', () => {
  if (!navigating) return;
  clearTimeout(navigationTimer);
  navigating = false;
  // An iframe load event is not proof the target application initialized successfully.
  try {
    if (!iframe.contentDocument) { say('Frame could not be read. Check the browser console and Wisp connection.', true); return; }
  } catch { say('Frame could not be read. Check the browser console and Wisp connection.', true); return; }
  say('Frame load finished. If the website is blank or displays an error, check the console.');
});
form.addEventListener('submit', event => {
  event.preventDefault();
  try { navigate(resolveAddress(address.value)); }
  catch (error) { say(error.message, true); }
});
async function boot() {
  let destination;
  let launchError;
  try { destination = launchDestination(location.search); }
  catch (error) { launchError = error.message; }
  // Download independent dependencies concurrently; core must execute before controller.
  const [serviceworker, , { default: LibcurlClient }] = await Promise.all([
    activeWorker(),
    loadScript('/scram/scramjet.js').then(() => loadScript('/controller/controller.api.js')),
    withTimeout(import('/libcurl/index.mjs'), 'Transport module did not load.'),
  ]);
  const { Controller } = window.$scramjetController;
  const wisp = new URL('/wisp/', location.href);
  wisp.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const controller = new Controller({
    serviceworker,
    transport: new LibcurlClient({ wisp: wisp.href }),
    config: {
      scramjetPath: '/scram/scramjet.js',
      wasmPath: '/scram/scramjet.wasm',
      injectPath: '/controller/controller.inject.js',
    },
  });
  await withTimeout(controller.wait(), 'Scramjet initialization timed out. Reload and check the console.');
  frame = controller.createFrame(iframe);
  go.disabled = false;
  if (launchError) say(launchError, true);
  else if (destination) navigate(destination);
  else say('Ready');
}
boot().catch(error => { console.error('Proxy initialization failed:', error); say(`Proxy initialization failed: ${error.message}`, true); });
