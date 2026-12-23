"""Native LVGL unified scene engine: two data IDs, ordered pixels, actual
resident/peak cache, active-state eviction, UI actions and failure rescue."""
import argparse
import json
from pathlib import Path
import struct
import shutil
import subprocess
import tempfile
from smoke_external_theme import BOOT,TICKS,QUERY,make_sd,click,require
from make_scene_engine_fixture import make_fixture,BG_COLORS

PROBES=((2,2),(330,108),(225,160),(250,160),(10,195),(40,270),(270,195),(42,247),(96,240))

def collect(core,sd,commands,probes=PROBES):
    events=[];samples=[];cache=[];last=None
    with tempfile.TemporaryFile() as stream:
        p=subprocess.run([str(core),"460","460",str(sd)],input=commands+b"Q\n",
                         stdout=stream,stderr=subprocess.PIPE,timeout=60)
        assert p.returncode==0,p.stderr.decode(errors="replace")
        stream.seek(0)
        while header:=stream.read(12):
            magic,kind,size=struct.unpack("<III",header)
            assert magic==0x4d495341 and size<=8+460*460*2
            body=stream.read(size);assert len(body)==size
            if kind==1:
                assert struct.unpack_from("<II",body)==(460,460)
                last=[struct.unpack_from("<H",body,8+(y*460+x)*2)[0] for x,y in probes]
                if samples:
                    for values,pixel in zip(samples[-1],last):
                        values.add(pixel)
            elif kind==2:
                action,_,value=body.decode().partition("\t")
                events.append((action,value))
                if action=="scene_cache":
                    cache.append(dict((k,int(v)) for k,v in (pair.split("=") for pair in value.split())))
                    samples.append([{x} for x in last] if last is not None else [set() for _ in probes])
    return events,samples,cache

def smoke(core,firmware):
    with tempfile.TemporaryDirectory(prefix="prism-engine-") as td:
        sd=Path(td)/"sd";make_sd(sd,firmware)
        root,a=make_fixture(sd,firmware,"prism.storybook")
        _,b=make_fixture(sd,firmware,"prism.flux","b")
        # Input is sent before first tick, so persisted generic shell route
        # cannot mount a theme without the requested resource identity.
        commands=(b"G 1\nF prism.storybook\n"+BOOT+b"D 600\nJ 1 0 1\nM prism.scene\n"+
                  TICKS+QUERY+b"G ?\n"+TICKS+b"G ?\n"+
                  b"J 3 0 0\n"+TICKS+b"G ?\n"+
                  b"J 4 1 0\n"+TICKS+b"G ?\n"+
                  b"J 6 0 0\n"+TICKS+b"G ?\n"+
                  b"D 1320\nJ 1 0 0\n"+TICKS+b"G ?\n"+
                  b"G 3\nF prism.flux\nM flux\n"+TICKS+QUERY+b"G ?\n"+
                  b"F prism.flux\nD 600\nJ 1 0 0\nM prism.scene\n"+TICKS+QUERY+b"G ?\n"+
                  click(375,430)+click(230,175)+b"H\n"+TICKS+b"G ?\n"+
                  b"R\n"+TICKS+QUERY+b"G ?\n")
        events,samples,cache=collect(core,sd,commands)
        require(events,"theme",["prism.scene","flux","prism.scene","prism.scene"])
        require(events,"scene_select",["accepted","rejected","accepted"])
        require(events,"scene_budget",["accepted","rejected"])
        require(events,"launch",["test.demo"])
        assert len(cache)==10,(cache,events)
        # snapshot index 0 collects frames until the next cache query.
        p=samples[0]
        assert 0xffe0 in p[1] and {0xf800, BG_COLORS[1]} <= p[3],p
        assert 0x7800 in p[4] and 0x07e0 in p[5] and 0x001f in p[6],p
        # At each query: no full-screen tint, sun disappears on overcast,
        # umbrella/music are shown on rain+playing, moon at night.
        assert 0xffe0 not in samples[2][1],samples[2]
        assert 0x8410 in samples[2][6],samples[2]
        assert 0xf81f in samples[3][7] and 0xffe0 in samples[3][8],samples[3]
        assert 0xffff in samples[5][1] and BG_COLORS[4] in samples[5][0],samples[5]
        for i,c in enumerate(cache):
            assert c["limit"]==1024*1024 and c["peak"]+16384<=c["limit"],(i,c)
            if i in (6,8):
                assert c["resident"]==c["peak"]==c["schema"]==0,(i,c)
            else:
                assert c["schema"]==2 and c["resident"]>512*1024,(i,c)
        assert cache[3]["resident"]>cache[2]["resident"],cache
        assert cache[5]["resident"]==cache[0]["resident"],cache
        assert cache[7]["resident"]==cache[9]["resident"],cache
        assert (BG_COLORS[1]^0xffff) in samples[7][0] and 0x03e0 in samples[7][4],samples[7]
        print("PASS: independent resource IDs and UI coordinates, layered RGB565 pixels, motion and conditions")
        print("PASS: 1 MiB active-only cache, weather eviction, peak, APP cleanup and remount",cache)
        # Missing inactive asset, old schema, mismatched ID: fail closed.
        for failure in ("missing","legacy","wrong-id","over-budget"):
            sd=Path(td)/failure;make_sd(sd,firmware)
            root,doc=make_fixture(sd,firmware)
            if failure=="missing":
                (root/doc["layers"][6]["path"]).unlink() # fog even when clear
            elif failure=="legacy": doc["schema"]=1
            elif failure=="wrong-id": doc["id"]="prism.other"
            else:
                layer=dict(doc["layers"][3],path="layers/ly-huge.rgb565a8",width=460,height=250,x=0,y=160,frames=2,fps=1)
                doc["layers"].append(layer)
                (root/layer["path"]).write_bytes(bytes(460*250*2*3))
            (root/"manifest.json").write_text(json.dumps(doc),encoding="utf-8")
            events,_,_=collect(core,sd,b"G 1\nF prism.scene-test\n"+BOOT+b"J 1 0 1\nM prism.scene\n"+TICKS+QUERY)
            require(events,"theme",["flux"])
        print("PASS: missing inactive asset, old schema, mismatched ID and budget rejected safely")

