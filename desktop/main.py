"""PrismOS native desktop simulator using the existing Aster-compatible APP runtime."""

from __future__ import annotations
import argparse
import base64
import json
import hashlib
import math
import os
from pathlib import Path
import shutil
import struct
import sys
import subprocess
import time
import tempfile
import tomllib

from PySide6.QtCore import Qt, QProcess, QTimer, Signal, QEvent, QRect, QRectF, QSize, QUrl
from PySide6.QtMultimedia import (
    QAudioFormat,
    QAudioSink,
    QMediaDevices,
    QMediaPlayer,
    QAudioOutput,
    QAudioBufferOutput,
)
from PySide6.QtGui import (
    QImage,
    QPainter,
    QColor,
    QKeySequence,
    QShortcut,
    QCloseEvent,
    QFontDatabase,
    QDesktopServices,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QSpinBox,
    QSlider,
    QDialogButtonBox,
    QFileDialog,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QFrame,
    QInputDialog,
    QMenu,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
)
from bootstrap import Bootstrap
from recording import AudioTracks, SOURCES
from install_dialog import InstallDialog
from device_profiles import fakepod_profile, bridge_profile_options
from firmware_paths import runtime_firmware
from app_build import compile_project
from system_media import SystemMedia
from scene_time_options import preview_times
from weather_service import WeatherService, display_snapshot
from fairy_assets import inspect as inspect_fairy, THEME_REL

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
FIRMWARE_ROOT = runtime_firmware(ROOT)
CONFIG_DIR = FIRMWARE_ROOT / 'config'
STATE_ROOT = Path(sys.executable).parent if getattr(sys, 'frozen', False) else ROOT


def distribution():
    config = json.loads((CONFIG_DIR / 'distribution.json').read_text(encoding='utf-8-sig'))
    return config, (CONFIG_DIR / config['ca_bundle']).resolve()


PROFILES = {
    'fakepod-s31': {
        'label': 'FakePod Nano Pro · ESP32-S31 · CO5300 · 460 × 460',
        'width': 460,
        'height': 460,
        'board': 'fakepod-s31',
        'arch': 3,
        'soc': 'esp32-s31',
        'touch': 2,
        'target': 'riscv',
    },
    'osptek-p4': {
        'label': '鱼鹰光电 P4C5 · ST7102 · 480 × 480',
        'width': 480,
        'height': 480,
        'board': 'osptek-p4-st7102',
        'arch': 3,
        'soc': 'esp32p4',
        'touch': 5,
        'target': 'riscv',
    },
    'lckfb-s3': {
        'label': '立创 ESP32-S3 实战派 · 240 × 320',
        'width': 240,
        'height': 320,
        'board': 'aster.esp32s3.lckfb',
        'arch': 1,
        'soc': 'esp32s3',
        'touch': 2,
        'target': 'xtensa',
    },
    'fakepod-s31': fakepod_profile(ROOT),
    'custom': {
        'label': '自定义分辨率',
        'width': 320,
        'height': 480,
        'board': 'aster.simulator',
        'arch': 4,
        'soc': 'host',
        'touch': 5,
        'target': 'riscv',
    },
}

PROFILE_ALIASES = {'p4': 'osptek-p4', 'lckfb': 'lckfb-s3'}


class Screen(QWidget):
    touched = Signal(int, int, int, int)

    def __init__(self):
        super().__init__()
        self.image = QImage()
        self.zoom = 1
        self.contacts = {}
        self.mouse_down = False
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def pixel_ratio(self):
        return max(1.0, float(self.devicePixelRatioF()))

    def sizeHint(self):
        if self.image.isNull():
            return QSize(480, 480)
        ratio = self.pixel_ratio()
        return QSize(
            max(1, math.ceil(self.image.width() * self.zoom / ratio)),
            max(1, math.ceil(self.image.height() * self.zoom / ratio)),
        )

    def set_image(self, image):
        changed = self.image.size() != image.size()
        self.image = image
        if changed:
            self.updateGeometry()
        self.update()

    def physical_rect(self):
        if self.image.isNull():
            return None, 1.0
        ratio = self.pixel_ratio()
        width = self.image.width() * self.zoom
        height = self.image.height() * self.zoom
        device_width = round(self.width() * ratio)
        device_height = round(self.height() * ratio)
        return (
            QRect((device_width - width) // 2, (device_height - height) // 2,
                  width, height),
            ratio,
        )

    def rect_on_widget(self):
        physical, ratio = self.physical_rect()
        if physical is None:
            return None
        return QRectF(
            physical.x() / ratio,
            physical.y() / ratio,
            physical.width() / ratio,
            physical.height() / ratio,
        )

    def position(self, p):
        area = self.rect_on_widget()
        if not area:
            return None
        scale = self.zoom / self.pixel_ratio()
        x = int((p.x() - area.x()) / scale)
        y = int((p.y() - area.y()) / scale)
        return max(0, min(self.image.width() - 1, x)), max(0, min(self.image.height() - 1, y))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#111315'))
        area = self.rect_on_widget()
        if area:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
            painter.drawImage(area, self.image)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        area = self.rect_on_widget()
        if not area or not area.contains(event.position()):
            return
        self.mouse_down = True
        self.setFocus()
        p = self.position(event.position())
        self.touched.emit(1, *p, 0)

    def mouseMoveEvent(self, event):
        if self.mouse_down:
            self.touched.emit(2, *self.position(event.position()), 0)

    def mouseReleaseEvent(self, event):
        if self.mouse_down and event.button() == Qt.MouseButton.LeftButton:
            self.mouse_down = False
            self.touched.emit(3, *self.position(event.position()), 0)

    def release_all(self):
        if self.mouse_down:
            self.mouse_down = False
            self.touched.emit(3, 0, 0, 0)
        for slot, p in list(self.contacts.values()):
            self.touched.emit(3, *p, slot)
        self.contacts.clear()

    def event(self, event):
        if event.type() in (QEvent.Type.ScreenChangeInternal,
                            QEvent.Type.DevicePixelRatioChange):
            result = super().event(event)
            self.updateGeometry()
            self.update()
            return result
        if event.type() in (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd):
            from PySide6.QtGui import QEventPoint

            for point in event.points():
                key = point.id()
                state = point.state()
                p = self.position(point.position())
                if not p:
                    continue
                if state == QEventPoint.State.Pressed:
                    used = {v[0] for v in self.contacts.values()}
                    slot = next((n for n in range(5) if n not in used), None)
                    if slot is None:
                        continue
                    self.contacts[key] = (slot, p)
                    self.touched.emit(1, *p, slot)
                elif key in self.contacts:
                    slot, _ = self.contacts[key]
                    self.contacts[key] = (slot, p)
                    if state == QEventPoint.State.Released:
                        self.touched.emit(3, *p, slot)
                        del self.contacts[key]
                    elif state == QEventPoint.State.Updated:
                        self.touched.emit(2, *p, slot)
            return True
        if event.type() in (QEvent.Type.TouchCancel, QEvent.Type.WindowDeactivate):
            self.release_all()
        return super().event(event)


