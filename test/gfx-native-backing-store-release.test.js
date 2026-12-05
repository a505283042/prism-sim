'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const scenarios = [
  'canvas-create-destroy',
  'canvas-put-image-data-persistent',
  'canvas-put-image-data-flush',
  'frame-cancel-no-copy-sync565'
];

function parseProbeLine(stderr, size) {
  const line = stderr.split(/\r?\n/).find(value =>
    value.includes('[skia-alloc-probe]') && value.includes('size=' + size + ' ')
  );
  assert.ok(line, 'missing allocation counter for ' + size + ' bytes:\n' + stderr);
  const fields = {};
  for (const key of ['allocs', 'frees', 'live', 'live_bytes', 'peak_live', 'table_overflow']) {
    const match = new RegExp('\\b' + key + '=(\\d+)').exec(line);
    assert.ok(match, 'missing ' + key + ' in: ' + line);
    fields[key] = Number(match[1]);
  }
  return fields;
}

function parseHeapLine(stderr, phase) {
  const line = stderr.split(/\r?\n/).find(value =>
    value.includes('[glibc-heap]') && value.includes('phase=' + phase + ' ')
  );
  assert.ok(line, 'missing glibc heap snapshot ' + phase + ':\n' + stderr);
  const fields = {};
  for (const key of ['arena', 'uordblks', 'fordblks', 'keepcost', 'VmRSS_kB', 'RssAnon_kB']) {
    const match = new RegExp('\\b' + key + '=(\\d+)').exec(line);
    assert.ok(match, 'missing ' + key + ' in: ' + line);
    fields[key] = Number(match[1]);
  }
  if (phase === 'after-trim') {
    const match = /\btrim_return=(\d+)/.exec(line);
    assert.ok(match, 'missing malloc_trim return value in: ' + line);
    fields.trimReturn = Number(match[1]);
  }
  return fields;
}

if (process.platform !== 'linux' || !process.report.getReport().header.glibcVersionRuntime) {
  test('Skia backing-store release probe requires Linux glibc', { skip: true }, () => {});
} else {
  const temporaryDirectory = fs.mkdtempSync(path.join(os.tmpdir(), 'aster-glibc-probe-'));
  const libraryPath = path.join(temporaryDirectory, 'libaster-calloc-probe.so');
  const sourcePath = path.join(__dirname, 'native-calloc-probe.c');
  const compile = spawnSync(
    'cc',
    ['-std=c11', '-O2', '-fPIC', '-shared', '-pthread', '-o', libraryPath, sourcePath, '-ldl'],
    { encoding: 'utf8', timeout: 30000, maxBuffer: 1024 * 1024 }
  );

  test('compile the glibc calloc/free interposer', () => {
    assert.equal(compile.error, undefined, compile.error?.message);
    assert.equal(compile.status, 0, compile.stderr || compile.stdout);
    assert.ok(fs.existsSync(libraryPath));
  });

  for (const scenario of scenarios) {
    test('native backing-store release: ' + scenario, t => {
      const runner = path.join(__dirname, 'gfx-native-allocation-attribution-scenario.js');
      const inheritedPreload = process.env.LD_PRELOAD;
      const env = {
        ...process.env,
        MIMALLOC_SHOW_STATS: '0',
        LD_PRELOAD: [libraryPath, inheritedPreload].filter(Boolean).join(':')
      };
      const result = spawnSync(
        process.execPath,
        ['--expose-gc', runner, scenario],
        {
          encoding: 'utf8',
          timeout: 120000,
          maxBuffer: 16 * 1024 * 1024,
          env
        }
      );

      assert.equal(result.error, undefined, result.error?.message);
      assert.equal(
        result.status,
        0,
        'child signal=' + result.signal + '\\n' + (result.stderr || '') + '\\n' + (result.stdout || '')
      );
      const jsonLine = result.stdout.split(/\r?\n/).find(line => line.startsWith('{"scenario":'));
      assert.ok(jsonLine, 'scenario did not emit JSON: ' + result.stdout.slice(-2000));
      const report = JSON.parse(jsonLine);
      assert.equal(report.scenario, scenario);
      assert.equal(report.gcAvailable, true);
      assert.equal(report.alive.canvas, 0);
      assert.equal(report.alive.context, 0);

      const rgba = parseProbeLine(result.stderr, 846400);
      assert.ok(rgba.allocs > 0, 'no 460x460 RGBA backing-store calloc observed');
      assert.equal(rgba.allocs, rgba.frees, '460x460 RGBA calloc/free counts do not balance');
      assert.equal(rgba.live, 0, '460x460 RGBA backing-store allocations remain live');
      assert.equal(rgba.live_bytes, 0);
      assert.equal(rgba.table_overflow, 0);

      const beforeTrim = parseHeapLine(result.stderr, 'before-trim');
      const afterTrim = parseHeapLine(result.stderr, 'after-trim');
      t.diagnostic(JSON.stringify({
        scenario,
        trackedRgbaBackingStore: rgba,
        glibcBeforeTrim: beforeTrim,
        glibcAfterTrim: afterTrim,
        rssTrimDeltaKiB: beforeTrim.VmRSS_kB - afterTrim.VmRSS_kB,
        anonymousTrimDeltaKiB: beforeTrim.RssAnon_kB - afterTrim.RssAnon_kB
      }));
    });
  }

  test('cleanup temporary glibc probe library', () => {
    fs.rmSync(temporaryDirectory, { recursive: true, force: true });
  });
}
