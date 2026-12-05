'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { Host } = require('../src/host');
const { createCanvas, clearAllCache } = require('@napi-rs/canvas');

const MAGIC = 0x47465231;
const WIDTH = 460;
const HEIGHT = 460;
const INPUT = 16384;
const OUTPUT = 32768;
const PIXELS = 40000;

const records = [];
const finalized = Object.create(null);
const registry = new FinalizationRegistry(({ role, kind }) => {
  const key = role + ':' + kind;
  finalized[key] = (finalized[key] || 0) + 1;
});

function snapshot() {
  const { rss, heapUsed, external, arrayBuffers } = process.memoryUsage();
  return { rss, heapUsed, external, arrayBuffers };
}

function trackedCanvasFactory(width, height, role = 'unspecified') {
  const canvas = createCanvas(width, height);
  const context = canvas.getContext('2d');
  const id = records.length + 1;
  records.push({
    id,
    role,
    width,
    height,
    canvas: new WeakRef(canvas),
    context: new WeakRef(context)
  });
  registry.register(canvas, { id, role, kind: 'canvas' });
  registry.register(context, { id, role, kind: 'context' });
  return canvas;
}

function latest(role) {
  const record = records.filter(item => item.role === role).at(-1);
  assert.ok(record, 'missing tracked Canvas role: ' + role);
  return record;
}

function state(record) {
  return {
    canvasAlive: record.canvas.deref() !== undefined,
    contextAlive: record.context.deref() !== undefined
  };
}

async function collect(rounds = 2) {
  for (let i = 0; i < rounds; i++) {
    // WeakRef.deref() keeps its target alive through the current job. Yield
    // before GC so a prior state() call cannot pin the target for this cycle.
    await new Promise(resolve => setImmediate(resolve));
    global.gc();
    await new Promise(resolve => setImmediate(resolve));
  }
}

const transitions = [];
async function expectAlive(record, stage) {
  await collect(2);
  const current = state(record);
  assert.deepEqual(current, { canvasAlive: true, contextAlive: true }, stage + ': ' + JSON.stringify(current));
  transitions.push({ stage, role: record.role, ...current });
}

async function expectCollected(record, stage) {
  for (let i = 0; i < 20; i++) {
    await collect(1);
    const current = state(record);
    if (!current.canvasAlive && !current.contextAlive) {
      transitions.push({ stage, role: record.role, ...current });
      return;
    }
  }
  throw new Error(stage + ': Canvas/context wrapper still reachable: ' + JSON.stringify(state(record)));
}

function makePng() {
  const canvas = createCanvas(4, 4);
  const context = canvas.getContext('2d');
  context.fillStyle = '#2468ac';
  context.fillRect(0, 0, 4, 4);
  return canvas.toBuffer('image/png');
}

