'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { Host } = require('../src/host');

function makeHost() {
  const host = new Host(
    {
      manifest: {
        id: 'test.s31-surface-flags',
        permissions: [],
        memory: { heap: 600000 }
      },
      assets: new Map()
    },
    { profile: 'fakepod-s31' }
  );
  host.memory = new WebAssembly.Memory({ initial: 10 });
  host.heap = 600000;
  return host;
}

function createSurface(host, width, height, flags) {
  const api = host.imports();
  const descriptor = 64;
  const output = 128;
  [24, 1, width, height, 0x1002, flags].forEach((value, index) =>
    host.u32(descriptor + index * 4, value)
  );
  assert.equal(api.aster_surface_create(descriptor, 24, output), 0);
  const handle = host.u32(output);
  return { api, handle, surface: host.handles.get(handle) };
}

function acquire(host, api, handle) {
  const output = 256;
  host.u32(output, 32);
  host.u32(output + 4, 1);
  assert.equal(api.aster_surface_acquire(handle, output, 32), 0);
  return {
    ptr: host.u32(output + 8),
    width: host.u32(output + 12),
    height: host.u32(output + 16),
    pitch: host.u32(output + 20),
    format: host.u32(output + 24),
    flags: host.u32(output + 28)
  };
}

test('full-panel no-copy surface is granted flags=1 and never receives an RGB565 ptr', () => {
  const host = makeHost();
  try {
    const { api, handle, surface } = createSurface(host, 460, 460, 1);
    assert.equal(surface.flags, 1);
    assert.equal(surface.ptr, 0);

    const info = acquire(host, api, handle);
    assert.equal(info.width, 460);
    assert.equal(info.height, 460);
    assert.equal(info.format, 0x1002);
    assert.equal(info.flags, 1);
    assert.equal(info.ptr, 0);
    assert.equal(surface.ptr, 0);
  } finally {
    host.stop();
  }
});

test('full-panel APP-owned surface uses flags=0 and receives an RGB565 ptr on acquire', () => {
  const host = makeHost();
  try {
    const { api, handle, surface } = createSurface(host, 460, 460, 0);
    assert.equal(surface.flags, 0);
    assert.equal(surface.ptr, 0);

    const info = acquire(host, api, handle);
    assert.equal(info.width, 460);
    assert.equal(info.height, 460);
    assert.equal(info.format, 0x1002);
    assert.equal(info.flags, 0);
    assert.ok(info.ptr > 0);
    assert.equal(surface.ptr, info.ptr);
  } finally {
    host.stop();
  }
});

test('partial surface cannot retain the no-copy flag and falls back to APP-owned RGB565 memory', () => {
  const host = makeHost();
  try {
    const { api, handle, surface } = createSurface(host, 320, 240, 1);
    assert.equal(surface.flags, 0);
    assert.equal(surface.ptr, 0);

    const info = acquire(host, api, handle);
    assert.equal(info.width, 320);
    assert.equal(info.height, 240);
    assert.equal(info.flags, 0);
    assert.ok(info.ptr > 0);
    assert.equal(surface.ptr, info.ptr);
  } finally {
    host.stop();
  }
});