def smoke_actors(core,firmware,renderer=0):
    with tempfile.TemporaryDirectory(prefix="prism-actors-") as td:
        sd=Path(td)/"sd";make_sd(sd,firmware)
        make_fixture(sd,firmware,"prism.actor-test","actors")
        probes=((2,2),(52,201),(87,201),(59,195),(30,238),(160,285),(160,340),(65,209))
        settle=TICKS*2
        commands=(f"K {renderer}\nG 1\nF prism.actor-test\n".encode()+BOOT+b"D 600\nJ 1 0 1\nM prism.scene\n"+
                  TICKS+QUERY+b"V ?\nG ?\nK ?\nK 0\n"+
                  b"V 1 2\nV 2 2\nV 1 9\n"+settle+b"V ?\nG ?\nK ?\n"+
                  b"V 2 2\n"+settle+b"V ?\nG ?\n"+
                  b"D 1050\n"+TICKS+b"G ?\n"+
                  b"D 1320\n"+TICKS+b"G ?\n"+
                  b"D 600\n"+TICKS+b"G ?\n"+
                  b"J 1 0 0\nV 1 1\n"+TICKS+b"V ?\nG ?\n"+
                  b"H\n"+TICKS+b"V 1 2\nG ?\nR\n"+TICKS+QUERY+b"V ?\nG ?\n")
        events,samples,cache=collect(core,sd,commands,probes)
        require(events,"theme",["prism.scene","prism.scene"])
        require(events,"scene_actor",["accepted","rejected","rejected","accepted","accepted","rejected"])
        states=[dict((k,int(v)) for k,v in (pair.split("=") for pair in value.split()))
                for action,value in events if action=="scene_actors"]
        assert [(x["person_active"],x["pet_active"]) for x in states]==[(1,1),(2,1),(2,2),(1,2),(1,2)],states
        assert all(x["person_phase"]==x["pet_phase"]==0 for x in states),states
        require(events,"scene_renderer",["accepted","rejected"])
        damages=[dict((k,int(v)) for k,v in (pair.split("=") for pair in value.split()))
                 for action,value in events if action=="scene_damage"]
        assert len(damages)==2 and all(d["renderer"]==renderer for d in damages),damages
        if renderer:
            assert damages[0]["full"]==damages[0]["updates"]==1,damages
            # Character animation must not redraw a whole composition canvas.
            assert damages[1]["full"]==1 and damages[1]["updates"]>damages[0]["updates"],damages
            assert cache[0]["resident"]>=2*460*460*2,cache
        assert len(cache)==9,cache
        # The masked half restores the exact background; transparent half
        # retains far cloud. Near cloud is above mask. Fade creates a blended
        # intermediate color while still only holding one actor variant.
        assert BG_COLORS[1] in samples[0][1] and 0xf800 in samples[0][2] and 0xffff in samples[0][3],samples[0]
        assert 0xf800 in samples[0][5] and any(c not in (0xf800,0x07e0,BG_COLORS[1]) for c in samples[0][5]),samples[0]
        assert 0x07e0 in samples[1][5] and 0xffff in samples[1][6],samples[1]
        assert 0xf81f in samples[2][6],samples[2]
        assert BG_COLORS[3] in samples[3][1] and 0x03e0 in samples[3][4],samples[3]
        assert BG_COLORS[4] in samples[4][1] and 0x001f in samples[4][4] and 0xffe0 in samples[4][7],samples[4]
        assert 0x07e0 in samples[5][4],samples[5]
        for i,c in enumerate(cache):
            assert c["peak"]+16384<=c["limit"],(i,c)
            if i==7: assert c["resident"]==0,c
        # Same-sized actor variants must not grow the resident or peak cache.
        assert cache[0]["resident"]==cache[1]["resident"]==cache[2]["resident"],cache
        assert cache[0]["peak"]==cache[1]["peak"]==cache[2]["peak"],cache
        assert cache[6]["resident"]==cache[8]["resident"],cache
        print(f"PASS renderer={renderer}: actor independent exit/enter, intermediate alpha, static swap, cache, remount; occlusion and nonaccumulating tint",damages)

