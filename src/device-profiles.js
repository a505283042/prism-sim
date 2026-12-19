'use strict';

// Profiles describe the guest-visible device contract. They do not emulate
// electrical interfaces, DMA timing, physical memory, or peripheral drivers.
const GENERIC = Object.freeze({
  id: 'generic',
  platform: 'simulator',
  board: 'aster.simulator',
  soc: 'portable-wasm',
  arch: 4,
  cpuFreqHz: 0,
  cpuCount: 1,
  ramInternal: 0,
  ramExternal: 0,
  flashSize: 0,
  width: 240,
  height: 320,
  maxTouchPoints: 2,
  features: ['display', 'touch', 'mouse', 'keyboard', 'accelerometer', 'gyroscope', 'filesystem', 'rtc', 'framebuffer'],
  display: {
    dpiX100: 9600,
    nativeFormat: 0x1002,
    supportedFormats: 1n << 2n,
    refreshRate: 60,
    orientation: 'portrait',
    controller: null,
    interface: 'canvas',
    teHz: null,
    qspiClockMHz: null
  },
  graphics: { frameMaxPixels: 153600 }
});

// Shared plain device metadata for CLI and the Python desktop picker.
const s31 = require('./fakepod-s31-profile.json');

const FAKEPOD_S31 = Object.freeze({
  ...s31,
  features: [
    ...new Set([
      ...(s31.features || []),
      'accelerometer',
      'gyroscope'
    ])
  ],
  display: {
    ...s31.display,
    supportedFormats: BigInt(s31.display.supportedFormats)
  },
  // Host-side transaction guard only; not physical S31 SRAM/PSRAM simulation.
  graphics: {
    frameMaxPixels: s31.width * s31.height,
    frameMaxTransactionBytes: s31.width * s31.height * 4 * 2
  }
});

const PROFILES = Object.freeze({
  generic: GENERIC,
  'fakepod-s31': FAKEPOD_S31
});

function getDeviceProfile(id = 'generic') {
  const profile = PROFILES[id];
  if (!profile) throw Error(`Unknown device profile: ${id}`);
  return profile;
}

function listDeviceProfiles() {
  return Object.values(PROFILES).map(({ id, board, width, height }) => ({
    id,
    board,
    width,
    height
  }));
}

module.exports = { getDeviceProfile, listDeviceProfiles };
