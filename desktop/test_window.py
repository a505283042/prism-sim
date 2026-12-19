"""Integration checks against the real native UI and isolated APP process."""

import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import json
import base64
import io
import math
import subprocess
import wave
from array import array
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtCore import QPointF, QProcess
from PySide6.QtGui import QColor, QImage
from main import Screen, Window, ROOT, parse_args
from system_media import SystemMedia, PLAY, ENDED, ERROR, source_audio_format

APP = QApplication.instance() or QApplication([])
ARTIFACTS = ROOT / 'build/desktop-artifacts'


def until(predicate, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError('Desktop operation timed out')


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.01)


class ScreenTests(unittest.TestCase):
    def test_fractional_system_dpi_keeps_integer_physical_screen_zoom(self):
        screen = Screen()
        screen.pixel_ratio = lambda: 1.5
        image = QImage(460, 460, QImage.Format.Format_RGB32)
        image.fill(QColor('#ffffff'))
        screen.set_image(image)
        screen.resize(2000, 2000)
        for zoom in (1, 2, 3):
            screen.zoom = zoom
            physical, ratio = screen.physical_rect()
            self.assertEqual(ratio, 1.5)
            self.assertEqual((physical.width(), physical.height()), (460 * zoom, 460 * zoom))
            area = screen.rect_on_widget()
            self.assertAlmostEqual(area.width(), 460 * zoom / 1.5, places=4)
            self.assertAlmostEqual(area.height(), 460 * zoom / 1.5, places=4)
            self.assertEqual(
                screen.position(QPointF(area.x() + 1e-6, area.y() + 1e-6)), (0, 0)
            )
            self.assertEqual(
                screen.position(QPointF(area.right() - 1e-6, area.bottom() - 1e-6)),
                (459, 459),
            )


