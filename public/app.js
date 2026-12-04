import { launchDestination, resolveAddress } from './navigation.js';

const form = document.querySelector('#address-form');
const address = document.querySelector('#address');
const go = document.querySelector('#go');
const status = document.querySelector('#status');
const welcome = document.querySelector('#welcome');
const iframe = document.querySelector('#proxy-frame');
let frame;
let controller;
let lastRebind = -Infinity;
const searchEngine = document.querySelector('#search-engine');
let navigationTimer;
let navigationStarted = null;
let previousDocument = null;
let navigationGeneration = 0;
const loadTime = document.querySelector('#load-time');
const menuToggle = document.querySelector('#menu-toggle');
const fullscreenToggle = document.querySelector('#fullscreen-toggle');

function setMenuHidden(hidden) {
  document.body.classList.toggle('menu-hidden', hidden);
  menuToggle.setAttribute('aria-pressed', String(hidden));
  menuToggle.title = hidden ? 'Show menu bar' : 'Hide menu bar';
}
menuToggle.addEventListener('click', () => {
  setMenuHidden(!document.body.classList.contains('menu-hidden'));
});

function syncFullscreen() {
  const active = Boolean(document.fullscreenElement);
  fullscreenToggle.setAttribute('aria-pressed', String(active));
  fullscreenToggle.title = active ? 'Exit fullscreen' : 'Enter fullscreen';
}
const fullscreenSupported = Boolean(document.fullscreenEnabled &&
  document.documentElement.requestFullscreen && document.exitFullscreen);
fullscreenToggle.disabled = !fullscreenSupported;
if (!fullscreenSupported) fullscreenToggle.title = 'Fullscreen unavailable in this browser';
else {
  document.addEventListener('fullscreenchange', syncFullscreen);
  fullscreenToggle.addEventListener('click', async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch (error) {
      console.warn('Fullscreen request failed:', error);
      // Reveal the status row so a denied request is not a silent failure.
      setMenuHidden(false);
      say('Fullscreen unavailable. Check your browser permissions.', true);
    } finally {
      syncFullscreen();
    }
  });
}


function showTime(message, error = false) {
  loadTime.textContent = message;
  loadTime.dataset.error = String(error);
}
function failNavigation(message) {
  clearTimeout(navigationTimer);
  navigationStarted = null;
  showTime('failed', true);
  say(message, true);
}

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
// Controller 0.1.0 retains the original ServiceWorker object and has a
// five-second revive guard. Rebind only when the browser changes controller
// or the worker reports that our exact session is missing.
function rebindWorker(worker, force=false) {
  if (!controller || !worker || worker.state === 'redundant') return;
  const replaced = controller.serviceWorkerController !== worker;
  if (!replaced && (!force || performance.now()-lastRebind<750)) return;
  if (typeof controller.setupMessagePort !== 'function') {
    failNavigation('Proxy session expired. Reset the proxy and try again.');
    return;
  }
  try {
    controller.serviceWorkerController = worker;
    controller.guardServiceWorkerRevive = true;
    controller.setupMessagePort();
    lastRebind = performance.now();
  } catch (error) {
    console.error('Unable to recover proxy session:',error);
    failNavigation('Proxy session expired. Reset the proxy and try again.');
  }
}
function installWorkerRecovery() {
  const sw=navigator.serviceWorker;
  sw.addEventListener('controllerchange',()=>rebindWorker(sw.controller));
  sw.addEventListener('message',event=>{
    if (event.source !== sw.controller || event.data?.type !== 'scramjet-session-recover'
        || event.data.prefix !== controller?.prefix) return;
    rebindWorker(sw.controller,true);
  });
  rebindWorker(sw.controller);
}
function navigate(url, started = performance.now()) {
  if (!frame) throw new Error('Proxy is not ready. Reload the page.');
  clearTimeout(navigationTimer);
  address.value = url;
  try { previousDocument = iframe.contentDocument; } catch { previousDocument = null; }
  navigationStarted = started;
  const generation = ++navigationGeneration;
  showTime('loading...');
  say('Opening website...');
  try {
    frame.go(url);
  } catch (error) {
    failNavigation(error.message);
    return;
  }
  welcome.hidden = true;
  iframe.hidden = false;
  navigationTimer = setTimeout(() => {
    if (generation !== navigationGeneration || navigationStarted === null) return;
    showTime(Math.round(performance.now() - navigationStarted) + ' ms (still loading)', true);
    say('Still loading. The destination or tunnel may be unavailable; try again or reset.', true);
  }, 30000);
}
iframe.addEventListener('load', () => {
  if (iframe.hidden) return;
  let doc, timing, origin;
  try {
    doc = iframe.contentDocument;
    if (doc && (doc.URL === 'about:blank' || doc === previousDocument)) return;
    if (!doc) { failNavigation('Frame could not be read. Check the browser console and Wisp connection.'); return; }
    // Detect HTTP errors when Chromium exposes Navigation Timing responseStatus.
    timing = iframe.contentWindow.performance.getEntriesByType('navigation')[0];
    origin = iframe.contentWindow.performance.timeOrigin;
  } catch {
    failNavigation('Frame could not be read. Check the browser console and Wisp connection.');
    return;
  }
  previousDocument = doc;
  clearTimeout(navigationTimer);
  const started = navigationStarted;
  navigationStarted = null;
  // Avoid flattening the complete DOM on every navigation just to detect a
  // plain-text proxy error. Restrict the fallback scan to plain-text documents.
  const plainText = doc.contentType === 'text/plain' ? doc.body?.textContent ?? '' : '';
  const sessionError = plainText.startsWith('Proxy session unavailable.');
  const plainError = plainText.startsWith('Internal Service Worker Error:') || sessionError;
  if (timing?.responseStatus >= 400 || plainError) {
    showTime('failed', true);
    const code = timing?.responseStatus;
    say(sessionError ? 'Proxy session unavailable. Reset the proxy and try again.' :
      code >= 400 ? `Website request returned HTTP ${code}.` : 'Website returned an error. Check the page or console.', true);
    return;
  }
  // Use the parent clock for submitted URLs, and the frame clock for document
  // navigations initiated by links inside the proxied page.
  const elapsed = started !== null ? performance.now() - started :
    (Number.isFinite(origin) ? performance.timeOrigin + performance.now() - origin : NaN);
  showTime(Number.isFinite(elapsed) && elapsed >= 0 ? Math.round(elapsed) + ' ms' : 'unavailable');
  say('Frame load finished. If the website is blank or displays an error, check the console.');
});
form.addEventListener('submit', event => {
  event.preventDefault();
  try { navigate(resolveAddress(address.value, searchEngine.value)); }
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
  controller = new Controller({
    serviceworker,
    transport: new LibcurlClient({ wisp: wisp.href }),
    config: {
      scramjetPath: '/scram/scramjet.js',
      wasmPath: '/scram/scramjet.wasm',
      injectPath: '/controller/controller.inject.js',
    },
  });
  installWorkerRecovery();
  await withTimeout(controller.wait(), 'Scramjet initialization timed out. Reload and check the console.');
  frame = controller.createFrame(iframe);
  go.disabled = false;
  if (launchError) say(launchError, true);
  else if (destination) navigate(destination, 0);
  else say('Ready');
}
boot().catch(error => { console.error('Proxy initialization failed:', error); showTime('failed', true); say(`Proxy initialization failed: ${error.message}`, true); });
