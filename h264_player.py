# h264_player.py
"""Internal H.264 and AV1 playback that does not depend on Qt Multimedia's video codecs.

Video and audio are decoded with PyAV (``pip install av``), video is painted by a
plain QWidget and audio is sent to a QAudioSink. ``HybridPlayer`` exposes the
part of the QMediaPlayer interface this app uses, so H.264 and AV1 files go to
the internal decoder and everything else still goes to QMediaPlayer.
"""
import collections
import os
import sys
import threading
import time
from fractions import Fraction

from PySide6.QtCore import QObject, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QStackedWidget, QWidget

try:
    import av
    import av.filter
except ImportError:
    av = None

# Containers handled by the internal decoder, per video codec.
INTERNAL_CODECS = {
    "h264": ('.mp4', '.m4v', '.mov'),
    "av1": ('.mp4', '.m4v', '.mov', '.mkv', '.webm'),
}
CHANNELS = 2
BYTES_PER_SAMPLE = 2  # signed 16 bit


def _log(message: str):
    if sys.stdout is not None:
        try:
            sys.stdout.write(f"[H264] {message}\n")
            sys.stdout.flush()
        except Exception:
            pass


def can_play_internally(path: str) -> bool:
    """True when PyAV can actually decode this file's H.264 or AV1 video."""
    ext = os.path.splitext(path or "")[1].lower()
    if not any(ext in exts for exts in INTERNAL_CODECS.values()):
        return False
    if av is None:
        _log("PyAV is not installed (pip install av); using the previous playback method.")
        return False
    try:
        with av.open(path) as container:
            if not container.streams.video:
                return False
            stream = container.streams.video[0]
            codec = stream.codec_context.codec.canonical_name
            if ext not in INTERNAL_CODECS.get(codec, ()):
                return False
            # Some FFmpeg builds list a decoder that only works with special
            # hardware, so prove that a frame really comes out.
            return next(container.decode(stream), None) is not None
    except Exception as e:
        _log(f"Cannot decode {os.path.basename(path)} internally: {e}")
        return False