class SystemMediaRecordingTests(unittest.TestCase):
    def test_system_media_pcm_is_48k_stereo_s16_for_recording(self):
        with tempfile.TemporaryDirectory(prefix='system-pcm-test-', dir=ROOT / 'build') as folder:
            root = Path(folder)
            music = root / 'shared/music'
            music.mkdir(parents=True)
            tone = array('h', (int(3000 * math.sin(2 * math.pi * 440 * i / 44100))
                               for i in range(44100 // 3)))
            path = music / 'tone.wav'
            with wave.open(str(path), 'wb') as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(44100)
                file.writeframes(tone.tobytes())
            chunks = []
            media = SystemMedia(
                None, lambda message: None, lambda message: None,
                lambda data, gain: chunks.append((data, gain)),
            )
            try:
                media.configure(root, 1, True)
                media.set_volume(50)
                media.command({
                    'epoch': 1, 'request': 'r1', 'command': PLAY,
                    'path': '/music/tone.wav', 'file': str(path), 'value': 3,
                })
                until(lambda: media.info['state'] in (ENDED, ERROR), 10)
                pcm = b''.join(data for data, _ in chunks)
                self.assertGreater(len(pcm), 48000 * 4 // 5)
                self.assertEqual(len(pcm) % 4, 0)
                self.assertTrue(all(gain == 0.5 for _, gain in chunks))
                samples = array('h')
                samples.frombytes(pcm)
                self.assertTrue(any(abs(value) > 100 for value in samples))
                self.assertEqual(media.info['rate'], 44100)
                self.assertEqual(media.info['bits'], 16)
                self.assertEqual(media.info['channels'], 1)
                self.assertGreater(media.info['decoded_buffers'], 0)
            finally:
                media.close()

    def test_mp3_source_header_still_reports_source_rate_and_channels(self):
        with tempfile.TemporaryDirectory(prefix='mp3-probe-', dir=ROOT / 'build') as folder:
            path = Path(folder) / 'tone.mp3'
            path.write_bytes(b'ID3\x03\x00\x00\x00\x00\x00\x00' + b'\xff\xfb\x90\x00' + b'\x00' * 16)
            self.assertEqual(source_audio_format(path), {'rate': 44100, 'channels': 2})


class WindowTests(unittest.TestCase):
    def test_fakepod_s31_virtual_imu_shake_injects_sensor_samples(self):
        with tempfile.TemporaryDirectory(
            prefix='imu-window-test-', dir=ROOT / 'build'
        ) as folder:
            args = SimpleNamespace(
                profile='fakepod-s31',
                width=None,
                height=None,
                state=folder,
                wsl='Ubuntu-22.04',
                smoke=True,
                seed_local=True,
                title='Virtual IMU integration test',
            )
            window = Window(args)
            sent = []
            window.send_bridge = lambda message: sent.append(message)
            try:
                self.assertEqual(window.profile['board'], 'fakepod-s31')
                self.assertEqual(window.profile['width'], 460)
                window.open_imu_dialog()
                shake = next(
                    button for button in window.imu_dialog.findChildren(QPushButton)
                    if button.text() == '摇动一次'
                )
                shake.click()
                pump(0.5)
                samples = [m for m in sent if m.get('type') == 'sensor']
                self.assertGreaterEqual(len(samples), 5)
                self.assertTrue(any(abs(m['accel'][0]) > 10 for m in samples))
                self.assertTrue(any(abs(m['gyro'][2]) > 500 for m in samples))
                self.assertEqual(samples[-1]['accel'], [0.0, 0.0, 9.80665])
                self.assertEqual(samples[-1]['gyro'], [0.0, 0.0, 0.0])
            finally:
                window.close()
                APP.processEvents()

    def test_physical_profile_names_and_legacy_aliases(self):
        from main import PROFILES

        self.assertEqual(parse_args(['--profile', 'p4']).profile, 'osptek-p4')
        self.assertEqual(parse_args(['--profile', 'lckfb']).profile, 'lckfb-s3')
        self.assertEqual(parse_args(['--profile', 'osptek-p4']).profile, 'osptek-p4')
        self.assertIn('鱼鹰光电', PROFILES['osptek-p4']['label'])
        self.assertEqual(PROFILES['osptek-p4']['board'], 'osptek-p4-st7102')
        self.assertEqual(parse_args(['--profile', 'fakepod-s31']).profile, 'fakepod-s31')
        self.assertEqual(PROFILES['fakepod-s31']['target'], 'riscv')
        self.assertEqual((PROFILES['fakepod-s31']['width'], PROFILES['fakepod-s31']['height']), (460, 460))

    def test_install_progress_result_and_failure_preserve_installed_app(self):
        with tempfile.TemporaryDirectory(
            prefix='install-window-test-', dir=ROOT / 'build'
        ) as folder:
            args = SimpleNamespace(
                profile='p4',
                width=None,
                height=None,
                state=folder,
                wsl='Ubuntu-22.04',
                smoke=True,
                seed_local=True,
                title='Install integration test',
            )
            window = Window(args)
            try:
                until(lambda: window.dependencies_ready())
                app = ROOT.parent / 'aster-apps/GoldMiner/dist/riscv/aster.goldminer.ast'
                resources = app.parent / 'resources'
                window.install_package(app, resources)
                self.assertTrue(window.import_busy)
                self.assertFalse(window.install_button.isEnabled())
                until(lambda: not window.import_busy)
                self.assertEqual(window.install_dialog.title.text(), '安装成功')
                self.assertEqual(window.install_dialog.bar.value(), 1000)
                self.assertFalse(window.install_dialog.open_button.isHidden())
                self.assertTrue(window.install_button.isEnabled())
                self.assertIsNone(window.active)
                ARTIFACTS.mkdir(parents=True, exist_ok=True)
                window.install_dialog.grab().save(str(ARTIFACTS / 'install-success.png'))
                index = (window.state() / 'registry.json').read_bytes()
                window.install_package(app, Path(folder) / 'missing-resources')
                until(lambda: not window.import_busy)
                self.assertEqual(window.install_dialog.title.text(), '安装失败')
                self.assertEqual((window.state() / 'registry.json').read_bytes(), index)
                window.install_dialog.close()
                window.start_app('aster.goldminer')
                until(lambda: window.active and window.active['id'] == 'aster.goldminer')
                pump(0.3)
                self.assertIsNotNone(window.active)
            finally:
                window.close()
                APP.processEvents()

    def test_command_line_project_autodetects_resources_and_launches_game(self):
        with tempfile.TemporaryDirectory(prefix='cli-window-test-', dir=ROOT / 'build') as folder:
            project = ROOT.parent / 'aster-apps/GoldMiner'
            args = parse_args(
                ['--profile', 'p4', '--app', str(project), '--state', folder, '--smoke']
            )
            self.assertEqual(Path(args.resources), project / 'dist/riscv/resources')
            window = Window(args)
            try:
                until(lambda: window.active and window.active['id'] == 'aster.goldminer')
                pump(0.4)
                self.assertFalse(window.import_busy)
                self.assertEqual(window.install_dialog.title.text(), '安装成功')
                self.assertFalse(window.install_dialog.isVisible())
                self.assertTrue((window.state() / 'registry.json').exists())
                self.assertIsNotNone(window.active)
                self.assertIn('安装成功', window.logs.toPlainText())
                self.assertEqual(window.screen.image.width(), 480)
            finally:
                window.close()
                APP.processEvents()

    def test_native_ui_app_profile_switch_and_video(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='window-test-', dir=ROOT / 'build') as folder:
            args = SimpleNamespace(
                profile='p4',
                width=None,
                height=None,
                state=folder,
                wsl='Ubuntu-22.04',
                smoke=True,
                seed_local=True,
                title='Integration test',
            )
            window = Window(args)
            try:
                until(lambda: window.dependencies_ready() and window.screen.image.width() == 480)
                pump(0.4)
                self.assertEqual(window.core.state(), QProcess.ProcessState.Running)
                self.assertTrue(window.save_screenshot(ARTIFACTS / 'p4-launcher.png'))
                app = ROOT.parent / 'aster-apps/TouchTest/dist/riscv/aster.touchtest.ast'
                window.send_bridge({'type': 'import', 'file': str(app)})
                until(lambda: any(a['id'] == 'aster.touchtest' for a in window.catalog))
                window.start_app('aster.touchtest')
                until(lambda: window.active and 'WASM' in window.status.text())
                pump(1)
                self.assertTrue(window.save_screenshot(ARTIFACTS / 'p4-touchtest.png'))
                # Binary RGB565 includes CR/LF/EOF bytes: the native process must remain alive.
                self.assertEqual(window.core.state(), QProcess.ProcessState.Running)
                window.touch(1, 120, 160, 4)
                pump(0.1)
                window.touch(3, 120, 160, 4)
                window.go_home()
                until(lambda: not window.active)
                pump(0.3)
                window.start_recording(str(ARTIFACTS / 'p4-system.mp4'))
                self.assertIsNotNone(window.encoder)
                window.native_command('N 1')
                pump(1.2)
                window.native_command('N -1')
                pump(1.2)
                window.stop_recording()
                until(lambda: window.muxer is None)
                self.assertGreater(window.record_frames, 30)
                self.assertGreater((ARTIFACTS / 'p4-system.mp4').stat().st_size, 1000)
                window.device.setCurrentIndex(1)
                window.apply_geometry()
                until(lambda: window.dependencies_ready() and window.screen.image.width() == 240)
                pump(0.4)
                self.assertEqual(window.profile_key, 'lckfb-s3')
                self.assertTrue(window.save_screenshot(ARTIFACTS / 'lckfb-launcher.png'))
                # A custom size retains this device's persistent card and installed APPs.
                window.width_box.setValue(320)
                window.height_box.setValue(480)
                window.apply_geometry()
                until(
                    lambda: window.screen.image.width() == 320
                    and window.screen.image.height() == 480
                )
                pump(0.4)
                self.assertTrue(window.save_screenshot(ARTIFACTS / 'custom-320x480.png'))
                errors = window.logs.toPlainText()
                self.assertNotIn('通信数据无效', errors)
                self.assertNotIn('系统界面进程已退出', errors)
                (ARTIFACTS / 'integration.log').write_text(errors, encoding='utf-8')
            finally:
                window.close()
                APP.processEvents()

    def test_recorded_music_and_effects_have_synchronized_aac_audio(self):
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='audio-window-test-', dir=ROOT / 'build') as folder:
            args = SimpleNamespace(
                profile='p4',
                width=None,
                height=None,
                state=folder,
                wsl='Ubuntu-22.04',
                smoke=True,
                seed_local=True,
                title='Audio integration test',
            )
            window = Window(args)
            try:
                until(lambda: window.dependencies_ready() and window.screen.image.width() == 480)
                pump(0.2)
                output = ARTIFACTS / 'p4-system-audio.mp4'
                window.start_recording(str(output))
                self.assertIsNotNone(window.record_audio)
                # Deliberately use mono 44.1 kHz music; Qt must supply stereo 48 kHz capture.
                music = array(
                    'h',
                    (int(4000 * math.sin(2 * math.pi * 440 * i / 44100)) for i in range(44100 * 4)),
                )
                wav = io.BytesIO()
                with wave.open(wav, 'wb') as file:
                    file.setnchannels(1)
                    file.setsampwidth(2)
                    file.setframerate(44100)
                    file.writeframes(music.tobytes())
                window.audio_message(
                    {
                        'op': 'start',
                        'session': 999,
                        'volume': 50,
                        'data': base64.b64encode(wav.getvalue()).decode(),
                    }
                )
                until(lambda: window.record_audio.ends['music'] > 0, 10)
                effect = array(
                    'h', (int(4000 * math.sin(2 * math.pi * 880 * i / 16000)) for i in range(16000))
                )
                window.audio_message(
                    {
                        'op': 'effect-load',
                        'handle': 999,
                        'info': {
                            'offset': 0,
                            'bytes': len(effect) * 2,
                            'rate': 16000,
                            'channels': 1,
                        },
                        'data': base64.b64encode(effect.tobytes()).decode(),
                    }
                )
                window.audio_message({'op': 'effect', 'handle': 999})
                pump(0.8)
                self.assertGreater(window.record_audio.ends['effects'], 0)
                window.audio_message({'op': 'pause'})
                window.audio_message({'op': 'effect-stop', 'handle': 999, 'ms': 0})
                pump(0.3)
                window.audio_message({'op': 'resume'})
                pump(0.5)
                frames = window.record_frames
                window.stop_recording()
                until(lambda: window.muxer is None)
                self.assertTrue(output.exists(), window.logs.toPlainText())
                linux = '/mnt/' + str(output)[0].lower() + output.as_posix()[2:]
                probe = subprocess.run(
                    [
                        'wsl',
                        '-d',
                        args.wsl,
                        '--',
                        'ffprobe',
                        '-v',
                        'error',
                        '-show_streams',
                        '-of',
                        'json',
                        linux,
                    ],
                    capture_output=True,
                    check=True,
                )
                streams = json.loads(probe.stdout)['streams']
                video = next(s for s in streams if s['codec_type'] == 'video')
                audio = next(s for s in streams if s['codec_type'] == 'audio')
                self.assertEqual(audio['codec_name'], 'aac')
                self.assertEqual(audio['channels'], 2)
                self.assertEqual(audio['sample_rate'], '48000')
                self.assertLess(abs(float(video['duration']) - float(audio['duration'])), 0.04)
                decoded = subprocess.run(
                    [
                        'wsl',
                        '-d',
                        args.wsl,
                        '--',
                        'ffmpeg',
                        '-v',
                        'error',
                        '-i',
                        linux,
                        '-map',
                        '0:a:0',
                        '-f',
                        's16le',
                        '-ar',
                        '48000',
                        '-ac',
                        '1',
                        'pipe:1',
                    ],
                    capture_output=True,
                    check=True,
                )
                pcm = array('h')
                pcm.frombytes(decoded.stdout)

                # Both independent test tones must survive capture and AAC mixing.
                def magnitude(hz):
                    count = min(len(pcm), frames * 1600)
                    a = sum(pcm[i] * math.cos(2 * math.pi * hz * i / 48000) for i in range(count))
                    b = sum(pcm[i] * math.sin(2 * math.pi * hz * i / 48000) for i in range(count))
                    return 2 * math.hypot(a, b) / count

                self.assertGreater(magnitude(440), 150)
                self.assertGreater(magnitude(880), 150)
                self.assertNotIn('录音格式无效', window.logs.toPlainText())
            finally:
                window.close()
                APP.processEvents()


if __name__ == '__main__':
    unittest.main()
