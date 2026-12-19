'use strict';

const assert = require('node:assert/strict');
const { Host } = require('../src/host');
const { createCanvas } = require('../src/graphics');

const WIDTH = 460;
const HEIGHT = 460;
const CYCLES_PER_SURFACE = 500;
const FRAME_BYTES = WIDTH * HEIGHT * 4;
const RGB565_BYTES = WIDTH * HEIGHT * 2;
const FRAME_MAGIC = 0x47465231;
const records = [];
const finalized = Object.create(null);
const registry = new FinalizationRegistry(({ mode, role, kind }) => {
  const key = mode + ':' + role + ':' + kind;
  finalized[key] = (finalized[key] || 0) + 1;
});

function memorySnapshot() {
  const { rss, heapUsed, external, arrayBuffers } = process.memoryUsage();
  return { rss, heapUsed, external, arrayBuffers };
}

function trackedCanvasFactory(mode, width, height, role = 'gfx-frame') {
  const canvas = createCanvas(width, height);
  const context = canvas.getContext('2d');
  const record = {
    mode,
    role,
    width,
    height,
    canvas: new WeakRef(canvas),
    context: new WeakRef(context)
  };
  records.push(record);
  registry.register(canvas, { mode, role, kind: 'canvas' });
  registry.register(context, { mode, role, kind: 'context' });
  return canvas;
}

async function collect(rounds = 1) {
  for (let i = 0; i < rounds; i++) {
    await new Promise(resolve => setImmediate(resolve));
    global.gc();
    await new Promise(resolve => setImmediate(resolve));
  }
}

function makeHost(mode) {
  const host = new Host(
    {
      manifest: {
        id: 'test.s31-acceptance.' + mode,
        permissions: [],
        memory: { heap: 2 * 1024 * 1024, max: 4 * 1024 * 1024 }
      },
      assets: new Map()
    },
    {
      profile: 'fakepod-s31',
      canvasFactory: (width, height, role) => trackedCanvasFactory(mode, width, height, role),
      gfxCanvasFactory: (width, height) => trackedCanvasFactory(mode, width, height, 'gfx-frame'),
      send: () => {}
    }
  );

  // A 2 MiB guest memory keeps the 460x460 RGB565 surface allocation in
  // bounds without growing linear memory during the acceptance run.
  host.memory = new WebAssembly.Memory({ initial: 32 });
  host.heap = 600000;
  const api = host.imports();
  const flags = mode === 'panel-no-copy' ? 1 : 0;
  const descriptor = 64;
  const output = 128;
  [24, 1, WIDTH, HEIGHT, 0x1002, flags].forEach((value, index) =>
    host.u32(descriptor + index * 4, value)
  );
  assert.equal(api.aster_surface_create(descriptor, 24, output), 0, mode + ': surface create');
  const handle = host.u32(output);
  const surface = host.handles.get(handle);
  assert.ok(surface, mode + ': surface handle missing');

  const bufferInfo = 256;
  host.u32(bufferInfo, 32);
  host.u32(bufferInfo + 4, 1);
  assert.equal(api.aster_surface_acquire(handle, bufferInfo, 32), 0, mode + ': surface acquire');
  const info = {
    ptr: host.u32(bufferInfo + 8),
    width: host.u32(bufferInfo + 12),
    height: host.u32(bufferInfo + 16),
    pitch: host.u32(bufferInfo + 20),
    format: host.u32(bufferInfo + 24),
    flags: host.u32(bufferInfo + 28)
  };

  assert.equal(host.width, WIDTH);
  assert.equal(host.height, HEIGHT);
  assert.equal(info.width, WIDTH);
  assert.equal(info.height, HEIGHT);
  assert.equal(info.pitch, WIDTH * 2);
  assert.equal(info.format, 0x1002);

  if (mode === 'panel-no-copy') {
    assert.equal(info.flags, 1, 'full-panel no-copy flag must be granted');
    assert.equal(info.ptr, 0, 'no-copy surface must not expose an RGB565 pointer');
  } else {
    assert.equal(info.flags, 0, 'APP-owned surface must remain flags=0');
    assert.ok(info.ptr > 0, 'APP-owned surface must expose an RGB565 pointer');
    assert.equal(host.allocations.get(info.ptr), RGB565_BYTES);
  }

  return { host, api, handle, surface, info, guestBytes: host.memory.buffer.byteLength };
}

