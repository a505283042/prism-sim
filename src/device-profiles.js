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

const FAKEPOD_S31 = Object.freeze({
  id: 'fakepod-s31',
  platform: 'esp-idf',
  board: 'fakepod-s31',
  // ESP32-S3 is the target inferred from the project's N16R8 board identity.
  // Keep CPU clock and internal SRAM unset until the board configuration
  // supplies authoritative values.
  soc: 'esp32-s3',
  arch: 1, // ASTER_ARCH_XTENSA
  cpuFreqHz: 0,
  cpuCount: 2,
  ramInternal: 0,
  ramExternal: 8 * 1024 * 1024,
  flashSize: 16 * 1024 * 1024,
  width: 460,
  height: 460,
  // Two points are the simulator's default input fixture, not a verified
  // controller limit for the physical S31 touch panel.
  maxTouchPoints: 2,
  features: ['display', 'touch', 'filesystem', 'framebuffer'],
  display: {
    dpiX100: 0,
    nativeFormat: 0x1002,
    supportedFormats: 1n << 2n,
    refreshRate: 60,
    orientation: 'portrait',
    controller: 'CO5300',
    interface: 'QSPI',
    qspiClockMHz: 80,
    teHz: 59.86
  },
  // Deliberately retains the non-P4 safe frame budget until P1.3.3.0c.3
  // defines and validates a dedicated 460x460 staging allocation policy.
  graphics: { frameMaxPixels: 153600 }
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
