'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');

const root = path.resolve(__dirname, '..');
const fixture = process.env.ASTER_SIM_2048_AST;

test('native desktop bridge installs and runs the SDK example on the S31 Host', {
  skip: !fixture,
  timeout: 30000
}, async () => {
  const state = fs.mkdtempSync(path.join(os.tmpdir(), 'prism-desktop-s31-'));
  const child = spawn(process.execPath, [path.join(root, 'src/desktop-bridge.js')], {
    stdio: ['pipe', 'pipe', 'pipe']
  });
  const queue = [];
  let failure, stderr = '', wake;
  child.stderr.on('data', data => { stderr += data; });
  child.on('error', e => { failure = e; wake?.(); });
  const closed = new Promise(resolve => child.once('close', (code) => {
    failure = new Error('Bridge closed: ' + code + ' ' + stderr);
    wake?.();
    resolve();
  }));
  const lines = readline.createInterface({ input: child.stdout });
  lines.on('line', line => {
    try { queue.push(JSON.parse(line)); }
    catch (e) { failure = e; }
    wake?.();
  });
  const send = m => child.stdin.write(JSON.stringify(m) + '\n');
  async function waitFor(type) {
    const end = Date.now() + 10000;
    while (Date.now() < end) {
      if (failure) throw failure;
      while (queue.length) {
        const m = queue.shift();
        if (m.type === 'error' || m.type === 'import-failed' || m.error)
          throw Error(m.message || m.error);
        if (m.type === type) return m;
      }
      await new Promise(resolve => {
        const timeout = setTimeout(() => { wake = null; resolve(); }, 100);
        wake = () => { clearTimeout(timeout); wake = null; resolve(); };
      });
    }
    throw Error('Bridge timed out waiting for ' + type + ': ' + stderr);
  }
  try {
    // Matches the Qt bridge_profile_options() S31 branch. Do not send deviceProfile:
    // that would bypass the full named Host profile / transaction budget.
    send({ type: 'configure', options: { state, profile: 'fakepod-s31',
      width: 460, height: 460, noAudio: true } });
    await waitFor('home');
    send({ type: 'import', file: path.resolve(fixture) });
    const imported = await waitFor('imported');
    send({ type: 'start', id: imported.id });
    const ready = await waitFor('ready');
    assert.equal(ready.width, 460);
    assert.equal(ready.height, 460);
    assert.deepEqual(ready.profile, {
      id: 'fakepod-s31', board: 'fakepod-s31', soc: 'esp32-s31',
      ramExternal: 16 * 1024 * 1024, frameMaxPixels: 460 * 460
    });
    const frame = await waitFor('frame');
    const png = Buffer.from(frame.data, 'base64');
    assert.equal(png.readUInt32BE(16), 460);
    assert.equal(png.readUInt32BE(20), 460);
    send({ type: 'touch', action: 1, x: 20, y: 20, slot: 0 });
    send({ type: 'touch', action: 3, x: 20, y: 20, slot: 0 });
    send({ type: 'home' });
    await waitFor('home');
    assert.ok(fs.existsSync(path.join(state, 'registry.json')));
  } finally {
    child.kill();
    await closed;
    lines.close();
    fs.rmSync(state, { recursive: true, force: true });
  }
});
