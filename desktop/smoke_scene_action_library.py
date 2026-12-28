"""Native exact S31 worker smoke, optional PAD, QoS, one-hop interaction."""
import argparse,subprocess,sys,tempfile,time
from pathlib import Path
from accept_fairy_runtime import Core,check

def run(core,firmware,compressed=False):
    with tempfile.TemporaryDirectory(prefix="prism-pad-") as t,tempfile.TemporaryFile() as log:
        sd=Path(t);subprocess.run([sys.executable,str(firmware/"tools/make_fairy_action_fixture.py"),"--sd",str(sd)],check=True)
        pack=sd/"aster/themes/prism.fairy"
        if compressed:
            sys.path.insert(0,str(firmware/"tools"))
            from prism_asset_codec import compress_pack
            report=compress_pack(pack)
            check(report["stored_bytes"]<report["raw_bytes"],"fixture did not compress")
            print("PZC1:",report)
        c=Core(core,sd,log,100);success=False
        try:
            def stats():
                c.send("SR ?");return {k:int(v) for k,v in (p.split("=") for p in c.receive(2,"scene_runtime_stats").split())}
            def wait(pred,msg):
                deadline=time.monotonic()+15;d={}
                while time.monotonic()<deadline:
                    c.tick(3);time.sleep(.015);d=stats()
                    if pred(d):return d
                raise RuntimeError(f"{msg}: {d}")
            def cmd(value,event="scene_runtime"):
                c.send(value);check(c.receive(2,event)=="accepted","rejected: "+value)
            for command in ("I 1","C","R"):c.send(command)
            c.tick(70);cmd("D 600","scene_time");c.send("M prism.scene");check(c.receive(2,"theme_request")=="queued","theme rejected")
            wait(lambda d:d["ready"],"mount")
            cmd("SR pressure 10 100")
            held=wait(lambda d:d["defer"]>0,"pressure gate")
            c.tick(100);d=stats()
            check(d["person_starts"]==held["person_starts"],"random started under PCM pressure")
            cmd("SR pressure -1 -1")
            d=wait(lambda d:d["person_starts"]>held["person_starts"] and d["pet_starts"]>0,"one hop response")
            check(d["peak"]<=3*1024*1024,"pixel budget")
            cmd("D 1300","scene_time")
            wait(lambda d:d["period"]==1 and not d["person_action"] and not d["pet_action"],"night preemption")
            # select an ordinary PAL actor before returning; legacy pack remains operational.
            cmd("V 1 2","scene_actor");wait(lambda d:d["person_active"]==2 and not d["pending"],"legacy actor")
            cmd("D 600","scene_time")
            (pack/"layers/ac-1-1-1.rgb565a8").unlink()
            cmd("V 1 1","scene_actor");wait(lambda d:d["person_active"]==1 and not d["pending"],"actor restored")
            d=wait(lambda d:d["action_fallbacks"]>0 and d["ready"],"missing extra did not degrade")
            check(not d["person_action"],"missing action published")
            c.send("M flux");check(c.receive(2,"theme_request")=="queued","FLUX rejected")
            wait(lambda d:not d["worker"] and not d["ready"] and not d["live"],"worker leaked")
            success=True
        finally:c.close(success)
    print("PASS: PAD worker, PCM gate, one-hop, night, optional fallback, FLUX")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--core",type=Path,required=True);p.add_argument("--firmware",type=Path,required=True);p.add_argument("--compressed",action="store_true");a=p.parse_args();run(a.core.resolve(),a.firmware.resolve(),a.compressed)