def smoke_stream(core,firmware,renderer):
    """Long clips >3 MiB on disk, two banks only; real output pixel changes,
    weather eviction, lit expansion, hide/remount and inactive-file checks."""
    with tempfile.TemporaryDirectory(prefix="prism-stream-") as td:
        sd=Path(td)/"sd";make_sd(sd,firmware)
        root,doc=make_fixture(sd,firmware,"prism.stream-test")
        doc["layers"]=[]
        colors=((0xf800,0xffe0,0x07e0),(0x001f,0x07ff,0xf81f))
        for i,(count,weather) in enumerate(((60,7),(120,120))):
            layer=dict(path=f"layers/ly-stream-{i}.rgb565a8",x=20,y=200,width=160,height=180,
                       frames=count,fps=10,role="character",periods=31,weather=weather,
                       when="always",motion="still",travel=0,cycle_ms=0)
            if i:layer["lit"]=1
            doc["layers"].append(layer)
            with (root/layer["path"]).open("wb") as out:
                for f in range(count):
                    out.write(struct.pack("<HB",colors[i][f%3],255)*(160*180))
        doc["lighting"]=[[0,0]]*5
        (root/"manifest.json").write_text(json.dumps(doc),encoding="utf-8")
        assert sum((root/l["path"]).stat().st_size for l in doc["layers"])>3*1024*1024
        commands=(f"K {renderer}\nG 2\nF prism.stream-test\n".encode()+BOOT+
                  b"D 600\nJ 1 0 1\nM prism.scene\n"+TICKS+QUERY+b"G ?\n"+
                  TICKS+b"G ?\nJ 3 0 1\n"+TICKS+b"G ?\n"+TICKS+b"G ?\n"+
                  b"J 1 0 1\n"+TICKS+b"G ?\nH\n"+TICKS+b"G ?\n"+
                  b"R\n"+TICKS+QUERY+b"G ?\n")
        events,samples,cache=collect(core,sd,commands,probes=((100,250),))
        require(events,"theme",["prism.scene","prism.scene"])
        assert len(cache)==7,(cache,events)
        bg=(1+renderer)*460*460*2
        expected1=bg+160*180*2*(3 if renderer else 4)
        expected2=bg+160*180*2*4
        assert [c["resident"] for c in cache]==[expected1,expected1,expected2,expected2,expected1,0,expected1],cache
        assert all(c["peak"]+16384<=c["limit"] for c in cache),cache
        assert len(set(colors[0]) & samples[0][0])>=2,samples[0]
        assert len(set(colors[1]) & samples[2][0])>=2,samples[2]
        # A short inactive resource must still fail preflight, even though
        # the active scene and its two banks would otherwise fit.
        bad=Path(td)/"bad";make_sd(bad,firmware)
        badroot=bad/"aster/themes"/root.name
        shutil.copytree(root,badroot)
        with (badroot/doc["layers"][1]["path"]).open("r+b") as out:
            out.truncate(160*180*3*2)
        events,_,_=collect(core,bad,(f"K {renderer}\nG 2\nF prism.stream-test\n".encode()+
            BOOT+b"D 600\nJ 1 0 1\nM prism.scene\n"+TICKS+QUERY))
        require(events,"theme",["flux"])
        print(f"PASS renderer={renderer}: streamed 60/120 frames, bank-only cache and inactive length rescue",cache)


