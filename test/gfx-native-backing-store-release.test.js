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
const fields = ['arena', 'uordblks', 'fordblks', 'keepcost', 'VmRSS_kB', 'RssAnon_kB'];

function assertHeapSnapshot(snapshot, label) {
  assert.ok(snapshot && typeof snapshot === 'object', label + ' missing');
  for (const field of fields) {
    assert.ok(Number.isFinite(snapshot[field]) && snapshot[field] >= 0,
      label + '.' + field + ' is invalid');
  }
}

if (process.platform !== 'linux' || !process.report.getReport().header.glibcVersionRuntime) {
  test('Skia backing-store release probe requires Linux glibc', { skip: true }, () => {});
} else {
  const temporaryDirectory = fs.mkdtempSync(path.join(os.tmpdir(), 'aster-glibc-probe-'));
  const addonPath = path.join(temporaryDirectory, 'aster_glibc_probe.node');
  const includePath = path.resolve(path.dirname(process.execPath), '..', 'include', 'node');
  const sourcePath = path.join(__dirname, 'native-glibc-probe.c');
  const compile = spawnSync(
    'cc',
    [
      '-std=c11', '-O2', '-fPIC', '-shared',
      '-DNODE_GYP_MODULE_NAME=aster_glibc_probe',
      '-I', includePath,
      '-o', addonPath,
      sourcePath
    ],
    { encoding: 'utf8', timeout: 30000, maxBuffer: 1024 * 1024 }
  );

  test('compile the N-API glibc heap probe', () => {
    assert.equal(compile.error, undefined, compile.error?.message);
    assert.equal(compile.status, 0, compile.stderr || compile.stdout);
    assert.ok(fs.existsSync(addonPath));
  });

  for (const scenario of scenarios) {
    test('native backing-store release and glibc trim: ' + scenario, t => {
      const runner = path.join(__dirname, 'gfx-native-allocation-attribution-scenario.js');
      const result = spawnSync(
        process.execPath,
        ['--expose-gc', runner, scenario],
        {
          encoding: 'utf8',
          timeout: 120000,
          maxBuffer: 16 * 1024 * 1024,
          env: {
            ...process.env,
            MIMALLOC_SHOW_STATS: '0',
            ASTER_GLIBC_PROBE_ADDON: addonPath
          }
        }
      );

      assert.equal(result.error, undefined, result.error?.message);
      assert.equal(result.status, 0,
        'child signal=' + result.signal + '\n' + (result.stderr || '') + '\n' + (result.stdout || ''));
      const jsonLine = result.stdout.split(/\r?\n/).find(line => line.startsWith('{"scenario":'));
      assert.ok(jsonLine, 'scenario did not emit JSON: ' + result.stdout.slice(-2000));
      const report = JSON.parse(jsonLine);
      assert.equal(report.scenario, scenario);
      assert.equal(report.gcAvailable, true);
      assert.equal(report.alive.canvas, 0);
      assert.equal(report.alive.context, 0);
      assert.ok(report.allocator, 'glibc probe was not loaded');

      const { before, afterGc, afterCachePurge, afterTrim } = report.allocator;
      assertHeapSnapshot(before, 'allocator.before');
      assertHeapSnapshot(afterGc, 'allocator.afterGc');
      assertHeapSnapshot(afterCachePurge, 'allocator.afterCachePurge');
      assertHeapSnapshot(afterTrim, 'allocator.afterTrim');
      assert.ok(afterTrim.trimReturn === 0 || afterTrim.trimReturn === 1);

      // malloc_trim must not increase the process's resident footprint materially.
      assert.ok(afterTrim.VmRSS_kB <= afterCachePurge.VmRSS_kB + 256,
        'RSS unexpectedly rose after malloc_trim(0)');

      // The 460x460 RGBA PixelRef is 846,400 bytes. A large retained live-byte
      // increase after every wrapper has finalized would indicate that its
      // GLIBC allocation has not returned to the allocator's free space.
      const liveBytesDelta = afterGc.uordblks - before.uordblks;
      t.diagnostic(JSON.stringify({
        scenario,
        glibcBefore: before,
        glibcAfterGc: afterGc,
        glibcAfterCachePurge: afterCachePurge,
        glibcAfterTrim: afterTrim,
        liveBytesDelta,
        rssTrimDeltaKiB: afterCachePurge.VmRSS_kB - afterTrim.VmRSS_kB,
        anonymousTrimDeltaKiB: afterCachePurge.RssAnon_kB - afterTrim.RssAnon_kB
      }));
      assert.ok(liveBytesDelta < 8 * 1024 * 1024,
        'GLIBC live allocation delta exceeds 8 MiB after Canvas / Context finalization: ' +
        liveBytesDelta);
    });
  }

  test('cleanup temporary glibc probe addon', () => {
    fs.rmSync(temporaryDirectory, { recursive: true, force: true });
  });
}
