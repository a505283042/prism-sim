"""Native S31 worker PAD2 event conditions; synthetic assets only."""
import argparse, struct, subprocess, sys, tempfile, time
from pathlib import Path
from accept_fairy_runtime import Core, check

def run(core,firmware):
    with tempfile.TemporaryDirectory(prefix="prism-behavior-") as t,tempfile.TemporaryFile() as log:
        sd=Path(t)
        subprocess.run([sys.executable,str(firmware/"tools/make_fairy_action_fixture.py"),"--sd",str(sd)],check=True)
        pack=sd/"aster/themes/prism.fairy"
        for slot,event,flags in ((1,8,2),(2,2,3)):
            (pack/f"actors/a-{slot}-1.pad").write_bytes(
                struct.pack("<4s6H",b"PAD2",2,slot,1,1,1,0)+
                struct.pack("<13H",280+slot*40,300,5,7,5,5,100,5,1,flags,event,9,8))
        c=Core(core,sd,log,100);success=False
        try:
            def stats():
                c.send("SR ?")
                return {k:int(v) for k,v in (p.split("=") for p in c.receive(2,"scene_runtime_stats").split())}
            def wait(pred,msg):
                deadline=time.monotonic()+15;d={}
                while time.monotonic()<deadline:
                    c.tick(3);time.sleep(.015);d=stats()
                    if pred(d):return d
                raise RuntimeError(f"{msg}: {d}")
            def cmd(value,event="scene_runtime"):
                c.send(value);check(c.receive(2,event)=="accepted","rejected: "+value)
            for command in ("I 1","C","R"):c.send(command)
            c.tick(70);cmd("D 600","scene_time");cmd("SR playing 0")
            c.send("M prism.scene");check(c.receive(2,"theme_request")=="queued","theme rejected")
            wait(lambda d:d["ready"],"mount")
            check(not stats()["person_starts"],"unexpected idle action")
            cmd("SR playing 1")
            d=wait(lambda d:d["person_action"]==1 and d["pet_action"]==1,"music event and partner response")
            check(d["person_starts"]==1 and d["pet_starts"]==1,"incorrect repeat")
            cmd("SR playing 0")
            wait(lambda d:not d["person_action"] and not d["pet_action"],"condition invalidation")
            cmd("D 1300","scene_time")
            wait(lambda d:d["period"]==1,"night")
            cmd("SR playing 1")
            c.tick(40);d=stats()
            check(d["person_starts"]==1 and d["pet_starts"]==1,"night condition ignored")
            c.send("M flux");check(c.receive(2,"theme_request")=="queued","FLUX rejected")
            wait(lambda d:not d["worker"] and not d["ready"] and not d["live"],"worker leaked")
            success=True
        finally:c.close(success)
    print("PASS: PAD2 native event, partner, playing/night conditions, rescue cleanup")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--core",type=Path,required=True);p.add_argument("--firmware",type=Path,required=True)
    a=p.parse_args();run(a.core.resolve(),a.firmware.resolve())