def smoke_paths(core,firmware):
    with tempfile.TemporaryDirectory(prefix="prism-paths-") as td:
        sd=Path(td)/"sd";make_sd(sd,firmware)
        make_fixture(sd,firmware,"prism.path-test","paths")
        # Collect several full cycles independently of tick phase. The central
        # off-axis probe requires enlargement; the mask must stay background.
        commands=(b"K 1\nG 2\nF prism.path-test\n"+BOOT+
                  b"D 600\nJ 1 0 1\nM prism.scene\n"+TICKS+QUERY+b"G ?\n"+
                  TICKS*9+b"G ?\nK ?\nH\n"+TICKS+b"G ?\n")
        events,samples,cache=collect(core,sd,commands,
                    probes=((80,220),(220,237),(210,220),(330,220)))
        require(events,"theme",["prism.scene"])
        assert len(cache)==3 and cache[-1]["resident"]==0,cache
        assert cache[0]["resident"]==cache[1]["resident"]==2*460*460*2+32*24*3*2+10*40*3,cache
        colors={0xf800,0xffe0}
        for probe in (0,1,3):
            assert samples[0][probe]&colors and BG_COLORS[1] in samples[0][probe],samples[0]
        assert samples[0][2]=={BG_COLORS[1]},samples[0]
        damage=[dict(pair.split("=") for pair in value.split()) for action,value in events if action=="scene_damage"]
        assert damage and int(damage[-1]["full"])==1 and int(damage[-1]["updates"])>1,damage
        events,_,_=collect(core,sd,b"K 0\nG 2\nF prism.path-test\n"+BOOT+
                            b"D 600\nJ 1 0 1\nM prism.scene\n"+TICKS+QUERY)
        require(events,"theme",["flux"])
        print("PASS: signed path, scale, occlusion, dirty replay, source cache and LVGL rescue")


def smoke_timeline(core,firmware,renderer):
    with tempfile.TemporaryDirectory(prefix="prism-timeline-") as td:
        sd=Path(td)/"sd";make_sd(sd,firmware)
        root,doc=make_fixture(sd,firmware,"prism.timeline-test","timeline")
        assert len(list((root/"backgrounds").glob("*.rgb565")))==8
        assert doc["timeline"][2][1]==doc["timeline"][4][1]
        # Consecutive cache snapshots isolate each interval before moving on.
        minutes=(0,300,360,450,660,810,990,1050,1110,1170,1439,450,810,450)
        colors=(0x2010,0xfda0,0x04ff,0x07e0,0x07ff,0x07e0,0xf81f,0xf800,0x8410,0x2010,0x2010,0x07e0,0x07e0,0x07e0)
        commands=(f"K {renderer}\nG 2\nF prism.timeline-test\n".encode()+BOOT+
                  b"D 0\nJ 1 0 0\nM prism.scene\n"+TICKS+QUERY)
        for minute in minutes:
            commands+=f"D {minute}\n".encode()+TICKS+b"G ?\n"+TICKS+b"G ?\n"
        events,samples,cache=collect(core,sd,commands,probes=((2,2),(25,205),(45,205)))
        require(events,"theme",["prism.scene"])
        assert len(cache)==2*len(minutes),(cache,events)
        for i,(minute,color) in enumerate(zip(minutes,colors)):
            p=samples[2*i]
            assert p[0]=={color},(minute,p)
            assert p[1]=={0xf800 if 300<=minute<1110 else color},(minute,p)
            wanted=0x7bef if minute==810 else 0xffff
            assert p[2]=={wanted},(minute,p)
            assert cache[2*i]["peak"]+16384<=cache[2*i]["limit"],cache[2*i]
        print(f"PASS renderer={renderer}: 9 periods, 8 files, midnight wrap, shared morning/afternoon sky and independent tint")


