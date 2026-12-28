"""Canonical Fairy asset directory and non-destructive one-time import."""
from __future__ import annotations
import argparse
import json
from pathlib import Path, PurePosixPath
import shutil
import struct
import tempfile

ROOT = Path(__file__).resolve().parents[1]
THEME_REL = Path("aster/themes/prism.fairy")
DEFAULT_STATE = ROOT / "state/desktop"


def theme_dir(state=DEFAULT_STATE):
    return Path(state).resolve() / "fakepod-s31/shared/sd" / THEME_REL


def _asset(root, name, size=None):
    if not isinstance(name, str) or "\\" in name or ":" in name:
        raise ValueError(f"非法素材路径: {name!r}")
    rel = PurePosixPath(name)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise ValueError(f"非法素材路径: {name}")
    p = root.joinpath(*rel.parts)
    if not p.resolve().is_relative_to(root) or not p.is_file():
        raise ValueError(f"缺少素材: {name}")
    if size is not None and p.stat().st_size != size:
        actual=p.stat().st_size
        valid=False
        if rel.parts[0] in ("layers","backgrounds") and 20<=actual<size:
            with p.open("rb") as f:
                magic,raw,frame,page,count=struct.unpack("<4s4I",f.read(20))
            valid=(magic==b"PZC1" and raw==size and page==8190 and 0<frame<=460*460*3
                   and raw%frame==0 and raw//frame<=1024
                   and count==raw//frame*((frame+page-1)//page) and 20+count*24<actual)
        if not valid:raise ValueError(f"素材大小不符: {name}")
    return p


def inspect(root):
    """Host preflight only; firmware parser remains authoritative."""
    root = Path(root).resolve()
    path = _asset(root, "manifest.json")
    if not 0 < path.stat().st_size <= 16 * 1024:
        raise ValueError("manifest.json 超出 16 KiB")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (data.get("schema"), data.get("kind"), data.get("id"), data.get("board"),
            data.get("width"), data.get("height")) != (
            2, "desktop-scene", "prism.fairy", "fakepod-s31", 460, 460):
        raise ValueError("需要完整 S31 Fairy schema 2 资源包，不能使用旧 PRAC 或测试主题")
    backgrounds = list(data.get("sky", {}).values())
    backgrounds.extend(row[1] for row in data.get("timeline", []))
    backgrounds.extend(data.get("weather_sky", {}).values())
    if not backgrounds:
        raise ValueError("缺少背景清单")
    for name in set(backgrounds):
        _asset(root, name, 460 * 460 * 2)
    for layer in data.get("layers", []):
        _asset(root, layer["path"], layer["width"] * layer["height"] * 3 * layer["frames"])
    pal = root / "actors/library.pal"
    if pal.exists():
        raw = _asset(root, "actors/library.pal", 12).read_bytes()
        magic, ver, a, b, reserved = struct.unpack("<4sHHHH", raw)
        if magic != b"PAL1" or ver != 1 or reserved or not (1 <= a <= 128 and 1 <= b <= 128):
            raise ValueError("PAL 索引不合法")
        # Check every base clip. Optional PAD clips are still validated by runtime.
        for slot, count in ((1, a), (2, b)):
            for ordinal in range(1, count + 1):
                pac = _asset(root, f"actors/a-{slot}-{ordinal}.pac", 48).read_bytes()
                if struct.unpack_from("<4sHHHH", pac) != (b"PAC1", 1, slot, ordinal, 0):
                    raise ValueError(f"PAC 描述符不合法: {slot}/{ordinal}")
                for i, action in enumerate(("idle", "music", "sleep")):
                    x, y, w, h, frames, fps = struct.unpack_from("<HHHHHH", pac, 12 + 12*i)
                    if not (1 <= w <= 256 and 1 <= h <= 256 and x <= 460-w and y <= 460-h
                            and 1 <= frames <= 1024 and (fps == 0 if frames == 1 else 1 <= fps <= 10)):
                        raise ValueError(f"PAC 动作尺寸/帧率不合法: {slot}/{ordinal}/{action}")
                    _asset(root, f"layers/ly-{slot}-{ordinal}-{action}.rgb565a8", w*h*3*frames)
        return f"PAL 人物 {a} / 宠物 {b}"
    if not data.get("layers"):
        raise ValueError("缺少角色图层")
    return "旧版 schema 2 固定角色包"


def discover(state_root, target):
    """Only known prior simulator state layouts; never scan a whole drive."""
    base = Path(state_root).resolve()
    target = Path(target).resolve()
    patterns = (
        "*/fakepod-s31/shared/sd/aster/themes/prism.fairy",
        "*/fakepod-s31/shared/sd/themes/prism.fairy",
        "fakepod-s31/shared/sd/aster/themes/prism.fairy",
        "fakepod-s31/shared/sd/themes/prism.fairy",
    )
    return sorted({p.resolve() for pattern in patterns for p in base.glob(pattern)
                   if p.is_dir() and p.resolve() != target})


def normalize_source(source):
    root = Path(source).resolve()
    candidates = [root, root / THEME_REL, root / "themes/prism.fairy", root / "prism.fairy",
                  root / "fakepod-s31/shared/sd" / THEME_REL]
    matches = [p for p in candidates if (p / "manifest.json").is_file()]
    if len(matches) != 1:
        raise ValueError("请选择包含 manifest.json 的完整 prism.fairy 目录（或 SD 根目录）")
    return matches[0]


def install(source, target):
    source, target = normalize_source(source), Path(target).resolve()
    info = inspect(source)
    if source == target:
        return info
    if target.exists():
        raise FileExistsError(f"固定目录已存在，不覆盖: {target}")
    if target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError("源和目标目录不能互相包含")
    # Reject symlinks and junctions in user export; never follow external data.
    for p in source.rglob("*"):
        if p.is_symlink() or not p.resolve().is_relative_to(source) or (
                hasattr(p, "is_junction") and p.is_junction()):
            raise ValueError(f"不能迁移链接: {p}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".fairy-import-", dir=target.parent) as tmp:
        stage = Path(tmp) / "prism.fairy"
        shutil.copytree(source, stage)
        inspect(stage)
        if target.exists():
            raise FileExistsError(f"固定目录已存在: {target}")
        stage.rename(target)
    return info


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state", type=Path, default=DEFAULT_STATE,
                   help="仅显式测试用，默认 state/desktop")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--source", type=Path, help="旧完整资源目录/SD 根")
    group.add_argument("--auto", action="store_true", help="只在唯一有效旧目录时复制")
    args = p.parse_args()
    dst = theme_dir(args.state)
    print("固定 Fairy 目录:", dst)
    try:
        if dst.exists():
            print("已有素材:", inspect(dst))
            if args.source and normalize_source(args.source) != dst:
                raise FileExistsError("已有完整资源，拒绝覆盖；请先手动备份旧目录")
            return
        if args.source:
            print("导入完成:", install(args.source, dst))
            return
        valid = []
        for path in discover(ROOT / "state", dst):
            try:
                info = inspect(path)
                valid.append(path)
                print("可用旧素材:", path, info)
            except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                print("跳过旧目录:", path, exc)
        if args.auto and len(valid) == 1:
            print("导入完成（原目录保留）:", install(valid[0], dst))
        elif len(valid) > 1:
            raise ValueError("找到多个有效旧目录；请用 --source 指定一个，避免选错素材")
        elif len(valid) == 1:
            print("可用 --auto 复制到固定目录")
        else:
            raise ValueError("没有发现完整旧包；请用 --source 指定你以前导出的 prism.fairy")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        p.exit(1, f"素材检查失败: {exc}\n")


if __name__ == "__main__":
    main()
