import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from firmware_paths import select_firmware, runtime_firmware, build_stamp


class FirmwarePathTests(unittest.TestCase):
    def test_prism_preferred_and_explicit_legacy_supported(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
            base = Path(folder)
            root = base / 'prism-sim'
            root.mkdir()
            for name in ('PrismOS', 'aster-firmware'):
                flux = base / name / 'systems/zephyr/ui/launcher/flux.c'
                flux.parent.mkdir(parents=True)
                flux.touch()
            self.assertEqual(select_firmware(root), base / 'PrismOS')
            self.assertEqual(select_firmware(root, str(base / 'aster-firmware')), base / 'aster-firmware')
            stamp = build_stamp(root)
            stamp.parent.mkdir(parents=True)
            stamp.write_text(str(base / 'aster-firmware'), encoding='utf-8')
            self.assertEqual(runtime_firmware(root), base / 'aster-firmware')
            bundled = root / 'resources/firmware'
            bundled.mkdir(parents=True)
            self.assertEqual(runtime_firmware(root), bundled)

    def test_legacy_firmware_is_never_selected_implicitly(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
            base = Path(folder)
            root = base / 'prism-sim'
            root.mkdir()
            flux = base / 'aster-firmware/systems/zephyr/ui/launcher/flux.c'
            flux.parent.mkdir(parents=True)
            flux.touch()
            self.assertEqual(select_firmware(root), (base / 'PrismOS').resolve())

    def test_firmware_aliases_and_explicit_precedence(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
            root = Path(folder) / 'prism-sim'
            aster = Path(folder) / 'configured-a'
            prism = Path(folder) / 'configured-p'
            with patch.dict(os.environ, {'PRISM_FIRMWARE': str(prism)}):
                self.assertEqual(select_firmware(root), prism)
                with patch.dict(os.environ, {'ASTER_FIRMWARE': str(aster)}):
                    self.assertEqual(select_firmware(root), aster)
                    self.assertEqual(select_firmware(root, prism), prism)
