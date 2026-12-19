"""Headless checks for the S31 desktop bridge; no PySide6/compiler needed."""
from pathlib import Path
import json
import unittest

from device_profiles import fakepod_profile, bridge_profile_options

ROOT = Path(__file__).resolve().parents[1]


class DesktopProfileTests(unittest.TestCase):
    def test_s31_picker_uses_shared_metadata(self):
        data = json.loads((ROOT / 'src/fakepod-s31-profile.json').read_text(encoding='utf-8'))
        picker = fakepod_profile(ROOT)
        self.assertEqual((picker['width'], picker['height']), (460, 460))
        self.assertEqual(picker['board'], data['board'])
        self.assertEqual(picker['arch'], 3)
        self.assertEqual(picker['soc'], 'esp32-s31')
        self.assertEqual(picker['target'], 'riscv')
        self.assertEqual(picker['touch'], data['maxTouchPoints'])
        self.assertEqual(data['ramExternal'], 16 * 1024 * 1024)

    def test_s31_forwards_named_host_profile_without_partial_override(self):
        self.assertEqual(
            bridge_profile_options('fakepod-s31', fakepod_profile(ROOT)),
            {'profile': 'fakepod-s31'},
        )

    def test_legacy_profile_behavior_unchanged(self):
        profile = {'board': 'osptek-p4-st7102', 'arch': 3, 'soc': 'esp32p4', 'touch': 5}
        opts = bridge_profile_options('osptek-p4', profile)
        self.assertEqual(opts['deviceProfile']['board'], profile['board'])
        self.assertEqual(opts['deviceProfile']['platform'], 'desktop')
        self.assertEqual(opts['maxTouchPoints'], 5)
        self.assertEqual(opts['missingFeatures'], ['accelerometer', 'gyroscope'])
        self.assertNotIn('profile', opts)
        self.assertEqual(bridge_profile_options('custom', profile)['deviceProfile']['platform'], 'simulator')
