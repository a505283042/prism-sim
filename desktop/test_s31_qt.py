"""End-to-end Qt, native PrismOS shell, Node bridge and WASM APP acceptance."""
import os
from pathlib import Path
import tempfile
import time
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
FIXTURE = os.environ.get('PRISM_SIM_S31_GUI_AST')


@unittest.skipUnless(FIXTURE, 'PRISM_SIM_S31_GUI_AST not supplied')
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
            args = parse_args(['--profile', 'fakepod-s31', '--app', FIXTURE,
                               '--state', state, '--smoke'])
            window = Window(args)
            window.show()
            try:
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
