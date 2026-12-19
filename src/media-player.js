'use strict';

// ABI 4.5 player.h. Only the explicitly configured desktop S31 backend
// advertises this optional system service. The Qt process owns playback;
// this adapter is a bounded, synchronous ABI view of its latest snapshot.
const fs = require('node:fs');
const path = require('node:path');
const { randomUUID } = require('node:crypto');

const SIZE = 800, REQUEST_SIZE = 272;
// WAV, FLAC, system output, firmware auto-next, firmware queue modes; no Bluetooth/spectrum.
const CAPABILITIES = 1 | 2 | 64 | 128 | 256;
const STATE = Object.freeze({ IDLE: 0, OPENING: 1, PLAYING: 2, PAUSED: 3, ENDED: 4, ERROR: 5, STOPPING: 6 });
const COMMAND = Object.freeze({
  PLAY: 1, PAUSE: 2, RESUME: 3, STOP: 4, SEEK: 5,
  NEXT: 8, PREVIOUS: 9, SET_QUEUE_MODE: 14
});
const QUEUE_MODE = Object.freeze({ SEQUENCE: 0, REPEAT_ALL: 1, REPEAT_ONE: 2, SHUFFLE: 3 });
const idle = () => ({
  state: STATE.IDLE, error: 0, queue_mode: QUEUE_MODE.REPEAT_ALL, path: '', request: null
});
function uint32(value) {
  return Number.isFinite(value) ? Math.max(0, Math.min(0xffffffff, Math.floor(value))) : 0;
}
function textField(host, offset, capacity, text) {
  if (typeof text !== 'string') return;
  // Bound the UTF-8 string, not JS code units; preserve a NUL terminator.
  const b = Buffer.from(text.replace(/\0/g, ''));
  let end = Math.min(b.length, capacity - 1);
  while (end < b.length && (b[end] & 0xc0) === 0x80) end--;
  b.copy(host.bytes(offset, capacity), 0, 0, end);
}
function within(base, file) {
  const relative = path.relative(base, file);
  return relative !== '..' && !relative.startsWith('..' + path.sep) && !path.isAbsolute(relative);
}

class PlayerAbi {
  constructor(host, snapshot) {
    this.host = host;
    this.snapshot = { ...idle(), ...snapshot };
    this.pending = null;
  }

  feedback(message) {
    if (message.epoch !== this.host.options.mediaEpoch || !message.snapshot) return;
    const s = message.snapshot;
    if (!Number.isInteger(s.state) || s.state < 0 || s.state > 6) return;
    // A buffered update from the previous decoder/command must not undo an
    // accepted play/stop/seek before Qt has acknowledged the new request.
    if (this.pending && s.request !== this.pending.request) return;
    this.pending = null;
    this.snapshot = { ...idle(), ...s };
  }

  expire() {
    if (this.pending && this.host.now() - this.pending.since > 5000) {
      this.pending = null;
      this.snapshot = { ...this.snapshot, state: STATE.ERROR, error: -7 };
    }
  }

  info(p, n) {
    this.expire();
    const h = this.host, s = this.snapshot;
    if (!p || !h.struct(p, n, SIZE)) return -1;
    h.u32(p + 8, CAPABILITIES);
    h.u32(p + 12, 1); // ASTER_PLAYER_LOCAL, including idle.
    h.u32(p + 16, uint32(s.state));
    h.bytes(p + 24, 4).writeInt32LE(Number.isInteger(s.error) ? Math.max(-2147483648, Math.min(2147483647, s.error)) : 0);
    [s.rate, s.bits, s.channels, s.position_ms, s.duration_ms].forEach((v, i) => h.u32(p + 28 + i * 4, uint32(v)));
    textField(h, p + 48, 192, s.title);
    textField(h, p + 240, 128, s.artist);
    textField(h, p + 368, 128, s.album);
    textField(h, p + 496, 256, s.path);
    // Device, flags and reserved[0..2] stay zero: no simulated BT or DSP data.
    h.u32(p + 796, uint32(s.queue_mode));
    return 0;
  }

  resolveSource(p, length) {
    const h = this.host, virtual = h.virtual(p, length);
    let base, file;
    if (virtual.area === 'assets') {
      if (!h.pkg.assets.has(virtual.rel) || !h.pkg.assetRoot)
        throw Object.assign(Error('Missing installed audio asset'), { code: 'ENOENT' });
      base = fs.realpathSync(h.pkg.assetRoot);
      file = fs.realpathSync(path.join(base, virtual.rel));
    } else if (virtual.area === 'music') {
      base = fs.realpathSync(path.join(h.shared, 'music'));
      file = fs.realpathSync(virtual.path);
    } else {
      throw Object.assign(Error('Player accepts only /music or /assets'), { code: 'EPERM' });
    }
    if (!within(base, file))
      throw Object.assign(Error('Player source escapes card'), { code: 'EPERM' });
    if (!fs.statSync(file).isFile())
      throw Object.assign(Error('Player source is not a file'), { code: 'EINVAL' });
    return file;
  }

  control(p, n) {
    const h = this.host;
    // Do not clear a guest input struct; validate its full bounds first.
    if (!p || !Number.isInteger(n) || n < REQUEST_SIZE || !h.range(p, REQUEST_SIZE) ||
        h.u32(p) < REQUEST_SIZE || h.u32(p + 4) !== 1) return -1;
    const command = h.u32(p + 8), value = h.u32(p + 12);
    if (!Object.values(COMMAND).includes(command)) return -3;
    if (command === COMMAND.SET_QUEUE_MODE &&
        !Object.values(QUEUE_MODE).includes(value)) return -1;
    this.expire();
    if (this.pending && command !== COMMAND.STOP) return -5;
    let next = { ...this.snapshot }, file;
    if (command === COMMAND.PLAY) {
      if (![1, 3].includes(value)) return value === 2 ? -3 : -1;
      const name = h.bytes(p + 16, 256), end = name.indexOf(0);
      if (end <= 0) return -1;
      const virtual = h.string(p + 16, end);
      if (!/\.(mp3|wav|flac)$/i.test(virtual)) return -3;
      file = this.resolveSource(p + 16, end);
      next = { ...idle(), path: virtual, title: path.basename(virtual, path.extname(virtual)), state: STATE.OPENING };
    } else if (command === COMMAND.SET_QUEUE_MODE) {
      next.queue_mode = value;
    } else if (command === COMMAND.NEXT || command === COMMAND.PREVIOUS) {
      // The Qt media service owns the system playlist and responds with feedback.
    } else if (command === COMMAND.STOP) {
      next.state = STATE.STOPPING;
    } else if (command === COMMAND.PAUSE) {
      if (next.state !== STATE.PLAYING) return -12;
    } else if (command === COMMAND.RESUME) {
      if (next.state !== STATE.PAUSED) return -12;
    } else if (command === COMMAND.SEEK) {
      if (![STATE.PLAYING, STATE.PAUSED, STATE.ENDED].includes(next.state) || !next.duration_ms) return -12;
    }
    const request = randomUUID();
    this.pending = { request, since: h.now() };
    this.snapshot = { ...next, request };
    h.send({
      type: 'media-command', epoch: h.options.mediaEpoch, request, command,
      value, ...(file ? { file, path: next.path } : {})
    });
    return 0;
  }
}
module.exports = {
  PlayerAbi, SIZE, REQUEST_SIZE, CAPABILITIES, STATE, COMMAND, QUEUE_MODE, idle
};
