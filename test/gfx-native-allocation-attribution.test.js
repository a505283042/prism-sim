'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const scenarios = [
  'canvas-create-destroy',
  'canvas-fill-rect',
  'canvas-draw-image',
  'canvas-draw-image-encode',
  'canvas-get-image-data',
  'canvas-put-image-data-persistent',
  'canvas-put-image-data-flush',
  'frame-cancel-no-copy',
  'frame-cancel-copy',
  'frame-cancel-no-copy-sync565',
  'frame-cancel-copy-sync565',
  'frame-commit-copy-present',
  'frame-commit-copy-present-sync565'
];

function runScenario(name) {
  const runner = path.join(__dirname, 'gfx-native-allocation-attribution-scenario.js');
  const result = spawnSync(
    process.execPath,
    ['--expose-gc', runner, name],
    {
      encoding: 'utf8',
      timeout: 120000,
      maxBuffer: 12 * 1024 * 1024,
      env: { ...process.env, MIMALLOC_SHOW_STATS: '1' }
    }
  );

  assert.equal(result.error, undefined, result.error?.message);
  assert.equal(result.status, 0, result.stderr || result.stdout);

  const jsonLine = result.stdout.split(/\r?\n/).find(line => line.startsWith('{"scenario":'));
  assert.ok(jsonLine, 'scenario did not emit its JSON report: ' + result.stdout.slice(-2000));
  const report = JSON.parse(jsonLine);

  assert.equal(report.scenario, name);
  assert.equal(report.gcAvailable, true);
  assert.equal(report.weakRefPreflight, true);
  assert.ok(report.trackedCanvasCount > 0);
  assert.equal(report.alive.canvas, 0, 'Canvas wrappers remain reachable: ' + JSON.stringify(report.alive));
  assert.equal(report.alive.context, 0, 'Context wrappers remain reachable: ' + JSON.stringify(report.alive));
  assert.ok(report.memory.samples.length >= 3);

  return {
    report,
    mimallocOutput: result.stderr
      .split(/\r?\n/)
      .filter(line => /mimalloc|process|heaps|blocks|current|peak|committed|reserved/i.test(line))
      .slice(0, 35)
  };
}

for (let index = 0; index < scenarios.length; index++) {
  const name = scenarios[index];
  test('native allocation attribution: ' + name, t => {
    const { report, mimallocOutput } = runScenario(name);
    if (report.platform === 'linux') {
      assert.ok(report.nativeBinary.path, 'Linux Canvas native binary was not located');
    }

    t.diagnostic(JSON.stringify({
      scenario: report.scenario,
      node: report.node,
      platform: report.platform,
      arch: report.arch,
      cycles: report.cycles,
      trackedCanvasCount: report.trackedCanvasCount,
      finalized: report.finalized,
      alive: report.alive,
      memory: report.memory,
      nativeBinary: index === 0 ? report.nativeBinary : undefined,
      mimallocStatsOutput: index === 0 ? mimallocOutput : undefined
    }));
  });
}