class Window(QMainWindow):
    def __init__(self, args):
        super().__init__()
        args.profile = PROFILE_ALIASES.get(args.profile, args.profile)
        self.args = args
        self.setWindowTitle(args.title or 'PrismOS · 系统模拟器')
        # The Qt offscreen platform does not enumerate Windows system fonts.
        if sys.platform == 'win32' and not QFontDatabase.families():
            font = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts/msyh.ttc'
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
        self.profile_key = args.profile
        self.profile = PROFILES[self.profile_key]
        self.state_base = Path(args.state).resolve()
        self.native_buffer = bytearray()
        self.bridge_buffer = bytearray()
        self.catalog = []
        self.active = None
        self.overlay = False
        self.core = None
        self.core_generation = 0
        self.pending_tick = False
        self.last_tick = time.monotonic()
        self.encoder = None
        self.record_frames = 0
        self.record_since = 0
        self.closing = False
        self.record_audio = None
        self.record_folder = None
        self.muxer = None
        self.bootstrap = None
        self.installing_bootstrap = False
        self.startup_app = getattr(args, 'app', None)
        self.debug_mode = bool(self.startup_app or getattr(args, 'theme_poc', False) or getattr(args, 'storybook', False) or getattr(args, 'scene_runtime', False))
        self.import_busy = False
        self.import_serial = 0
        self.import_request = None
        self.install_dialog = None
        self.launch_after_import = False
        self.pending_launch = None
        self.native_size = (
            args.width or self.profile['width'],
            args.height or self.profile['height'],
        )
        self.base_size = self.native_size
        self.pcm_queue = bytearray()
        audio_format = QAudioFormat()
        audio_format.setSampleRate(48000)
        audio_format.setChannelCount(2)
        audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        audio_device = QMediaDevices.defaultAudioOutput()
        self.audio_sink = None
        self.pcm_io = None
        if not audio_device.isNull() and audio_device.isFormatSupported(audio_format):
            self.audio_sink = QAudioSink(audio_device, audio_format, self)
            self.audio_sink.setBufferSize(19200)
            self.pcm_io = self.audio_sink.start()
        self.music = QMediaPlayer(self)
        self.music_output = QAudioOutput(self)
        self.music.setAudioOutput(self.music_output)
        self.music_session = None
        self.music_buffers = QAudioBufferOutput(audio_format, self)
        self.music.setAudioBufferOutput(self.music_buffers)
        self.music_buffers.audioBufferReceived.connect(self.capture_music)
        self.music.durationChanged.connect(self.music_duration)
        self.music.mediaStatusChanged.connect(self.music_status)
        # System-owned virtual media service
        self.media_epoch = 0
        self.system_media = SystemMedia(
            self, self.send_bridge, self.log, self.capture_system_music
        )
        # Virtual IMU state
        self.imu_accel = [0.0, 0.0, 9.80665]
        self.imu_gyro = [0.0, 0.0, 0.0]
        self.imu_dialog = None
        self.imu_shake_step = 0
        self.screen = Screen()
        self.screen.touched.connect(self.touch)
        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.document().setMaximumBlockCount(500)
        self.logs.hide()
        self.status = QLabel('准备系统…')
        self.statusBar().addWidget(self.status)
        self.device = QComboBox()
        for key, value in PROFILES.items():
            self.device.addItem(value['label'], key)
        self.device.setCurrentIndex(list(PROFILES).index(args.profile))
        self.device.currentIndexChanged.connect(self.choose_profile)
        self.width_box = QSpinBox()
        self.height_box = QSpinBox()
        for box, value in zip([self.width_box, self.height_box], self.base_size):
            box.setRange(240, 1280)
            box.setSingleStep(2)
            box.setValue(value)
        self.zoom = QComboBox()
        self.zoom.addItems(['1×', '2×', '3×'])
        self.zoom.setToolTip('模拟器画面按物理像素整数倍清晰显示，界面保持系统缩放')
        self.zoom.currentIndexChanged.connect(self.change_zoom)
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(14, 10, 14, 10)
        toolbar.setSpacing(8)
        for widget in [self.device, self.width_box, QLabel('×'), self.height_box]:
            toolbar.addWidget(widget)
        toolbar.addWidget(self.button('应用尺寸', self.apply_geometry))
        toolbar.addWidget(self.zoom)
        self.scene_time = None
        self.scene_weather = self.scene_motion = self.scene_music_preview = None
        self.scene_last = None
        self.weather_service = None
        self.weather_last = None
        self.runtime_weather_test = None
        scene_toolbar = None
        self.runtime_target = None
        self.runtime_queued = False
        self.runtime_deadline = 0.0
        self.runtime_timer = QTimer(self)
        self.runtime_timer.setInterval(500)
        self.runtime_timer.timeout.connect(self.poll_runtime_theme)
        if getattr(args, 'storybook', False):
            self.scene_time = QComboBox()
            scene_id = getattr(args, 'scene_theme', None) or 'prism.storybook'
            manifest = self.sd() / 'aster/themes' / scene_id / 'manifest.json'
            for title, minute in preview_times(manifest):
                self.scene_time.addItem(title, minute)
            initial = getattr(args, 'scene_minute', -1)
            index = self.scene_time.findData(initial)
            if index < 0:
                self.scene_time.addItem(f'{initial // 60:02}:{initial % 60:02}', initial)
                index = self.scene_time.count() - 1
            self.scene_time.setCurrentIndex(index)
            self.scene_time.currentIndexChanged.connect(
                lambda _: self.native_command(f'D {self.scene_time.currentData()}'))
            toolbar.addWidget(self.scene_time)
            toolbar.addWidget(self.button('时间', self.scene_time_dialog))
            self.scene_weather = QComboBox()
            for i, title in enumerate(('无天气', '晴', '多云', '阴', '雨', '雪', '雾')):
                self.scene_weather.addItem(title, i)
            self.scene_weather.setCurrentIndex(('unknown', 'clear', 'cloudy', 'overcast',
                                                'rain', 'snow', 'fog').index((getattr(args, 'scene_weather', None) or 'unknown')))
            self.scene_weather.setToolTip('虚拟天气预览，不连接在线天气服务')
            self.scene_motion = QPushButton('动画')
            self.scene_motion.setCheckable(True)
            self.scene_motion.setChecked(not getattr(args, 'scene_static', False))
            self.scene_music_preview = QPushButton('音乐预览')
            self.scene_music_preview.setCheckable(True)
            self.scene_music_preview.setChecked(getattr(args, 'scene_playing', False))
            self.scene_music_preview.setToolTip('仅预览音乐动效，不播放声音；真实后台播放也会触发')
            self.scene_weather.currentIndexChanged.connect(self.sync_scene_state)
            self.scene_motion.toggled.connect(self.sync_scene_state)
            self.scene_music_preview.toggled.connect(self.sync_scene_state)
            for widget in (self.scene_weather, self.scene_motion, self.scene_music_preview):
                toolbar.addWidget(widget)
            toolbar.addWidget(self.button('角色', lambda: self.native_command('V ?')))
            toolbar.addWidget(self.button('主题缓存', self.show_scene_cache))
            toolbar.addWidget(self.button('重绘统计', self.show_scene_damage))
        if getattr(args, 'scene_runtime', False):
            scene_toolbar = QHBoxLayout()
            scene_toolbar.setContentsMargins(14, 0, 14, 8)
            scene_toolbar.setSpacing(8)
            self.scene_time = QComboBox()
            manifest = self.sd() / THEME_REL / 'manifest.json'
            for title, minute in preview_times(manifest):
                self.scene_time.addItem(title, minute)
            initial = getattr(args, 'scene_minute', -1)
            index = self.scene_time.findData(initial)
            if index < 0:
                self.scene_time.addItem(f'{initial // 60:02}:{initial % 60:02}', initial)
                index = self.scene_time.count() - 1
            self.scene_time.setCurrentIndex(index)
            self.scene_time.currentIndexChanged.connect(
                lambda _: self.native_command(f'D {self.scene_time.currentData()}'))
            scene_toolbar.addWidget(self.scene_time)
            scene_toolbar.addWidget(self.button('时间', self.scene_time_dialog))
            scene_toolbar.addWidget(self.button('搭档', lambda: self.native_command('V ?')))
            self.runtime_pressure = QComboBox()
            for title, value in [('模拟音频：关闭', -1), ('PCM 充足', 100),
                                 ('PCM 保护', 65), ('PCM 预警', 40), ('PCM 临界', 10)]:
                self.runtime_pressure.addItem(title, value)
            self.runtime_pressure.currentIndexChanged.connect(self.sync_runtime_pressure)
            scene_toolbar.addWidget(self.runtime_pressure)
            self.runtime_delay = QComboBox()
            for ms in (0, 2, 5, 20, 50, 100):
                self.runtime_delay.addItem(f'SD +{ms}ms', ms)
            self.runtime_delay.currentIndexChanged.connect(
                lambda _: self.native_command(f'SR delay {self.runtime_delay.currentData()}'))
            scene_toolbar.addWidget(self.runtime_delay)
            scene_toolbar.addWidget(self.button('场景诊断', self.show_runtime_stats))
            self.weather_service = WeatherService(self.state() / 'weather-city.json',
                offline=bool(getattr(args,'smoke',False) or os.getenv('PRISM_WEATHER_OFFLINE')=='1'))
            self.weather_button = self.button('设置城市', self.choose_weather_city)
            self.weather_status = QLabel('天气：未设置城市')
            self.weather_status.setToolTip('Open-Meteo 当前天气，每15分钟刷新；只将选定城市坐标发送给服务。')
            scene_toolbar.addWidget(self.weather_button)
            scene_toolbar.addWidget(self.weather_status)
            self.runtime_weather_test = QComboBox()
            self.runtime_weather_test.addItem('天气：真实 / 自动', -1)
            for i, title in enumerate(('未知', '晴朗', '多云', '阴天', '雨天', '雪天', '雾')):
                self.runtime_weather_test.addItem('测试：' + title, i)
            test_weather = getattr(args, 'scene_weather', None)
            if test_weather is not None:
                self.runtime_weather_test.setCurrentIndex(1 + ('unknown','clear','cloudy','overcast','rain','snow','fog').index(test_weather))
            self.runtime_weather_test.setToolTip('仅本次模拟器会话；不写城市配置、不影响真机。选择真实/自动恢复联网天气。')
            self.runtime_weather_test.currentIndexChanged.connect(self.sync_scene_state)
            scene_toolbar.addWidget(self.runtime_weather_test)

            self.runtime_theme = QComboBox()
            self.runtime_theme.addItem('Fairy', 'prism.scene')
            self.runtime_theme.addItem('FLUX', 'flux')
            scene_toolbar.addWidget(self.runtime_theme)
            scene_toolbar.addWidget(self.button('切换主题', self.switch_runtime_theme))
            scene_toolbar.addWidget(self.button('素材目录', self.open_fairy_folder))
        toolbar.addStretch()
        self.imu_button = self.button('虚拟 IMU', self.open_imu_dialog)
        self.home_button = self.button('主页', self.go_home)
        self.install_button = self.button('安装 APP', self.import_app)
        self.media_button = QPushButton('音乐')
        media_menu = QMenu(self.media_button)
        media_menu.addAction('打开虚拟曲库目录', self.open_music_folder)
        media_menu.addAction('停止后台音乐', self.system_media.stop)
        self.media_button.setMenu(media_menu)
        self.shot_button = self.button('截图', self.screenshot_dialog)
        self.record_button = self.button('录屏', self.record_dialog)
        self.record_button.setToolTip(
            '导出原始屏幕画面及模拟器内的系统音效、APP 音效和背景音乐为 MP4'
        )
        for button in [
            self.imu_button,
            self.home_button,
            self.install_button,
            self.media_button,
            self.shot_button,
            self.record_button,
            self.button('日志', lambda: self.logs.setVisible(not self.logs.isVisible())),
        ]:
            toolbar.addWidget(button)
        top = QWidget()
        if scene_toolbar is not None:
            top_rows = QVBoxLayout(top)
            top_rows.setContentsMargins(0, 0, 0, 0)
            top_rows.setSpacing(0)
            top_rows.addLayout(toolbar)
            top_rows.addLayout(scene_toolbar)
        else:
            top.setLayout(toolbar)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.screen)
        splitter.addWidget(self.logs)
        splitter.setStretchFactor(0, 1)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top)
        layout.addWidget(splitter)
        self.setCentralWidget(central)
        self.setStyleSheet(
            'QMainWindow,QWidget{font-family:"Microsoft YaHei UI";font-size:12px;color:#20261d;} QMainWindow{background:#f5f5f2;} QPushButton{padding:6px 12px;border:1px solid #d8dcd7;border-radius:6px;background:white;color:#20261d;} QPushButton:hover{background:#eaf0e5;} QComboBox,QSpinBox{padding:5px;border:1px solid #d8dcd7;border-radius:5px;background:white;color:#20261d;} QPlainTextEdit{background:#151815;color:#d8e0d1;} QStatusBar{color:#596050;}'
        )
        self.resize(max(1000, self.base_size[0] + 60), self.base_size[1] + 150)
        QShortcut(QKeySequence('Escape'), self, activated=self.go_home)
        QShortcut(QKeySequence('Ctrl+Shift+S'), self, activated=self.screenshot_dialog)
        QShortcut(QKeySequence('Ctrl+Shift+R'), self, activated=self.record_dialog)
        self.bridge = QProcess(self)
        self.bridge.readyReadStandardOutput.connect(self.read_bridge)
        self.bridge.readyReadStandardError.connect(
            lambda: self.log(bytes(self.bridge.readAllStandardError()).decode(errors='replace'))
        )
        self.bridge.errorOccurred.connect(
            lambda error: self.error('APP 服务启动失败，请检查 Node.js 安装。')
        )
        node = os.environ.get('ASTER_SIM_NODE') or (
            str(ROOT / '.tools/desktop/node.exe')
            if (ROOT / '.tools/desktop/node.exe').exists()
            else shutil.which('node')
        )
        if not node:
            raise RuntimeError('需要 Node.js 22 或更高版本。')
        self.bridge.start(node, [str(ROOT / 'src/desktop-bridge.js')])
        if not self.bridge.waitForStarted(5000):
            raise RuntimeError('无法启动 APP 服务')
        self.seed()
        self.configure_bridge()
        self.start_core(*self.base_size)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)
        self.record_timer = QTimer(self)
        self.record_timer.timeout.connect(self.record_frame)
        self.record_timer.setInterval(33)
        self.audio_timer = QTimer(self)
        self.audio_timer.timeout.connect(self.flush_audio)
        self.audio_timer.start(10)

    def button(self, title, action):
        button = QPushButton(title)
        button.clicked.connect(action)
        return button

    def send_imu_sample(self, accel=None, gyro=None):
        if accel is not None:
            self.imu_accel = [float(v) for v in accel]
        if gyro is not None:
            self.imu_gyro = [float(v) for v in gyro]
        self.send_bridge({
            'type': 'sensor',
            'accel': self.imu_accel,
            'gyro': self.imu_gyro,
        })
        if self.imu_dialog:
            self.imu_dialog.setWindowTitle(
                '虚拟 IMU · 加速度 ' + ', '.join(f'{v:.2f}' for v in self.imu_accel)
                + ' m/s²'
            )

    def open_imu_dialog(self):
        if self.imu_dialog and self.imu_dialog.isVisible():
            self.imu_dialog.raise_()
            self.imu_dialog.activateWindow()
            return
        dialog = QDialog(self)
        self.imu_dialog = dialog
        dialog.setWindowTitle('虚拟 IMU · ESP32-S31')
        dialog.setMinimumWidth(390)
        layout = QVBoxLayout(dialog)
        hint = QLabel(
            '将传感器样本注入当前 APP。加速度单位 m/s²（静止时 Z≈9.81），'
            '角速度单位 °/s。'
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        controls = {}
        for group, names, values, limits in [
            ('加速度', ('X', 'Y', 'Z'), self.imu_accel, (-20.0, 20.0)),
            ('角速度', ('X', 'Y', 'Z'), self.imu_gyro, (-2000.0, 2000.0)),
        ]:
            for axis, value in zip(names, values):
                spin = QDoubleSpinBox(dialog)
                spin.setRange(*limits)
                spin.setDecimals(2)
                spin.setSingleStep(0.25 if group == '加速度' else 10.0)
                spin.setSuffix(' m/s²' if group == '加速度' else ' °/s')
                spin.setValue(value)
                form.addRow(f'{group} {axis}', spin)
                controls[(group, axis)] = spin

        def changed(_value=None):
            self.send_imu_sample(
                [controls[('加速度', a)].value() for a in ('X', 'Y', 'Z')],
                [controls[('角速度', a)].value() for a in ('X', 'Y', 'Z')],
            )

        for spin in controls.values():
            spin.valueChanged.connect(changed)
        layout.addLayout(form)
        actions = QHBoxLayout()
        shake = self.button('摇动一次', lambda: self.start_imu_shake(controls))
        reset = self.button('恢复水平', lambda: self.reset_imu(controls))
        actions.addWidget(shake)
        actions.addWidget(reset)
        layout.addLayout(actions)
        close = self.button('关闭', dialog.accept)
        layout.addWidget(close)
        dialog.finished.connect(lambda: setattr(self, 'imu_dialog', None))
        dialog.show()
        self.send_imu_sample()

    def reset_imu(self, controls):
        values = {
            ('加速度', 'X'): 0.0, ('加速度', 'Y'): 0.0, ('加速度', 'Z'): 9.80665,
            ('角速度', 'X'): 0.0, ('角速度', 'Y'): 0.0, ('角速度', 'Z'): 0.0,
        }
        for key, value in values.items():
            controls[key].setValue(value)
        self.send_imu_sample([0.0, 0.0, 9.80665], [0.0, 0.0, 0.0])

    def start_imu_shake(self, controls):
        # A short deterministic acceleration/rotation burst, then settle at rest.
        samples = [
            ([18.0, 0.0, 5.0], [0.0, 0.0, 900.0]),
            ([-18.0, 0.0, 14.0], [0.0, 0.0, -900.0]),
            ([0.0, 17.0, 6.0], [850.0, 0.0, 0.0]),
            ([0.0, -17.0, 13.0], [-850.0, 0.0, 0.0]),
            ([0.0, 0.0, 9.80665], [0.0, 0.0, 0.0]),
        ]
        self.imu_shake_step = 0

        def apply_next():
            if self.imu_dialog is None or not self.imu_dialog.isVisible():
                return
            if self.imu_shake_step >= len(samples):
                return
            accel, gyro = samples[self.imu_shake_step]
            self.imu_shake_step += 1
            for axis, value in zip(('X', 'Y', 'Z'), accel):
                controls[('加速度', axis)].setValue(value)
            for axis, value in zip(('X', 'Y', 'Z'), gyro):
                controls[('角速度', axis)].setValue(value)
            self.send_imu_sample(accel, gyro)
            if self.imu_shake_step < len(samples):
                QTimer.singleShot(70, apply_next)

        apply_next()

    def log(self, message):
        if message.strip():
            self.logs.appendPlainText(message.strip())

    def error(self, message):
        self.log(message)
        self.status.setText(message)
        if not self.args.smoke:
            QMessageBox.warning(self, 'PrismOS', message)

    def scene_time_dialog(self):
        if self.scene_time is None:
            return
        initial = self.scene_time.currentData()
        if initial < 0:
            now = time.localtime()
            initial = now.tm_hour * 60 + now.tm_min
        dialog = QDialog(self)
        dialog.setWindowTitle('场景时间预览')
        layout = QVBoxLayout(dialog)
        label = QLabel()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 1439)
        slider.setValue(initial)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        for widget in (label, slider, buttons):
            layout.addWidget(widget)
        def preview(value):
            label.setText(f'{value // 60:02}:{value % 60:02}')
            self.native_command(f'D {value}')
        slider.valueChanged.connect(preview)
        preview(initial)
        if dialog.exec():
            minute = slider.value()
            index = self.scene_time.findData(minute)
            if index < 0:
                self.scene_time.addItem(f'{minute // 60:02}:{minute % 60:02}', minute)
                index = self.scene_time.count() - 1
            self.scene_time.setCurrentIndex(index)
            self.native_command(f'D {minute}')
        else:
            self.native_command(f'D {self.scene_time.currentData()}')

    def state(self):
        current = self.state_base / self.profile_key
        # S31 has exactly one stable virtual SD per explicit state root.
        if self.profile_key == 'fakepod-s31':
            return current
        legacy = next(
            (
                self.state_base / alias
                for alias, key in PROFILE_ALIASES.items()
                if key == self.profile_key and (self.state_base / alias).exists()
            ),
            None,
        )
        return legacy if legacy and not current.exists() else current

    def sd(self):
        return self.state() / 'shared/sd'

    def seed(self):
        for relative in ['aster/fonts', 'aster/apps', 'aster/system/kv']:
            (self.sd() / relative).mkdir(parents=True, exist_ok=True)
        if self.args.seed_local or self.debug_mode:
            fonts = FIRMWARE_ROOT / 'resources/fonts'
            for file in fonts.glob('ui_*.cpfont'):
                dest = self.sd() / 'aster/fonts' / file.name
                if not dest.exists():
                    shutil.copy2(file, dest)

    def send_bridge(self, message):
        if self.bridge.state() == QProcess.ProcessState.Running:
            self.bridge.write((json.dumps(message, ensure_ascii=False) + '\n').encode())

    def configure_bridge(self):
        profile = self.profile
        self.media_epoch += 1
        enabled = self.profile_key == 'fakepod-s31' and not getattr(self.args, 'no_media_player', False)
        self.system_media.configure(self.state(), self.media_epoch, enabled)
        self.media_button.setEnabled(enabled)
        self.send_bridge(
            {
                'type': 'configure',
                'options': {
                    'state': str(self.state()),
                    'width': self.base_size[0],
                    'height': self.base_size[1],
                    'network': True,
                    'wifi': True,
                    'noAudio': False,
                    'mediaPlayer': enabled,
                    'mediaEpoch': self.media_epoch,
                    'mediaState': dict(self.system_media.info),
                    **bridge_profile_options(self.profile_key, profile),
                    'networkCA': str(distribution()[1]),
                    'firmwareFonts': str(self.sd() / 'aster/fonts'),
                },
            }
        )
        self.seed_store = self.args.seed_local

    def native_command(self, command):
        if self.core and self.core.state() == QProcess.ProcessState.Running:
            self.core.write((command + '\n').encode())

    def start_core(self, width, height):
        self.runtime_timer.stop()
        self.runtime_target = None
        self.runtime_user_selected = False
        self.core_generation += 1
        generation = self.core_generation
        if self.core:
            self.core.readyReadStandardOutput.disconnect()
            self.core.kill()
            self.core.waitForFinished(3000)
            self.core.deleteLater()
        self.native_size = (width, height)
        self.native_buffer.clear()
        self.pending_tick = False
        self.core = QProcess(self)
        core = self.core
        core.readyReadStandardOutput.connect(lambda: self.read_native(generation))
        core.readyReadStandardError.connect(
            lambda: self.log(bytes(core.readAllStandardError()).decode(errors='replace'))
        )
        executable = ROOT / (
            'build/desktop-windows/aster-desktop-core.exe'
            if sys.platform == 'win32'
            else 'build/desktop-core/aster-desktop-core'
        )
        if not executable.exists():
            raise RuntimeError('请先运行 python desktop/build_native.py 构建系统界面。')
        if sys.platform == 'win32':
            digest = hashlib.sha256(executable.read_bytes()).hexdigest()
            snapshot = ROOT / '.tools/desktop' / f'core-{digest[:24]}.exe'
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            if not snapshot.exists():
                shutil.copy2(executable, snapshot)
            elif hashlib.sha256(snapshot.read_bytes()).hexdigest() != digest:
                raise RuntimeError('系统界面运行副本校验失败')
            executable = snapshot
        core.finished.connect(lambda code, status: self.core_finished(generation, code))
        core.start(str(executable), [str(width), str(height), str(self.sd())])
        if not core.waitForStarted(5000):
            raise RuntimeError('系统界面进程启动失败')
        if getattr(self.args, 'storybook', False):
            self.native_command('K 1' if getattr(self.args, 'scene_renderer', 'lvgl') == '2d' else 'K 0')
            self.native_command(f"G {getattr(self.args, 'scene_cache_mib', None) or 2}")
            self.native_command(f"F {getattr(self.args, 'scene_theme', None) or 'prism.storybook'}")
        self.sync_catalog()
        self.scene_last = None
        self.weather_last = None
        self.sync_scene_state()
        if self.active:
            self.native_command('H')
        elif getattr(self.args, 'scene_runtime', False) and (width, height) == (460, 460):
            self.native_command(f'D {self.scene_time.currentData()}')
            self.sync_runtime_pressure()
            self.native_command(f'SR delay {self.runtime_delay.currentData()}')
            self.log(f'固定 Fairy 素材目录: {self.sd() / THEME_REL}')
            # Wait for the native launcher to finish initial ticks before requesting.
            QTimer.singleShot(900, lambda g=generation: self.start_runtime_theme(g))
        elif getattr(self.args, 'storybook', False) and (width, height) == (460, 460):
            self.native_command(f'D {self.scene_time.currentData()}')
            self.native_command('M prism.scene')
        elif getattr(self.args, 'theme_poc', False) and (width, height) == (460, 460):
            self.native_command('M prism.preview')
        self.last_tick = time.monotonic()

    def core_finished(self, generation, code):
        if generation == self.core_generation and not self.closing:
            self.pending_tick = False
            self.error(f'系统界面进程已退出（{code}），请检查日志。')

    def sync_catalog(self):
        if not self.core:
            return

        def clean(value):
            return str(value).replace('\t', ' ').replace('\n', ' ').replace('\r', ' ')

        self.native_command('C')
        for app in self.catalog:
            self.native_command(
                'A\t'
                + '\t'.join(
                    clean(app.get(k, ''))
                    for k in ['id', 'name', 'description', 'version', 'category']
                )
            )
        self.native_command('I ' + str(int(self.dependencies_ready())))
        if not self.active:
            self.native_command('R')

    def dependencies_ready(self):
        return (self.debug_mode or any(app['id'] == 'aster.store' for app in self.catalog)) and all(
            (self.sd() / f'aster/fonts/ui_{px}.cpfont').exists()
            for px in [12, 14, 16, 18, 20, 24, 28, 32, 40, 48]
        )

    def begin_setup(self):
        if self.bootstrap and self.bootstrap.thread and self.bootstrap.thread.is_alive():
            return
        config, ca = distribution()
        source, ok = QInputDialog.getText(
            self,
            '模拟联网',
            '模拟器使用电脑当前网络，无需连接虚拟热点。\n系统资源服务器：',
            text=config['source_url'],
        )
        if not ok:
            return
        if self.profile_key == 'custom':
            self.error('首次联网准备请先选择实际设备配置；准备后可修改宽高测试布局。')
            return
        try:
            self.bootstrap = Bootstrap(self.sd(), self.profile, source, ca)
        except Exception as error:
            self.error(str(error))
            return
        self.bootstrap.progress.connect(self.setup_progress)
        self.bootstrap.complete.connect(self.setup_complete)
        self.bootstrap.failed.connect(self.setup_failed)
        self.bootstrap.start()

    def setup_progress(self, data):
        self.native_command(
            f"S {data['phase']} {data['bytes']} {data['total']} {data['index']} {data['files']} {data['seconds']} {data['file'] or '-'}"
        )

    def setup_complete(self, file, market):
        self.installing_bootstrap = True
        kv = self.state() / 'aster.store/kv'
        kv.mkdir(parents=True, exist_ok=True)
        (kv / 'store.url'.encode().hex()).write_bytes(market.encode() + b'\0')
        self.send_bridge({'type': 'import', 'file': file})

    def setup_failed(self, message):
        self.native_command('K -5')
        self.error(message)

    def read_native(self, generation):
        if generation != self.core_generation:
            return
        self.native_buffer.extend(bytes(self.core.readAllStandardOutput()))
        while len(self.native_buffer) >= 12:
            magic, kind, size = struct.unpack_from('<III', self.native_buffer)
            if magic != 0x4D495341 or size > 16 * 1024 * 1024:
                self.error('系统界面通信数据无效')
                self.core.kill()
                return
            if len(self.native_buffer) < 12 + size:
                break
            data = bytes(self.native_buffer[12 : 12 + size])
            del self.native_buffer[: 12 + size]
            if kind == 1:
                w, h = struct.unpack_from('<II', data)
                pixels = data[8:]
                if len(pixels) != w * h * 2:
                    continue
                if not self.active or self.overlay:
                    self.screen.set_image(
                        QImage(pixels, w, h, w * 2, QImage.Format.Format_RGB16).copy()
                    )
            elif kind == 2:
                action, _, value = data.decode('utf-8', errors='replace').partition('\t')
                if action == 'launch':
                    self.start_app(value)
                elif action == 'uninstall':
                    self.send_bridge({'type': 'uninstall', 'id': value})
                elif action == 'home':
                    self.go_home()
                elif action == 'touch':
                    a, x, y, slot = map(int, value.split())
                    self.send_bridge({'type': 'touch', 'action': a, 'x': x, 'y': y, 'slot': slot})
                elif action == 'overlay':
                    self.overlay = value == '1'
                    self.send_bridge({'type': 'pause'})
                elif action == 'volume':
                    volume = max(0, min(100, int(value)))
                    self.music_output.setVolume(volume / 100)
                    self.system_media.set_volume(volume)
                    self.send_bridge({'type': 'volume', 'volume': volume})
                elif action == 'theme_request':
                    self.log('主题切换请求：' + value)
                    if self.runtime_target and value in ('queued', 'rejected'):
                        self.runtime_queued = value == 'queued'
                elif action == 'theme':
                    self.runtime_theme_response(value)
                elif action == 'weather_city':
                    QTimer.singleShot(0, self.choose_weather_city)
                elif action == 'scene_actors':
                    QTimer.singleShot(0, lambda v=value: self.choose_scene_actor(v))
                elif action in ('scene_select', 'scene_budget', 'scene_cache', 'scene_actor', 'scene_renderer', 'scene_damage', 'scene_runtime', 'scene_runtime_stats', 'scene_time'):
                    self.log(f'{action}: {value}')
                elif action == 'setup':
                    QTimer.singleShot(0, self.begin_setup)
            elif kind == 3:
                if self.record_audio:
                    self.record_audio.add('effects', data, at=time.monotonic() - len(data) / 192000)
                if self.pcm_io:
                    self.pcm_queue.extend(data)
                    if len(self.pcm_queue) > 384000:
                        del self.pcm_queue[:-19200]
                    self.flush_audio()
            elif kind == 4:
                self.pending_tick = False

    def read_bridge(self):
        self.bridge_buffer.extend(bytes(self.bridge.readAllStandardOutput()))
        while b'\n' in self.bridge_buffer:
            line, _, self.bridge_buffer = self.bridge_buffer.partition(b'\n')
            try:
                self.bridge_message(json.loads(line))
            except Exception as error:
                self.error(str(error))

    def bridge_message(self, message):
        if message.get('state') and Path(message['state']).resolve() != self.state().resolve():
            return
        kind = message.get('type')
        if kind == 'catalog':
            self.catalog = message['apps']
            self.sync_catalog()
            if self.installing_bootstrap and self.dependencies_ready():
                self.installing_bootstrap = False
                self.native_command('S 9 1 1 11 11 0 done')
                self.native_command('R')
            if not self.active:
                self.status.setText(
                    f"{self.profile['label']} · 系统桌面 · {len(self.catalog)} 个应用"
                )
            if self.seed_store:
                self.seed_store = False
                if not any(app['id'] == 'aster.store' for app in self.catalog):
                    file = (
                        (ROOT.parent / ('prism-apps' if (ROOT.parent / 'prism-apps').is_dir() else 'aster-apps'))
                        / 'AppStore/dist'
                        / self.profile['target']
                        / 'aster.store.ast'
                    )
                    if file.exists():
                        self.send_bridge({'type': 'import', 'file': str(file)})
            if self.startup_app and (
                not self.args.seed_local or any(a['id'] == 'aster.store' for a in self.catalog)
            ):
                file = self.startup_app
                self.startup_app = None
                QTimer.singleShot(
                    0,
                    lambda: self.install_package(
                        file, getattr(self.args, 'resources', None), launch=True
                    ),
                )
        elif kind == 'ready':
            self.active = message['manifest']
            self.overlay = False
            size = (message['width'], message['height'])
            if size != self.native_size:
                self.start_core(*size)
            else:
                self.native_command('H')
            self.status.setText(
                f"{self.active.get('name')} · {size[0]} × {size[1]} · WASM 桌面执行"
            )
        elif kind == 'frame':
            image = QImage.fromData(base64.b64decode(message['data']), 'PNG')
            if not image.isNull() and self.active:
                if not self.overlay:
                    self.screen.set_image(image)
                if self.core and self.core.bytesToWrite() < 2 * 1024 * 1024 and not self.overlay:
                    frame = image.convertToFormat(QImage.Format.Format_RGB16)
                    raw = bytes(frame.constBits())
                    # QImage pads rows; the native port expects a tightly packed frame.
                    raw = b''.join(
                        raw[y * frame.bytesPerLine() : y * frame.bytesPerLine() + frame.width() * 2]
                        for y in range(frame.height())
                    )
                    self.core.write(f'B {len(raw)}\n'.encode() + raw)
        elif kind == 'home':
            if self.active:
                self.active = None
                self.overlay = False
                if self.native_size != self.base_size:
                    self.start_core(*self.base_size)
                else:
                    self.native_command('R')
            self.status.setText(f"{self.profile['label']} · 系统桌面 · {len(self.catalog)} 个应用")
            if message.get('error'):
                self.error(message['error'])
            if self.pending_launch:
                id = self.pending_launch
                self.pending_launch = None
                QTimer.singleShot(0, lambda: self.start_app(id))
        elif kind == 'log':
            self.log(message.get('message', ''))
        elif kind == 'error':
            self.error(message['message'])
        elif kind == 'install':
            if self.import_busy and message.get('request') == self.import_request:
                self.install_dialog.update_progress(message)
            elif not message.get('request'):
                self.status.setText('正在安装资源…' if message['phase'] == 'copy' else '安装完成')
        elif (
            kind == 'imported'
            and self.import_busy
            and message.get('request') == self.import_request
        ):
            self.import_busy = False
            self.install_button.setEnabled(True)
            self.home_button.setEnabled(True)
            app = next((a for a in self.catalog if a['id'] == message['id']), {})
            name = app.get('name', message['id'])
            self.install_dialog.finish(message['id'], name)
            self.status.setText('安装成功：' + name)
            self.log('安装成功：' + name + ' (' + message['id'] + ')')
            if self.launch_after_import:
                self.install_dialog.accept()
                self.open_installed(message['id'])
        elif kind == 'import-failed':
            if self.import_busy and message.get('request') == self.import_request:
                self.import_busy = False
                self.install_button.setEnabled(True)
                self.home_button.setEnabled(True)
                self.install_dialog.fail(message['message'])
                self.status.setText('安装失败：' + message['message'])
                self.log('安装失败：' + message['message'])
            else:
                self.error('安装失败：' + message['message'])
        elif kind == 'audio':
            self.audio_message(message)
        elif kind == 'media-command':
            self.system_media.command(message)

    def flush_audio(self):
        if self.pcm_io and self.pcm_queue:
            size = min(len(self.pcm_queue), self.audio_sink.bytesFree())
            if size:
                written = self.pcm_io.write(bytes(self.pcm_queue[:size]))
                if written > 0:
                    del self.pcm_queue[:written]

    def audio_message(self, message):
        op = message.get('op')
        handle = message.get('handle', 0)
        if op == 'effect-load':
            data = base64.b64decode(message['data'])
            info = message['info']
            pcm = data[info['offset'] : info['offset'] + info['bytes']]
            if self.core:
                self.core.write(
                    f"L {handle} {info['rate']} {info['channels']} {len(pcm)}\n".encode() + pcm
                )
        elif op == 'effect':
            d = message.get('desc') or {
                'flags': 0,
                'start': 0,
                'end': 0,
                'fade': 0,
                'pitch': 65536,
                'gain': 65536,
                'ms': 0,
            }
            self.native_command(
                f"E {handle} "
                + ' '.join(
                    str(d[k]) for k in ['flags', 'start', 'end', 'fade', 'pitch', 'gain', 'ms']
                )
            )
        elif op == 'effect-params':
            p = message['params']
            self.native_command(f"U {handle} {p['pitch']} {p['gain']} {p['ms']}")
        elif op == 'effect-stop':
            self.native_command(f"V {handle} {message['ms']}")
        elif op == 'effect-unload':
            self.native_command(f'X {handle}')
        elif op == 'effect-suspend':
            self.native_command('Y ' + str(int(message['paused'])))
        elif op == 'start':
            if self.record_audio:
                self.record_audio.reset('music')
            data = base64.b64decode(message['data'])
            self.music_session = message['session']
            suffix = '.wav' if data[:4] == b'RIFF' else '.mp3'
            cache = self.state() / 'audio'
            cache.mkdir(parents=True, exist_ok=True)
            file = cache / f'music-{time.time_ns()}{suffix}'
            file.write_bytes(data)
            self.music.setSource(QUrl.fromLocalFile(str(file)))
            self.music_output.setVolume(message.get('volume', 70) / 100)
            self.music.play()
        elif op == 'stop':
            self.native_command('Z')
            self.music_session = None
            self.music.stop()
            self.music.setSource(QUrl())
            self.pcm_queue.clear()
            if self.record_audio:
                self.record_audio.reset('music')
        elif op == 'pause':
            self.music.pause()
        elif op == 'resume':
            if self.record_audio:
                self.record_audio.reset('music')
            self.music.play()
        elif op == 'seek':
            if self.record_audio:
                self.record_audio.reset('music')
            self.music.setPosition(message['ms'])
        elif op == 'volume':
            self.native_command(f"W {message['volume']}")
            self.music_output.setVolume(message['volume'] / 100)
            self.system_media.set_volume(message['volume'])

    def music_duration(self, duration):
        if self.music_session and duration > 0:
            self.send_bridge(
                {
                    'type': 'audio-feedback',
                    'session': self.music_session,
                    'event': 'started',
                    'durationMs': duration,
                    'positionMs': self.music.position(),
                }
            )

    def music_status(self, status):
        if not self.music_session:
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.send_bridge(
                {'type': 'audio-feedback', 'session': self.music_session, 'event': 'ended'}
            )
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.send_bridge(
                {'type': 'audio-feedback', 'session': self.music_session, 'event': 'error'}
            )

    def capture_music(self, buffer):
        if (
            not self.record_audio
            or not buffer.isValid()
            or self.music.playbackState() != QMediaPlayer.PlaybackState.PlayingState
        ):
            return
        format = buffer.format()
        if (
            format.sampleRate() != 48000
            or format.channelCount() != 2
            or format.sampleFormat() != QAudioFormat.SampleFormat.Int16
        ):
            self.error('背景音乐录音格式无效，请检查 Qt FFmpeg 后端。')
            return
        gain = 0 if self.music_output.isMuted() else self.music_output.volume()
        self.record_audio.add('music', bytes(buffer.constData()), gain=gain)

    def capture_system_music(self, data, gain):
        if self.record_audio and data:
            self.record_audio.add('system', data, gain=gain)

    def open_music_folder(self):
        if self.system_media.enabled:
            folder = self.state() / 'shared/music'
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def start_app(self, id):
        if self.active:
            return
        self.send_bridge({'type': 'start', 'id': id})

    def go_home(self):
        self.screen.release_all()
        self.send_bridge({'type': 'home'})

    def touch(self, action, x, y, slot):
        if slot < self.profile['touch']:
            self.native_command(f'P {action} {x} {y} {slot}')

    def choose_scene_actor(self, value):
        self.log('scene_actors: ' + value)
        stats = dict(pair.split('=') for pair in value.split())
        choices = []
        # PC-only labels; native worker authoritatively bounds selection and
        # validates the PAC descriptor. Names never become paths/commands.
        names = {}
        if getattr(self.args, 'scene_runtime', False):
            path = self.sd() / 'aster/themes/prism.fairy/actor-index.json'
            try:
                if path.stat().st_size <= 256 * 1024:
                    index = json.loads(path.read_text(encoding='utf-8'))
                    for key in ('person', 'pet'):
                        for entry in index.get(key, [])[:128]:
                            if type(entry.get('variant')) is int:
                                value = entry.get('id', entry.get('source', ''))
                                if isinstance(value, str):
                                    names[key, entry['variant']] = ' '.join(value.split())[:60]
            except (OSError, ValueError, TypeError, AttributeError):
                names = {}
        for slot, name, label in ((1, 'person', '人物'), (2, 'pet', '动物')):
            for variant in range(1, min(128, int(stats.get(name, '0'))) + 1):
                if variant != int(stats.get(name + '_active', '0')):
                    source = names.get((name, variant), '')
                    caption = f'{label} {variant}' + (f' · {source}' if source else '')
                    choices.append((caption, slot, variant))
        if not choices:
            self.log('当前主题没有可切换的角色素材，请先加载具有角色变体的主题。')
            return
        selected, ok = QInputDialog.getItem(self, '切换角色', '请选择：',
                                            [item[0] for item in choices], 0, False)
        if ok:
            _, slot, variant = next(item for item in choices if item[0] == selected)
            self.native_command(f'V {slot} {variant}')

    def show_scene_damage(self):
        self.logs.setVisible(True)
        self.native_command('K ?')

    def show_scene_cache(self):
        self.logs.setVisible(True)
        self.native_command('G ?')

    def open_fairy_folder(self):
        folder = self.sd() / THEME_REL
        # Do not create an empty theme (it would mask an import). Open its parent
        # if the resource pack has not been imported yet.
        folder.parent.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder if folder.is_dir() else folder.parent)))
        self.log(f'固定 Fairy 素材目录: {folder}')

    def start_runtime_theme(self, generation):
        if generation == self.core_generation and not self.closing and not self.runtime_user_selected and self.runtime_target is None:
            self.request_runtime_theme('prism.scene')

    def switch_runtime_theme(self):
        self.runtime_user_selected = True
        self.request_runtime_theme(self.runtime_theme.currentData())

    def request_runtime_theme(self, target):
        if target not in ('prism.scene', 'flux') or self.closing:
            return
        if self.profile_key != 'fakepod-s31' or self.native_size != (460, 460) or self.active:
            self.log('请先返回 S31 460×460 主页再切换主题。')
            self.logs.setVisible(True)
            return
        if target == 'prism.scene':
            try:
                info = inspect_fairy(self.sd() / THEME_REL)
            except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                self.logs.setVisible(True)
                self.log(f'Fairy 素材检查失败: {exc}。固定路径: {self.sd() / THEME_REL}')
                self.log('可用 python desktop/fairy_assets.py --auto 从旧 state 复制完整资源。')
                self.statusBar().showMessage('Fairy 资源缺失或不完整，保留当前桌面', 12000)
                return
            self.log(f'Fairy 素材检查: {info}')
        self.runtime_target = target
        self.runtime_queued = False
        self.runtime_deadline = time.monotonic() + 20
        self.runtime_timer.start()
        self.poll_runtime_theme()

    def poll_runtime_theme(self):
        target = self.runtime_target
        if not target or self.closing or self.active:
            self.runtime_timer.stop()
            self.runtime_target = None
            return
        if time.monotonic() >= self.runtime_deadline:
            self.runtime_timer.stop()
            self.runtime_target = None
            self.logs.setVisible(True)
            self.log(f'主题未在 20 秒内切换至 {target}；请查看场景诊断与构建参数。')
            self.log('若命令被拒绝，请确认 build_native.py --scene-runtime --fairy。')
            self.statusBar().showMessage('主题切换未完成，请查看日志', 12000)
            self.native_command('SR ?')
            return
        # Query actual committed theme; "queued" does not mean success.
        self.native_command('M ?')
        if not self.runtime_queued:
            self.native_command(f'M {target}')

    def runtime_theme_response(self, value):
        if not getattr(self.args, 'scene_runtime', False):
            return
        if self.runtime_target == value:
            self.runtime_timer.stop()
            self.runtime_target = None
            self.log(f'主题已切换: {value}')
            self.statusBar().showMessage(f'当前主题: {value}', 5000)
        if self.runtime_target is None:
            index = self.runtime_theme.findData(value)
            if index >= 0:
                self.runtime_theme.setCurrentIndex(index)

    def sync_runtime_pressure(self, *_):
        if getattr(self.args, 'scene_runtime', False):
            pcm = self.runtime_pressure.currentData()
            self.native_command(f'SR pressure {pcm} {100 if pcm >= 0 else -1}')

    def show_runtime_stats(self):
        self.logs.setVisible(True)
        self.native_command('SR ?')

    def choose_weather_city(self):
        service=self.weather_service
        if not service:return
        if service.offline:
            self.statusBar().showMessage("离线测试模式：天气查询已禁用",5000);return
        text,ok=QInputDialog.getText(self,"天气所在地","输入城市名称（例如 Taipei 或 Shanghai）")
        if ok and text.strip():
            if service.search(text):
                self.weather_status.setText("正在查找城市…")
            else:self.statusBar().showMessage("天气查询正在进行，请稍后",3000)

    def sync_weather(self):
        service=self.weather_service
        if not service:return
        result=service.tick()
        if result:
            kind,value,error=result
            if kind=="cities":
                if error:self.error(error)
                else:
                    names=[loc["name"] for loc in value]
                    selected,ok=QInputDialog.getItem(self,"确认所在地","仅选择城市，不选择天气",names,0,False)
                    if ok:
                        try:service.choose(value[names.index(selected)])
                        except OSError as e:self.error(str(e))
            elif error:
                self.log("天气刷新失败："+error)
        override = self.runtime_weather_test.currentData() if self.runtime_weather_test is not None else -1
        label,snapshot=display_snapshot(service,override)
        if self.weather_status.text()!=label:self.weather_status.setText(label)
        if self.weather_last!=snapshot:
            self.weather_last=snapshot
            self.native_command("SR weather_info %d %d %d" % snapshot)

    def sync_scene_state(self, *_):
        if getattr(self.args, 'scene_runtime', False):
            if not self.core or self.core.state() != QProcess.ProcessState.Running or self.native_size != (460,460):
                return
            self.sync_weather()
            player = self.system_media.player
            playing = int(getattr(self.args, 'scene_playing', False) or
                          (player is not None and player.playbackState() == QMediaPlayer.PlaybackState.PlayingState))
            if self.scene_last != playing:
                self.scene_last = playing
                self.native_command(f'SR playing {playing}')
            return
        if (self.scene_weather is None or not self.core or
                self.core.state() != QProcess.ProcessState.Running or self.native_size != (460, 460)):
            return
        player = self.system_media.player
        actual = player is not None and player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        state = (self.scene_weather.currentData(), int(actual or self.scene_music_preview.isChecked()),
                 int(self.scene_motion.isChecked()))
        if state != self.scene_last:
            self.scene_last = state
            self.native_command('J %d %d %d' % state)

    def tick(self):
        if not self.core or self.core.state() != QProcess.ProcessState.Running:
            return
        if self.pending_tick:
            return
        self.sync_scene_state()
        now = time.monotonic()
        elapsed = max(1, min(100, int((now - self.last_tick) * 1000)))
        self.last_tick = now
        self.pending_tick = True
        self.native_command(f'T {elapsed}')

    def choose_profile(self):
        profile = PROFILES[self.device.currentData()]
        self.width_box.setValue(profile['width'])
        self.height_box.setValue(profile['height'])

    def apply_geometry(self):
        if self.import_busy:
            self.error('请等待应用安装完成后再切换设备。')
            return
        if self.encoder:
            self.error('请先结束录屏再切换设备或尺寸。')
            return
        if self.bootstrap and self.bootstrap.thread and self.bootstrap.thread.is_alive():
            self.error('请等待系统资源下载完成后再切换设备。')
            return
        self.screen.release_all()
        self.profile_key = self.device.currentData()
        self.profile = PROFILES[self.profile_key]
        self.base_size = (self.width_box.value(), self.height_box.value())
        self.active = None
        self.catalog = []
        self.seed()
        self.configure_bridge()
        self.start_core(*self.base_size)

    def change_zoom(self, index):
        self.screen.zoom = index + 1
        self.screen.updateGeometry()
        self.screen.update()
        self.screen.updateGeometry()
        self.screen.update()
        self.resize(
            max(1000, self.native_size[0] * (index + 1) + 50),
            self.native_size[1] * (index + 1) + 150,
        )

    def import_app(self):
        if self.active:
            self.error('请先返回主页再安装 APP。')
            return
        file, _ = QFileDialog.getOpenFileName(self, '安装 PrismOS 应用', '', 'PrismOS 应用 (*.ast)')
        if not file:
            return
        resources = None
        if (
            QMessageBox.question(self, '外部资源', '此应用是否还需要导入一个外部资源目录？')
            == QMessageBox.StandardButton.Yes
        ):
            resources = QFileDialog.getExistingDirectory(self, '选择对应的资源目录') or None
        self.install_package(file, resources)

    def install_package(self, file, resources=None, launch=False):
        if self.import_busy or self.active:
            self.error('请先返回主页并等待当前安装完成。')
            return
        if self.install_dialog:
            self.install_dialog.close()
            self.install_dialog.deleteLater()
        self.import_serial += 1
        self.import_request = str(self.import_serial)
        self.import_busy = True
        self.launch_after_import = launch
        self.install_dialog = InstallDialog(self)
        self.install_dialog.open_app.connect(self.open_installed)
        self.install_dialog.show()
        self.install_button.setEnabled(False)
        self.home_button.setEnabled(False)
        self.status.setText('正在安装应用…')
        self.send_bridge(
            {
                'type': 'import',
                'request': self.import_request,
                'file': str(file),
                'resources': str(resources) if resources else None,
            }
        )

    def open_installed(self, id):
        if self.active:
            self.pending_launch = id
            self.go_home()
        else:
            self.start_app(id)

    def save_screenshot(self, path):
        if self.screen.image.isNull():
            return False
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        return self.screen.image.save(str(path), 'PNG')

    def screenshot_dialog(self):
        file, _ = QFileDialog.getSaveFileName(
            self, '保存屏幕截图', f'aster-{self.profile_key}.png', 'PNG 图片 (*.png)'
        )
        if file and self.save_screenshot(file):
            self.status.setText('截图已保存：' + file)

    def record_dialog(self):
        if self.encoder:
            self.stop_recording()
            return
        file, _ = QFileDialog.getSaveFileName(
            self, '保存屏幕录像', f'aster-{self.profile_key}.mp4', 'MP4 视频 (*.mp4)'
        )
        if file:
            self.start_recording(file)

    def start_recording(self, file):
        if self.encoder or self.muxer:
            return
        image = self.screen.image
        if image.isNull():
            return
        if image.width() % 2 or image.height() % 2:
            self.error('MP4 录制需要偶数宽高，请调整分辨率。')
            return
        self.record_path = str(Path(file).resolve())
        Path(self.record_path).parent.mkdir(parents=True, exist_ok=True)
        self.record_folder = Path(
            tempfile.mkdtemp(prefix='.aster-record-', dir=Path(self.record_path).parent)
        )
        self.record_size = image.size()
        self.encoder = QProcess(self)
        encoder = self.encoder
        bundled = ROOT / '.tools/desktop/ffmpeg.exe'
        ffmpeg = str(bundled) if bundled.is_file() else shutil.which('ffmpeg')
        arguments = []
        if not ffmpeg and sys.platform == 'win32':
            ffmpeg = 'wsl'
            arguments = ['-d', self.args.wsl, '--', 'ffmpeg']
        if not ffmpeg:
            self.encoder = None
            self.cleanup_record_folder()
            self.error('录屏需要 FFmpeg。')
            return
        self.record_ffmpeg = ffmpeg
        self.record_prefix = arguments[:]
        self.record_wsl = ffmpeg == 'wsl'
        output = self.record_file(self.record_folder / 'video.mp4')
        arguments += [
            '-hide_banner',
            '-loglevel',
            'error',
            '-y',
            '-f',
            'rawvideo',
            '-pixel_format',
            'rgb24',
            '-video_size',
            f'{image.width()}x{image.height()}',
            '-framerate',
            '30',
            '-i',
            'pipe:0',
            '-an',
            '-c:v',
            'libx264',
            '-preset',
            'veryfast',
            '-crf',
            '18',
            '-pix_fmt',
            'yuv420p',
            '-movflags',
            '+faststart',
            output,
        ]
        encoder.readyReadStandardError.connect(
            lambda: self.log(bytes(encoder.readAllStandardError()).decode(errors='replace'))
        )
        encoder.start(ffmpeg, arguments)
        if not encoder.waitForStarted(5000):
            self.encoder = None
            encoder.deleteLater()
            self.cleanup_record_folder()
            self.error('无法启动 FFmpeg。')
            return
        self.record_frames = 0
        self.record_since = time.monotonic()
        self.record_audio = AudioTracks(self.record_folder, self.record_since)
        self.record_button.setText('■ 结束录屏')
        self.record_timer.start()

    def record_file(self, file):
        value = Path(file).resolve().as_posix()
        return '/mnt/' + value[0].lower() + value[2:] if self.record_wsl else value

    def cleanup_record_folder(self):
        if self.record_audio:
            self.record_audio.abort()
            self.record_audio = None
        if self.record_folder:
            # Only the uniquely created recording directory is removed.
            folder = self.record_folder
            self.record_folder = None
            if (
                folder.name.startswith('.aster-record-')
                and folder.parent == Path(self.record_path).parent
            ):
                shutil.rmtree(folder)

    def record_frame(self):
        if not self.encoder:
            return
        if self.encoder.state() != QProcess.ProcessState.Running:
            self.stop_recording()
            return
        image = self.screen.image
        if image.size() != self.record_size:
            self.stop_recording()
            self.error('屏幕方向变化，已结束本段录制。')
            return
        if self.encoder.bytesToWrite() > 4 * 1024 * 1024:
            return
        frame = image.convertToFormat(QImage.Format.Format_RGB888)
        data = bytes(frame.constBits())
        raw = b''.join(
            data[y * frame.bytesPerLine() : y * frame.bytesPerLine() + frame.width() * 3]
            for y in range(frame.height())
        )
        # Preserve wall-clock duration after encoder startup/backpressure. Repeating
        # the latest image is preferable to silently speeding up the exported clip.
        target = max(1, int((time.monotonic() - self.record_since) * 30))
        count = min(6, max(0, target - self.record_frames))
        if count:
            self.encoder.write(raw * count)
            self.record_frames += count
        self.record_button.setText(f'■ {int(time.monotonic()-self.record_since):02d}s')

    def stop_recording(self):
        if not self.encoder:
            return
        self.record_timer.stop()
        encoder = self.encoder
        self.encoder = None
        tracks = self.record_audio
        self.record_audio = None
        if tracks:
            tracks.close(self.record_frames * 1600)
        encoder.closeWriteChannel()
        if not encoder.waitForFinished(10000):
            encoder.kill()
            encoder.waitForFinished(2000)
        self.record_button.setText('录屏')
        if (
            encoder.exitStatus() == QProcess.ExitStatus.NormalExit
            and encoder.exitCode() == 0
            and self.record_frames
            and tracks
        ):
            self.status.setText('正在合成录像声音…')
            self.record_button.setEnabled(False)
            self.record_button.setText('正在导出…')
            self.muxer = QProcess(self)
            muxer = self.muxer
            args = self.record_prefix + [
                '-hide_banner',
                '-loglevel',
                'error',
                '-y',
                '-i',
                self.record_file(self.record_folder / 'video.mp4'),
            ]
            for name in SOURCES:
                args += [
                    '-f',
                    's16le',
                    '-ar',
                    '48000',
                    '-ac',
                    '2',
                    '-i',
                    self.record_file(tracks.paths[name]),
                ]
            inputs = ''.join(f'[{index}:a]' for index in range(1, len(SOURCES) + 1))
            args += [
                '-filter_complex',
                f'{inputs}amix=inputs={len(SOURCES)}:duration=longest:normalize=0[a]',
                '-map',
                '0:v:0',
                '-map',
                '[a]',
                '-c:v',
                'copy',
                '-c:a',
                'aac',
                '-b:a',
                '192k',
                '-t',
                str(self.record_frames / 30),
                '-movflags',
                '+faststart',
                self.record_file(self.record_folder / 'complete.mp4'),
            ]
            muxer.readyReadStandardError.connect(
                lambda: self.log(bytes(muxer.readAllStandardError()).decode(errors='replace'))
            )
            muxer.finished.connect(self.record_mux_finished)
            muxer.errorOccurred.connect(
                lambda error: (
                    self.record_mux_finished(-1, QProcess.ExitStatus.CrashExit)
                    if error == QProcess.ProcessError.FailedToStart
                    else None
                )
            )
            muxer.start(self.record_ffmpeg, args)
        else:
            self.error('录像未成功完成；临时数据保存在 ' + str(self.record_folder))
        encoder.deleteLater()

    def record_mux_finished(self, code, status):
        muxer = self.muxer
        if not muxer:
            return
        self.muxer = None
        self.record_button.setEnabled(True)
        self.record_button.setText('录屏')
        try:
            if code != 0 or status != QProcess.ExitStatus.NormalExit:
                raise RuntimeError('声音合成失败')
            os.replace(self.record_folder / 'complete.mp4', self.record_path)
            self.cleanup_record_folder()
            self.status.setText('有声录像已保存：' + self.record_path)
        except Exception as error:
            self.error(str(error) + '；临时数据保存在 ' + str(self.record_folder))
        muxer.deleteLater()

    def closeEvent(self, event: QCloseEvent):
        self.closing = True
        self.timer.stop()
        self.screen.release_all()
        self.stop_recording()
        self.send_bridge({'type': 'quit'})
        self.bridge.closeWriteChannel()
        muxer = self.muxer
        if muxer and not muxer.waitForFinished(30000):
            muxer.kill()
            muxer.waitForFinished(2000)
        if self.bootstrap:
            self.bootstrap.cancel.set()
        self.audio_timer.stop()
        self.system_media.close()
        self.music_session = None
        self.music.stop()
        self.music.setSource(QUrl())
        if self.audio_sink:
            self.audio_sink.stop()
        if not self.bridge.waitForFinished(3000):
            self.bridge.kill()
            self.bridge.waitForFinished(1000)
        if self.core:
            self.core.kill()
            self.core.waitForFinished(3000)
        event.accept()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--profile', type=lambda v: PROFILE_ALIASES.get(v, v), choices=PROFILES, default='osptek-p4'
    )
    parser.add_argument('--width', type=int)
    parser.add_argument('--height', type=int)
    parser.add_argument('--state', default=str(STATE_ROOT / 'state/desktop'))
    parser.add_argument('--title')
    parser.add_argument('--wsl', default='Ubuntu-22.04')
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--theme-poc', action='store_true', help='Request external desktop layout from virtual SD (requires POC native build)')
    parser.add_argument('--scene-runtime', action='store_true', help='Use the exact asynchronous S31 backend on the desktop')
    parser.add_argument('--storybook', action='store_true', help='Select prism.storybook through the common scene engine')
    parser.add_argument('--scene-theme', help='Select a schema-2 scene ID (prism.<name>) from virtual SD')
    parser.add_argument('--scene-minute', type=int, default=-1, help='Storyboard local minute 0–1439, or -1 for real time')
    parser.add_argument('--scene-weather', choices=('unknown', 'clear', 'cloudy', 'overcast', 'rain', 'snow', 'fog'), default=None, help='Simulated weather for this session; Scene Runtime defaults to live weather')
    parser.add_argument('--scene-cache-mib', type=int, choices=(1, 2, 3),
                        help='Schema-2 theme cache limit in MiB (default 2; schema 1 stays 512 KiB)')
    parser.add_argument('--scene-renderer', choices=('lvgl', '2d'), default='lvgl',
                        help='Select reference LVGL image objects or experimental 2D compositor')
    parser.add_argument('--scene-static', action='store_true', help='Freeze Storybook animation')
    parser.add_argument('--scene-playing', action='store_true', help='Preview music effects without audio')
    parser.add_argument('--no-media-player', action='store_true', help='Disable the S31 desktop media service')
    parser.add_argument(
        '--seed-local',
        action='store_true',
        help='Developer shortcut: seed local fonts and compiled Store instead of first-boot download',
    )
    parser.add_argument(
        '--app', help='Install and launch an AST package or the compiled project directory'
    )
    parser.add_argument(
        '--resources', help='External resource root (defaults to resources beside the package)'
    )
    parser.add_argument('--build', action='store_true', help='Build APP project to an isolated WASM AST before launch')
    parser.add_argument('--sdk', help='Prism SDK source checkout for --build (default: sibling prism-sdk)')
    args = parser.parse_args(argv)
    if args.scene_theme:
        import re
        if (len(args.scene_theme) >= 48 or args.scene_theme == 'prism.scene' or
                not re.fullmatch(r'prism\.[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)*', args.scene_theme)):
            parser.error('invalid scene theme ID')
        if args.storybook and args.scene_theme != 'prism.storybook':
            parser.error('select one scene ID')
        args.storybook = True
    for dimension in (args.width, args.height):
        if dimension is not None and not 240 <= dimension <= 1280:
            parser.error('尺寸范围为 240..1280')
    if (args.theme_poc or args.storybook or args.scene_runtime) and (args.profile != 'fakepod-s31' or args.width not in (None, 460) or args.height not in (None, 460)):
        parser.error('external theme preview requires the FakePod S31 460x460 profile')
    if sum(bool(v) for v in (args.theme_poc,args.storybook,args.scene_runtime)) > 1:
        parser.error('select only one external theme')
    if not -1 <= args.scene_minute < 1440 or (args.scene_minute != -1 and not (args.storybook or args.scene_runtime)):
        parser.error('--scene-minute requires --storybook and a minute from 0 through 1439, or -1')
    if args.scene_weather is not None and not (args.storybook or args.scene_runtime):
        parser.error('--scene-weather requires --storybook or --scene-runtime')
    if not args.storybook and (args.scene_static or (args.scene_playing and not args.scene_runtime) or args.scene_cache_mib is not None or args.scene_renderer != 'lvgl'):
        parser.error('scene preview flags require --storybook')
    if args.resources and not args.app:
        parser.error('--resources 需要同时指定 --app')
    if args.build and not args.app:
        parser.error('--build 需要同时指定 --app 工程目录')
    if args.sdk and not args.build:
        parser.error('--sdk 需要同时指定 --build')
    if args.resources and not Path(args.resources).resolve().is_dir():
        parser.error('资源目录不存在：' + str(Path(args.resources).resolve()))
    if args.app:
        file = Path(args.app).resolve()
        if args.build:
            try:
                file = compile_project(ROOT, file, PROFILES[args.profile]['target'], args.wsl, args.sdk)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
                parser.error('APP 编译失败，不启动旧应用：' + str(error))
        elif file.is_dir():
            try:
                with (file / 'app.toml').open('rb') as stream:
                    manifest = tomllib.load(stream)
                output = file / 'dist' / PROFILES[args.profile]['target']
                hardware_package = output / args.profile / (manifest['app']['id'] + '.ast')
                file = (
                    hardware_package
                    if hardware_package.is_file()
                    else output / (manifest['app']['id'] + '.ast')
                )
            except (OSError, ValueError, KeyError) as error:
                parser.error('无法读取 APP 工程：' + str(error))
        if not file.is_file():
            parser.error('安装包不存在，请先使用 SDK 编译：' + str(file))
        args.app = str(file)
        resources = Path(args.resources).resolve() if args.resources else file.parent / 'resources'
        if args.resources and not resources.is_dir():
            parser.error('资源目录不存在：' + str(resources))
        args.resources = str(resources) if resources.is_dir() else None
    return args


def main():
    args = parse_args()
    app = QApplication(sys.argv)
    app.setApplicationName('PrismOS Desktop')
    window = Window(args)
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
