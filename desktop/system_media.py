"""System-owned desktop media backend, deliberately separate from APP BGM/SFX."""
from pathlib import Path
import random
import struct
import wave
import zlib

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtMultimedia import (
    QAudioBufferOutput, QAudioFormat, QAudioOutput, QMediaDevices, QMediaMetaData,
    QMediaPlayer,
)

IDLE, OPENING, PLAYING, PAUSED, ENDED, ERROR, STOPPING = range(7)
PLAY, PAUSE, RESUME, STOP, SEEK = range(1, 6)
NEXT, PREVIOUS, SET_QUEUE_MODE = 8, 9, 14
SEQUENCE, REPEAT_ALL, REPEAT_ONE, SHUFFLE = range(4)
QUEUE_MODE_FILE = 'system-media-queue'
AUTO_NEXT_DELAY_MS = 300
AUDIO_SUFFIXES = ('.mp3', '.wav', '.flac')
HIF_MAGIC, HIF_VERSION, HIF_MAX = 0x32464948, 2, 16384


def idle():
    return dict(state=IDLE, error=0, queue_mode=REPEAT_ALL, rate=0, bits=0,
                channels=0, position_ms=0, duration_ms=0, title='', artist='',
                album='', path='', request=None, decoded_buffers=0)


def source_audio_format(file):
    """Bounded source header probe. Do not report decoded PCM width as source bits."""
    try:
        if file.suffix.lower() == '.wav':
            with wave.open(str(file), 'rb') as stream:
                return dict(rate=stream.getframerate(), bits=stream.getsampwidth() * 8,
                            channels=stream.getnchannels())
        if file.suffix.lower() == '.flac':
            with file.open('rb') as stream:
                b = stream.read(42)
            if len(b) == 42 and b[:4] == b'fLaC' and b[4] & 127 == 0 and b[5:8] == b'\x00\x00\x22':
                packed = int.from_bytes(b[18:26], 'big')
                return dict(rate=(packed >> 44) & 0xfffff, channels=((packed >> 41) & 7) + 1,
                            bits=((packed >> 36) & 31) + 1)
        if file.suffix.lower() == '.mp3':
            with file.open('rb') as stream:
                head = stream.read(10)
                offset = 0
                if len(head) == 10 and head[:3] == b'ID3':
                    size = ((head[6] & 127) << 21) | ((head[7] & 127) << 14) \
                        | ((head[8] & 127) << 7) | (head[9] & 127)
                    offset = 10 + size + (10 if head[5] & 0x10 else 0)
                stream.seek(offset)
                data = stream.read(4096)
            for index in range(max(0, len(data) - 3)):
                b0, b1, b2, b3 = data[index:index + 4]
                if b0 != 0xff or (b1 & 0xe0) != 0xe0:
                    continue
                version, layer = (b1 >> 3) & 3, (b1 >> 1) & 3
                bitrate, sample = (b2 >> 4) & 15, (b2 >> 2) & 3
                if version == 1 or layer == 0 or bitrate == 15 or sample == 3:
                    continue
                rate = [44100, 48000, 32000][sample] // (4 if version == 0 else 2 if version == 2 else 1)
                return dict(rate=rate, channels=1 if (b3 >> 6) == 3 else 2)
    except (OSError, EOFError, wave.Error, ValueError):
        pass
    return {}


