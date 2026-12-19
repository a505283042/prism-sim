'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const scenarios = [
  { name: 'canvas-create-destroy', cycles: 100, frameCycles: 0 },
  { name: 'frame-cancel', cycles: 100, frameCycles: 100 },
  { name: 'frame-commit', cycles: 50, frameCycles: 50 },
  { name: 'host-stop-recreate', cycles: 50, frameCycles: 50 },
  { name: 'canvas-create-destroy-reset', cycles: 100, frameCycles: 0 },
  { name: 'frame-cancel-reset', cycles: 100, frameCycles: 100 },
  { name: 'frame-commit-reset', cycles: 50, frameCycles: 50 },
  { name: 'host-stop-recreate-reset', cycles: 50, frameCycles: 50 }
];

function runScenario(name) {
  const runner = path.join(__dirname, 'gfx-native-memory-scenario.js');
  const result = spawnSync(
    process.execPath,
    ['--expose-gc', runner, name],
    { encoding: 'utf8', timeout: 120000, maxBuffer: 4 * 1024 * 1024 }
  );
  assert.equal(result.error, undefined, result.error?.message);
  assert.equal(result.status, 0, result.stderr || result.stdout);
  return JSON.parse(result.stdout);
}

for (const scenario of scenarios) {
  test(`native memory diagnostic: ${scenario.name}`, t => {
    const report = runScenario(scenario.name);
    assert.equal(report.scenario, scenario.name);
    assert.equal(report.gcAvailable, true);
    assert.equal(report.eventLoopYieldBeforeAndAfterGc, true);
    assert.equal(report.samples.length >= 3, true);
    assert.equal(report.samples.at(-1).iteration, scenario.cycles);

    if (scenario.name.startsWith('frame-cancel') || scenario.name.startsWith('frame-commit')) {
      assert.equal(report.metrics.gfxFrameAllocations, scenario.frameCycles);
      assert.equal(report.metrics.gfxFrameReleases, scenario.frameCycles);
      assert.equal(report.metrics.gfxFrameActiveBytes, 0);
    }

    t.diagnostic(JSON.stringify({
      scenario: report.scenario,
      resizeToDefaults: report.resizeToDefaults,
      cycles: scenario.cycles,
      gcAvailable: report.gcAvailable,
      samples: report.samples,
      transactionMetrics: report.metrics
        ? {
            allocations: report.metrics.gfxFrameAllocations,
            releases: report.metrics.gfxFrameReleases,
            activeBytes: report.metrics.gfxFrameActiveBytes,
            peakBytes: report.metrics.gfxFramePeakBytes
          }
        : null,
      final: report.final
    }));
  });
}
