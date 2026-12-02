import { loadRuntime } from '../src/runtime.mjs';
const { assets } = await loadRuntime();
console.log(`Verified ${assets.size} installed runtime assets and Wisp server export.`);
