'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { Host } = require('../src/host');
const { parse } = require('../src/cli');
const { getDeviceProfile, listDeviceProfiles } = require('../src/device-profiles');

function hostFor(profile = 'fakepod-s31') {
  const host = new Host(
    { manifest: { id: 'test.s31-profile', permissions: [] }, assets: new Map() },
    { profile }
  );
  host.memory = new WebAssembly.Memory({ initial: 2 });
  host.heap = 16384;
  return host;
}

test('fakepod-s31 is a named profile with the board display geometry', () => {
  const profile = getDeviceProfile('fakepod-s31');
  assert.equal(profile.id, 'fakepod-s31');
  assert.equal(profile.board, 'fakepod-s31');
  assert.equal(profile.soc, 'esp32-s31');
  assert.equal(profile.arch, 3); // ASTER_ARCH_RISCV
  assert.equal(profile.width, 460);
  assert.equal(profile.height, 460);
  assert.equal(profile.display.controller, 'CO5300');
  assert.equal(profile.display.interface, 'QSPI');
  assert.equal(profile.display.qspiClockMHz, 80);
  assert.equal(profile.display.teHz, 59.86);
  assert.equal(profile.graphics.frameMaxPixels, 460 * 460);
  assert.equal(profile.graphics.frameMaxTransactionBytes, 460 * 460 * 8);
  assert.deepEqual(
    listDeviceProfiles().map(p => p.id).sort(),
    ['fakepod-s31', 'generic']
  );
});

test('CLI profile selects 460x460 by default and explicit resolution overrides it', () => {
  const selected = parse(['demo.ast', '--profile', 'fakepod-s31']);
  assert.equal(selected.profile, 'fakepod-s31');
  assert.equal(selected.width, 460);
  assert.equal(selected.height, 460);
  const overridden = parse(['demo.ast', '--profile', 'fakepod-s31', '--resolution', '320x240']);
  assert.equal(overridden.width, 320);
  assert.equal(overridden.height, 240);
  assert.throws(() => parse(['demo.ast', '--profile', 'not-a-board']), /Unknown device profile/);
});

test('S31 ABI system and display info report profile identity and known capacities', t => {
  const host = hostFor();
  try {
    const api = host.imports();
    host.u32(512, 128);
    host.u32(516, 1);
    assert.equal(api.aster_system_get_info(512, 128), 0);
    assert.equal(host.string(524, 16).split('\0')[0], 'esp-idf');
    assert.equal(host.string(540, 40).split('\0')[0], 'fakepod-s31');
    assert.equal(host.string(580, 24).split('\0')[0], 'esp32-s31');
    assert.equal(host.u32(604), 3); // RISC-V
    assert.equal(host.u32(608), 0); // CPU frequency not asserted by profile
    assert.equal(host.u32(612), 0); // CPU count not yet confirmed
    assert.equal(host.u32(616), 0); // Internal SRAM not asserted
    assert.equal(host.u32(620), 16 * 1024 * 1024); // Current S31 16 MiB board profile
    assert.equal(host.u32(624), 16 * 1024 * 1024); // Flash capacity metadata

    host.u32(768, 56);
    host.u32(772, 1);
    assert.equal(api.aster_display_get_info(0, 768, 56), 0);
    assert.equal(host.u32(776), 460);
    assert.equal(host.u32(780), 460);
    assert.equal(host.u32(784), 0); // Unknown physical DPI
    assert.equal(host.u32(788), 0x1002); // RGB565
    assert.equal(host.u32(800), 60); // Nominal refresh; not TE/DMA simulation
    assert.equal(host.u32(804), 0); // Portrait

    host.u32(832, 20);
    host.u32(836, 1);
    assert.equal(api.aster_input_get_info(832, 20), 0);
    assert.equal(host.u32(844), 2); // Simulator input fixture, not panel limit

    // Physical capacity metadata must not imply a simulated PSRAM allocator.
    assert.equal(api.aster_system_has_feature(13), 0);
    assert.equal(api.aster_system_has_feature(8), 0);
    assert.equal(api.aster_system_has_feature(23), 0);
    assert.equal(api.aster_system_has_feature(0), 1);
    assert.equal(api.aster_system_has_feature(1), 1);
  } finally {
    host.stop();
  }
});

test('generic profile remains backward compatible with existing default dimensions', () => {
  const selected = parse(['demo.ast']);
  assert.equal(selected.profile, 'generic');
  assert.equal(selected.width, 240);
  assert.equal(selected.height, 320);
  const host = hostFor('generic');
  try {
    assert.equal(host.width, 240);
    assert.equal(host.height, 320);
    assert.equal(host.deviceProfile.board, 'aster.simulator');
  } finally {
    host.stop();
  }
});
