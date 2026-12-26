"""P1.3.3.4 native acceptance. Private assets copied into disposable SD root."""
import argparse
import json
import statistics
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from smoke_fairy_theme import fixture, pack_fixture


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


class Core:
    def __init__(self, core, sd, log, timeout):
        self.p = subprocess.Popen([str(core), '460', '460', str(sd)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
        self.watchdog = threading.Timer(timeout, self.p.kill)
        self.watchdog.daemon = True
        self.watchdog.start()
        self.frames = 0
        self.tick_ms = []

    def send(self, cmd):
        self.p.stdin.write((cmd + '\n').encode('ascii'))
        self.p.stdin.flush()

    def read(self, n):
        b = self.p.stdout.read(n)
        check(len(b) == n, f'Native protocol EOF (wanted {n}, got {len(b)})')
        return b

    def receive(self, kind, event=None):
        while True:
            magic, k, n = struct.unpack('<III', self.read(12))
            check(magic == 0x4d495341 and n <= 8 + 460 * 460 * 2, 'Invalid packet')
            data = self.read(n)
            if k == 1:
                check(n == 8 + 460 * 460 * 2 and struct.unpack_from('<II', data) == (460, 460),
                      'Invalid frame size')
                self.frames += 1
            elif k == 2:
                name, _, value = data.decode('utf-8', errors='replace').partition('\t')
                check(name != 'theme_error', f'Theme command rejected: {value}')
                if k == kind and name == event:
                    return value
            elif k == kind:
                return data

    def tick(self, count=1):
        for _ in range(count):
            t = time.perf_counter()
            self.send('T 16')
            self.receive(4)
            self.tick_ms.append((time.perf_counter() - t) * 1000)

    def stats(self):
        self.send('FA stats')
        d = json.loads(self.receive(2, 'fairy_stats'))
        check(d['bytes'] == d['live'], f'Bitmap accounting mismatch: {d}')
        check(d['max_read'] <= 32768, f'Stream chunk exceeds budget: {d}')
        return d

    def theme(self, expected):
        self.send('FA ?')
        actual = self.receive(2, 'theme')
        check(actual == expected, f'Expected {expected}, got {actual}')

    def unloaded(self):
        d = self.stats()
        check(not d['ready'] and not d['pending'] and d['live'] == 0
              and d['allocs'] == d['frees'] and d['mounts'] == d['unmounts']
              and not d['pack_live'] and d['pack_opens']==d['pack_closes'],
              f'Unreleased resources: {d}')
        return d

    def close(self, success):
        try:
            if self.p.poll() is None:
                if success:
                    self.send('Q')
                    check(self.p.wait(timeout=5) == 0, 'Core did not exit cleanly')
                else:
                    self.p.kill()
        finally:
            self.watchdog.cancel()
            if self.p.poll() is None:
                self.p.kill()
            self.p.wait()
            self.p.stdin.close()
            self.p.stdout.close()


def accept(core, sd, log, cycles, timeout, report, packed=False):
    c = Core(core, sd, log, timeout)
    success = False
    try:
        for cmd in ('I 1', 'C', 'R', 'FA day'):
            c.send(cmd)
        c.tick(40)
        c.theme('flux')
        c.unloaded()
        c.send('FA fairy')
        c.tick(20)
        c.theme('fairy')
        d = c.stats()
        check(d['ready'] and not d['night'] and d['live'] > 0, f'Day mount failed: {d}')
        c.tick(100)
        day = c.stats()
        check(day['shown_state'] == [0, 0] and all(a > b for a, b in
              zip(day['presented'], d['presented'])), f'Day animation stalled: {day}')
        check(day['reads'] > 0 and day['read_bytes'] > 0, f'No stream activity: {day}')
        if packed:
            check(day['pack_live']==2 and day['pack_seeks']>d['pack_seeks'] and day['legacy_opens']==0, f'PRAP streaming not active: {day}')
        report['day'] = day
        c.send('FA night')
        c.tick(125)
        night = c.stats()
        check(night['night'] and night['shown_state'] == [2, 2] and all(a > b for a, b in
              zip(night['presented'], day['presented'])), f'Night / sleep failed: {night}')
        report['night'] = night
        # Switch while a frame may be in flight; no assumption on asset frame sizes.
        c.send('H')
        c.tick(4)
        report['app_hide'] = c.unloaded()
        c.send('R')
        c.tick(20)
        c.theme('fairy')
        check(c.stats()['ready'], 'Fairy did not resume after app')
        c.send('FA flux')
        c.tick(20)
        c.theme('flux')
        c.unloaded()
        # Compare day-to-day / night-to-night memory rather than different variants.
        live_by_variant = {}
        for i in range(cycles):
            variant = 'day' if i % 2 == 0 else 'night'
            c.send('FA ' + variant)
            c.send('FA fairy')
            c.tick(20)
            c.theme('fairy')
            d = c.stats()
            check(d['ready'] and bool(d['night']) == (variant == 'night') and d['live'] > 0
                  and d['errors'] == 0, f'Mount cycle {i+1}: {d}')
            if packed:check(d['pack_live']==2 and d['legacy_opens']==0,f'PRAP mount failed: {d}')
            baseline = live_by_variant.setdefault(variant, d['live'])
            check(d['live'] == baseline, f'Live bytes drift on {variant}: {d}')
            c.send('FA flux')
            c.tick(20)
            c.theme('flux')
            end = c.unloaded()
            report['cycles_completed'] = i + 1
            report['last_unloaded'] = end
            if (i+1) % 10 == 0 or i+1 == cycles:
                print(f'PASS {i+1}/{cycles} switch cycles; live=0', flush=True)
        report['mounted_bytes'] = live_by_variant
        report['submitted_frames'] = c.frames
        report['host_tick_roundtrip_ms'] = {
            'median': round(statistics.median(c.tick_ms), 3),
            'p95': round(sorted(c.tick_ms)[int(.95*(len(c.tick_ms)-1))], 3),
            'max': round(max(c.tick_ms), 3),
            'note': 'Host pipe/render round trip; not S31 frame time or audio QoS.'
        }
        check(c.frames > 0, 'No display frames submitted')
        success = True
    finally:
        c.close(success)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--core', type=Path, required=True)
    p.add_argument('--firmware', type=Path, required=True)
    p.add_argument('--assets', type=Path, help='Extracted fairy folder (scene.prac at root)')
    p.add_argument('--packed',action='store_true',help='Pack assets in disposable SD root; verify PRAP lifecycle')
    p.add_argument('--cycles', type=int, default=20)
    p.add_argument('--timeout', type=int, default=300)
    p.add_argument('--report', type=Path, required=True)
    a = p.parse_args()
    check(1 <= a.cycles <= 1000 and a.timeout > 0, 'Invalid cycles/timeout')
    if a.assets:
        check((a.assets / 'scene.prac').is_file(), 'Expected extracted fairy folder containing scene.prac')
    a.report.parent.mkdir(parents=True, exist_ok=True)
    report = {'schema': 1, 'scope': 'native scene bitmap lifecycle',
              'assets': 'private' if a.assets else 'synthetic layered', 'cycles_requested': a.cycles,
              'cycles_completed': 0, 'result': 'FAIL'}
    try:
        with tempfile.TemporaryDirectory(prefix='fairy-accept-') as tmp, \
                a.report.with_suffix('.log').open('wb') as log:
            sd = Path(tmp)
            fixture(sd, a.firmware.resolve(), 'layout', a.assets.resolve() if a.assets else None)
            if a.packed:
                root=sd/'prism/themes/fairy'
                if not list(root.rglob('*.prap')):pack_fixture(root,a.firmware.resolve(),'pack')
            report['packed']=a.packed
            accept(a.core.resolve(), sd, log, a.cycles, a.timeout, report,a.packed)
        report['result'] = 'PASS'
    except Exception as exc:
        report['error'] = str(exc)
        raise
    finally:
        a.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(f"{report['result']}: {a.report}", flush=True)


if __name__ == '__main__':
    main()
