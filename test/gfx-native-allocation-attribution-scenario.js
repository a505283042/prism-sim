'use strict';

// Set allocator diagnostics before loading the native Canvas module.
process.env.MIMALLOC_SHOW_STATS ||= '1';

const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const v8 = require('node:v8');
const { Host } = require('../src/host');
const { createCanvas, clearAllCache } = require('@napi-rs/canvas');
const glibcProbe = process.env.ASTER_GLIBC_PROBE_ADDON
  ? require(process.env.ASTER_GLIBC_PROBE_ADDON)
  : null;

const WIDTH = 460;
const HEIGHT = 460;
const MAGIC = 0x47465231;

const tracked = [];
const finalized = { canvas: 0, context: 0 };
const registry = new FinalizationRegistry(({ kind }) => {
  finalized[kind] = (finalized[kind] || 0) + 1;
});

function trackedCanvas(width, height, role) {
  const canvas = createCanvas(width, height);
  const context = canvas.getContext('2d');
  tracked.push({
    role,
    canvas: new WeakRef(canvas),
    context: new WeakRef(context)
  });
  registry.register(canvas, { role, kind: 'canvas' });
  registry.register(context, { role, kind: 'context' });
  return { canvas, context };
}

function parseProcFile(file, keys) {
  if (process.platform !== 'linux') return null;
  try {
    const result = {};
    for (const line of fs.readFileSync(file, 'utf8').split('\n')) {
      const match = /^([A-Za-z_]+):\s+(\d+)\s*(kB)?/.exec(line);
      if (match && keys.includes(match[1])) {
        result[match[1]] = Number(match[2]);
      }
    }
    return result;
  } catch {
    return null;
  }
}

function snapshot() {
  const memory = process.memoryUsage();
  const heap = v8.getHeapStatistics();
  return {
    rss: memory.rss,
    heapUsed: memory.heapUsed,
    external: memory.external,
    arrayBuffers: memory.arrayBuffers,
    v8ExternalMemory: heap.external_memory,
    v8MallocedMemory: heap.malloced_memory,
    procStatus: parseProcFile('/proc/self/status', [
      'VmRSS', 'VmSize', 'RssAnon', 'RssFile', 'RssShmem'
    ]),
    smapsRollup: parseProcFile('/proc/self/smaps_rollup', [
      'Rss', 'Pss', 'Private_Clean', 'Private_Dirty',
      'Shared_Clean', 'Shared_Dirty', 'Anonymous', 'LazyFree', 'Swap'
    ])
  };
}

function command(name, args) {
  const childEnv = { ...process.env };
  delete childEnv.LD_PRELOAD;
  const result = spawnSync(name, args, {
    encoding: 'utf8',
    timeout: 15000,
    maxBuffer: 8 * 1024 * 1024,
    env: childEnv
  });
  if (result.error) return { available: false, error: result.error.message };
  return {
    available: result.status === 0,
    output: (result.stdout || '') + (result.stderr || '')
  };
}

function locateNativeBinary() {
  let sharedObjects = [];
  try {
    sharedObjects = process.report.getReport().sharedObjects || [];
  } catch {}
  const fromReport = sharedObjects.find(file =>
    /\.node$/i.test(file) && /(canvas|skia)/i.test(path.basename(file))
  );
  if (fromReport && fs.existsSync(fromReport)) return fromReport;

  try {
    const entry = require.resolve('@napi-rs/canvas');
    const scope = path.dirname(path.dirname(entry));
    for (const name of fs.readdirSync(scope)) {
      if (!name.startsWith('canvas-')) continue;
      const dir = path.join(scope, name);
      for (const file of fs.readdirSync(dir)) {
        if (file.endsWith('.node')) return path.join(dir, file);
      }
    }
  } catch {}
  return null;
}

function nativeBinaryReport() {
  const file = locateNativeBinary();
  if (!file) {
    return {
      path: null,
      note: 'Native .node path was not found through process report or platform package scan'
    };
  }
  const result = {
    path: file,
    size: fs.statSync(file).size,
    sha256: crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')
  };
  if (process.platform === 'linux') {
    const symbols = command('readelf', ['-Ws', file]);
    result.allocatorSymbols = symbols.available
      ? [...new Set(symbols.output.split('\n').filter(line =>
          /\b(malloc|calloc|realloc|free|mi_malloc|mi_calloc|mi_realloc|mi_free)(@|$)/.test(line)
        ))].slice(0, 80)
      : { unavailable: symbols.error || 'readelf returned non-zero' };
    const deps = command('ldd', [file]);
    result.dynamicDependencies = deps.available
      ? deps.output.trim().split('\n').slice(0, 40)
      : { unavailable: deps.error || 'ldd returned non-zero' };
  }
  return result;
}

