"""Run the real LVGL native core with a disposable virtual SD layout.

This tests desktop input, launch handoff and return (the existing Qt/WASM
tests independently cover real guest execution). No physical SD is touched.
"""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

FIXTURE = Path(__file__).resolve().parent / "fixtures/external-theme/layout.json"
PATH = Path("aster/themes/prism.preview/desktop/layout.json")
PREF = Path("aster/system/kv/prism.ui.theme")
TICKS = b"T 16\n" * 36
QUERY = b"M ?\n"
# Cold boot includes FLUX splash minimum and font warm-up before preference restore.
BOOT = (b"I 1\nC\nA\ttest.demo\tDemo\tFixture\t1.0\ttool\n"
        b"A\ttest.music\tMusic\tFixture\t1.0\ttool\nR\n" + b"T 16\n" * 160)


def click(x, y):
    return (f"P 1 {x} {y} 0\n".encode() + b"T 16\n" * 6 +
            f"P 3 {x} {y} 0\n".encode() + b"T 16\n" * 10)


def rgb565(color):
    n = int(color[1:], 16)
    return ((n >> 19) << 11) | (((n >> 8) & 255) >> 2 << 5) | ((n & 255) >> 3)


def run(core, sd, commands):
    p = subprocess.run([str(core), "460", "460", str(sd)],
                       input=commands + b"Q\n", capture_output=True, timeout=50)
    if p.returncode:
        raise RuntimeError(f"native core exit {p.returncode}: {p.stderr.decode(errors='replace')}")
    events, pixels = [], set()
    offset = acks = 0
    while offset < len(p.stdout):
        magic, kind, size = struct.unpack_from("<III", p.stdout, offset)
        offset += 12
        assert magic == 0x4D495341 and offset + size <= len(p.stdout)
        body = p.stdout[offset:offset + size]
        offset += size
        if kind == 1:
            assert struct.unpack_from("<II", body) == (460, 460)
            assert size == 8 + 460 * 460 * 2
            pixels.add(struct.unpack_from("<H", body, 8 + (2 * 460 + 2) * 2)[0])
        elif kind == 2:
            action, _, value = body.decode("utf-8", errors="strict").partition("\t")
            events.append((action, value))
        elif kind == 4:
            assert size == 0
            acks += 1
    assert acks > 0 and pixels, (acks, pixels)
    return events, pixels, p.stderr.decode(errors="replace")


def make_sd(sd, firmware):
    for rel in ("aster/fonts", "aster/apps", "aster/system/kv", str(PATH.parent)):
        (sd / rel).mkdir(parents=True, exist_ok=True)
    for font in (firmware / "resources/fonts").glob("ui_*.cpfont"):
        shutil.copy2(font, sd / "aster/fonts" / font.name)


def require(events, action, values):
    got = [value for kind, value in events if kind == action]
    assert got == values, (action, got, values, events)


def smoke(core, firmware):
    with tempfile.TemporaryDirectory(prefix="prism-external-poc-") as directory:
        root = Path(directory)
        sd = root / "valid"
        make_sd(sd, firmware)
        doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
        shutil.copy2(FIXTURE, sd / PATH)
        # From FLUX select the external layout, launch row 0 with real
        # pointer events, reject theme switching during foreground APP,
        # remount the same theme and launch row 1, then tap FLUX rescue.
        commands = (BOOT + QUERY + b"M prism.preview\n" + TICKS + QUERY +
                    click(230, 140) + b"H\nM flux\n" + TICKS + QUERY +
                    b"R\n" + TICKS + QUERY + click(230, 188) + b"H\nR\n" +
                    TICKS + QUERY + click(230, 420) + TICKS + QUERY)
        events, pixels, logs = run(core, sd, commands)
        require(events, "theme", ["flux", "prism.preview", "prism.preview",
                                  "prism.preview", "prism.preview", "flux"])
        require(events, "theme_request", ["queued", "rejected"])
        require(events, "launch", ["test.demo", "test.music"])
        assert rgb565(doc["palette"]["bg"]) in pixels, (pixels, logs)
        assert (sd / PREF).read_bytes() == b"flux\0"
        print("PASS: external layout paint, two touch launches, APP return, busy rejection, FLUX rescue")

        # A different data file changes both color and component coordinates:
        # first list row is now at the top, not the original y=140.
        sd = root / "reordered"
        make_sd(sd, firmware)
        doc["palette"]["bg"] = "#522E81"
        children = doc["layout"]["children"]
        children.insert(0, children.pop(2))
        (sd / PATH).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        events, pixels, _ = run(core, sd, BOOT + b"M prism.preview\n" + TICKS +
                                QUERY + click(230, 40) + b"H\nR\n" + TICKS + QUERY)
        require(events, "theme", ["prism.preview", "prism.preview"])
        require(events, "launch", ["test.demo"])
        assert rgb565(doc["palette"]["bg"]) in pixels
        assert (sd / PREF).read_bytes() == b"prism.preview\0"
        # A fresh process restores a previously saved valid theme.
        events, _, _ = run(core, sd, BOOT + QUERY)
        require(events, "theme", ["prism.preview"])
        assert (sd / PREF).read_bytes() == b"prism.preview\0"
        (sd / PATH).unlink()
        events, _, _ = run(core, sd, BOOT + QUERY)
        require(events, "theme", ["flux"])
        assert (sd / PREF).read_bytes() == b"flux\0"
        print("PASS: layout order and palette driven by file; restart restore and missing-file rollback")

        sd = root / "invalid"
        make_sd(sd, firmware)
        (sd / PATH).write_text('{"schema":2}', encoding="utf-8")
        events, _, _ = run(core, sd, BOOT + b"M prism.preview\n" + TICKS + QUERY)
        require(events, "theme", ["flux"])
        require(events, "launch", [])
        assert (sd / PREF).read_bytes() == b"flux\0"
        print("PASS: invalid layout rollback with no launch")

        # Reparse/symlink tests are exercised on the Linux CI native port.
        sd = root / "symlink"
        make_sd(sd, firmware)
        try:
            (sd / PATH).symlink_to(FIXTURE.resolve())
        except (OSError, NotImplementedError):
            print("SKIP: this host cannot create a symlink")
        else:
            events, _, _ = run(core, sd, BOOT + b"M prism.preview\n" + TICKS + QUERY)
            require(events, "theme", ["flux"])
            print("PASS: external layout symlink rejected")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--core", type=Path, required=True)
    ap.add_argument("--firmware", type=Path, required=True)
    a = ap.parse_args()
    smoke(a.core.resolve(), a.firmware.resolve())
