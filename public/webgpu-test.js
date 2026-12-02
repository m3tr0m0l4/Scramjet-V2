import { probe } from './webgpu-probe.js';
const result = document.querySelector('#result');
const details = document.querySelector('#details');
const report = {};
function deadline(promise, label, ms = 30000) {
  let timer;
  return Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(label + ' timed out')), ms); })]).finally(() => clearTimeout(timer));
}
async function workerProbe() {
  const worker = new Worker(new URL('./webgpu-worker.js', import.meta.url), {type: 'module'});
  try {
    return await deadline(new Promise((resolve, reject) => {
      worker.onmessage = ({data}) => data.ok ? resolve(data.result) : reject(new Error(data.error));
      worker.onerror = event => reject(new Error(event.message || 'Worker failed'));
    }), 'Worker WebGPU');
  } finally { worker.terminate(); }
}
try { report.window = await deadline(probe(document.querySelector('canvas')), 'Window WebGPU'); }
catch (error) { report.window = {error: String(error)}; }
try { report.worker = await workerProbe(); }
catch (error) { report.worker = {error: String(error)}; }
const ok = report.window.value === 42 && report.window.canvas && report.worker.value === 42;
result.textContent = ok ? 'WEBGPU_PASS' : 'WEBGPU_FAIL';
details.textContent = JSON.stringify(report, null, 2);
