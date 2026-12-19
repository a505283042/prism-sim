'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { Host } = require('../src/host');
const { createCanvas } = require('../src/graphics');
const MAGIC = 0x47465231;
const WIDTH = 460;
const HEIGHT = 460;
const FRAME_BYTES = WIDTH * HEIGHT * 4;

function makeHost(options = {}) {
  const host = new Host(
    {
      manifest: {
        id: 'test.s31-native-memory',
        permissions: [],
        memory: { heap: 600000 }
      },
      assets: new Map()
    },
    { profile: 'fakepod-s31', ...options }
  );
  host.memory = new WebAssembly.Memory({ initial: 10 });
  host.heap = 600000;
  const handle = host.add(
    'surface',
    {
      w: WIDTH,
      h: HEIGHT,
      ptr: 8192,
      flags: 0,
      canvas: createCanvas(WIDTH, HEIGHT)
    },
    0x02000000
  );
  const api = host.imports();
  function control(action, id = 0) {
    [24, 1, action, id, 0, 0].forEach((value, index) =>
      host.u32(64 + index * 4, value)
    );
    return api.aster_gfx_exec(handle, 0, -1, 64, 24, MAGIC, 1, 0, 0);
  }
  function commit() {
    assert.equal(control(1), 0);
    const id = host.gfxFrame.id;
    // The first batch initializes a canvas transaction with a full clear.
    [0, 0x001f, 0, 0, 0, 0].forEach((value, index) =>
      host.u32(256 + index * 4, value)
    );
    assert.equal(api.aster_gfx_exec(handle, 256, 1, 0, 0, id, MAGIC, 0, 0), 1);
    assert.equal(control(2, id), 0);
  }
  function cancel() {
    assert.equal(control(1), 0);
    assert.equal(control(3, host.gfxFrame.id), 0);
  }
  return { host, control, commit, cancel };
}

function memorySnapshot() {
  const { rss, heapUsed, external, arrayBuffers } = process.memoryUsage();
  return { rss, heapUsed, external, arrayBuffers };
}

async function drainEventLoop(rounds = 2) {
  for (let i = 0; i < rounds; i++) {
    await new Promise(resolve => setImmediate(resolve));
    if (typeof global.gc === 'function') global.gc();
    await new Promise(resolve => setImmediate(resolve));
  }
}

test('S31 native Canvas memory stress keeps transaction accounting bounded over repeated lifecycle cycles', async t => {
  const fixture = makeHost();
  const { host } = fixture;
  const before = memorySnapshot();

  // Warm up native allocations and the Canvas implementation before sampling.
  let eventLoopYields = 0;
  for (let i = 0; i < 10; i++) {
    fixture.cancel();
    fixture.commit();
    await drainEventLoop(1);
    eventLoopYields++;
  }
  await drainEventLoop(3);
  eventLoopYields += 3;
  const afterWarmup = memorySnapshot();

  // Repeatedly allocate and discard private drafts, then replace the committed
  // surface. This exercises both cancellation and ownership transfer.
  for (let i = 0; i < 120; i++) {
    fixture.cancel();
    if ((i + 1) % 5 === 0) {
      await drainEventLoop(1);
      eventLoopYields++;
    }
  }
  for (let i = 0; i < 60; i++) {
    fixture.commit();
    if ((i + 1) % 5 === 0) {
      await drainEventLoop(1);
      eventLoopYields++;
    }
  }

  assert.equal(host.metrics.gfxFrameAllocations, 200);
  assert.equal(host.metrics.gfxFrameReleases, 200);
  assert.equal(host.metrics.gfxFrameActiveBytes, 0);
  assert.equal(host.metrics.gfxFramePeakBytes, FRAME_BYTES);
  assert.equal(host.gfxFrame, null);

  await drainEventLoop(8);
  eventLoopYields += 8;
  const afterStress = memorySnapshot();
  for (const sample of [before, afterWarmup, afterStress]) {
    for (const value of Object.values(sample)) {
      assert.ok(Number.isFinite(value) && value >= 0);
    }
  }

  // RSS/native allocators may retain freed arenas, so this test records their
  // behavior rather than asserting that RSS must immediately fall after GC.
  t.diagnostic(JSON.stringify({
    memory: { before, afterWarmup, afterStress },
    gcAvailable: typeof global.gc === 'function',
    eventLoopYields,
    cycles: 200,
    frameBytes: FRAME_BYTES
  }));
  assert.equal(host.metrics.gfxFrameActiveBytes, 0);
  host.stop();
  host.screen = null;
  await drainEventLoop(3);
});

test('S31 recovers after a native Canvas allocation failure', () => {
  let failNext = true;
  const fixture = makeHost({
    gfxCanvasFactory(width, height) {
      if (failNext) {
        failNext = false;
        throw new Error('injected one-shot native allocation failure');
      }
      return createCanvas(width, height);
    }
  });
  const { host } = fixture;

  assert.equal(fixture.control(1), -2);
  assert.equal(host.gfxFrame, undefined);
  assert.equal(host.metrics.gfxFrameActiveBytes, 0);
  assert.equal(host.metrics.gfxFrameAllocations, 0);

  fixture.cancel();
  assert.equal(host.metrics.gfxFrameActiveBytes, 0);
  assert.equal(host.metrics.gfxFrameAllocations, 1);
  assert.equal(host.metrics.gfxFrameReleases, 1);
  assert.equal(host.metrics.gfxFramePeakBytes, FRAME_BYTES);
  host.stop();
});