function control(host, api, handle, action, id = 0) {
  const arena = 512;
  [24, 1, action, id, 0, 0].forEach((value, index) =>
    host.u32(arena + index * 4, value)
  );
  return api.aster_gfx_exec(handle, 0, -1, arena, 24, FRAME_MAGIC, 1, 0, 0);
}

function beginFrame(fixture) {
  const { host, api, handle } = fixture;
  assert.equal(control(host, api, handle, 1), 0, 'Frame Begin');
  const id = host.u32(524);
  assert.ok(id > 0, 'Frame ID must be nonzero');
  return id;
}

function drawClear(fixture, id, color) {
  const { host, api, handle } = fixture;
  const command = 1024;
  [0, color, 0, 0, 0, 0].forEach((value, index) =>
    host.u32(command + index * 4, value)
  );
  assert.equal(
    api.aster_gfx_exec(handle, command, 1, 0, 0, id, FRAME_MAGIC, 0, 0),
    1,
    'full-surface CLEAR command'
  );
}

async function runSurfaceMode(mode) {
  const recordStart = records.length;
  const before = memorySnapshot();
  let fixture = makeHost(mode);
  const host = fixture.host;
  const guestBytesBefore = fixture.guestBytes;
  const warmup = 20;
  let commits = 0;
  let cancels = 0;
  const samples = [];

  for (let i = 0; i < CYCLES_PER_SURFACE; i++) {
    const id = beginFrame(fixture);
    if ((i & 1) === 0) {
      drawClear(fixture, id, 0x001f); // blue: committed frames
      assert.equal(control(host, fixture.api, fixture.handle, 2, id), 0, 'Frame Commit');
      commits++;
    } else {
      drawClear(fixture, id, 0xf800); // red: must never escape a cancelled draft
      assert.equal(control(host, fixture.api, fixture.handle, 3, id), 0, 'Frame Cancel');
      cancels++;
    }

    assert.equal(host.gfxFrame, null, 'frame transaction must be released after each cycle');
    assert.equal(host.metrics.gfxFrameActiveBytes, 0);
    if ((i + 1) % 25 === 0) await collect(1);
    if ((i + 1) % 100 === 0) {
      samples.push({
        cycle: i + 1,
        memory: memorySnapshot(),
        activeFrameBytes: host.metrics.gfxFrameActiveBytes,
        allocations: host.metrics.gfxFrameAllocations,
        releases: host.metrics.gfxFrameReleases
      });
    }
    if (i + 1 === warmup) samples.push({ cycle: warmup, warmup: memorySnapshot() });
  }

  assert.equal(commits, CYCLES_PER_SURFACE / 2);
  assert.equal(cancels, CYCLES_PER_SURFACE / 2);
  assert.equal(host.metrics.gfxFrameAllocations, CYCLES_PER_SURFACE);
  assert.equal(host.metrics.gfxFrameReleases, CYCLES_PER_SURFACE);
  assert.equal(host.metrics.gfxFrameActiveBytes, 0);
  assert.equal(host.metrics.gfxFramePeakBytes, FRAME_BYTES);
  assert.equal(host.presentCount, commits);
  assert.equal(host.memory.buffer.byteLength, guestBytesBefore, 'guest linear memory must not grow');

  // The last operation is a cancelled red draft. The visible screen must
  // still contain the blue pixel from the preceding successful commit.
  const pixel = [...host.screen.getContext('2d').getImageData(0, 0, 1, 1).data.slice(0, 3)];
  assert.deepEqual(pixel, [0, 0, 255], 'cancelled draft must not publish to the screen');

  const metrics = {
    allocations: host.metrics.gfxFrameAllocations,
    releases: host.metrics.gfxFrameReleases,
    activeBytes: host.metrics.gfxFrameActiveBytes,
    peakBytes: host.metrics.gfxFramePeakBytes,
    hostAllocatedBytesBeforeDestroy: [...host.allocations.values()].reduce((a, b) => a + b, 0),
    handlesBeforeDestroy: host.handles.size,
    presents: host.presentCount
  };

  assert.equal(host.gfxFrame, null);
  assert.equal(host.handles.size, 1, 'only the test surface handle should remain');
  assert.equal(host.allocations.size, mode === 'panel-no-copy' ? 0 : 1);

  assert.equal(fixture.api.aster_surface_destroy(fixture.handle), 0, 'surface destroy');
  assert.equal(host.handles.size, 0, 'surface handle must be removed');
  assert.equal(host.allocations.size, 0, 'APP-owned RGB565 allocation must be returned');

  host.stop();
  host.screen = null;
  fixture.surface = null;
  fixture.api = null;
  fixture = null;

  // Drop all local strong references before checking Canvas / Context wrappers.
  for (let i = 0; i < 20; i++) {
    await collect(1);
    const alive = records.slice(recordStart).filter(record =>
      record.canvas.deref() !== undefined || record.context.deref() !== undefined
    );
    if (!alive.length) break;
  }
  const alive = records.slice(recordStart).filter(record =>
    record.canvas.deref() !== undefined || record.context.deref() !== undefined
  );
  assert.equal(alive.length, 0, mode + ': Canvas / Context wrappers must be collectible');

  return {
    mode,
    cycles: CYCLES_PER_SURFACE,
    commits,
    cancels,
    surface: {
      width: WIDTH,
      height: HEIGHT,
      flags: mode === 'panel-no-copy' ? 1 : 0,
      ptr: mode === 'panel-no-copy' ? 0 : 'nonzero',
      rgb565Bytes: mode === 'panel-no-copy' ? 0 : RGB565_BYTES
    },
    metrics,
    guestBytes: guestBytesBefore,
    pixelAfterCancelledDraft: pixel,
    memory: { before, after: memorySnapshot(), samples },
    trackedCanvasContexts: records.slice(recordStart).length,
    finalized: Object.fromEntries(
      Object.entries(finalized).filter(([key]) => key.startsWith(mode + ':'))
    )
  };
}

async function main() {
  assert.equal(typeof global.gc, 'function', 'run with --expose-gc');
  const profile = require('../src/device-profiles').getDeviceProfile('fakepod-s31');
  assert.equal(profile.width, WIDTH);
  assert.equal(profile.height, HEIGHT);
  assert.equal(profile.graphics.frameMaxPixels, WIDTH * HEIGHT);
  assert.equal(profile.graphics.frameMaxTransactionBytes, WIDTH * HEIGHT * 8);

  const results = [];
  results.push(await runSurfaceMode('panel-no-copy'));
  results.push(await runSurfaceMode('app-owned-rgb565'));

  const report = {
    suite: 'P1.3.3.0c.3.5 S31 Acceptance Test',
    target: 'fakepod-s31',
    hostOnly: true,
    totalCycles: results.reduce((sum, item) => sum + item.cycles, 0),
    totalCommits: results.reduce((sum, item) => sum + item.commits, 0),
    totalCancels: results.reduce((sum, item) => sum + item.cancels, 0),
    results
  };
  process.stdout.write(JSON.stringify(report) + '\n');
}

main().catch(error => {
  process.stderr.write((error && error.stack) || String(error));
  process.stderr.write('\n');
  process.exitCode = 1;
});
