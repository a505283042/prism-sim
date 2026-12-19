"""Build the real HiFiPlayer with the pinned SDK; exercise Qt media and APP UI."""
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import wave

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
PROJECT = os.environ.get('PRISM_SIM_HIFI_PROJECT')
SDK = os.environ.get('PRISM_SIM_HIFI_SDK')


def write_music(file, hz):
    # Original deterministic test tone, stereo, 30 seconds.
    rate = 44100
    samples = [round(1200 * math.sin(2 * math.pi * hz * n / rate)) for n in range(rate)]
    block = b''.join(struct.pack('<hh', value, value) for value in samples)
    with wave.open(str(file), 'wb') as stream:
        stream.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
        for _ in range(30):
            stream.writeframes(block)


@unittest.skipUnless(PROJECT and SDK, 'HiFiPlayer project and SDK not supplied')
class HiFiQtTest(unittest.TestCase):
    def test_real_app_library_playback_background_and_card_isolation(self):
        from PySide6.QtWidgets import QApplication
        from main import ROOT, Window, parse_args
        from system_media import IDLE, PLAYING, PAUSED

        app = QApplication.instance() or QApplication([])
        out = ROOT / 'build/desktop-artifacts/hifi'
        out.mkdir(parents=True, exist_ok=True)

        def until(predicate, seconds=30):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.processEvents()
                if predicate():
                    return
                time.sleep(.015)
            raise AssertionError('HiFi operation timed out: ' + str(window.system_media.info) +
                                 '\n' + window.logs.toPlainText()[-4000:])

        def pump(seconds=.4):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.015)

        with tempfile.TemporaryDirectory(prefix='prism-hifi-') as temp:
            state = Path(temp) / 'cards'
            music = state / 'fakepod-s31/shared/music'
            music.mkdir(parents=True)
            write_music(music / '01 Test.wav', 440)
            source = Path(temp) / 'source.wav'
            write_music(source, 660)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(source), '-ar', '96000',
                            '-sample_fmt', 's32', '-c:a', 'flac', str(music / '02 Test.flac')], check=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(source), '-c:a', 'libmp3lame',
                            '-b:a', '192k', str(music / '03 Test.mp3')], check=True)
            (music / '01 Test.lrc').write_text('[00:00.00]First line\n[00:10.00]Second line\n', encoding='utf-8')
            project = Path(temp) / 'HiFiPlayer project'
            shutil.copytree(PROJECT, project, ignore=shutil.ignore_patterns('build', 'dist', '__pycache__'))
            args = parse_args(['--profile', 'fakepod-s31', '--state', str(state), '--smoke',
                               '--build', '--sdk', SDK, '--app', str(project)])
            window = Window(args)
            window.show()

            def tap(x, y):
                window.touch(1, x, y, 0)
                pump(.10)
                window.touch(3, x, y, 0)
                pump(.25)

            def media():
                return window.system_media.info

            try:
                until(lambda: window.active and window.active['id'] == 'aster.hifi')
                until(lambda: 'HiFi catalog committed tracks=3' in window.logs.toPlainText(), 45)
                pump(.8)
                self.assertEqual(media()['state'], IDLE)
                self.assertTrue(window.save_screenshot(out / 'idle.png'))
                tap(230, 195)
                until(lambda: media()['state'] == PLAYING and media()['position_ms'] > 300
                      and media()['decoded_buffers'] > 0)
                self.assertEqual(media()['path'], '/music/01 Test.wav')
                self.assertEqual(media()['duration_ms'], 30000)
                self.assertEqual((media()['rate'], media()['bits'], media()['channels']), (44100, 16, 2))
                self.assertTrue(window.save_screenshot(out / 'playing.png'))
                tap(230, 195)
                until(lambda: media()['state'] == PAUSED)
                pos = media()['position_ms']
                pump(.6)
                self.assertLessEqual(abs(media()['position_ms'] - pos), 250)
                tap(230, 286)
                until(lambda: media()['position_ms'] > 10000)
                self.assertEqual(media()['state'], PAUSED)
                tap(230, 195)
                until(lambda: media()['state'] == PLAYING)
                pump(.5)
                tap(344, 195)
                until(lambda: media()['state'] == PLAYING and media()['path'] == '/music/02 Test.flac'
                      and media()['decoded_buffers'] > 0)
                self.assertEqual((media()['rate'], media()['bits'], media()['channels']), (96000, 24, 2))
                pump(.5)
                tap(344, 195)
                until(lambda: media()['state'] == PLAYING and media()['path'] == '/music/03 Test.mp3'
                      and media()['decoded_buffers'] > 0)
                window.go_home()
                until(lambda: window.active is None)
                pos = media()['position_ms']
                until(lambda: media()['position_ms'] > pos + 300)
                self.assertEqual(media()['state'], PLAYING)
                self.assertTrue(window.save_screenshot(out / 'home-background.png'))
                window.start_app('aster.hifi')
                until(lambda: window.active and window.active['id'] == 'aster.hifi')
                pump(.6)
                self.assertEqual(media()['path'], '/music/03 Test.mp3')
                self.assertEqual(media()['state'], PLAYING)
                self.assertTrue(window.save_screenshot(out / 'reopened.png'))
                # The reopened guest must actually see the live service state,
                # not merely leave the independent Qt decoder running.
                tap(230, 195)
                until(lambda: media()['state'] == PAUSED)
                tap(230, 195)
                until(lambda: media()['state'] == PLAYING)
                window.go_home()
                until(lambda: window.active is None)
                window.device.setCurrentIndex(window.device.findData('lckfb-s3'))
                window.apply_geometry()
                until(lambda: window.profile_key == 'lckfb-s3' and window.screen.image.width() == 240)
                self.assertFalse(window.system_media.enabled)
                self.assertEqual(media()['state'], IDLE)
                self.assertFalse(window.media_button.isEnabled())
                self.assertNotIn('系统界面进程已退出', window.logs.toPlainText())
            finally:
                (out / 'qt.log').write_text(window.logs.toPlainText(), encoding='utf-8')
                window.close()
                app.processEvents()
