"""Native async PAL/1 worker test (synthetic assets, not device/audio timing)."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from accept_fairy_runtime import Core, check


class MusicCardCore(Core):
    """Inspect the last complete native framebuffer without altering protocol."""
    last_frame=None

    def read(self,n):
        data=super().read(n)
        if n==8+460*460*2:
            self.last_frame=data
        return data

    def pixel(self,x,y):
        check(self.last_frame is not None,"no framebuffer for music card")
        i=8+2*(y*460+x)
        return int.from_bytes(self.last_frame[i:i+2],"little")

    def music_card(self,night):
        self.tick(6)
        panel=self.pixel(224,203)
        sky=self.pixel(8,203)
        check(sky==(0x4321 if night else 0x1234),f"unexpected sky {sky:#06x}")
        red=panel>>11
        check(panel!=sky and (red<15 if night else red>20),
              f"music card not visible or wrong palette: {panel:#06x}")


def run(core,firmware):
    with tempfile.TemporaryDirectory(prefix="prism-pal-") as tmp,tempfile.TemporaryFile() as log:
        sd=Path(tmp)
        subprocess.run([sys.executable,str(firmware/"tools/make_fairy_streaming_fixture.py"),"--sd",str(sd)],check=True)
        pack=sd/"aster/themes/prism.fairy"
        c=MusicCardCore(core,sd,log,90);success=False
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
            c.music_card(False)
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
            c.music_card(True)
            cmd("SR playing 1")
            c.tick(50)
            c.send("H")
            wait(lambda d:not d["ready"] and not d["worker"] and d["live"]==0,"APP hide leaked")
            c.send("R")
            d=wait(lambda d:d["ready"] and d["person_active"]==48 and d["pet_active"]==12,"APP remount lost selection")
            c.music_card(True)
            check(d["peak"]<=3*1024*1024 and d["peak"]<=initial["peak"]+65536,"actor count increased pixel cache")
            cmd("SR delay 50");cmd("V 1 1","scene_actor")
            c.tick(20);route("flux")
            wait(lambda d:not d["ready"] and not d["worker"] and d["live"]==0,"FLUX leaked")
            c.send("M ?");check(c.receive(2,"theme")=="flux","not FLUX")
            # Keep the old pack regression above; mount the same private layout
            # with a new Widget/1 override without changing any pixel resources.
            manifest=pack/"manifest.json"
            doc=json.loads(manifest.read_text())
            preset=json.loads((firmware/"docs/Fairy_widget_example.json").read_text())
            music=preset["items"][0]
            music.update(rect=[20,246,226,164],opacity=255,radius=0,day=[0xffffff,0xff0000,0x669944])
            preset["items"][1].update(opacity=255,radius=0,day=[0x000000,0x00ff00,0x669944])
            doc["widgets"]=preset
            manifest.write_text(json.dumps(doc,separators=(",",":")),encoding="ascii")
            cmd("SR delay 0");cmd("D 600","scene_time");route("prism.scene")
            d=wait(lambda d:d["ready"] and d["period"]==0,"Widget/1 mount")
            c.tick(10)
            check(c.pixel(224,203)==0x1234,"old fixed music card still visible")
            check(c.pixel(224,256)==0xf800,"custom music position/color not applied")
            check(c.pixel(430,78)==0x07e0,"device status widget not rendered")
            check(d["peak"]<=3*1024*1024,"widget changed pixel budget")
            route("flux");wait(lambda d:not d["ready"] and not d["worker"] and not d["live"],"Widget/1 cleanup")
            # A hidden widget must have no pixels at its configured location.
            music["visible"]=0
            manifest.write_text(json.dumps(doc,separators=(",",":")),encoding="ascii")
            route("prism.scene");wait(lambda d:d["ready"],"hidden widget mount")
            c.tick(10);check(c.pixel(224,256)==0x1234,"hidden music widget rendered")
            route("flux");wait(lambda d:not d["ready"] and not d["worker"] and not d["live"],"hidden widget cleanup")
            success=True
        finally:
            c.close(success)
    print("PASS: 48+12 library, day/night and configurable Widget/1, hidden widget, high ordinal, PCM defer, rollback, APP remount, FLUX cleanup")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--core",type=Path,required=True);p.add_argument("--firmware",type=Path,required=True)
    a=p.parse_args();run(a.core.resolve(),a.firmware.resolve())
