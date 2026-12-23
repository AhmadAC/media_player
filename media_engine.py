# media_engine.py
import os
import sys
import json
from PySide6.QtCore import QObject, Signal, QUrl, QTimer
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtWidgets import QStackedWidget

from h264_player import HybridPlayer, can_play_internally
from image_loader import IMAGE_EXTENSIONS
from image_view import ImageView
from svg_icons import audio_placeholder

_av_module = None
_av_checked = False

def _get_av():
    global _av_module, _av_checked
    if not _av_checked:
        _av_checked = True
        try:
            import av
            _av_module = av
        except ImportError:
            _av_module = None
    return _av_module

VIDEO_EXTENSIONS = ('.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.av1')
AUDIO_EXTENSIONS = ('.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a', '.wma', '.opus', '.mka')

if getattr(sys, "frozen", False):
    base_dir = os.path.dirname(os.path.abspath(sys.executable))
else:
    base_dir = os.path.dirname(os.path.abspath(__file__))

HISTORY_FILE = os.path.join(base_dir, "history.json")

class MediaEngine(QObject):
    position_changed = Signal(int)
    duration_changed = Signal(int)
    media_finished = Signal()
    isolated_cut_finished = Signal()
    history_updated = Signal(list)
    media_started = Signal(str, bool)
    external_playback_required = Signal(str)

    def __init__(self):
        super().__init__()
        self.session_queue = []
        self.current_index = -1
        self.current_filepath = ""
        self.history = []
        self.current_cuts = []
        self.is_playing_video = False
        self.is_playing_audio = False
        self.loop_single = False
        self.image_interval = 3000
        self.skip_cuts_enabled = False
        self.mute_video_audio = False
        self.current_volume = 100
        self.current_speed = 1.0
        self.active_cut_range = None

        self.video_container = QStackedWidget()
        self.player = HybridPlayer()  # H.264 and AV1 are decoded internally
        self.standard_widget = self.player.video_widget
        self.video_container.addWidget(self.standard_widget)

        self.image_label = ImageView()
        self.image_label.setStyleSheet("background-color: black; color: white;")

        self.audio_output = QAudioOutput()
        self.player.setAudioOutput(self.audio_output)

        self.image_timer = QTimer()
        self.image_timer.timeout.connect(self.media_finished.emit)

        self.player.positionChanged.connect(self.check_cuts_and_emit_position)
        self.player.durationChanged.connect(self.duration_changed.emit)
        self.player.mediaStatusChanged.connect(self._status_changed)

        self.load_history()

    def shutdown(self):
        self.player.stop()
        self.image_timer.stop()
        self.image_label.clear()

    def stop_all(self):
        self.player.stop()
        self.image_timer.stop()
        self.video_container.hide()
        self.image_label.clear()
        self.image_label.hide()
        self.is_playing_video = False
        self.is_playing_audio = False
        self.current_index = -1
        self.current_filepath = ""
        self.active_cut_range = None
        self.session_queue.clear()

    def load_history(self):
        if os.path.exists(HISTORY_FILE):
            try:
                with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    cleaned = []
                    for item in data:
                        p = None
                        if isinstance(item, str) and item.strip():
                            p = item.strip()
                        elif isinstance(item, dict):
                            p = item.get("file_path") or item.get("path") or item.get("root_filename")
                            if p and isinstance(p, str):
                                p = p.strip()
                        if p and p not in cleaned:
                            cleaned.append(p)
                    self.history = cleaned[:20]
            except Exception:
                self.history = []

    def save_history(self):
        try:
            with open(HISTORY_FILE, "w", encoding="utf-8") as f:
                json.dump(self.history, f, indent=4)
        except Exception:
            pass

    def _requires_external_player(self, path: str) -> bool:
        """AV1 goes to an external player only if it cannot be decoded here."""
        if os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS:
            return False
        av_mod = _get_av()
        if av_mod is not None:
            try:
                with av_mod.open(path) as container:
                    if len(container.streams.video) > 0:
                        codec = container.streams.video[0].codec_context.name
                        if codec and 'av1' in codec.lower():
                            return not can_play_internally(path)
            except Exception:
                pass
        return False

    def _show_audio(self, path: str):
        self.video_container.hide()
        self.image_label.setStyleSheet("background-color: black;")
        self.image_label.setPixmap(audio_placeholder(os.path.basename(path)))
        self.image_label.show()

    def _show_image(self):
        self.video_container.hide()
        self.image_label.setStyleSheet("background-color: black; color: white; font-size: 14pt;")
        self.image_label.clear()
        self.image_label.show()

    def _show_video(self):
        self.video_container.setCurrentWidget(self.standard_widget)
        self.image_label.clear()
        self.image_label.hide()
        self.video_container.show()

    def _render_image(self, path: str):
        error = self.image_label.show_file(path)
        if error:
            self.image_label.setText(f"Cannot display {os.path.basename(path)}\n\n{error}")

    def prepare_media(self, path: str):
        if not os.path.exists(path):
            return

        self.current_filepath = os.path.abspath(path)
        self.image_timer.stop()

        if self._requires_external_player(path):
            # Only stage it; pressing Play opens the external player.
            self.player.stop()
            self.player.setSource(QUrl())
            self.is_playing_video = False
            self.is_playing_audio = False
            self.video_container.hide()
            self.image_label.setText(f"Press Play to open externally\n\n{os.path.basename(path)}")
            self.image_label.show()
            return

        ext = os.path.splitext(path)[1].lower()
        self.player.stop()

        if ext in VIDEO_EXTENSIONS:
            self.is_playing_video = True
            self.is_playing_audio = False
            if self.mute_video_audio:
                self.audio_output.setVolume(0)
            else:
                self.audio_output.setVolume(self.current_volume / 100.0)
            self.player.setSource(QUrl.fromLocalFile(self.current_filepath))
            self.player.setPlaybackRate(self.current_speed)
            self.player.pause()
            self._show_video()
            self.media_started.emit(self.current_filepath, True)
        elif ext in AUDIO_EXTENSIONS:
            self.is_playing_video = False
            self.is_playing_audio = True
            self.audio_output.setVolume(self.current_volume / 100.0)
            self.player.setSource(QUrl.fromLocalFile(self.current_filepath))
            self.player.setPlaybackRate(self.current_speed)
            self.player.pause()
            self._show_audio(self.current_filepath)
            self.media_started.emit(self.current_filepath, True)
        else:
            self.is_playing_video = False
            self.is_playing_audio = False
            self._show_image()
            self.media_started.emit(self.current_filepath, False)
            self._render_image(self.current_filepath)

    def play_media(self, path):
        if not os.path.exists(path):
            return

        self.current_filepath = os.path.abspath(path)
        self.image_timer.stop()

        if self._requires_external_player(path):
            self.external_playback_required.emit(path)
            return

        if path in self.history: self.history.remove(path)
        self.history.insert(0, path)
        self.history = self.history[:10]
        self.save_history()
        self.history_updated.emit(self.history)

        ext = os.path.splitext(path)[1].lower()
        self.player.stop()

        if ext in VIDEO_EXTENSIONS:
            self.is_playing_video = True
            self.is_playing_audio = False
            if self.mute_video_audio:
                self.audio_output.setVolume(0)
            else:
                self.audio_output.setVolume(self.current_volume / 100.0)
            self.player.setSource(QUrl.fromLocalFile(path))
            self.player.setPlaybackRate(self.current_speed)
            self.player.play()
            self._show_video()
            self.media_started.emit(path, True)
        elif ext in AUDIO_EXTENSIONS:
            self.is_playing_video = False
            self.is_playing_audio = True
            self.audio_output.setVolume(self.current_volume / 100.0)
            self.player.setSource(QUrl.fromLocalFile(path))
            self.player.setPlaybackRate(self.current_speed)
            self.player.play()
            self._show_audio(path)
            self.media_started.emit(path, True)
        else:
            self.is_playing_video = False
            self.is_playing_audio = False
            self._show_image()
            self.media_started.emit(path, False)
            self._render_image(path)
            self.image_timer.start(self.image_label.hold_ms(self.image_interval))

    def toggle_play_pause(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            return False
        else:
            if self.player.source().isEmpty() and self.current_filepath:
                self.player.setSource(QUrl.fromLocalFile(self.current_filepath))
            if not self.player.source().isEmpty():
                self.player.play()
                return True
            return False

    def get_position(self):
        return self.player.position()

    def set_position(self, ms):
        self.player.setPosition(ms)

    def set_volume(self, vol):
        self.current_volume = vol
        if self.is_playing_video and self.mute_video_audio:
            self.audio_output.setVolume(0)
        else:
            self.audio_output.setVolume(vol / 100.0)

    def set_mute_video_audio(self, mute: bool):
        self.mute_video_audio = mute
        if self.is_playing_video:
            if mute:
                self.audio_output.setVolume(0)
            else:
                self.audio_output.setVolume(self.current_volume / 100.0)

    def set_speed(self, speed: float):
        self.current_speed = speed
        self.player.setPlaybackRate(speed)

    def set_skip_cuts(self, enabled: bool):
        self.skip_cuts_enabled = enabled

    def seek_relative(self, ms):
        if self.active_cut_range:
            start_ms, end_ms = self.active_cut_range
            new_pos = max(start_ms, min(self.get_position() + ms, end_ms))
            self.set_position(new_pos)
        else:
            self.set_position(max(0, self.get_position() + ms))

    def check_cuts_and_emit_position(self, pos):
        if self.active_cut_range is not None:
            start_ms, end_ms = self.active_cut_range
            if pos >= end_ms:
                self.player.pause()
                self.isolated_cut_finished.emit()
                return
            self.position_changed.emit(pos)
            return

        if self.skip_cuts_enabled:
            for s, e in self.current_cuts:
                if s <= pos < e:
                    self.set_position(e)
                    return

        self.position_changed.emit(pos)

    def _status_changed(self, status):
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            if abs(self.player.playbackRate() - self.current_speed) > 1e-5:
                self.player.setPlaybackRate(self.current_speed)
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            if self.loop_single and (self.is_playing_video or self.is_playing_audio):
                self.player.setPosition(0)
                self.player.play()
                self.player.setPlaybackRate(self.current_speed)
            else:
                self.media_finished.emit()
