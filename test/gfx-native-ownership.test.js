'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const path = require('node:path');

test('native Canvas ownership transfers and release paths are observable', t => {
  const runner = path.join(__dirname, 'gfx-native-ownership-scenario.js');
  const result = spawnSync(
    process.execPath,
    ['--expose-gc', runner],
    { encoding: 'utf8', timeout: 120000, maxBuffer: 4 * 1024 * 1024 }
  );
  assert.equal(result.error, undefined, result.error?.message);
  assert.equal(result.status, 0, result.stderr || result.stdout);

  const report = JSON.parse(result.stdout);
  assert.equal(report.scenario, 'native-canvas-ownership-audit');
  assert.equal(report.canvasPackageVersion, '0.1.100');
  assert.equal(report.weakRefPreflight, true);
  assert.deepEqual(report.zeroDimensionSetter, {
    afterWidthZero: { width: 350, height: 460 },
    afterHeightZero: { width: 350, height: 150 },
    disposeMethod: false
  });
  assert.ok(report.trackedCanvasCount >= 10);
  assert.ok(report.trackedRoles.standalone >= 1);
  assert.ok(report.trackedRoles.screen >= 1);
  assert.ok(report.trackedRoles.surface >= 2);
  assert.ok(report.trackedRoles['surface-flush-temp'] >= 1);
  assert.ok(report.trackedRoles['gfx-frame'] >= 4);
  assert.ok(report.trackedRoles['image-decode-source'] >= 4);
  assert.ok(report.trackedRoles['image-decode-result'] >= 4);

  const expectedStages = [
    'standalone Canvas and Context cycle is collectible',
    'Camera decode releases source Canvas',
    'Host.camera owns decoded camera Canvas',
    'Surface flush releases temporary Canvas',
    'Cancel releases draft Canvas and context',
    'Commit releases replaced surface Canvas',
    'Commit transfers draft ownership to surface',
    'Surface destroy releases active draft',
    'Surface destroy releases committed Canvas',
    'Bitmap load releases decode source Canvas',
    'Bitmap handle owns decoded Canvas',
    'Bitmap free releases decoded Canvas',
    'Image probe releases decode source Canvas',
    'Image probe releases decoded Canvas',
    'Image render releases decode source Canvas',
    'Image render releases decoded Canvas',
    'Host.stop releases active draft',
    'Host.stop clears surface handles',
    'Host.stop clears bitmap handles',
    'Host.stop leaves camera reachable through Host.camera',
    'Host.stop leaves screen reachable through Host.screen',
    'Dropping Host.camera releases camera Canvas and context',
    'Dropping Host.screen releases screen Canvas and context'
  ];
  for (const stage of expectedStages) {
    assert.ok(report.transitions.some(item => item.stage === stage), 'missing ownership transition: ' + stage);
  }

  for (const transition of report.transitions) {
    assert.equal(transition.canvasAlive, transition.contextAlive, transition.stage);
  }

  t.diagnostic(JSON.stringify(report));
});