async function main() {
  assert.equal(typeof global.gc, 'function', 'run this scenario with --expose-gc');
  const before = snapshot();
  const png = makePng();
  const assetPath = Buffer.from('/assets/fixture.png');
  const cameraDir = fs.mkdtempSync(path.join(os.tmpdir(), 'aster-canvas-owner-'));
  const cameraPath = path.join(cameraDir, 'camera.png');
  fs.writeFileSync(cameraPath, png);
  let zeroDimensionProbe = createCanvas(WIDTH, HEIGHT);
  zeroDimensionProbe.width = 0;
  const afterWidthZero = { width: zeroDimensionProbe.width, height: zeroDimensionProbe.height };
  zeroDimensionProbe.height = 0;
  const afterHeightZero = { width: zeroDimensionProbe.width, height: zeroDimensionProbe.height };
  assert.deepEqual(afterWidthZero, { width: 350, height: HEIGHT });
  assert.deepEqual(afterHeightZero, { width: 350, height: 150 });
  assert.equal(typeof zeroDimensionProbe.dispose, 'undefined');
  zeroDimensionProbe = null;
  await collect(2);
  function makeStandaloneRecord() {
    trackedCanvasFactory(16, 16, 'standalone');
    return latest('standalone');
  }
  const weakObjectProbe = (() => {
    const value = {};
    return new WeakRef(value);
  })();
  await collect(4);
  assert.equal(weakObjectProbe.deref(), undefined, 'WeakRef GC preflight failed');
  const standaloneRecord = makeStandaloneRecord();
  await expectCollected(standaloneRecord, 'standalone Canvas and Context cycle is collectible');
  const host = new Host(
    {
      manifest: { id: 'test.s31-native-ownership', permissions: ['fs'], memory: { heap: 600000 } },
      assets: new Map([['fixture.png', png]])
    },
    { profile: 'fakepod-s31', camera: cameraPath, canvasFactory: trackedCanvasFactory }
  );
  fs.rmSync(cameraDir, { recursive: true, force: true });
  host.memory = new WebAssembly.Memory({ initial: 10 });
  host.heap = 600000;
  const api = host.imports();
  const cameraSource = records.filter(item => item.role === 'image-decode-source').at(-1);
  const cameraCanvas = records.filter(item => item.role === 'image-decode-result').at(-1);
  await expectCollected(cameraSource, 'Camera decode releases source Canvas');
  await expectAlive(cameraCanvas, 'Host.camera owns decoded camera Canvas');
  const screen = latest('screen');

  function addSurface() {
    const request = 128;
    const output = 30000;
    [24, 1, WIDTH, HEIGHT, 0x1002, 1].forEach((value, index) => host.u32(request + index * 4, value));
    assert.equal(api.aster_surface_create(request, 24, output), 0, 'surface create failed');
    return new DataView(host.memory.buffer).getUint32(output, true);
  }

  function control(handle, action, id = 0) {
    [24, 1, action, id, 0, 0].forEach((value, index) => host.u32(64 + index * 4, value));
    return api.aster_gfx_exec(handle, 0, -1, 64, 24, MAGIC, 1, 0, 0);
  }

  function begin(handle) {
    assert.equal(control(handle, 1), 0, 'frame begin failed');
    return host.gfxFrame.id;
  }

  function commit(handle) {
    const id = begin(handle);
    [0, 0x001f, 0, 0, 0, 0].forEach((value, index) => host.u32(256 + index * 4, value));
    assert.equal(api.aster_gfx_exec(handle, 256, 1, 0, 0, id, MAGIC, 0, 0), 1, 'frame batch failed');
    assert.equal(control(handle, 2, id), 0, 'frame commit failed');
  }

  const handle = addSurface();
  const initialSurface = latest('surface');

  // A. Partial flush creates a short-lived staging Canvas.
  const flushPixels = 45000;
  new Uint16Array(host.memory.buffer, flushPixels, 4).set([0xf800, 0x07e0, 0x001f, 0xffff]);
  assert.equal(api.aster_surface_flush(handle, flushPixels, 0, 0, 2, 2, 2), 0, 'surface flush failed');
  const flushTemp = latest('surface-flush-temp');
  await expectCollected(flushTemp, 'Surface flush releases temporary Canvas');

  // B. A draft is strongly owned by Host.gfxFrame until Cancel.
  let id = begin(handle);
  const cancelledDraft = latest('gfx-frame');
  await expectAlive(screen, 'screen remains owned by live Host');
  await expectAlive(initialSurface, 'surface remains owned by handle');
  await expectAlive(cancelledDraft, 'draft remains owned by active frame');
  assert.equal(control(handle, 3, id), 0, 'frame cancel failed');
  await expectCollected(cancelledDraft, 'Cancel releases draft Canvas and context');
  await expectAlive(initialSurface, 'Cancel preserves committed surface');
  await expectAlive(screen, 'Cancel preserves screen');

  // C. Commit transfers the draft to the Surface and releases the previous Canvas.
  commit(handle);
  const committedDraft = latest('gfx-frame');
  await expectCollected(initialSurface, 'Commit releases replaced surface Canvas');
  await expectAlive(committedDraft, 'Commit transfers draft ownership to surface');

  // D. Surface destroy discards an active draft and releases the committed Canvas.
  id = begin(handle);
  const destroyedSurfaceDraft = latest('gfx-frame');
  assert.equal(api.aster_surface_destroy(handle), 0, 'surface destroy failed');
  await expectCollected(destroyedSurfaceDraft, 'Surface destroy releases active draft');
  await expectCollected(committedDraft, 'Surface destroy releases committed Canvas');
  await expectAlive(screen, 'surface destroy preserves screen');

  // E. Decode path: temporary source Canvas is released; bitmap output remains owned by its handle.
  new Uint8Array(host.memory.buffer).set(assetPath, INPUT);
  const bitmapOut = OUTPUT;
  assert.equal(api.aster_gfx_bmp_load(INPUT, assetPath.length, 4, 4, bitmapOut, bitmapOut + 4, bitmapOut + 8), 0);
  const bitmapHandle = new DataView(host.memory.buffer).getUint32(bitmapOut, true);
  const bitmapSource = latest('image-decode-source');
  const bitmapCanvas = latest('image-decode-result');
  await expectCollected(bitmapSource, 'Bitmap load releases decode source Canvas');
  await expectAlive(bitmapCanvas, 'Bitmap handle owns decoded Canvas');
  assert.equal(api.aster_gfx_bmp_free(bitmapHandle), 0, 'bitmap free failed');
  await expectCollected(bitmapCanvas, 'Bitmap free releases decoded Canvas');

  // F. Probe and render use temporary decode canvases and must retain neither after return.
  new Uint8Array(host.memory.buffer).set(assetPath, INPUT);
  host.u32(OUTPUT, 88);
  host.u32(OUTPUT + 4, 1);
  assert.equal(api.aster_img_probe(INPUT, assetPath.length, OUTPUT, 88), 0, 'image probe failed');
  const probeSource = records.filter(item => item.role === 'image-decode-source').at(-1);
  const probeCanvas = records.filter(item => item.role === 'image-decode-result').at(-1);
  await expectCollected(probeSource, 'Image probe releases decode source Canvas');
  await expectCollected(probeCanvas, 'Image probe releases decoded Canvas');

  new Uint8Array(host.memory.buffer).set(assetPath, INPUT);
  host.u32(OUTPUT, 40);
  host.u32(OUTPUT + 4, 1);
  host.u32(OUTPUT + 8, PIXELS);
  host.u32(OUTPUT + 12, 128);
  host.u32(OUTPUT + 16, 4);
  host.u32(OUTPUT + 20, 4);
  assert.equal(api.aster_img_render(INPUT, assetPath.length, OUTPUT, 40), 0, 'image render failed');
  const renderSource = records.filter(item => item.role === 'image-decode-source').at(-1);
  const renderCanvas = records.filter(item => item.role === 'image-decode-result').at(-1);
  await expectCollected(renderSource, 'Image render releases decode source Canvas');
  await expectCollected(renderCanvas, 'Image render releases decoded Canvas');

  // Keep a second bitmap handle alive to verify Host.stop clears bitmap ownership too.
  new Uint8Array(host.memory.buffer).set(assetPath, INPUT);
  assert.equal(api.aster_gfx_bmp_load(INPUT, assetPath.length, 4, 4, bitmapOut, bitmapOut + 4, bitmapOut + 8), 0);
  const stopBitmapCanvas = latest('image-decode-result');
  await expectAlive(stopBitmapCanvas, 'bitmap handle remains alive until Host.stop');

  // G. Host.stop releases handles and an active draft, but intentionally retains Host.screen.
  const stopHandle = addSurface();
  begin(stopHandle);
  const stopDraft = latest('gfx-frame');
  const stopSurface = latest('surface');
  await expectAlive(stopDraft, 'active draft is alive before Host.stop');
  await expectAlive(stopSurface, 'surface is alive before Host.stop');
  host.stop();
  await expectCollected(stopDraft, 'Host.stop releases active draft');
  await expectCollected(stopSurface, 'Host.stop clears surface handles');
  await expectCollected(stopBitmapCanvas, 'Host.stop clears bitmap handles');
  await expectAlive(cameraCanvas, 'Host.stop leaves camera reachable through Host.camera');
  await expectAlive(screen, 'Host.stop leaves screen reachable through Host.screen');

  // The audit explicitly drops the remaining Host roots to prove finalization.
  host.camera = null;
  await expectCollected(cameraCanvas, 'Dropping Host.camera releases camera Canvas and context');
  host.screen = null;
  await expectCollected(screen, 'Dropping Host.screen releases screen Canvas and context');

  const afterLifecycle = snapshot();
  clearAllCache();
  await collect(8);
  const afterSkiaCachePurge = snapshot();
  process.stdout.write(JSON.stringify({
    scenario: 'native-canvas-ownership-audit',
    canvasPackageVersion: require('../package.json').dependencies['@napi-rs/canvas'],
    zeroDimensionSetter: { afterWidthZero, afterHeightZero, disposeMethod: false },
    gcAvailable: typeof global.gc === 'function',
    weakRefPreflight: true,
    trackedCanvasCount: records.length,
    trackedRoles: records.reduce((counts, item) => {
      counts[item.role] = (counts[item.role] || 0) + 1;
      return counts;
    }, {}),
    transitions,
    finalized,
    memory: { before, afterLifecycle, afterSkiaCachePurge },
    cachePurge: 'clearAllCache() called after all audited Canvas roots were released'
  }) + '\n');
}

main().catch(error => {
  process.stderr.write(String(error.stack || error) + '\n');
  process.exitCode = 1;
});
