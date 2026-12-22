"""Exercise actual native LVGL animation pixels and expanded budget fallback."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import tempfile
from smoke_external_theme import BOOT, TICKS, QUERY, make_sd, require, run
from smoke_storybook import scene

PROBES = ((205, 184), (75, 184), (295, 184))

def fixture(sd):
    root, doc = scene(sd)
    (root / "sprites").mkdir()
    for name, x, colors, when in (
        ("always", 200, (0xf800, 0x001f), "always"),
        ("music", 70, (0xffe0,), "playing"),
        ("snow", 290, (0xf81f,), "snow"),
    ):
        rel = f"sprites/sp-{name}.rgb565a8"
        doc["sprites"].append(dict(path=rel, x=x, y=180, width=12, height=12,
                                  frames=len(colors), fps=5 if len(colors)>1 else 0, when=when))
        (root / rel).write_bytes(b"".join(struct.pack("<HB", c, 255)*144 for c in colors))
    (root / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
    return root, doc

def capture(core, sd, commands):
    events, groups, last_pixels = [], [], None
    with tempfile.TemporaryFile() as stream:
        p = subprocess.run([str(core), "460", "460", str(sd)],
                           input=commands+b"Q\n", stdout=stream, stderr=subprocess.PIPE, timeout=50)
        assert p.returncode == 0, p.stderr.decode(errors="replace")
        stream.seek(0)
        while header := stream.read(12):
            magic, kind, size = struct.unpack("<III", header)
            assert magic == 0x4d495341 and size <= 8+460*460*2
            body = stream.read(size)
            assert len(body) == size
            if kind == 2:
                action, _, value = body.decode().partition("\t")
                events.append((action, value))
                if action == "theme":
                    # A frozen scene need not flush again; the latest native
                    # framebuffer is still the displayed frame at the query.
                    assert last_pixels is not None
                    groups.append([{pixel} for pixel in last_pixels])
            elif kind == 1:
                assert struct.unpack_from("<II", body) == (460, 460)
                last_pixels = [struct.unpack_from("<H", body, 8+(y*460+x)*2)[0] for x,y in PROBES]
                if groups:
                    for i, pixel in enumerate(last_pixels):
                        groups[-1][i].add(pixel)
    return events, groups

def smoke(core, firmware):
    with tempfile.TemporaryDirectory(prefix="prism-scene-animation-") as td:
        for mode, flags in (("motion", "0 0 1"), ("static", "0 0 0"),
                            ("snow_music", "5 1 1")):
            sd = Path(td)/mode
            make_sd(sd, firmware)
            fixture(sd)
            commands = BOOT + f"D 600\nJ {flags}\nM prism.storybook\n".encode() + TICKS + QUERY
            # Observe after mount and native theme query; the last query is a delimiter.
            events, groups = capture(core, sd, commands + TICKS + b"J 7 0 1\n" + QUERY)
            require(events, "theme", ["prism.storybook", "prism.storybook"])
            require(events, "scene_state", ["accepted", "rejected"])
            always, music, snow = groups[0]
            assert 0xf800 in always, (mode, always)
            assert (0x001f in always) == (mode != "static"), (mode, always)
            assert (0xffe0 in music) == (mode == "snow_music"), (mode, music)
            assert (0xf81f in snow) == (mode == "snow_music"), (mode, snow)
            print("PASS: native layer pixels", mode)
        sd = Path(td)/"bad"
        make_sd(sd, firmware)
        root, doc = fixture(sd)
        (root / doc["sprites"][0]["path"]).write_bytes(b"broken")
        events, _, _ = run(core,sd,BOOT+b"M prism.storybook\n"+TICKS+QUERY)
        require(events,"theme",["flux"])
        doc["sprites"] = [dict(path="sprites/sp-large.rgb565a8", x=0, y=0,
                              width=120, height=60, frames=3, fps=5, when="always")]
        (root / doc["sprites"][0]["path"]).write_bytes(bytes(120*60*3*3))
        (root / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
        events, _, _ = run(core,sd,BOOT+b"M prism.storybook\n"+TICKS+QUERY)
        require(events,"theme",["flux"])
        print("PASS: invalid sprite length and expanded-cache overflow rollback")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True)
    args = parser.parse_args()
    smoke(args.core.resolve(), args.firmware.resolve())