function nextTurn() {
  return new Promise(resolve => setImmediate(resolve));
}

async function collect(rounds = 3) {
  for (let i = 0; i < rounds; i++) {
    await nextTurn();
    global.gc();
    await nextTurn();
  }
}

function makeHost(flags, useWasmPixels = false) {
  let host = new Host(
    {
      manifest: {
        id: 'test.s31-native-allocation-attribution',
        permissions: [],
        memory: { heap: 600000 }
      },
      assets: new Map()
    },
    {
      profile: 'fakepod-s31',
      canvasFactory(width, height, role) {
        return trackedCanvas(width, height, role || 'host-canvas').canvas;
      },
      send() {}
    }
  );
  host.memory = new WebAssembly.Memory({ initial: 10 });
  host.heap = 600000;
  const surface = trackedCanvas(WIDTH, HEIGHT, 'surface').canvas;
  const handle = host.add(
    'surface',
    { w: WIDTH, h: HEIGHT, ptr: useWasmPixels ? 8192 : 0, flags, canvas: surface },
    0x02000000
  );
  const api = host.imports();

  function control(action, id = 0) {
    [24, 1, action, id, 0, 0].forEach((value, index) =>
      host.u32(64 + index * 4, value)
    );
    return api.aster_gfx_exec(handle, 0, -1, 64, 24, MAGIC, 1, 0, 0);
  }

  function cancel() {
    if (control(1) !== 0) throw Error('frame begin failed');
    if (control(3, host.gfxFrame.id) !== 0) throw Error('frame cancel failed');
  }

  function commit() {
    if (control(1) !== 0) throw Error('frame begin failed');
    const id = host.gfxFrame.id;
    [0, 0x001f, 0, 0, 0, 0].forEach((value, index) =>
      host.u32(256 + index * 4, value)
    );
    if (api.aster_gfx_exec(handle, 256, 1, 0, 0, id, MAGIC, 0, 0) !== 1)
      throw Error('frame batch failed');
    if (control(2, id) !== 0) throw Error('frame commit failed');
  }

  function close() {
    if (!host) return;
    host.stop();
    // Host.stop intentionally retains screen for the worker's final screenshot.
    // This isolated allocation probe has no worker, so release that final root.
    host.screen = null;
    host = null;
  }

  return { cancel, commit, close };
}

