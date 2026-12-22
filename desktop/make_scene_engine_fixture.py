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
        (root/rel).write_bytes(struct.pack("<H", color if variant=="a" else color^0xffff)*(460*460))

    def layer(name, x,y,w,h,color,role,periods=31,weather=127,when="always",
              motion="still",travel=0,cycle_ms=0,alpha=255):
        rel=f"layers/ly-{name}.rgb565a8"
        doc["layers"].append(dict(path=rel,x=x,y=y,width=w,height=h,frames=1,fps=0,
                    role=role,periods=periods,weather=weather,when=when,motion=motion,
                    travel=travel,cycle_ms=cycle_ms))
        (root/rel).write_bytes(struct.pack("<HB",color,alpha)*(w*h))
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
    # This additional inactive weather variant never coexists with the
    # other three; stacked only in fog behind system UI, still under 1 MiB.
    # (Use select masks and distinct positions to prove cache eviction.)
    layer("foreground",0,385,460,20,0x07ff,"foreground")
    (root/"manifest.json").write_text(json.dumps(doc,indent=2)+"\n",encoding="utf-8")
    return root,doc

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sd",type=Path,required=True,help="isolated profile's shared/sd folder")
    p.add_argument("--firmware",type=Path,required=True)
    p.add_argument("--id",default="prism.scene-test")
    p.add_argument("--variant",choices=("a","b"),default="a")
    args=p.parse_args()
    root,_=make_fixture(args.sd.resolve(),args.firmware.resolve(),args.id,args.variant)
    print("Synthetic diagnostics only:",root)