def frame_to_image(frame, sar=1.0, legacy_rotation=0) -> QImage:
    """PyAV frame to QImage with pixel aspect ratio and rotation applied."""
    # FFmpeg's rotation is counter-clockwise, Qt's QTransform is clockwise.
    angle = -int(getattr(frame, "rotation", 0) or 0) or legacy_rotation
    rgb = frame.reformat(format="bgra")
    plane = rgb.planes[0]
    data = bytes(plane)
    image = QImage(data, rgb.width, rgb.height, plane.line_size, QImage.Format_RGB32).copy()
    if abs(sar - 1.0) > 0.01:
        image = image.scaled(max(1, round(image.width() * sar)), image.height(),
                             Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    if angle % 360:
        image = image.transformed(QTransform().rotate(angle))
    return image


def _start_seconds(container) -> float:
    return (container.start_time or 0) / av.time_base


class _Decoder(threading.Thread):
    """Decodes one stream on its own thread into a small queue of (ms, payload)."""

    def __init__(self, path: str, limit: int):
        super().__init__(daemon=True)
        self.path = path
        self.limit = limit
        self.items = collections.deque()
        self.cond = threading.Condition()
        self.serial = 0
        self.target_ms = 0
        self.rate = 1.0
        self.eof = False
        self.failed = ""
        self.quit = False

    def seek(self, ms: int, rate: float):
        with self.cond:
            self.serial += 1
            self.target_ms = ms
            self.rate = rate
            self.items.clear()
            self.eof = False
            self.cond.notify_all()

    def shutdown(self):
        with self.cond:
            self.quit = True
            self.items.clear()
            self.cond.notify_all()

    def peek(self):
        with self.cond:
            return self.items[0] if self.items else None

    def pop(self):
        with self.cond:
            item = self.items.popleft() if self.items else None
            self.cond.notify_all()
            return item

    def push(self, serial: int, item) -> bool:
        """Blocks while the queue is full. False means a seek or shutdown happened."""
        with self.cond:
            while len(self.items) >= self.limit and serial == self.serial and not self.quit:
                self.cond.wait()
            if serial != self.serial or self.quit:
                return False
            self.items.append(item)
            return True

    def stale(self, serial: int) -> bool:
        return self.quit or serial != self.serial

    def run(self):
        try:
            with av.open(self.path) as container:
                done = -1
                while True:
                    with self.cond:
                        while not self.quit and self.serial == done:
                            self.cond.wait()
                        if self.quit:
                            return
                        serial, target, rate = self.serial, self.target_ms, self.rate
                    self.decode(container, serial, target, rate)
                    done = serial
                    with self.cond:
                        if serial == self.serial:
                            self.eof = True
        except Exception as e:
            self.failed = str(e) or type(e).__name__
            self.eof = True

    def frames(self, container, stream, serial, target_ms):
        """Seeks, then yields decoded frames, skipping corrupt packets."""
        offset = int((target_ms / 1000.0 + _start_seconds(container)) * av.time_base)
        container.seek(max(0, offset))
        bad = 0
        for packet in container.demux(stream):
            if self.stale(serial):
                return
            try:
                decoded = packet.decode()
            except av.error.InvalidDataError:
                bad += 1
                if bad > 100:
                    raise
                continue
            for frame in decoded:
                if self.stale(serial):
                    return
                yield frame

    def decode(self, container, serial, target_ms, rate):
        raise NotImplementedError


class _VideoDecoder(_Decoder):
    def __init__(self, path: str):
        super().__init__(path, limit=8)
        self.clock_ms = 0  # set by the player so hopelessly late frames are not converted

    def seek(self, ms: int, rate: float):
        self.clock_ms = ms
        super().seek(ms, rate)

    def decode(self, container, serial, target_ms, rate):
        stream = container.streams.video[0]
        if not stream.codec_context.is_open:  # cannot change after the first seek
            stream.thread_type = "AUTO"
        start = _start_seconds(container)
        fps = float(stream.average_rate or 30)
        half_frame = 500.0 / fps
        sar = float(stream.sample_aspect_ratio or 1) or 1.0
        legacy_rotation = int(float(stream.metadata.get("rotate", 0) or 0))
        skipped, index = 0, 0
        for frame in self.frames(container, stream, serial, target_ms):
            if frame.time is None:
                ms = int(target_ms + index * 1000.0 / fps)
                index += 1
            else:
                ms = int((frame.time - start) * 1000)
            if ms < target_ms - half_frame:
                continue
            # When decoding cannot keep up, show only every 6th late frame.
            if ms < self.clock_ms - 150 and skipped < 5:
                skipped += 1
                continue
            skipped = 0
            if not self.push(serial, (ms, frame_to_image(frame, sar, legacy_rotation))):
                return


class _AudioDecoder(_Decoder):
    def __init__(self, path: str, sample_rate: int):
        super().__init__(path, limit=40)
        self.sample_rate = sample_rate

    @staticmethod
    def tempo_graph(rate: float, sample_rate: int):
        """Changes playback speed without changing pitch."""
        graph = av.filter.Graph()
        nodes = [graph.add_abuffer(sample_rate=sample_rate, format="s16", layout="stereo",
                                   time_base=Fraction(1, sample_rate))]
        remaining = rate
        while remaining < 0.5:  # a single atempo stage cannot go below 0.5x
            nodes.append(graph.add("atempo", "0.5"))
            remaining /= 0.5
        nodes.append(graph.add("atempo", f"{remaining:.6f}"))
        nodes.append(graph.add("abuffersink"))
        for first, second in zip(nodes, nodes[1:]):
            first.link_to(second)
        graph.configure()
        return graph

    def decode(self, container, serial, target_ms, rate):
        stream = container.streams.audio[0]
        start = _start_seconds(container)
        resampler = av.AudioResampler(format="s16", layout="stereo", rate=self.sample_rate)
        graph = self.tempo_graph(rate, self.sample_rate) if abs(rate - 1.0) > 1e-3 else None
        first_ms, sent_samples = None, 0

        def emit(chunk):
            # A chunk's media time advances by (samples heard * playback rate).
            nonlocal sent_samples
            size = chunk.samples * CHANNELS * BYTES_PER_SAMPLE
            ms = first_ms + sent_samples * 1000.0 * rate / self.sample_rate
            sent_samples += chunk.samples
            return self.push(serial, (ms, bytes(chunk.planes[0])[:size]))

        def drain():
            while True:
                try:
                    out = graph.pull()
                except (av.error.BlockingIOError, av.error.EOFError):
                    return True
                if not emit(out):
                    return False

        for frame in self.frames(container, stream, serial, target_ms):
            ms = target_ms if frame.time is None else (frame.time - start) * 1000
            if first_ms is None:
                if ms + frame.samples * 1000.0 / frame.sample_rate <= target_ms:
                    continue
                first_ms = ms
            frame.pts = None
            for chunk in resampler.resample(frame):
                if graph is None:
                    if not emit(chunk):
                        return
                else:
                    chunk.pts = None
                    graph.push(chunk)
                    if not drain():
                        return
        if graph is not None and first_ms is not None and not self.stale(serial):
            graph.push(None)
            drain()


class H264VideoWidget(QWidget):
    """Paints decoded frames, letterboxed to keep the aspect ratio."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = None
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)

    def set_image(self, image):
        self.image = image
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.black)
        if self.image is not None:
            size = self.image.size().scaled(self.size(), Qt.KeepAspectRatio)
            target = QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                           size.width(), size.height())
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(target, self.image)


class H264Player(QObject):
    """Clock, A/V sync and transport controls for the internal decoder."""
    positionChanged = Signal(int)
    durationChanged = Signal(int)
    mediaStatusChanged = Signal(object)
    errorOccurred = Signal(object, str)

    def __init__(self, widget: H264VideoWidget, parent=None):
        super().__init__(parent)
        self.widget = widget
        self.audio_output = None
        self.path = ""
        self.video = None
        self.audio = None
        self.sink = None
        self.sink_io = None
        self.state = QMediaPlayer.PlaybackState.StoppedState
        self.rate = 1.0
        self._duration = 0
        self._position = 0
        self._ended = False
        self._base_ms = 0.0
        self._base_time = None  # None while the clock is not running
        self._need_frame = False
        self._seeks = 0
        self._last_emit = 0.0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(5)
        self.timer.timeout.connect(self._tick)

    # ---- setup -------------------------------------------------------------
    def set_audio_output(self, output):
        self.audio_output = output
        output.volumeChanged.connect(self._apply_volume)
        output.mutedChanged.connect(self._apply_volume)

    def _apply_volume(self, *_):
        if self.sink is not None and self.audio_output is not None:
            muted = self.audio_output.isMuted()
            self.sink.setVolume(0.0 if muted else self.audio_output.volume())

    def _open_sink(self):
        device = self.audio_output.device() if self.audio_output else QMediaDevices.defaultAudioOutput()
        if device.isNull():
            device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            return None
        fmt = QAudioFormat()
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        fmt.setChannelCount(CHANNELS)
        for sample_rate in (48000, 44100):
            fmt.setSampleRate(sample_rate)
            if device.isFormatSupported(fmt):
                break
        sink = QAudioSink(device, fmt, self)
        sink.setBufferSize(sample_rate * CHANNELS * BYTES_PER_SAMPLE // 5)  # 200 ms
        self.sample_rate = sample_rate
        return sink

    def load(self, path: str):
        self.close()
        self.path = path
        try:
            with av.open(path) as container:
                stream = container.streams.video[0]
                if container.duration:
                    seconds = container.duration / av.time_base
                else:
                    seconds = float(stream.duration * stream.time_base) if stream.duration else 0
                has_audio = bool(container.streams.audio)
        except Exception as e:
            self.path = ""
            message = str(e)
            QTimer.singleShot(0, self, lambda: self.errorOccurred.emit(
                QMediaPlayer.Error.ResourceError, message))
            return
        self._duration = int(seconds * 1000)
        self._position = 0
        self._open(has_audio)
        self._restart(0)
        path_loaded = path

        def announce():
            if self.path == path_loaded:
                self.durationChanged.emit(self._duration)
                self.positionChanged.emit(self._position)
                self.mediaStatusChanged.emit(QMediaPlayer.MediaStatus.LoadedMedia)
        QTimer.singleShot(0, self, announce)

    def _open(self, has_audio: bool):
        self.video = _VideoDecoder(self.path)
        self.video.start()
        if has_audio:
            self.sink = self._open_sink()
            if self.sink is not None:
                self.audio = _AudioDecoder(self.path, self.sample_rate)
                self.audio.start()
                self._apply_volume()
            else:
                _log("No audio output device; playing video only.")

    def close(self):
        """Releases threads, the audio device and the file."""
        self.timer.stop()
        self._seeks += 1
        for decoder in (self.video, self.audio):
            if decoder is not None:
                decoder.shutdown()
        for decoder in (self.video, self.audio):
            if decoder is not None:
                decoder.join(timeout=1.0)
        self.video = self.audio = None
        if self.sink is not None:
            self.sink.reset()
            self.sink.deleteLater()
            self.sink = self.sink_io = None
        self._base_time = None

    # ---- transport ---------------------------------------------------------
    def _restart(self, ms: int):
        """Repositions both decoders; the clock restarts once data has arrived."""
        self._seeks += 1
        self._position = ms
        self._base_ms = float(ms)
        self._base_time = None
        self._ended = False
        self._need_frame = True
        if self.sink is not None:
            self.sink.reset()
            self.sink_io = None
        self._written = 0
        self._audio_start = None
        self._played = 0
        self._played_at = 0.0
        self._pending = b""
        for decoder in (self.video, self.audio):
            if decoder is not None:
                decoder.seek(ms, self.rate)
        self.timer.start()

    def play(self):
        if not self.path or self.state == QMediaPlayer.PlaybackState.PlayingState:
            return
        self.state = QMediaPlayer.PlaybackState.PlayingState
        if self.video is None:  # after stop()
            self.load(self.path)
        elif self._ended:
            self._restart(0)
        elif self.sink is not None and self.sink_io is not None:
            self.sink.resume()
        self.timer.start()

    def pause(self):
        if not self.path:
            return
        if self.state == QMediaPlayer.PlaybackState.PlayingState:
            self._base_ms = self._clock()
            self._base_time = None
            if self.sink is not None and self.sink_io is not None:
                self.sink.suspend()
        self.state = QMediaPlayer.PlaybackState.PausedState

    def stop(self):
        self.state = QMediaPlayer.PlaybackState.StoppedState
        had_media = self.video is not None
        self.close()
        self._position = 0
        self.widget.set_image(None)
        if had_media:
            self.positionChanged.emit(0)

    def set_position(self, ms: int):
        if self.video is None:
            return
        ms = max(0, min(int(ms), self._duration or int(ms)))
        self._restart(ms)
        self.positionChanged.emit(ms)

    def set_rate(self, rate: float):
        if rate <= 0 or abs(rate - self.rate) < 1e-5:
            return
        position = int(self._clock())
        self.rate = rate
        if self.video is not None and not self._ended:
            self._restart(position)

    def position(self):
        return self._position

    def duration(self):
        return self._duration

    # ---- playback loop -----------------------------------------------------
    def _clock(self) -> float:
        if self._base_time is None:
            return self._base_ms
        return self._base_ms + (time.perf_counter() - self._base_time) * 1000.0 * self.rate

    def _ready(self) -> bool:
        return all(d is None or d.eof or d.peek() is not None for d in (self.video, self.audio))

    def _feed_audio(self, now_ms: float):
        if self.audio is None or self.sink is None:
            return
        if self.sink_io is None:
            first = self.audio.peek()
            if first is None or first[0] > now_ms + 40:
                return  # the audio track has not started yet
            self.sink_io = self.sink.start()
            if self.sink_io is None:
                return
            self._audio_start = first[0]
        while self.sink.bytesFree() > 0:
            if not self._pending:
                item = self.audio.pop()
                if item is None:
                    break
                self._pending = item[1]
            written = self.sink_io.write(self._pending[:self.sink.bytesFree()])
            if written <= 0:
                break
            self._written += written
            self._pending = self._pending[written:]

    def _sync_to_audio(self):
        """Audio is the master clock whenever it is audibly progressing."""
        if self.sink is None or self.sink_io is None or self.sink.state() != QAudio.State.ActiveState:
            return
        queued = max(0, self.sink.bufferSize() - self.sink.bytesFree())
        played = max(0, self._written - queued)
        now = time.perf_counter()
        if played != self._played:
            self._played, self._played_at = played, now
        if played <= 0 or now - self._played_at > 0.3:
            return
        seconds = played / (self.sample_rate * CHANNELS * BYTES_PER_SAMPLE)
        audio_ms = self._audio_start + seconds * 1000.0 * self.rate
        drift = audio_ms - self._clock()
        if abs(drift) > 45 * max(1.0, self.rate):
            self._base_ms += drift

    def _fail(self, message: str):
        self.state = QMediaPlayer.PlaybackState.StoppedState
        self.close()
        _log(f"Playback failed: {message}")
        self.errorOccurred.emit(QMediaPlayer.Error.ResourceError, message)

    def _tick(self):
        if self.video is None:
            self.timer.stop()
            return
        if self.video.failed:
            self._fail(self.video.failed)
            return

        if self.state != QMediaPlayer.PlaybackState.PlayingState:
            # Paused: show the frame at the current position, then idle.
            if self._need_frame:
                item = self.video.pop()
                if item is not None:
                    self.widget.set_image(item[1])
                    self._need_frame = False
                elif self.video.eof:
                    self._need_frame = False
            else:
                self.timer.stop()
            return

        if self._base_time is None:
            if not self._ready():
                return
            self._base_time = time.perf_counter()

        self._feed_audio(self._clock())
        self._sync_to_audio()
        now_ms = self._clock()
        self.video.clock_ms = now_ms

        due = None
        while True:
            item = self.video.peek()
            if item is None or (item[0] > now_ms and not self._need_frame):
                break
            due = self.video.pop()
            self._need_frame = False
        if due is not None:
            self.widget.set_image(due[1])

        video_done = self.video.eof and self.video.peek() is None
        audio_done = (self.audio is None or
                      (self.audio.eof and self.audio.peek() is None and not self._pending
                       and (self.sink_io is None or self.sink.bytesFree() >= self.sink.bufferSize()
                            or self.sink.state() != QAudio.State.ActiveState)))
        if video_done and audio_done and (not self._duration or now_ms >= self._duration - 100):
            self._finish()
            return
        if self._duration and now_ms > self._duration + 1500:
            self._finish()  # safety net for files with inaccurate durations
            return

        now = time.perf_counter()
        if now - self._last_emit >= 0.03:
            self._last_emit = now
            position = int(min(now_ms, self._duration or now_ms))
            if position != self._position:
                self._position = position
                self.positionChanged.emit(position)  # may seek or pause us

    def _finish(self):
        self.timer.stop()
        self.state = QMediaPlayer.PlaybackState.StoppedState
        self._ended = True
        self._base_time = None
        self._base_ms = float(self._duration)
        self._position = self._duration
        if self.sink is not None:
            self.sink.reset()
            self.sink_io = None
        seeks = self._seeks
        self.positionChanged.emit(self._duration)
        if seeks == self._seeks:
            self.mediaStatusChanged.emit(QMediaPlayer.MediaStatus.EndOfMedia)


class HybridPlayer(QObject):
    """QMediaPlayer look-alike that routes H.264 and AV1 to the internal decoder."""
    PlaybackState = QMediaPlayer.PlaybackState
    MediaStatus = QMediaPlayer.MediaStatus

    positionChanged = Signal(int)
    durationChanged = Signal(int)
    mediaStatusChanged = Signal(object)
    errorOccurred = Signal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.video_widget = QStackedWidget()
        self.qt_widget = QVideoWidget()
        self.qt_widget.setAspectRatioMode(Qt.KeepAspectRatio)
        self.h264_widget = H264VideoWidget()
        self.video_widget.addWidget(self.qt_widget)
        self.video_widget.addWidget(self.h264_widget)

        self.qt = QMediaPlayer(self)
        self.qt.setVideoOutput(self.qt_widget)
        self.internal = H264Player(self.h264_widget, self)
        self._active = self.qt
        self._source = QUrl()

        for backend in (self.qt, self.internal):
            for name in ("positionChanged", "durationChanged", "mediaStatusChanged", "errorOccurred"):
                getattr(backend, name).connect(self._forwarder(backend, name))

    def _forwarder(self, backend, name):
        def forward(*args):
            if backend is self._active:
                getattr(self, name).emit(*args)
        return forward

    def setAudioOutput(self, output):
        self.qt.setAudioOutput(output)
        self.internal.set_audio_output(output)

    def setSource(self, url: QUrl):
        self._source = QUrl(url)
        path = url.toLocalFile()
        if can_play_internally(path):
            self._active = self.internal
            self.qt.stop()
            self.qt.setSource(QUrl())
            self.video_widget.setCurrentWidget(self.h264_widget)
            self.internal.state = QMediaPlayer.PlaybackState.StoppedState
            self.internal.load(path)
        else:
            self._active = self.qt
            self.internal.state = QMediaPlayer.PlaybackState.StoppedState
            self.internal.close()
            self.internal.path = ""
            self.video_widget.setCurrentWidget(self.qt_widget)
            self.qt.setSource(url)

    def source(self):
        return self._source

    def play(self):
        self._active.play()

    def pause(self):
        self._active.pause()

    def stop(self):
        self._active.stop()

    def position(self):
        return self._active.position()

    def duration(self):
        return self._active.duration()

    def setPosition(self, ms):
        if self._active is self.qt:
            self.qt.setPosition(ms)
        else:
            self.internal.set_position(ms)

    def playbackRate(self):
        return self.qt.playbackRate() if self._active is self.qt else self.internal.rate

    def setPlaybackRate(self, rate):
        self.qt.setPlaybackRate(rate)
        self.internal.set_rate(rate)

    def playbackState(self):
        return self.qt.playbackState() if self._active is self.qt else self.internal.state

    def errorString(self):
        return self.qt.errorString() if self._active is self.qt else ""
