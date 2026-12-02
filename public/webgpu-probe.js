// Native WebGPU compute and readback, shared by the window and dedicated worker.
export async function probe(canvas) {
  if (!globalThis.isSecureContext) throw new Error('Not a secure context');
  if (!navigator.gpu) throw new Error('navigator.gpu unavailable');
  const adapter = await navigator.gpu.requestAdapter();
  if (!adapter) throw new Error('No WebGPU adapter available');
  const device = await adapter.requestDevice();
  let output, readback, mapped = false;
  device.pushErrorScope('validation');
  try {
    output = device.createBuffer({size: 4, usage: GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_SRC});
    readback = device.createBuffer({size: 4, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ});
    const module = device.createShaderModule({code: '@group(0) @binding(0) var<storage, read_write> out: array<u32>; @compute @workgroup_size(1) fn main() { out[0] = 42u; }'});
    const pipeline = await device.createComputePipelineAsync({layout: 'auto', compute: {module, entryPoint: 'main'}});
    const group = device.createBindGroup({layout: pipeline.getBindGroupLayout(0), entries: [{binding: 0, resource: {buffer: output}}]});
    const encoder = device.createCommandEncoder();
    const pass = encoder.beginComputePass();
    pass.setPipeline(pipeline); pass.setBindGroup(0, group); pass.dispatchWorkgroups(1); pass.end();
    encoder.copyBufferToBuffer(output, 0, readback, 0, 4);
    if (canvas) {
      const context = canvas.getContext('webgpu');
      if (!context) throw new Error('WebGPU canvas context unavailable');
      context.configure({device, format: navigator.gpu.getPreferredCanvasFormat()});
      const render = encoder.beginRenderPass({colorAttachments: [{view: context.getCurrentTexture().createView(), loadOp: 'clear', storeOp: 'store', clearValue: {r: 0, g: 0.7, b: 0.2, a: 1}}]});
      render.end();
    }
    device.queue.submit([encoder.finish()]);
    await readback.mapAsync(GPUMapMode.READ); mapped = true;
    const value = new Uint32Array(readback.getMappedRange())[0];
    if (value !== 42) throw new Error(`Wrong GPU result: ${value}`);
    const validation = await device.popErrorScope();
    if (validation) throw new Error(validation.message);
    return {value, canvas: Boolean(canvas), isolated: globalThis.crossOriginIsolated, fallback: adapter.info?.isFallbackAdapter ?? null};
  } finally {
    if (mapped) readback.unmap();
    output?.destroy(); readback?.destroy();
    // Allow canvas presentation before destroying the device on a window.
    if (!canvas) device.destroy();
  }
}
