'use strict';
const { Host } = require('../src/host');
const { createCanvas } = require('../src/graphics');
const MAGIC = 0x47465231;
const WIDTH = 460;
const HEIGHT = 460;

function snapshot() {
  const { rss, heapUsed, external, arrayBuffers } = process.memoryUsage();
  return { rss, heapUsed, external, arrayBuffers };
}
function gc() {
  if (global.gc) {
    global.gc();
    global.gc();
  }
}
function makeHost() {
  const host = new Host(
    {
      manifest: { id: 'test.s31-memory-diagnostic', permissions: [], memory: { heap: 600000 } },
      assets: new Map()
    },
    { profile: 'fakepod-s31' }
  );
  host.memory = new WebAssembly.Memory({ initial: 10 });
  host.heap = 600000;
  const handle = host.add(
    'surface',
    { w: WIDTH, h: HEIGHT, ptr: 8192, flags: 0, canvas: createCanvas(WIDTH, HEIGHT) },
    0x02000000
  );
  const api = host.imports();
  function control(action, id = 0) {
    [24, 1, action, id, 0, 0].forEach((v, i) => host.u32(64 + i * 4, v));
    return api.aster_gfx_exec(handle, 0, -1, 64, 24, MAGIC, 1, 0, 0);
  }
  function cancel() {
    if (control(1) !== 0) throw Error('begin failed');
    if (control(3, host.gfxFrame.id) !== 0) throw Error('cancel failed');
  }
  function commit() {
    if (control(1) !== 0) throw Error('begin failed');
    const id = host.gfxFrame.id;
    [0, 0x001f, 0, 0, 0, 0].forEach((v, i) => host.u32(256 + i * 4, v));
    if (api.aster_gfx_exec(handle, 256, 1, 0, 0, id, MAGIC, 0, 0) !== 1)
      throw Error('batch failed');
    if (control(2, id) !== 0) throw Error('commit failed');
  }
  return { host, cancel, commit };
}
function sampleSeries(run, count, step = 10) {
  const samples = [{ iteration: 0, ...snapshot() }];
  for (let i = 1; i <= count; i++) {
    run(i);
    if (i % step === 0 || i === count) {
      gc();
      samples.push({ iteration: i, ...snapshot() });
    }
  }
  return samples;
}
const scenario = process.argv[2];
let report;
let metrics = null;
if (scenario === 'canvas-create-destroy') {
  report = sampleSeries(() => {
    let canvas = createCanvas(WIDTH, HEIGHT);
    canvas.getContext('2d').fillRect(0, 0, WIDTH, HEIGHT);
    canvas = null;
  }, 100, 10);
} else if (scenario === 'frame-cancel') {
  const f = makeHost();
  report = sampleSeries(() => f.cancel(), 100, 10);
  metrics = { ...f.host.metrics };
  f.host.stop();
} else if (scenario === 'frame-commit') {
  const f = makeHost();
  report = sampleSeries(() => f.commit(), 50, 5);
  metrics = { ...f.host.metrics };
  f.host.stop();
} else if (scenario === 'host-stop-recreate') {
  report = sampleSeries(() => {
    const f = makeHost();
    f.commit();
    f.host.stop();
  }, 50, 5);
} else {
  throw Error('Unknown memory diagnostic scenario');
}
process.stdout.write(JSON.stringify({
  scenario,
  gcAvailable: typeof global.gc === 'function',
  samples: report,
  metrics,
  final: snapshot()
}) + '\n');
