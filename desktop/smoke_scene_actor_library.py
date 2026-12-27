"""Native async PAL/1 worker test (synthetic assets, not device/audio timing)."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from accept_fairy_runtime import Core, check


def run(core,firmware):
    with tempfile.TemporaryDirectory(prefix="prism-pal-") as tmp,tempfile.TemporaryFile() as log:
        sd=Path(tmp)
        subprocess.run([sys.executable,str(firmware/"tools/make_fairy_streaming_fixture.py"),"--sd",str(sd)],check=True)
        pack=sd/"aster/themes/prism.fairy"
        c=Core(core,sd,log,90);success=False
        try:
            def stats():
                c.send("SR ?")
                return {k:int(v) for k,v in (p.split("=") for p in c.receive(2,"scene_runtime_stats").split())}
            def wait(predicate,message):
                deadline=time.monotonic()+12
                while time.monotonic()<deadline:
                    c.tick(3);time.sleep(.012);d=stats()
                    if predicate(d): return d
                raise RuntimeError(f"{message}: {d}")
            def cmd(value,event="scene_runtime"):
                c.send(value);check(c.receive(2,event)=="accepted","rejected: "+value)
            def route(value):
                c.send("M "+value);check(c.receive(2,"theme_request")=="queued","theme rejected")
            for command in ("I 1","C","R"): c.send(command)
            c.tick(70);cmd("D 600","scene_time");route("prism.scene")
            initial=wait(lambda d:d["ready"] and d["person"]==48 and d["pet"]==12,"PAL not mounted")
            cmd("SR pressure 10 100");cmd("V 1 48","scene_actor")
            d=wait(lambda d:d["pending"] and d["defer"]>0,"selection not deferred")
            check(d["person_active"]==1,"published under pressure")
            cmd("SR pressure -1 -1")
            wait(lambda d:d["person_active"]==48 and not d["pending"],"high actor ordinal")
            cmd("V 2 12","scene_actor")
            d=wait(lambda d:d["pet_active"]==12 and not d["pending"],"high pet ordinal")
            check(d["person_active"]==48,"pet replaced person")
            # Missing descriptor must roll back without theme change.
            (pack/"actors/a-1-47.pac").unlink()
            cmd("V 1 47","scene_actor")
            d=wait(lambda d:d["rollback"] and not d["pending"],"missing descriptor did not roll back")
            check(d["person_active"]==48 and d["pet_active"]==12 and d["ready"],"rollback lost pair")
            cmd("D 1300","scene_time")
            wait(lambda d:d["period"]==1,"night failed")
            cmd("SR playing 1")
            c.tick(50)
            c.send("H")
            wait(lambda d:not d["ready"] and not d["worker"] and d["live"]==0,"APP hide leaked")
            c.send("R")
            d=wait(lambda d:d["ready"] and d["person_active"]==48 and d["pet_active"]==12,"APP remount lost selection")
            check(d["peak"]<=3*1024*1024 and d["peak"]<=initial["peak"]+65536,"actor count increased pixel cache")
            cmd("SR delay 50");cmd("V 1 1","scene_actor")
            c.tick(20);route("flux")
            wait(lambda d:not d["ready"] and not d["worker"] and d["live"]==0,"FLUX leaked")
            c.send("M ?");check(c.receive(2,"theme")=="flux","not FLUX")
            success=True
        finally:
            c.close(success)
    print("PASS: 48+12 library, high ordinal, PCM defer, rollback, APP remount, FLUX cleanup")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--core",type=Path,required=True);p.add_argument("--firmware",type=Path,required=True)
    a=p.parse_args();run(a.core.resolve(),a.firmware.resolve())
