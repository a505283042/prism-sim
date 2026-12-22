"""Native LVGL Storybook acceptance with synthetic raw assets, not user artwork."""
import argparse
import json
from pathlib import Path
import struct
import tempfile
from smoke_external_theme import BOOT, TICKS, QUERY, click, make_sd, run, require, PREF

SCENE = Path("aster/themes/prism.storybook")
PERIODS = ["dawn", "morning", "afternoon", "dusk", "night"]
COLORS = [0xfda0, 0x04ff, 0x07e0, 0xf81f, 0x2010]

def scene(sd):
    root = sd / SCENE
    (root / "backgrounds").mkdir(parents=True)
    paths = {name: f"backgrounds/bg-{name}.rgb565" for name in PERIODS}
    doc = dict(schema=1, kind="desktop-scene", id="prism.storybook", version=1,
               board="fakepod-s31", width=460, height=460, backgrounds=paths, sprites=[])
    for name, color in zip(PERIODS, COLORS):
        (root / paths[name]).write_bytes(struct.pack("<H", color) * (460 * 460))
    (root / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
    return root, doc

def smoke(core, firmware):
    with tempfile.TemporaryDirectory(prefix="prism-storybook-") as td:
        sd = Path(td) / "sd"
        make_sd(sd, firmware)
        root, doc = scene(sd)
        commands = BOOT + b"D 360\nM prism.storybook\n" + TICKS + QUERY
        for minute in (600, 840, 1080, 1320):
            commands += f"D {minute}\n".encode() + TICKS + QUERY
        commands += b"D 1440\n" + TICKS
        # APP panel row 0 -> native launch event, then APP foreground and return.
        commands += (click(80, 430) + click(230, 175) + b"H\nM flux\n" + TICKS +
                     QUERY + b"R\n" + TICKS + QUERY)
        events, pixels, logs = run(core, sd, commands)
        require(events, "theme", ["prism.storybook"] * 7)
        require(events, "theme_request", ["queued", "rejected"])
        require(events, "scene_time", ["accepted"] * 5 + ["rejected"])
        require(events, "launch", ["test.demo"])
        assert set(COLORS) <= pixels, (pixels, logs)
        assert (sd / PREF).read_bytes() == b"prism.storybook\0"
        print("PASS: five native RGB565 backgrounds, preview validation, APP handoff and return")
        events, _, _ = run(core, sd, BOOT + b"D 600\n" + TICKS + QUERY +
                            click(375, 430) + TICKS + QUERY)
        require(events, "theme", ["prism.storybook", "flux"])
        assert (sd / PREF).read_bytes() == b"flux\0"
        print("PASS: restart restore and FLUX rescue")

        # All five files must pass preflight even if not the current period.
        (root / doc["backgrounds"]["night"]).write_bytes(b"broken")
        events, _, _ = run(core, sd, BOOT + b"D 360\nM prism.storybook\n" + TICKS + QUERY)
        require(events, "theme", ["flux"])
        (root / doc["backgrounds"]["night"]).write_bytes(struct.pack("<H", COLORS[4]) * (460 * 460))
        (root / "manifest.json").write_text(json.dumps(dict(doc, schema=2)), encoding="utf-8")
        events, _, _ = run(core, sd, BOOT + b"M prism.storybook\n" + TICKS + QUERY)
        require(events, "theme", ["flux"])
        (root / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
        asset = root / doc["backgrounds"]["night"]
        target = Path(td) / "outside.rgb565"
        asset.replace(target)
        try:
            asset.symlink_to(target)
        except (OSError, NotImplementedError):
            print("SKIP: host cannot create symlinks")
        else:
            events, _, _ = run(core, sd, BOOT + b"M prism.storybook\n" + TICKS + QUERY)
            require(events, "theme", ["flux"])
            print("PASS: symlink rejected")
        print("PASS: wrong-sized and invalid manifest fallback")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True)
    args = parser.parse_args()
    smoke(args.core.resolve(), args.firmware.resolve())
