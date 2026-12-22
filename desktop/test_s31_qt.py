"""End-to-end Qt, native PrismOS shell, Node bridge and WASM APP acceptance."""
import os
import shutil
from pathlib import Path
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
FIXTURE = os.environ.get('PRISM_SIM_S31_GUI_AST')
PROJECT = os.environ.get('PRISM_SIM_S31_GUI_PROJECT')
SDK = os.environ.get('PRISM_SIM_S31_GUI_SDK')


@unittest.skipUnless(FIXTURE or (PROJECT and SDK), 'S31 Qt fixture or SDK project not supplied')
class S31QtTest(unittest.TestCase):
    def test_app_lifecycle_screenshot_and_card_isolation(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QProcess
        from main import Window, ROOT, parse_args

        app = QApplication.instance() or QApplication([])
        out = ROOT / 'build/desktop-artifacts/s31'
        out.mkdir(parents=True, exist_ok=True)

        def until(predicate, seconds=25):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.processEvents()
                if predicate():
                    return
                time.sleep(0.01)
            raise AssertionError('Qt operation timed out')

        def pump(seconds=.5):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)

        with tempfile.TemporaryDirectory(prefix='prism-s31-qt-') as state:
            if PROJECT and SDK:
                project = Path(state) / '2048 project'
                shutil.copytree(PROJECT, project, ignore=shutil.ignore_patterns('build', 'dist', '__pycache__'))
                # Prove the development build cannot overwrite an existing device package.
                release = project / 'dist/riscv/aster.game.2048.ast'
                release.parent.mkdir(parents=True)
                release.write_bytes(b'device AOT sentinel')
                args = parse_args(['--profile', 'fakepod-s31', '--build',
                                   '--app', str(project), '--sdk', SDK,
                                   '--state', str(Path(state) / 'cards'), '--smoke'])
                self.assertEqual(release.read_bytes(), b'device AOT sentinel')
                self.assertEqual(Path(args.app), project / 'build/prism-sim/dist/riscv/aster.game.2048.ast')
            else:
                args = parse_args(['--profile', 'fakepod-s31', '--app', FIXTURE,
                                   '--state', state, '--smoke'])
            window = Window(args)
            window.show()
            try:
                self.assertEqual(window.windowTitle(), 'PrismOS · 系统模拟器')
                until(lambda: window.active and window.active['id'] == 'aster.game.2048')
                pump()
                self.assertEqual(window.native_size, (460, 460))
                self.assertEqual((window.screen.image.width(), window.screen.image.height()), (460, 460))
                self.assertTrue(window.save_screenshot(out / '2048.png'))
                self.assertEqual(window.state().name, 'fakepod-s31')
                self.assertTrue((window.state() / 'registry.json').is_file())

                # Exercise real Qt -> native input routing -> desktop Worker.
                window.touch(1, 150, 220, 0)
                pump(.15)
                window.touch(3, 200, 220, 0)
                pump(.15)
                window.go_home()
                until(lambda: window.active is None)
                pump()
                self.assertTrue(window.save_screenshot(out / 'launcher.png'))
                self.assertNotEqual((out / 'launcher.png').read_bytes(), (out / '2048.png').read_bytes())
                self.assertEqual(window.core.state(), QProcess.ProcessState.Running)

                # Same state root, distinct board cards; switch back and verify
                # the already installed APP, instead of importing again.
                window.device.setCurrentIndex(window.device.findData('lckfb-s3'))
                window.apply_geometry()
                until(lambda: window.profile_key == 'lckfb-s3' and window.screen.image.width() == 240)
                pump()
                self.assertFalse(any(a['id'] == 'aster.game.2048' for a in window.catalog))
                window.device.setCurrentIndex(window.device.findData('fakepod-s31'))
                window.apply_geometry()
                until(lambda: window.profile_key == 'fakepod-s31' and
                      any(a['id'] == 'aster.game.2048' for a in window.catalog) and
                      window.screen.image.width() == 460)
                self.assertNotIn('系统界面进程已退出', window.logs.toPlainText())
                self.assertNotIn('通信数据无效', window.logs.toPlainText())
                window.start_app('aster.game.2048')
                until(lambda: window.active and window.active['id'] == 'aster.game.2048')
                window.go_home()
                until(lambda: window.active is None)
            finally:
                (out / 'qt.log').write_text(window.logs.toPlainText(), encoding='utf-8')
                window.close()
                app.processEvents()

            # Opt-in CI verifies the entire external desktop -> real guest -> same
            # desktop path, with no preinstalled Store or network provisioning.
            if os.environ.get('PRISM_SIM_SCENE_ENGINE') == '1':
                from make_scene_engine_fixture import make_fixture, BG_COLORS
                card = Path(state) / 'scene-engine'
                make_fixture(card / 'fakepod-s31/shared/sd', ROOT.parent / 'PrismOS')
                pref = card / 'fakepod-s31/shared/sd/aster/system/kv/prism.ui.theme'
                preview = Window(parse_args(['--profile', 'fakepod-s31', '--scene-theme', 'prism.scene-test',
                                             '--scene-minute', '600',
                                             '--state', str(card), '--smoke']))
                preview.show()

                def is_preview():
                    if not pref.is_file() or pref.read_bytes() != b'prism.scene\0':
                        return False
                    image = preview.screen.image
                    if image.width() != 460:
                        return False
                    c = image.pixelColor(2, 2)
                    return ((c.red() >> 3) << 11 | (c.green() >> 2) << 5 | (c.blue() >> 3)) == BG_COLORS[1]

                try:
                    until(is_preview)
                    self.assertFalse(preview.catalog)
                    preview.install_package(args.app, launch=False)
                    until(lambda: not preview.import_busy and any(
                        a['id'] == 'aster.game.2048' for a in preview.catalog))
                    pump(.5)
                    self.assertTrue(preview.save_screenshot(out / 'external-home.png'))
                    # Open the manifest-defined catalog, then select its first row.
                    preview.touch(1, 80, 430, 0)
                    pump(.15)
                    preview.touch(3, 80, 430, 0)
                    pump(.3)
                    preview.touch(1, 230, 175, 0)
                    pump(.2)
                    preview.touch(3, 230, 175, 0)
                    until(lambda: preview.active and preview.active['id'] == 'aster.game.2048')
                    pump()
                    self.assertTrue(preview.save_screenshot(out / 'external-2048.png'))
                    preview.go_home()
                    until(lambda: preview.active is None and is_preview())
                    self.assertTrue(preview.save_screenshot(out / 'external-return.png'))
                    self.assertNotIn('系统界面进程已退出', preview.logs.toPlainText())
                    self.assertNotIn('通信数据无效', preview.logs.toPlainText())
                finally:
                    (out / 'external-qt.log').write_text(preview.logs.toPlainText(), encoding='utf-8')
                    preview.close()
                    app.processEvents()

