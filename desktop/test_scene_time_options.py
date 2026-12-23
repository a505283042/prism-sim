import json
from pathlib import Path
import tempfile
import unittest
from scene_time_options import preview_times, STORYBOOK, LEGACY

class SceneTimeTest(unittest.TestCase):
    def test_nine_times_custom_and_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"manifest.json"
            self.assertEqual(preview_times(p)[1:],list(LEGACY))
            for starts in (STORYBOOK,(0,1,600,1200)):
                p.write_text(json.dumps({"timeline":[[i,"sky",0,0,0] for i in starts]}))
                items=preview_times(p)
                self.assertEqual(items[0],("真实时间",-1))
                self.assertEqual([v for _,v in items[1:]],list(starts))
            p.write_text(json.dumps({"timeline":[[600,"sky",0,0,0],[600,"sky",0,0,0]]}))
            self.assertEqual(preview_times(p)[1:],list(LEGACY))

if __name__ == "__main__":
    unittest.main()
