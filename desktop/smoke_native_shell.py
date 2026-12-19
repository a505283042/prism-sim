"""Exercise the real native C/LVGL desktop binary without a Qt window."""
import argparse
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


def smoke(core, firmware):
    width = height = 460
    with tempfile.TemporaryDirectory(prefix='prism-shell-smoke-') as directory:
        sd = Path(directory)
        fonts = sd / 'aster/fonts'
        fonts.mkdir(parents=True)
        (sd / 'aster/apps').mkdir()
        (sd / 'aster/system/kv').mkdir(parents=True)
        for font in (firmware / 'resources/fonts').glob('ui_*.cpfont'):
            shutil.copy2(font, fonts / font.name)
        # UI readiness, registry, idle/render, APP hand-off, and return home.
        data = b'I 1\nC\nA\ttest.demo\tDemo\tDesktop fixture\t1.0\ttool\nR\n'
        data += b'T 16\n' * 40
        data += b'H\nB ' + str(width * height * 2).encode() + b'\n'
        data += b'\x1f\x00' * (width * height)
        data += b'T 16\n' * 3
        data += b'R\nT 16\n' + b'T 16\n' * 40
        data += b'Q\n'
        result = subprocess.run([str(core), str(width), str(height), str(sd)],
                                input=data, capture_output=True, timeout=40)
        if result.returncode:
            raise RuntimeError(f'Native shell exit {result.returncode}: {result.stderr.decode(errors="replace")}')
        offset = 0
        frames = acks = 0
        distinct = set()
        while offset < len(result.stdout):
            magic, kind, size = struct.unpack_from('<III', result.stdout, offset)
            assert magic == 0x4d495341
            offset += 12
            body = result.stdout[offset:offset + size]
            assert len(body) == size
            offset += size
            if kind == 1:
                w, h = struct.unpack_from('<II', body)
                assert (w, h) == (460, 460)
                assert size == 8 + 460 * 460 * 2
                frames += 1
                import hashlib
                distinct.add(hashlib.sha256(body[8:]).digest())
            elif kind == 4:
                assert size == 0
                acks += 1
        assert acks == 84, acks
        assert frames >= 2 and len(distinct) >= 2, (frames, len(distinct))
        print(f'PrismOS native shell PASS: {frames} 460x460 frames, {acks} tick acknowledgments, {len(distinct)} distinct images')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core', required=True, type=Path)
    parser.add_argument('--firmware', required=True, type=Path)
    args = parser.parse_args()
    smoke(args.core.resolve(), args.firmware.resolve())