async function runScenario(name) {
  assertGc();
  const nativeBinary = nativeBinaryReport();
  const allocatorBefore = glibcProbe ? glibcProbe.snapshot() : null;
  let source = null;
  let persistent = null;
  let imageData = null;
  let fixture = null;
  let runOne;
  let cycles;
  let sampleEvery;

  if (name === 'canvas-create-destroy') {
    cycles = 80;
    sampleEvery = 10;
    runOne = () => {
      trackedCanvas(WIDTH, HEIGHT, 'canvas-empty');
    };
  } else if (name === 'canvas-fill-rect') {
    cycles = 80;
    sampleEvery = 10;
    runOne = () => {
      const item = trackedCanvas(WIDTH, HEIGHT, 'canvas-fill');
      item.context.fillStyle = '#2468ac';
      item.context.fillRect(0, 0, WIDTH, HEIGHT);
    };
  } else if (name === 'canvas-draw-image') {
    cycles = 60;
    sampleEvery = 10;
    source = trackedCanvas(WIDTH, HEIGHT, 'draw-source');
    source.context.fillStyle = '#2468ac';
    source.context.fillRect(0, 0, WIDTH, HEIGHT);
    runOne = () => {
      const target = trackedCanvas(WIDTH, HEIGHT, 'draw-target');
      target.context.drawImage(source.canvas, 0, 0);
    };
  } else if (name === 'canvas-draw-image-encode') {
    cycles = 30;
    sampleEvery = 5;
    source = trackedCanvas(WIDTH, HEIGHT, 'encode-source');
    source.context.fillStyle = '#2468ac';
    source.context.fillRect(0, 0, WIDTH, HEIGHT);
    runOne = () => {
      const target = trackedCanvas(WIDTH, HEIGHT, 'encode-target');
      target.context.drawImage(source.canvas, 0, 0);
      target.canvas.toBuffer('image/png');
    };
  } else if (name === 'canvas-get-image-data') {
    cycles = 30;
    sampleEvery = 5;
    persistent = trackedCanvas(WIDTH, HEIGHT, 'get-image-data');
    persistent.context.fillStyle = '#2468ac';
    persistent.context.fillRect(0, 0, WIDTH, HEIGHT);
    runOne = () => persistent.context.getImageData(0, 0, WIDTH, HEIGHT);
  } else if (name === 'canvas-put-image-data-persistent') {
    cycles = 30;
    sampleEvery = 5;
    persistent = trackedCanvas(WIDTH, HEIGHT, 'put-image-data');
    imageData = persistent.context.createImageData(WIDTH, HEIGHT);
    imageData.data.fill(255);
    runOne = () => persistent.context.putImageData(imageData, 0, 0);
  } else if (name === 'canvas-put-image-data-flush') {
    cycles = 30;
    sampleEvery = 5;
    persistent = trackedCanvas(WIDTH, HEIGHT, 'put-image-data-flush');
    imageData = persistent.context.createImageData(WIDTH, HEIGHT);
    imageData.data.fill(255);
    runOne = () => {
      persistent.context.putImageData(imageData, 0, 0);
      persistent.canvas.toBuffer('image/png');
    };
  } else if (name === 'frame-cancel-no-copy') {
    cycles = 30;
    sampleEvery = 5;
    fixture = makeHost(1);
    runOne = () => fixture.cancel();
  } else if (name === 'frame-cancel-copy') {
    cycles = 30;
    sampleEvery = 5;
    fixture = makeHost(0);
    runOne = () => fixture.cancel();
  } else if (name === 'frame-cancel-no-copy-sync565') {
    cycles = 30;
    sampleEvery = 5;
    fixture = makeHost(1, true);
    runOne = () => fixture.cancel();
  } else if (name === 'frame-cancel-copy-sync565') {
    cycles = 30;
    sampleEvery = 5;
    fixture = makeHost(0, true);
    runOne = () => fixture.cancel();
  } else if (name === 'frame-commit-copy-present') {
    cycles = 20;
    sampleEvery = 5;
    fixture = makeHost(0);
    runOne = () => fixture.commit();
  } else if (name === 'frame-commit-copy-present-sync565') {
    cycles = 20;
    sampleEvery = 5;
    fixture = makeHost(0, true);
    runOne = () => fixture.commit();
  } else {
    throw Error('Unknown allocation-attribution scenario: ' + name);
  }

  const before = snapshot();
  for (let i = 0; i < 3; i++) runOne();
  await collect(5);
  const afterWarmup = snapshot();

  const samples = [{ iteration: 0, ...snapshot() }];
  for (let i = 1; i <= cycles; i++) {
    runOne();
    if (i % sampleEvery === 0 || i === cycles) {
      await collect(3);
      samples.push({ iteration: i, ...snapshot() });
    }
  }

  if (fixture) {
    fixture.close();
    fixture = null;
  }
  source = null;
  persistent = null;
  imageData = null;

  await collect(12);
  const afterGc = snapshot();
  const allocatorAfterGc = glibcProbe ? glibcProbe.snapshot() : null;
  clearAllCache();
  await collect(8);
  const afterCachePurge = snapshot();
  const allocatorAfterCachePurge = glibcProbe ? glibcProbe.snapshot() : null;
  const allocatorAfterTrim = glibcProbe ? glibcProbe.trim() : null;
  const afterTrim = glibcProbe ? snapshot() : null;

  // Dereference only after the last GC round; deref() itself pins a target
  // until the current JavaScript job completes.
  const alive = { canvas: 0, context: 0 };
  for (const item of tracked) {
    if (item.canvas.deref()) alive.canvas++;
    if (item.context.deref()) alive.context++;
  }

  return {
    scenario: name,
    packageVersion: require('../package.json').dependencies['@napi-rs/canvas'],
    node: process.version,
    platform: process.platform,
    arch: process.arch,
    gcAvailable: typeof global.gc === 'function',
    weakRefPreflight: weakRefPreflightResult,
    cycles,
    trackedCanvasCount: tracked.length,
    finalized,
    alive,
    memory: { before, afterWarmup, samples, afterGc, afterCachePurge, afterTrim },
    allocator: glibcProbe ? {
      before: allocatorBefore,
      afterGc: allocatorAfterGc,
      afterCachePurge: allocatorAfterCachePurge,
      afterTrim: allocatorAfterTrim
    } : null,
    nativeBinary,
    mimallocStatsRequested: process.env.MIMALLOC_SHOW_STATS === '1'
  };
}

let weakRefPreflightResult = false;
function assertGc() {
  if (typeof global.gc !== 'function') throw Error('Run with --expose-gc');
}

async function main() {
  const probe = (() => {
    const value = {};
    return new WeakRef(value);
  })();
  await collect(5);
  weakRefPreflightResult = probe.deref() === undefined;
  if (!weakRefPreflightResult) throw Error('WeakRef GC preflight failed');

  const name = process.argv[2];
  const report = await runScenario(name);
  process.stdout.write(JSON.stringify(report) + '\n');
}

main().catch(error => {
  process.stderr.write(String(error.stack || error) + '\n');
  process.exitCode = 1;
});
