"""Exact S31 native adapter: optional PEN/2, weather behavior, QoS and cleanup."""
import argparse,struct,subprocess,sys,tempfile,time
from pathlib import Path
from accept_fairy_runtime import Core,check

class FrameCore(Core):
    frame=None
    def read(self,n):
        data=super().read(n)
        if n==8+460*460*2:self.frame=data[8:]
        return data
    def cloud_region(self,base,visible_left):
        if self.frame is None:return False
        visible=blocked=0
        for y in range(365,400):
            for x in range(10,450):
                v=struct.unpack_from("<H",self.frame,(y*460+x)*2)[0]
                if v!=base:
                    if (x<230)==visible_left:visible+=1
                    else:blocked+=1
        return visible>20 and blocked==0

def run(core,firmware):
    with tempfile.TemporaryDirectory(prefix="prism-env-") as t,tempfile.TemporaryFile() as log:
        sd=Path(t);subprocess.run([sys.executable,str(firmware/"tools/make_fairy_action_fixture.py"),"--sd",str(sd)],check=True)
        pack=sd/"aster/themes/prism.fairy"
        (pack/"environment.pen").write_bytes(struct.pack("<4s4H",b"PEN2",2,1,4,0)+b"".join(
            struct.pack("<10HI",kind,count,period,weather,2,160,0,0,460,400,0xFFE7AA)
            for kind,count,period,weather in ((0,24,1,16),(0,22,2,16),(1,20,3,32),(5,24,2,2))))
        for slot,event,flags in ((1,128,2),(2,2,3)):
            (pack/f"actors/a-{slot}-1.pad").write_bytes(
                struct.pack("<4s6H",b"PAD2",2,slot,1,1,1,0)+
                struct.pack("<13H",280+slot*40,300,5,7,5,5,100,5,1,flags,event,15,8))
        c=FrameCore(core,sd,log,120);success=False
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
            c.tick(70);cmd("D 600","scene_time");cmd("SR playing 0");cmd("SR weather_info 1 18 1")
            c.send("M prism.scene");check(c.receive(2,"theme_request")=="queued","theme rejected")
            wait(lambda d:d["ready"] and d["env_updates"]>0 and d["weather"]==1,"clear mount")
            check(stats()["particles"]==0,"unexpected clear particles")
            cmd("SR weather_info 4 16 1")
            wait(lambda d:d["particles"]==24 and d["person_starts"]==1 and d["pet_starts"]==1,"rain behavior")
            before=stats()["env_skips"];cmd("SR pressure 10 100")
            held=wait(lambda d:d["env_skips"]>before,"environment pressure hold")
            c.tick(50);check(stats()["env_updates"]==held["env_updates"],"effects advanced under pressure")
            cmd("SR pressure -1 -1");cmd("SR weather 5")
            wait(lambda d:d["particles"]==20 and d["weather"]==5,"snow recovery")
            cmd("D 1300","scene_time");cmd("SR weather 4")
            wait(lambda d:d["particles"]==22 and d["period"]==1,"independent rain night profile")
            cmd("SR weather 1")
            d=wait(lambda d:d["particles"]==24 and d["period"]==1,"night stars")
            check(d["peak"]<=3*1024*1024,"pixel budget")
            c.send("M flux");check(c.receive(2,"theme_request")=="queued","FLUX rejected")
            wait(lambda d:not d["worker"] and not d["ready"] and not d["live"] and not d["particles"],"environment leaked")
            # Older resource packs without PEN must still follow live weather.
            (pack/"environment.pen").unlink()
            cmd("SR weather 4")
            c.send("M prism.scene");check(c.receive(2,"theme_request")=="queued","fallback theme rejected")
            wait(lambda d:d["ready"] and d["particles"]==24,"built-in weather fallback")
            cmd("SR weather_info 0 -999 0")
            wait(lambda d:d["weather"]==0 and d["particles"]==0,"unknown weather must not fabricate")
            c.send("M flux");check(c.receive(2,"theme_request")=="queued","FLUX rejected")
            wait(lambda d:not d["worker"] and not d["ready"] and not d["live"] and not d["particles"],"fallback leaked")
            # PCL2 mask: opaque on one half and wholly masked on the other;
            # switch period to reverse visibility; assert actual RGB565 pixels.
            (pack/"environment.pen").write_bytes(struct.pack("<4s4H",b"PEN2",2,1,1,0)+
                struct.pack("<10HI",6,24,3,2,1,255,0,360,460,45,0xffffff))
            def mask_row(left):
                return bytes(sum((3 if ((4*i+j<230)==left) else 0)<<(2*j) for j in range(4)) for i in range(115))
            (pack/"cloud.pcl").write_bytes(struct.pack("<4sHH",b"PCL2",460,460)+mask_row(True)*460+mask_row(False)*460)
            cmd("D 600","scene_time");cmd("SR weather 1")
            c.send("M prism.scene");check(c.receive(2,"theme_request")=="queued","pixel mask theme rejected")
            wait(lambda d:d["ready"] and d["particles"]==24 and c.cloud_region(0x1234,True),"PCL2 day pixels")
            cmd("D 1300","scene_time")
            wait(lambda d:d["period"]==1 and c.cloud_region(0x4321,False),"PCL2 night pixels")
            check(stats()["peak"]<=3*1024*1024,"PCL2 memory budget")
            c.send("M flux");check(c.receive(2,"theme_request")=="queued","FLUX rejected")
            wait(lambda d:not d["worker"] and not d["ready"] and not d["live"] and not d["particles"],"pixel mask leaked")
            success=True
        finally:c.close(success)
    print("PASS: PEN2 24-particle profiles, weather, day/night, behavior, QoS pause, bounded particles, PCL2 visible/blocked pixels and FLUX cleanup")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--core",type=Path,required=True);p.add_argument("--firmware",type=Path,required=True);a=p.parse_args();run(a.core.resolve(),a.firmware.resolve())
