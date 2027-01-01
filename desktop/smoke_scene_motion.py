"""Native S31 adapter acceptance: PMO transforms, optional assets, pressure and FLUX."""
import argparse,struct,subprocess,sys,tempfile,time
from pathlib import Path
from accept_fairy_runtime import Core,check
def run(core,firmware):
    with tempfile.TemporaryDirectory(prefix="prism-motion-") as t,tempfile.TemporaryFile() as log:
        sd=Path(t)
        subprocess.run([sys.executable,str(firmware/"tools/make_fairy_action_fixture.py"),"--sd",str(sd)],check=True)
        pack=sd/"aster/themes/prism.fairy"
        # Day person constant offset and rotation; night holds neutral; moving rear plane.
        def track(target,period,keys):
            return struct.pack("<4B",target,period,2,len(keys))+b"".join(struct.pack("<IhhHhBB",*k) for k in keys)
        tracks=[track(1,1,[[0,20,0,1100,100,255,0],[1000,20,0,1100,100,255,0]]),
                track(11,3,[[0,0,0,1000,0,255,3],[1000,8,4,1100,80,200,0]])]
        (pack/"motion").mkdir()
        (pack/"motion/rear.rgb565a8").write_bytes(struct.pack("<H",0xf81f)*64+bytes([255])*64)
        sprite=struct.pack("<H",0xffff)*256+bytes([180])*256
        (pack/"motion.pmo").write_bytes(struct.pack("<4s4B2I",b"PMO1",len(tracks),0,24,48,0xffeeee,0x8080ff)+b"".join(tracks)+sprite+struct.pack("<8H",5,180,8,8,0,0,0,0))
        c=Core(core,sd,log,120);success=False
        try:
            def stats():
                c.send("SR ?");return {k:int(v) for k,v in (p.split("=") for p in c.receive(2,"scene_runtime_stats").split())}
            def wait(pred,msg):
                deadline=time.monotonic()+18;d={}
                while time.monotonic()<deadline:
                    c.tick(3);time.sleep(.015);d=stats()
                    if pred(d):return d
                raise RuntimeError(f"{msg}: {d}")
            def cmd(value,event="scene_runtime"):
                c.send(value);check(c.receive(2,event)=="accepted","rejected: "+value)
            def theme(value):
                c.send("M "+value);check(c.receive(2,"theme_request")=="queued","theme rejected")
            for command in ("I 1","C","R"):c.send(command)
            c.tick(70);cmd("D 600","scene_time");cmd("SR playing 0");cmd("SR weather_info 4 18 1")
            theme("prism.scene")
            d=wait(lambda d:d["ready"] and d["motion_active"] and d["motion_ms"]>=100 and d["person_dx"]==20 and d["person_angle"]==100 and d["motion_sprite"],"day motion")
            check(d["peak"]<=3*1024*1024,"combined pixel budget")
            before=d["env_skips"];cmd("SR pressure 10 100")
            held=wait(lambda d:d["env_skips"]>before,"pressure hold")
            c.tick(40);check(stats()["motion_ms"]==held["motion_ms"],"motion advanced under pressure")
            cmd("SR pressure -1 -1");cmd("D 1300","scene_time")
            wait(lambda d:d["period"]==1 and d["motion_ms"]>held["motion_ms"] and not d["person_dx"] and not d["person_angle"],"night neutral")
            theme("flux");wait(lambda d:not d["worker"] and not d["ready"] and not d["live"] and not d["motion_active"],"cleanup")
            (pack/"motion/rear.rgb565a8").unlink()
            theme("prism.scene")
            wait(lambda d:d["ready"] and not d["motion_active"],"optional missing plane fallback")
            theme("flux");wait(lambda d:not d["worker"] and not d["ready"] and not d["live"],"fallback cleanup")
            success=True
        finally:c.close(success)
    print("PASS: PMO layered motion, sprite/plane, pressure, night and FLUX cleanup")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--core",type=Path,required=True);p.add_argument("--firmware",type=Path,required=True);a=p.parse_args();run(a.core.resolve(),a.firmware.resolve())
