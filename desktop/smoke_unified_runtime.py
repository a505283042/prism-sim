"""Direct cross-adapter switches in a single native core, synthetic SD only."""
import argparse
import json
import tempfile
from pathlib import Path
from accept_fairy_runtime import Core, check
from smoke_fairy_theme import fixture, pack_fixture
from make_scene_engine_fixture import make_fixture


def run(core, firmware):
    with tempfile.TemporaryDirectory(prefix="prism-unified-") as tmp, tempfile.TemporaryFile() as log:
        sd = Path(tmp)
        fixture(sd, firmware, "layout", None)
        pack_fixture(sd / "prism/themes/fairy", firmware, "pack")
        make_fixture(sd, firmware, "prism.unified-test")
        c = Core(core, sd, log, 90)
        success = False
        try:
            def route(id):
                c.send("M " + id)
                check(c.receive(2, "theme_request") == "queued", "route rejected: " + id)
                c.tick(60)
                c.theme(id)

            def scene_resident():
                c.send("G ?")
                return dict((k, int(v)) for k, v in
                            (pair.split("=") for pair in c.receive(2, "scene_cache").split()))["resident"]

            for cmd in ("I 1", "C", "R", "FA day"):
                c.send(cmd)
            c.tick(60)
            c.theme("flux")
            c.send("K 1")
            check(c.receive(2, "scene_renderer") == "accepted", "2D renderer missing")
            c.send("F prism.unified-test")
            check(c.receive(2, "scene_select") == "accepted", "scene route missing")
            c.send("J 1 0 1")
            check(c.receive(2, "scene_state") == "accepted", "scene state rejected")
            route("fairy")
            check(c.stats()["live"] > 0 and scene_resident() == 0, "Fairy must own only its cache")
            route("prism.scene")
            c.unloaded()
            check(scene_resident() > 0, "scene cache not mounted")
            route("fairy")
            check(c.stats()["live"] > 0 and scene_resident() == 0, "scene cache survived switch")
            route("flux")
            c.unloaded()
            check(scene_resident() == 0, "scene cache survived FLUX return")
            success = True
        finally:
            c.close(success)
        print("PASS: direct Fairy/Scene/FLUX route switches, single live cache, PRAP handle cleanup")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--core", required=True, type=Path)
    p.add_argument("--firmware", required=True, type=Path)
    a = p.parse_args()
    run(a.core.resolve(), a.firmware.resolve())
