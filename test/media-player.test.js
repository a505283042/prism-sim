'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { PlayerAbi, SIZE, REQUEST_SIZE, STATE, CAPABILITIES } = require('../src/media-player');


function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'prism-media-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const shared = path.join(root, 'shared'), assets = path.join(root, 'assets');
  fs.mkdirSync(path.join(shared, 'music'), { recursive: true });
  fs.mkdirSync(assets);
  fs.writeFileSync(path.join(shared, 'music', '测试.wav'), 'test');
  fs.writeFileSync(path.join(assets, 'demo.flac'), 'test');
  const memory = Buffer.alloc(2048), events = [];
  let clock = 0;
  const host = {
    shared, pkg: { assetRoot: assets, assets: new Map([['demo.flac', Buffer.from('test')]]) },
    options: { mediaEpoch: 5 },
    now: () => clock,
    send: m => events.push(m),
    range: (p, n) => p >= 0 && n >= 0 && p + n <= memory.length,
    bytes: (p, n) => memory.subarray(p, p + n),
    u32: (p, v) => v === undefined ? memory.readUInt32LE(p) : memory.writeUInt32LE(v, p),
    string: (p, n) => memory.toString('utf8', p, p + n),
    struct(p, n, size) {
      if (n < size || !this.range(p, size) || this.u32(p) < size || this.u32(p + 4) !== 1) return false;
      memory.fill(0, p, p + size);
      this.u32(p, size);
      this.u32(p + 4, 1);
      return true;
    },
    virtual(p, n) {
      const [, area, ...parts] = this.string(p, n).split('/');
      const rel = parts.join('/');
      return { area, rel, path: path.join(shared, area, rel) };
    }
  };
  const player = new PlayerAbi(host);
  const p = 16, out = 512;
  const cmd = (command, value = 0, file = '') => {
    memory.fill(0, p, p + REQUEST_SIZE);
    [REQUEST_SIZE, 1, command, value].forEach((v, i) => host.u32(p + i * 4, v));
    memory.write(file, p + 16, 255, 'utf8');
    return player.control(p, REQUEST_SIZE);
  };
  const info = () => {
    host.u32(out, SIZE);
    host.u32(out + 4, 1);
    assert.equal(player.info(out, SIZE), 0);
    return memory.subarray(out, out + SIZE);
  };
  const accept = snapshot => player.feedback({ epoch: 5, snapshot: { request: events.at(-1).request, ...snapshot } });
  return { root, host, player, memory, events, cmd, info, accept, p, setClock: n => clock = n };
}

