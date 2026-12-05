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
  // The deployed S31 target is the RISC-V build. Keep the exact SoC label
  // and unmeasured CPU details explicit rather than substituting ESP32-S3.
  soc: 'esp32-s31',
  arch: 3, // ASTER_ARCH_RISCV
  cpuFreqHz: 0,
  cpuCount: 0,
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
  // Simulator transaction budget: one committed RGBA canvas plus one private
  // draft canvas (4 bytes/pixel each). This is a host-side guard, not a claim
  // about physical S31 SRAM/PSRAM availability or DMA allocation.
  graphics: {
    frameMaxPixels: 460 * 460,
    frameMaxTransactionBytes: 460 * 460 * 4 * 2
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