class SystemMedia(QObject):
    """Keep one decoder across APP HOME/relaunch; reset upon card reconfiguration."""
    def __init__(self, parent, feedback, log, record=None):
        super().__init__(parent)
        self.feedback = feedback
        self.log = log
        self.record = record
        self.root = None
        self.epoch = 0
        self.enabled = False
        self.volume = .7
        self.player = None
        self.output = None
        self.buffer_output = None
        self.info = idle()
        self.queue_mode = REPEAT_ALL
        self.last = None
        self.pending_error = None
        self.shuffle_tracks = []
        self.shuffle_key = None
        self.shuffle_cursor = 0
        self.shuffle_rng = random.Random()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.publish)
        self.timer.start(100)

    def configure(self, root, epoch, enabled):
        self.release()
        self.root = Path(root).resolve()
        self.epoch = epoch
        self.enabled = enabled
        self.queue_mode = self.load_queue_mode()
        self.reset_shuffle()
        self.info = {**idle(), 'queue_mode': self.queue_mode}
        self.last = None
        if enabled:
            (self.root / 'shared/music').mkdir(parents=True, exist_ok=True)
            self.save_queue_mode()
        # Initial snapshot is included in the bridge configure message.

    def load_queue_mode(self):
        try:
            value = int((self.root / QUEUE_MODE_FILE).read_text(encoding='utf-8').strip())
            if SEQUENCE <= value <= SHUFFLE:
                return value
        except (OSError, ValueError):
            pass
        return REPEAT_ALL

    def save_queue_mode(self):
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / QUEUE_MODE_FILE).write_text(str(self.queue_mode), encoding='utf-8')
        except OSError as error:
            self.log('系统音乐队列模式保存失败：' + str(error))

    def reset_shuffle(self):
        self.shuffle_tracks = []
        self.shuffle_key = None
        self.shuffle_cursor = 0

    def set_volume(self, volume):
        self.volume = max(0., min(1., volume / 100))
        if self.output:
            self.output.setVolume(self.volume)

    def release(self):
        old, self.player = self.player, None
        self.pending_error = None
        self.output = None
        self.buffer_output = None
        if old:
            old.stop()
            old.setSource(QUrl())
            old.deleteLater()

    def close(self):
        self.enabled = False
        self.timer.stop()
        self.release()

    def stop(self):
        request = self.info['request']
        self.release()
        self.info = {**idle(), 'queue_mode': self.queue_mode, 'request': request}
        self.publish(force=True)

    def publish(self, force=False):
        if not self.enabled:
            return
        if self.player and self.info['state'] not in (IDLE, ENDED, ERROR):
            self.info['position_ms'] = max(0, self.player.position())
            self.info['duration_ms'] = max(0, self.player.duration())
        if force or self.info != self.last:
            self.last = dict(self.info)
            self.feedback(dict(type='media-feedback', epoch=self.epoch, snapshot=dict(self.info)))

    def allowed_source(self, message):
        # Never accept a host file picker path directly from guest WASM.
        virtual = message['path']
        if not isinstance(virtual, str) or '\\' in virtual:
            raise ValueError('invalid media sandbox path')
        segments = virtual.split('/')[2:]
        if not segments or any(p in ('', '.', '..') for p in segments):
            raise ValueError('invalid media sandbox path')
        file = Path(message['file']).resolve(strict=True)
        if not file.is_file() or file.suffix.lower() not in AUDIO_SUFFIXES:
            raise ValueError('invalid media source')
        if virtual.startswith('/music/'):
            base = (self.root / 'shared/music').resolve()
            if (base.joinpath(*segments).resolve() != file or not file.is_relative_to(base)):
                raise ValueError('media source escapes music directory')
        elif virtual.startswith('/assets/'):
            base = (self.root / 'installed').resolve()
            relative = file.relative_to(base).parts
            if len(relative) < 4 or relative[2] != 'assets' or relative[3:] != tuple(segments):
                raise ValueError('media source is not an installed asset')
        else:
            raise ValueError('unsupported media source')
        return file

    @staticmethod
    def valid_relative(name):
        if not name or name.startswith(('/', '\\')) or ':' in name or '\\' in name:
            return False
        return all(part not in ('', '.', '..') for part in name.split('/'))

    def catalog_tracks(self):
        """Read the APP's checked HIF2 catalog when available; otherwise scan music."""
        base = (self.root / 'shared/music').resolve()
        data = self.root / 'aster.hifi/data'
        usable = []
        for name in ('hifi_catalog_a.bin', 'hifi_catalog_b.bin'):
            try:
                raw = (data / name).read_bytes()
            except OSError:
                continue
            if len(raw) < 36:
                continue
            magic, version, generation, count, payload_crc, _, _, _, header_crc = (
                struct.unpack('<9I', raw[:36])
            )
            if (magic != HIF_MAGIC or version != HIF_VERSION or not 0 < count <= HIF_MAX
                    or zlib.crc32(raw[:32]) != header_crc
                    or len(raw) != 36 + count * 160
                    or zlib.crc32(raw[36:]) != payload_crc):
                continue
            usable.append((generation, raw, count))
        if len(usable) == 2:
            first = ((usable[0][0] - usable[1][0] + (1 << 31)) % (1 << 32)) - (1 << 31) >= 0
            usable = [usable[0] if first else usable[1]]
        if usable:
            raw, count = usable[0][1], usable[0][2]
            tracks = []
            for index in range(count):
                offset = 36 + index * 160 + 8
                try:
                    relative = raw[offset:offset + 152].split(b'\0', 1)[0].decode('utf-8')
                except UnicodeDecodeError:
                    continue
                if not self.valid_relative(relative):
                    continue
                file = base.joinpath(*relative.split('/'))
                try:
                    file = file.resolve(strict=True)
                except OSError:
                    continue
                if (file.is_file() and file.is_relative_to(base)
                        and file.suffix.lower() in AUDIO_SUFFIXES):
                    tracks.append(relative)
            return tracks
        if not base.is_dir():
            return []
        tracks = []
        for file in base.rglob('*'):
            if not file.is_file() or file.suffix.lower() not in AUDIO_SUFFIXES:
                continue
            parts = file.relative_to(base).parts
            if any(p.startswith('.') or p == '_FakePod' for p in parts):
                continue
            tracks.append('/'.join(parts))
        tracks.sort()
        return tracks

    def file_for_virtual(self, virtual):
        segments = virtual.split('/')[2:]
        candidate = (self.root / 'shared/music').joinpath(*segments)
        return self.allowed_source({'path': virtual, 'file': str(candidate)})

    def start_shuffle(self, tracks, current):
        order = list(tracks)
        self.shuffle_rng.shuffle(order)
        if current in order:
            index = order.index(current)
            order[0], order[index] = order[index], order[0]
        self.shuffle_tracks = order
        self.shuffle_key = tuple(tracks)
        self.shuffle_cursor = 0

    def choose_next(self, current, direction, automatic):
        if not current.startswith('/music/'):
            return None
        relative = current[7:]
        tracks = self.catalog_tracks()
        if relative not in tracks:
            return None
        if automatic and self.queue_mode == REPEAT_ONE:
            return current
        if self.queue_mode == SHUFFLE:
            key = tuple(tracks)
            if (not self.shuffle_tracks or self.shuffle_key != key
                    or self.shuffle_cursor >= len(self.shuffle_tracks)
                    or self.shuffle_tracks[self.shuffle_cursor] != relative):
                self.start_shuffle(tracks, relative)
            if direction < 0 and self.shuffle_cursor == 0:
                return None
            if direction > 0 and self.shuffle_cursor + 1 >= len(self.shuffle_tracks):
                self.start_shuffle(tracks, relative)
            base = self.root / 'shared/music'
            for _ in range(len(tracks)):
                if direction > 0:
                    if self.shuffle_cursor + 1 >= len(self.shuffle_tracks):
                        break
                    self.shuffle_cursor += 1
                else:
                    if self.shuffle_cursor == 0:
                        break
                    self.shuffle_cursor -= 1
                candidate = self.shuffle_tracks[self.shuffle_cursor]
                if base.joinpath(*candidate.split('/')).is_file():
                    return '/music/' + candidate
            return None
        candidate = tracks.index(relative)
        base = self.root / 'shared/music'
        for _ in range(len(tracks)):
            if direction > 0:
                if candidate + 1 >= len(tracks):
                    if self.queue_mode == SEQUENCE:
                        break
                    candidate = 0
                else:
                    candidate += 1
            else:
                if candidate == 0:
                    if self.queue_mode == SEQUENCE:
                        break
                    candidate = len(tracks) - 1
                else:
                    candidate -= 1
            target = tracks[candidate]
            if base.joinpath(*target.split('/')).is_file():
                return '/music/' + target
        return None

    def auto_advance(self, player, ended_path):
        if (player is not self.player or self.info.get('state') != ENDED
                or self.info.get('path') != ended_path):
            return
        next_path = self.choose_next(ended_path, 1, True)
        if not next_path:
            return
        try:
            file = self.file_for_virtual(next_path)
        except (OSError, ValueError) as error:
            self.log('系统音乐：' + str(error))
            return
        self.open(file, next_path, None)
        self.publish(force=True)

    def step(self, direction, request):
        current = self.info.get('path', '')
        if not current.startswith('/music/'):
            return
        candidate = self.choose_next(current, direction, False)
        if not candidate:
            candidate = current
        self.open(self.file_for_virtual(candidate), candidate, request)

    def command(self, message):
        if not self.enabled or message.get('epoch') != self.epoch:
            return
        self.info['request'] = message['request']
        command = message['command']
        try:
            if command == PLAY:
                file = self.allowed_source(message)
                self.open(file, message['path'], message['request'])
            elif command == SET_QUEUE_MODE:
                value = message.get('value')
                if (isinstance(value, int) and SEQUENCE <= value <= SHUFFLE
                        and value != self.queue_mode):
                    self.queue_mode = value
                    self.info['queue_mode'] = value
                    self.reset_shuffle()
                    self.save_queue_mode()
            elif command in (NEXT, PREVIOUS):
                if self.info['state'] not in (IDLE, ERROR):
                    self.step(1 if command == NEXT else -1, message['request'])
            elif command == STOP:
                self.stop()
            elif not self.player:
                raise ValueError('media session is not open')
            elif command == PAUSE:
                self.player.pause()
            elif command == RESUME:
                self.player.play()
            elif command == SEEK:
                position = max(0, min(int(message['value']), self.info['duration_ms']))
                self.player.setPosition(position)
                if self.info['state'] == ENDED:
                    self.info['state'] = OPENING
                    self.player.play()
            else:
                raise ValueError('unsupported media command')
        except (OSError, ValueError, KeyError) as error:
            self.release()
            self.info.update(state=ERROR, error=-7)
            self.log('系统音乐：' + str(error))
        self.publish(force=True)

    def open(self, file, virtual, request):
        self.release()
        self.info = {**idle(), **source_audio_format(file), 'state': OPENING,
                     'queue_mode': self.queue_mode, 'path': virtual,
                     'title': file.stem, 'request': request}
        player = QMediaPlayer(self)
        self.player = player
        # In offscreen CI the audio device may be absent. The decoded buffer
        # output is still used, so playback/position tests do not require speakers.
        if not QMediaDevices.defaultAudioOutput().isNull():
            self.output = QAudioOutput(player)
            self.output.setVolume(self.volume)
            player.setAudioOutput(self.output)
        record_format = QAudioFormat()
        record_format.setSampleRate(48000)
        record_format.setChannelCount(2)
        record_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self.buffer_output = QAudioBufferOutput(record_format, player)
        player.setAudioBufferOutput(self.buffer_output)
        self.buffer_output.audioBufferReceived.connect(lambda b: self.decoded(player, b))
        player.playbackStateChanged.connect(lambda value: self.playback_state(player, value))
        player.mediaStatusChanged.connect(lambda value: self.media_status(player, value))
        player.metaDataChanged.connect(lambda: self.metadata(player))
        player.errorOccurred.connect(lambda *_: self.error_occurred(player))
        player.setSource(QUrl.fromLocalFile(str(file)))
        player.play()
        self.log('系统音乐打开：' + virtual)

    def decoded(self, player, buffer):
        if player is not self.player or not buffer.isValid():
            return
        self.info['decoded_buffers'] += 1
        fmt = buffer.format()
        if not self.info['rate']:
            self.info['rate'] = max(0, fmt.sampleRate())
        if not self.info['channels']:
            self.info['channels'] = max(0, fmt.channelCount())
        if (
            self.record
            and player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
            and fmt.sampleRate() == 48000
            and fmt.channelCount() == 2
            and fmt.sampleFormat() == QAudioFormat.SampleFormat.Int16
        ):
            data = bytes(buffer.constData())
            if data and len(data) % 4 == 0:
                self.record(data, self.volume)

    def metadata(self, player):
        if player is not self.player:
            return
        meta = player.metaData()
        for name, key in (('title', QMediaMetaData.Key.Title),
                          ('artist', QMediaMetaData.Key.ContributingArtist),
                          ('album', QMediaMetaData.Key.AlbumTitle)):
            value = meta.stringValue(key)
            if value:
                self.info[name] = value

    def playback_state(self, player, state):
        if player is not self.player or self.info['state'] == ERROR:
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.info['state'] = PLAYING
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self.info['state'] = PAUSED
        elif state == QMediaPlayer.PlaybackState.StoppedState and self.pending_error:
            QTimer.singleShot(100, lambda: self.resolve_error(player))
        # StoppedState also occurs during loading and natural EOF; the media
        # status identifies the latter. Explicit STOP is handled separately.
        self.publish(force=True)

    def media_status(self, player, status):
        if player is not self.player:
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.pending_error = None
            self.info.update(state=ENDED, error=0,
                             position_ms=max(self.info['duration_ms'], player.duration()))
            path = self.info.get('path', '')
            if path.startswith('/music/'):
                QTimer.singleShot(
                    AUTO_NEXT_DELAY_MS, lambda: self.auto_advance(player, path)
                )
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.failed(player)
            return
        self.publish(force=True)

    def error_occurred(self, player):
        if player is not self.player:
            return
        # FFmpeg can report a decodable tail-frame error while playback still
        # reaches EndOfMedia. Keep PLAYING until the media status settles so a
        # transient warning is not misreported as a fatal ERROR.
        self.pending_error = player.errorString() or 'media decode error'
        if player.playbackState() == QMediaPlayer.PlaybackState.StoppedState:
            QTimer.singleShot(100, lambda: self.resolve_error(player))

    def resolve_error(self, player):
        if player is not self.player or not self.pending_error:
            return
        if self.info['state'] in (IDLE, ENDED, ERROR):
            return
        self.failed(player)

    def failed(self, player):
        if player is not self.player:
            return
        message = self.pending_error or player.errorString()
        self.pending_error = None
        self.info.update(state=ERROR, error=-7)
        self.log('系统音乐解码失败：' + message)
        self.publish(force=True)
