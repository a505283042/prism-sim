from pathlib import Path
import json
import struct
import tempfile
import unittest
from fairy_assets import theme_dir, inspect, discover, install


def fixture(root):
    root.mkdir(parents=True)
    (root / "backgrounds").mkdir()
    (root / "layers").mkdir()
    (root / "actors").mkdir()
    bg="backgrounds/day.rgb565"
    (root/bg).write_bytes(bytes(460*460*2))
    (root/"manifest.json").write_text(json.dumps(dict(schema=2,kind="desktop-scene",
        id="prism.fairy",board="fakepod-s31",width=460,height=460,
        timeline=[[0,bg,0,0,0]],layers=[])),encoding="utf-8")
    (root/"actors/library.pal").write_bytes(struct.pack("<4sHHHH",b"PAL1",1,1,1,0))
    for slot in (1,2):
        (root/f"actors/a-{slot}-1.pac").write_bytes(struct.pack("<4sHHHH",b"PAC1",1,slot,1,0)
            +struct.pack("<HHHHHH",0,0,1,1,1,0)*3)
        for state in ("idle","music","sleep"):
            (root/f"layers/ly-{slot}-1-{state}.rgb565a8").write_bytes(b"\x00\x00\xff")


class FixedAssets(unittest.TestCase):
    def test_copy_once_and_discover_old_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            src=theme_dir(base/"old")
            dst=theme_dir(base/"desktop")
            fixture(src)
            self.assertEqual(discover(base,dst),[src])
            self.assertEqual(install(src,dst),"PAL 人物 1 / 宠物 1")
            self.assertTrue(src.is_dir())
            self.assertEqual(inspect(dst),inspect(src))
            with self.assertRaises(FileExistsError):
                install(src,dst)
            self.assertEqual(discover(base,dst),[src])

    def test_missing_clip_and_legacy_prac(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"old"
            fixture(root)
            (root/"layers/ly-1-1-idle.rgb565a8").unlink()
            with self.assertRaisesRegex(ValueError,"缺少素材"):
                inspect(root)
            with self.assertRaises(ValueError):
                install(root,Path(tmp)/"new")
            self.assertFalse((Path(tmp)/"new").exists())

    def test_unsafe_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"old"
            fixture(root)
            doc=json.loads((root/"manifest.json").read_text())
            doc["timeline"][0][1]="../outside"
            (root/"manifest.json").write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError,"非法素材路径"):
                inspect(root)


if __name__=="__main__":
    unittest.main()
