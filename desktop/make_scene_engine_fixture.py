"""Generate a synthetic, data-only scene-engine fixture (not artwork).

No source asset or existing theme is overwritten. Intended for native
diagnostics and isolated virtual SD cards only.
"""
import argparse
import json
from pathlib import Path
import re
import struct

BG_COLORS = (0xfda0, 0x04ff, 0x07e0, 0xf81f, 0x2010)

def make_fixture(sd, firmware, theme_id="prism.scene-test", variant="a"):
    if (len(theme_id) >= 48 or theme_id == "prism.scene" or
            not re.fullmatch(r"prism\.[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)*",theme_id)):
        raise ValueError("invalid data theme ID")
    root=sd/"aster/themes"/theme_id
    doc=json.loads((firmware/"tests/fixtures/theme_scene/manifest.json").read_text(encoding="utf-8"))
    (root/"backgrounds").mkdir(parents=True,exist_ok=False)
    (root/"layers").mkdir()
    doc["id"]=theme_id
    if variant=="b":
        doc["ui"]["apps"],doc["ui"]["rescue"]=doc["ui"]["rescue"],doc["ui"]["apps"]
    for (period,rel),color in zip(doc["sky"].items(),BG_COLORS):
        (root/rel).write_bytes(struct.pack("<H", color if variant!="b" else color^0xffff)*(460*460))

    def layer(name, x,y,w,h,color,role,periods=31,weather=127,when="always",
              motion="still",travel=0,cycle_ms=0,alpha=255):
        rel=f"layers/ly-{name}.rgb565a8"
        doc["layers"].append(dict(path=rel,x=x,y=y,width=w,height=h,frames=1,fps=0,
                    role=role,periods=periods,weather=weather,when=when,motion=motion,
                    travel=travel,cycle_ms=cycle_ms))
        (root/rel).write_bytes(struct.pack("<HB",color,alpha)*(w*h))
    if variant == "timeline":
        # 9 chronological intervals, 8 distinct opaque files. 03/05 share
        # the morning pixels but have independent foreground masks and tint.
        old=doc.pop("sky")
        for path in old.values(): (root/path).unlink()
        colors=(0xfda0,0x04ff,0x07e0,0x07ff,0x07e0,0xf81f,0xf800,0x8410,0x2010)
        starts=(300,360,450,660,810,990,1050,1110,1170)
        doc["timeline"]=[]
        for i,(minute,color) in enumerate(zip(starts,colors)):
            rel=f"backgrounds/bg-{2 if i==4 else i}.rgb565"
            if i!=4: (root/rel).write_bytes(struct.pack("<H",color)*(460*460))
            doc["timeline"].append([minute,rel,0x000000,128 if i==4 else 0,int(i>=7)])
        layer("shadow",20,200,16,16,0xf800,"ground",periods=127)
        layer("grass",40,200,16,16,0xffff,"ground",periods=511)
        doc["layers"][-1]["lit"]=1
        (root/"manifest.json").write_text(json.dumps(doc,indent=2)+"\n",encoding="utf-8")
        return root,doc

    if variant == "paths":
        # Six-frame synthetic motion; visibly different frame colors. The bird
        # passes behind the fixed A8 mask, scales up, and leaves the screen.
        layer("bird",20,220,32,24,0xf800,"effect")
        bird=doc["layers"][-1]
        bird.update(frames=6,fps=10,motion="path",anchor=[500,500],track=[
            [0,-40,220,500,255],[500,80,220,1000,255],
            [1000,210,220,2000,255],[1500,330,220,1000,255],
            [2000,500,220,500,255]])
        (root/bird["path"]).write_bytes(b"".join(
            struct.pack("<HB",color,255)*(32*24)
            for color in (0xf800,0xffe0)*3))
        layer("mask",205,200,10,40,0,"landscape")
        doc["layers"][-1]["occluder"]=1
        (root/"manifest.json").write_text(json.dumps(doc,indent=2)+"\n",encoding="utf-8")
        return root,doc

    if variant == "actors":
        # Independent diagnostic tiles, no actual character artwork.
        layer("far",20,185,100,35,0xf800,"cloud")
        layer("castle-mask",50,185,50,35,0,"landscape")
        doc["layers"][-1]["occluder"]=1
        # Alpha silhouette: only left half restores the sky/castle pixels.
        (root/doc["layers"][-1]["path"]).write_bytes(
            (struct.pack("<HB",0,255)*25+struct.pack("<HB",0,0)*25)*35)
        layer("near",55,190,10,10,0xffff,"cloud")
        layer("grass-day",20,230,80,25,0x07e0,"ground",periods=15)
        doc["layers"][-1]["lit"]=1
        layer("grass-night",20,230,80,25,0x001f,"ground",periods=16)
        layer("windows",60,205,10,8,0xffe0,"effect",periods=16)
        for slot, y, colors in ((1,270,(0xf800,0x07e0)),(2,325,(0xffff,0xf81f))):
            for i,color in enumerate(colors,1):
                layer(f"actor-{slot}-{i}",120,y,80,35,color,"character")
                doc["layers"][-1].update(slot=slot,variant=i)
        doc["lighting"]=[[0,64],[0,0],[0,0],[0,128],[0,0]]
        (root/"manifest.json").write_text(json.dumps(doc,indent=2)+"\n",encoding="utf-8")
        return root,doc

    # Layers below are deliberately simple monochrome diagnostic tiles.
    # Sky, sun and moon, moving cloud, fixed island, alternative weather
    # layers, foreground character, rain umbrella, and fog.
    layer("sun",320,100,24,24,0xffe0,"celestial",periods=15,weather=7)
    layer("moon",320,100,24,24,0xffff,"celestial",periods=16,weather=7)
    layer("cloud",200,155,20,12,0xf800,"cloud",motion="sway-x",travel=60,cycle_ms=600)
    layer("island",0,182,200,200,0x7800 if variant=="a" else 0x03e0,"landscape")
    layer("clear",245,182,200,200,0x001f,"cloud",weather=7)
    layer("overcast",245,182,200,200,0x8410,"cloud",weather=56)
    layer("fog",245,182,200,200,0x7bef,"weather",weather=64,alpha=128)
    layer("character",30,260,30,30,0x07e0,"character")
    layer("umbrella",30,240,30,20,0xf81f,"character",weather=16)
    layer("music",90,235,12,12,0xffe0,"effect",when="playing")
    # Foreground is a fixed independent layer; weather variants above are mutually exclusive.
    layer("foreground",0,385,460,20,0x07ff,"foreground")
    (root/"manifest.json").write_text(json.dumps(doc,indent=2)+"\n",encoding="utf-8")
    return root,doc

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sd",type=Path,required=True,help="isolated profile's shared/sd folder")
    p.add_argument("--firmware",type=Path,required=True)
    p.add_argument("--id",default="prism.scene-test")
    p.add_argument("--variant",choices=("a","b","actors","paths","timeline"),default="a")
    args=p.parse_args()
    root,_=make_fixture(args.sd.resolve(),args.firmware.resolve(),args.id,args.variant)
    print("Synthetic diagnostics only:",root)