test('player ABI: exact layout, local capabilities and bounded UTF-8 strings', t => {
  const f = fixture(t);
  assert.equal(f.info().readUInt32LE(16), STATE.IDLE);
  assert.equal(f.info().readUInt32LE(8), CAPABILITIES);
  assert.equal(f.info().readUInt32LE(12), 1);
  f.player.feedback({ epoch: 5, snapshot: {
    state: STATE.PLAYING, error: -7, rate: 96000, bits: 24, channels: 2,
    position_ms: 1234, duration_ms: 300000, title: '曲'.repeat(100),
    artist: '歌手', album: '专辑', path: '/music/测试.wav'
  } });
  const b = f.info();
  assert.deepEqual([24, 28, 32, 36, 40, 44].map(o => b.readInt32LE(o)), [-7, 96000, 24, 2, 1234, 300000]);
  assert.equal(b.subarray(48, 240).toString('utf8').split('\0')[0], '曲'.repeat(63));
  assert.equal(b.subarray(240, 368).toString('utf8').split('\0')[0], '歌手');
  assert.equal(b.subarray(496, 752).toString('utf8').split('\0')[0], '/music/测试.wav');
  assert.ok(b.subarray(752, 796).every(x => x === 0));
  assert.equal(b.readUInt32LE(796), 1);
});
test('player ABI: firmware queue modes and transport commands', t => {
  const f = fixture(t);
  assert.equal(f.cmd(1, 3, '/music/测试.wav'), 0);
  f.accept({ state: STATE.PLAYING, duration_ms: 20000, path: '/music/测试.wav' });
  assert.equal(f.cmd(14, 3), 0);
  assert.equal(f.events.at(-1).command, 14);
  assert.equal(f.events.at(-1).value, 3);
  assert.equal(f.info().readUInt32LE(796), 3);
  f.accept({ state: STATE.PLAYING, queue_mode: 3, duration_ms: 20000, path: '/music/测试.wav' });
  assert.equal(f.info().readUInt32LE(796), 3);
  assert.equal(f.cmd(14, 4), -1);
  assert.equal(f.cmd(8), 0);
  assert.equal(f.events.at(-1).command, 8);
  f.accept({ state: STATE.OPENING, path: '/music/测试.wav' });
  assert.equal(f.cmd(9), 0);
  assert.equal(f.events.at(-1).command, 9);
});
test('player ABI: play, pause, resume, seek, stop and stale feedback', t => {
  const f = fixture(t);
  assert.equal(f.cmd(1, 3, '/music/测试.wav'), 0);
  assert.equal(f.events[0].file, fs.realpathSync(path.join(f.root, 'shared/music/测试.wav')));
  assert.equal(f.info().readUInt32LE(16), STATE.OPENING);
  f.player.feedback({ epoch: 5, snapshot: { request: 'old', state: STATE.IDLE } });
  assert.equal(f.info().readUInt32LE(16), STATE.OPENING);
  f.accept({ state: STATE.PLAYING, duration_ms: 20000, path: '/music/测试.wav' });
  assert.equal(f.cmd(2), 0);
  f.accept({ state: STATE.PAUSED, duration_ms: 20000, path: '/music/测试.wav' });
  assert.equal(f.cmd(5, 8000), 0);
  f.accept({ state: STATE.PAUSED, position_ms: 8000, duration_ms: 20000 });
  assert.equal(f.info().readUInt32LE(40), 8000);
  assert.equal(f.cmd(3), 0);
  f.accept({ state: STATE.PLAYING, duration_ms: 20000 });
  assert.equal(f.cmd(4), 0);
  f.player.feedback({ epoch: 4, snapshot: { request: f.events.at(-1).request, state: STATE.IDLE } });
  assert.equal(f.info().readUInt32LE(16), STATE.STOPPING);
  f.accept({ state: STATE.IDLE });
  assert.equal(f.info().readUInt32LE(16), STATE.IDLE);
});
test('player ABI: checked input, pending command, unsupported BT, invalid source', t => {
  const f = fixture(t);
  assert.equal(f.player.control(f.p, 8), -1);
  assert.equal(f.player.info(0, SIZE), -1);
  assert.equal(f.cmd(6), -3);
  assert.equal(f.cmd(1, 2, '/music/测试.wav'), -3);
  assert.equal(f.cmd(1, 3, '/music/not-audio.txt'), -3);
  assert.equal(f.cmd(2), -12);
  assert.throws(() => f.cmd(1, 3, '/music/missing.wav'), { code: 'ENOENT' });
  assert.equal(f.cmd(1, 3, '/assets/demo.flac'), 0);
  assert.equal(f.events[0].file, fs.realpathSync(path.join(f.root, 'assets/demo.flac')));
  assert.equal(f.cmd(1, 3, '/assets/demo.flac'), -5);
  f.setClock(6000);
  assert.equal(f.info().readUInt32LE(16), STATE.ERROR);
  assert.equal(f.cmd(4), 0);
});
test('player ABI rejects symlink and traversal outside media roots', t => {
  const f = fixture(t);
  fs.writeFileSync(path.join(f.root, 'outside.wav'), 'not a card file');
  assert.throws(() => f.cmd(1, 3, '/music/../../outside.wav'), { code: 'EPERM' });
  if (process.platform !== 'win32') {
    fs.symlinkSync(path.join(f.root, 'outside.wav'), path.join(f.root, 'shared/music/link.wav'));
    assert.throws(() => f.cmd(1, 3, '/music/link.wav'), { code: 'EPERM' });
  }
});
test('media service is opt-in and S31-only in real Host', t => {
  const { Host } = require('../src/host');
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'prism-host-media-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const pkg = { manifest: { id: 'test.player', requires: ['media-player'], permissions: ['fs'] }, assets: new Map() };
  for (const options of [{ profile: 'fakepod-s31' }, { profile: 'generic', mediaPlayer: true },
    { profile: 'fakepod-s31', mediaPlayer: true, noAudio: true }]) {
    assert.throws(() => new Host(pkg, { ...options, state: root }), /Required capability unavailable/);
  }
  const host = new Host(pkg, { profile: 'fakepod-s31', state: root, mediaPlayer: true, mediaEpoch: 1 });
  host.memory = new WebAssembly.Memory({ initial: 1 });
  const abi = host.imports();
  host.u32(16, SIZE);
  host.u32(20, 1);
  assert.equal(abi.aster_system_has_feature(23), 1);
  assert.equal(abi.aster_player_get_info(16, SIZE), 0);
  assert.equal(abi.aster_player_bt_list(16, 736), -3);
  assert.equal(host.u32(24), CAPABILITIES);
  assert.equal(host.u32(28), 1);
  host.stop();
});
