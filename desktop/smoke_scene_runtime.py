"""End-to-end S31 scene runtime via real native worker and synthetic SD.
Host QoS injection is NOT an audio glitch measurement or physical DMA gate.
"""
import argparse
import importlib.util
from pathlib import Path
import tempfile
import time
from accept_fairy_runtime import Core, check

def run(core,firmware):
    with tempfile.TemporaryDirectory(prefix="prism-sr-") as tmp, tempfile.TemporaryFile() as log:
        sd=Path(tmp)
        spec=importlib.util.spec_from_file_location("scene_fixture",firmware/"tools/make_s31_scene_fixture.py")
        module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        module.make(sd)
        c=Core(core,sd,log,90); success=False
        try:
            def stats():
                c.send("SR ?")
                return {k:int(v) for k,v in (p.split("=") for p in c.receive(2,"scene_runtime_stats").split())}
            def wait(predicate,message):
                end=time.monotonic()+10
                while time.monotonic()<end:
                    c.tick(3); time.sleep(.012)
                    d=stats()
                    if predicate(d): return d
                raise RuntimeError(f"{message}: {d}")
            def cmd(value,event="scene_runtime"):
                c.send(value)
                check(c.receive(2,event)=="accepted","command rejected: "+value)
            def route(value):
                c.send("M "+value)
                check(c.receive(2,"theme_request")=="queued","route rejected: "+value)
            for command in ("I 1","C","R"): c.send(command)
            c.tick(70)
            cmd("D 600","scene_time"); cmd("SR delay 2")
            cmd("SR pressure 10 100")
            route("prism.scene")
            d=wait(lambda x:x["worker"] and x["waits"]>0,"worker did not wait on QoS")
            check(not d["ready"],"mounted under critical pressure")
            cmd("SR pressure -1 -1")
            d=wait(lambda x:x["ready"] and x["person"]==2 and x["pet"]==2,"scene did not mount")
            check(0<d["live"]<=3*1024*1024,"bad cache budget")
            cmd("SR pressure 10 100")
            cmd("V 1 2","scene_actor")
            d=wait(lambda x:x["pending"] and x["defer"]>0,"selector did not defer")
            check(d["person_active"]==1 and d["pet_active"]==1,"premature publish")
            cmd("SR pressure -1 -1")
            wait(lambda x:x["person_active"]==2 and not x["pending"],"person not selected")
            cmd("V 2 2","scene_actor")
            d=wait(lambda x:x["pet_active"]==2 and not x["pending"],"pet not selected")
            check(d["person_active"]==2,"pet change modified person")
            cmd("D 1300","scene_time")
            wait(lambda x:x["period"]==4,"night background did not publish")
            c.send("H")
            wait(lambda x:not x["ready"] and not x["worker"] and x["live"]==0,"APP hide leaked worker")
            c.send("R")
            wait(lambda x:x["ready"] and x["person_active"]==2 and x["pet_active"]==2,"APP return lost selections")
            cmd("SR delay 50")
            cmd("D 600","scene_time")
            c.tick(20)
            route("flux")
            wait(lambda x:not x["ready"] and not x["worker"] and x["live"]==0,"FLUX return leaked worker")
            c.send("M ?"); check(c.receive(2,"theme")=="flux","not FLUX")
            check(c.frames>0,"no rendered frames")
            success=True
        finally:
            c.close(success)
        print("PASS: real async scene worker, injected PCM pressure, independent actors, night, APP/FLUX cleanup")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--core",type=Path,required=True); p.add_argument("--firmware",type=Path,required=True)
    a=p.parse_args(); run(a.core.resolve(),a.firmware.resolve())
