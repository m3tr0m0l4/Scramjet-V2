import { probe } from './webgpu-probe.js';
try { postMessage({ok: true, result: await probe()}); }
catch (error) { postMessage({ok: false, error: String(error)}); }
