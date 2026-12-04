import { createApp, parsePort } from './server.mjs';
import { loadRuntime } from './runtime.mjs';

try {
  const runtime = await loadRuntime();
  const server = createApp({ ...runtime, publicOrigin: process.env.PUBLIC_ORIGIN, maxConnections: Number(process.env.MAX_WISP_CONNECTIONS ?? 100) });
  const port = parsePort(process.env.PORT);
  await server.readyAssets();
  server.on('error', error => { console.error(error); process.exitCode = 1; });
  server.listen(port, '0.0.0.0', () => console.log(`Scramjet 2.1.0 listening on ${port}`));
  let stopping = false;
  const shutdown = () => {
    if (stopping) return;
    stopping = true;
    server.closeTunnels();
    server.close(() => process.exit(0));
    server.closeIdleConnections();
    setTimeout(() => process.exit(1), 5000).unref();
  };
  process.once('SIGTERM', shutdown);
  process.once('SIGINT', shutdown);
} catch (error) {
  console.error('Startup failed:', error);
  process.exitCode = 1;
}
