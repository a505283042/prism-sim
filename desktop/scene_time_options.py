"""Presentation-only preview times; native engine owns manifest validation."""
import json
from pathlib import Path

LEGACY = (("清晨 06:00",360),("上午 10:00",600),("午后 14:00",840),
          ("黄昏 18:00",1080),("夜晚 22:00",1320))
STORYBOOK = (300,360,450,660,810,990,1050,1110,1170)
NAMES = ("晨曦","日出","上午","正午","午后","傍晚","黄昏","暮光","深夜")

def preview_times(manifest):
    """Read bounded chronological starts, fallback to the existing five presets.
    Loading/validating actual resources remains exclusively in the native core.
    """
    try:
        with Path(manifest).open("rb") as f:
            raw=f.read(16385)
        if len(raw)>16384:raise ValueError("manifest too large")
        doc=json.loads(raw)
        rows=doc.get("timeline")
        if not isinstance(rows,list) or not 1<=len(rows)<=16:
            raise ValueError("no timeline")
        if any(not isinstance(r,list) or len(r)!=5 or type(r[0])!=int for r in rows):
            raise ValueError("bad timeline")
        starts=tuple(r[0] for r in rows)
        if any(not 0<=v<1440 for v in starts) or tuple(sorted(set(starts)))!=starts:
            raise ValueError("bad starts")
        labels=NAMES if starts==STORYBOOK else tuple(f"时段 {i+1}" for i in range(len(starts)))
        return [("真实时间",-1)]+[(f"{name} {n//60:02}:{n%60:02}",n) for name,n in zip(labels,starts)]
    except (OSError,ValueError,TypeError,AttributeError):
        return [("真实时间",-1),*LEGACY]