def smoke_weather_skies(core,firmware,renderer):
    # Change weather at an identical minute; change time while staying in
    # rain/snow; then return to the timeline sky. No extra resident sky buffer.
    with tempfile.TemporaryDirectory(prefix="prism-weather-skies-") as td:
        sd=Path(td)/"sd";make_sd(sd,firmware)
        root,doc=make_fixture(sd,firmware,"prism.weather-test","timeline")
        colors={"rain":0x39e7,"rain-night":0x2104,"snow":0xef7d,"snow-night":0x4a69}
        doc["weather_sky"]={}
        for name,color in colors.items():
            rel=f"backgrounds/bg-{name}.rgb565"
            doc["weather_sky"][name]=rel
            (root/rel).write_bytes(struct.pack("<H",color)*(460*460))
        (root/"manifest.json").write_text(json.dumps(doc),encoding="utf-8")
        states=((600,1,0x07e0),(600,4,colors["rain"]),(600,5,colors["snow"]),
                (1170,5,colors["snow-night"]),(1170,4,colors["rain-night"]),
                (1170,1,0x2010),(600,1,0x07e0))
        commands=(f"K {renderer}\nG 2\nF prism.weather-test\n".encode()+BOOT+
                  b"D 600\nJ 1 0 0\nM prism.scene\n"+TICKS+QUERY)
        for minute,weather,_ in states:
            commands+=f"D {minute}\nJ {weather} 0 0\n".encode()+TICKS+b"G ?\n"+TICKS+b"G ?\n"
        events,samples,cache=collect(core,sd,commands,probes=((2,2),(25,205),(45,205)))
        require(events,"theme",["prism.scene"])
        assert len(cache)==2*len(states),(cache,events)
        for i,(minute,weather,color) in enumerate(states):
            # Rain/snow particles are intentionally independent. A distant
            # corner and a shadow pixel (only day) verify actual sky repaint.
            p=samples[2*i]
            assert color in p[0],(minute,weather,p)
            assert (0xf800 if minute<1110 else color) in p[1],(minute,weather,p)
            assert 0xffff in p[2],(minute,weather,p)
            assert cache[2*i]["peak"]+16384<=cache[2*i]["limit"],cache[2*i]
        assert cache[0]["resident"]==cache[2]["resident"]==cache[4]["resident"]==cache[12]["resident"],cache
        assert cache[6]["resident"]==cache[8]["resident"]==cache[10]["resident"],cache
        # Missing an inactive weather background must reject the mount.
        (root/doc["weather_sky"]["snow-night"]).unlink()
        events,_,_=collect(core,sd,(f"K {renderer}\nG 2\nF prism.weather-test\n".encode()+
            BOOT+b"D 600\nJ 1 0 0\nM prism.scene\n"+TICKS+QUERY))
        require(events,"theme",["flux"])
        print(f"PASS renderer={renderer}: four weather skies, same-minute switch, day/night, fallback, no added sky allocation")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--core",type=Path,required=True)
    p.add_argument("--firmware",type=Path,required=True)
    args=p.parse_args()
    smoke(args.core.resolve(),args.firmware.resolve())
    smoke_actors(args.core.resolve(),args.firmware.resolve())
    smoke_actors(args.core.resolve(),args.firmware.resolve(),renderer=1)
    for renderer in (0,1):
        smoke_stream(args.core.resolve(),args.firmware.resolve(),renderer)
    smoke_paths(args.core.resolve(),args.firmware.resolve())
    for renderer in (0,1):
        smoke_timeline(args.core.resolve(),args.firmware.resolve(),renderer)
        smoke_weather_skies(args.core.resolve(),args.firmware.resolve(),renderer)



