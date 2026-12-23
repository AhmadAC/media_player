# side_panels.py
import json
import os
import sys
import re
import copy
import importlib.util
import importlib.abc

from PySide6.QtCore import Signal, Qt, QSize, QObject, QRunnable, QThreadPool
from PySide6.QtGui import QIcon, QPixmap, QImage, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QCheckBox, 
    QSpinBox, QPushButton, QListWidget, QListWidgetItem, 
    QLineEdit, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
    QApplication, QAbstractItemView, QComboBox, QMenu, QFileDialog, QGroupBox
)

from h264_player import frame_to_image
from svg_icons import arrow_style, svg_file, svg_icon

AUDIO_EXTENSIONS = ('.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a', '.wma', '.opus', '.mka')

# Base directory for executable vs scripts
if getattr(sys, "frozen", False):
    base_dir = os.path.dirname(os.path.abspath(sys.executable))
else:
    base_dir = os.path.dirname(os.path.abspath(__file__))

def ensure_check_icon() -> str:
    """Path of the white SVG checkmark used by checkbox stylesheets."""
    return svg_file("check", "#ffffff")

_cv2_module = None
_cv2_checked = False

def _get_cv2():
    global _cv2_module, _cv2_checked
    if not _cv2_checked:
        _cv2_checked = True
        try:
            import cv2
            _cv2_module = cv2
        except ImportError:
            _cv2_module = None
    return _cv2_module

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

CONFIG_FILE = os.path.join(base_dir, "slideshow_config.json")
CUT_FILE = os.path.join(base_dir, "cut.json")

THUMB_CACHE = {}
_cached_roots = None

def get_available_roots() -> list:
    global _cached_roots
    if _cached_roots is not None:
        return _cached_roots

    roots = []
    if sys.platform.startswith("win"):
        try:
            import ctypes
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
                if bitmask & 1:
                    drive = f"{letter}:\\"
                    if os.path.exists(drive):
                        roots.append(drive)
                bitmask >>= 1
        except Exception:
            for letter in "CDEFGHIJKLMNOP":
                drive = f"{letter}:\\"
                if os.path.exists(drive):
                    roots.append(drive)
    else:
        candidates = [
            "/var/mnt/shared-drive", "/var/mnt", "/mnt/shared-drive", "/mnt", 
            "/media", "/run/media", "/Volumes", os.path.expanduser("~"), "/"
        ]
        for c in candidates:
            if os.path.exists(c):
                roots.append(c)

    _cached_roots = roots
    return roots

def resolve_cross_platform_path(file_path: str, hint_filename: str = "", extra_search_dirs: list = None) -> str:
    if not file_path and not hint_filename:
        return ""

    target_path = file_path or hint_filename

    if os.path.exists(target_path):
        return os.path.abspath(target_path)

    norm_path = os.path.normpath(target_path)
    if os.path.exists(norm_path):
        return os.path.abspath(norm_path)

    fname = hint_filename or os.path.basename(target_path)
    
    search_dirs = []
    if extra_search_dirs:
        search_dirs.extend([d for d in extra_search_dirs if d and os.path.exists(d)])
    search_dirs.append(base_dir)

    for d in search_dirs:
        candidate = os.path.join(d, fname)
        if os.path.exists(candidate):
            return os.path.abspath(candidate)

    parts = [p for p in re.split(r'[\\/]', target_path) if p and not p.endswith(':')]
    suffixes = []
    for i in range(len(parts)):
        suffixes.append(os.path.join(*parts[i:]))

    for root in get_available_roots():
        for suffix in suffixes:
            candidate = os.path.normpath(os.path.join(root, suffix))
            if os.path.exists(candidate):
                return os.path.abspath(candidate)

    user_dirs = [
        os.path.expanduser("~/Videos"),
        os.path.expanduser("~/Movies"),
        os.path.expanduser("~/Pictures"),
        os.path.expanduser("~/Music"),
        os.path.expanduser("~/Downloads"),
        os.path.expanduser("~/Desktop"),
        os.path.expanduser("~")
    ]
    for udir in user_dirs:
        if os.path.exists(udir):
            candidate = os.path.join(udir, fname)
            if os.path.exists(candidate):
                return os.path.abspath(candidate)

    return ""

def extract_video_thumbnail(file_path: str, ms: int, size: tuple = (110, 62)) -> QImage:
    resolved = resolve_cross_platform_path(file_path)
    if not resolved or not os.path.exists(resolved):
        return None

    cache_key = (resolved, ms)
    if cache_key in THUMB_CACHE:
        return THUMB_CACHE[cache_key]

    cv2_mod = _get_cv2()
    if cv2_mod is not None:
        try:
            cap = cv2_mod.VideoCapture(resolved)
            cap.set(cv2_mod.CAP_PROP_POS_MSEC, max(0, ms))
            ret, frame = cap.read()
            cap.release()
            if ret and frame is not None:
                rgb_frame = cv2_mod.cvtColor(frame, cv2_mod.COLOR_BGR2RGB)
                h, w, ch = rgb_frame.shape
                qimg = QImage(rgb_frame.data, w, h, ch * w, QImage.Format_RGB888)
                thumb = qimg.scaled(size[0], size[1], Qt.KeepAspectRatio, Qt.SmoothTransformation).copy()
                THUMB_CACHE[cache_key] = thumb
                return thumb
        except Exception:
            pass

    av_mod = _get_av()
    if av_mod is not None:
        try:
            with av_mod.open(resolved) as container:
                if container.streams.video:
                    stream = container.streams.video[0]
                    start = (container.start_time or 0) / av_mod.time_base
                    container.seek(int((max(0, ms) / 1000.0 + start) * av_mod.time_base))
                    # Seeking lands on the previous keyframe; decode on to the requested time.
                    found = None
                    for frame in container.decode(stream):
                        found = frame
                        if frame.time is None or (frame.time - start) * 1000 >= ms:
                            break
                    if found is not None:
                        sar = float(stream.sample_aspect_ratio or 1) or 1.0
                        rotate = int(float(stream.metadata.get("rotate", 0) or 0))
                        thumb = frame_to_image(found, sar, rotate).scaled(
                            size[0], size[1], Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        THUMB_CACHE[cache_key] = thumb
                        return thumb
        except Exception:
            pass

    return None

class ThumbnailSignals(QObject):
    thumbnail_ready = Signal(str, int, QImage)

class ThumbnailTask(QRunnable):
    def __init__(self, file_path: str, ms: int, signals: ThumbnailSignals):
        super().__init__()
        self.file_path = file_path
        self.ms = ms
        self.signals = signals

    def run(self):
        image = extract_video_thumbnail(self.file_path, self.ms)
        if image is not None and not image.isNull():
            self.signals.thumbnail_ready.emit(self.file_path, self.ms, image)

def build_dock_style() -> str:
    check_icon = ensure_check_icon()
    return f"""
QDockWidget {{
    color: #ffffff;
    font-weight: bold;
    titlebar-close-icon: url("{svg_file("close")}");
    titlebar-normal-icon: url("{svg_file("float")}");
}}
QDockWidget::title {{
    background-color: #262626;
    padding: 6px;
    border-bottom: 1px solid #3c3c3c;
    color: #ffffff;
}}
QWidget#DockContent {{
    background-color: #1a1a1a;
    color: #ffffff;
}}
QCheckBox {{
    color: #f0f0f0;
    spacing: 7px;
    font-size: 12px;
}}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    background-color: #2b2b2b;
    border: 1px solid #666666;
    border-radius: 3px;
}}
QCheckBox::indicator:hover {{
    border-color: #0078d7;
}}
QCheckBox::indicator:checked {{
    background-color: #0078d7;
    border-color: #0078d7;
    image: url("{check_icon}");
}}
QCheckBox::indicator:checked:hover {{
    background-color: #1a88e8;
    border-color: #1a88e8;
}}
QLabel {{
    color: #e0e0e0;
    font-size: 12px;
}}
QGroupBox {{
    color: #4fc3f7;
    font-weight: bold;
    border: 1px solid #444444;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 10px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 6px;
    color: #4fc3f7;
}}
QPushButton {{
    background-color: #383838;
    color: #ffffff;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 5px 10px;
    font-size: 12px;
}}
QPushButton:hover {{
    background-color: #4a4a4a;
    border-color: #777777;
}}
QPushButton:pressed {{
    background-color: #242424;
}}
QLineEdit, QSpinBox, QComboBox {{
    background-color: #282828;
    color: #ffffff;
    border: 1px solid #555555;
    border-radius: 4px;
    padding: 4px;
    font-size: 12px;
}}
QComboBox QAbstractItemView {{
    background-color: #242424;
    color: #ffffff;
    selection-background-color: #0078d7;
}}
{arrow_style()}
QListWidget {{
    background-color: #141414;
    color: #f0f0f0;
    border: 1px solid #3c3c3c;
    border-radius: 4px;
}}
QListWidget::item:selected {{
    background-color: #0078d7;
    color: #ffffff;
}}
"""

class SlideshowDock(QDockWidget):
    load_media_requested = Signal(bool)
    reload_folder_requested = Signal()
    start_slideshow_requested = Signal()
    clear_media_requested = Signal()
    closed_by_user = Signal()

    def __init__(self, parent=None):
        super().__init__("Slideshow && Music Settings", parent)
        self.setObjectName("SlideshowDock")
        self.toggleViewAction().setText("Slideshow && Music Settings")
        self.setStyleSheet(build_dock_style())
        
        self.last_media_folder = ""
        self.music_files = []
        self.music_source_path = ""
        self.music_source_type = "none"

        content = QWidget()
        content.setObjectName("DockContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        
        self.chk_images = QCheckBox("Include Images")
        self.chk_videos = QCheckBox("Include Videos")
        self.chk_audio = QCheckBox("Include Audio / Music in Queue")
        self.chk_loop = QCheckBox("Loop Media Queue")
        self.chk_mute_playlist = QCheckBox("Mute Playlist")
        self.chk_mute_playlist.setToolTip("Mute video audio in the playlist (added background music remains audible)")
        
        layout.addWidget(self.chk_images)
        layout.addWidget(self.chk_videos)
        layout.addWidget(self.chk_audio)
        layout.addWidget(self.chk_loop)
        layout.addWidget(self.chk_mute_playlist)

        form = QFormLayout()
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(1, 600)
        lbl_interval = QLabel("Image Duration (s):")
        form.addRow(lbl_interval, self.spin_interval)
        layout.addLayout(form)

        btn_files = QPushButton("Load Media Files...")
        btn_files.clicked.connect(lambda: self.load_media_requested.emit(False))
        btn_folder = QPushButton("Load Media Folder...")
        btn_folder.clicked.connect(lambda: self.load_media_requested.emit(True))
        
        self.btn_reload_folder = QPushButton("Reload Remembered Folder")
        self.btn_reload_folder.setIcon(svg_icon("reload"))
        self.btn_reload_folder.setToolTip("Reload media files from the remembered folder")
        self.btn_reload_folder.clicked.connect(self.reload_folder_requested.emit)

        btn_clear_media = QPushButton("Clear Loaded Media")
        btn_clear_media.setIcon(svg_icon("clear"))
        btn_clear_media.setToolTip("Empty the queue and forget the remembered folder (files are not deleted)")
        btn_clear_media.clicked.connect(self.clear_media_requested.emit)

        self.lbl_folder_status = QLabel("No folder loaded")
        self.lbl_folder_status.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        self.lbl_folder_status.setWordWrap(True)

        layout.addWidget(btn_files)
        layout.addWidget(btn_folder)
        layout.addWidget(self.btn_reload_folder)
        layout.addWidget(btn_clear_media)
        layout.addWidget(self.lbl_folder_status)

        music_group = QGroupBox("Background Music")
        music_layout = QVBoxLayout(music_group)
        music_layout.setSpacing(6)
        
        self.chk_enable_music = QCheckBox("Enable Background Music")
        self.chk_enable_music.setChecked(False)
        music_layout.addWidget(self.chk_enable_music)

        music_btn_layout = QHBoxLayout()
        self.btn_select_music_file = QPushButton("Add Song / Music...")
        self.btn_select_music_file.clicked.connect(self.select_music_file)
        self.btn_select_music_folder = QPushButton("Add Music Folder...")
        self.btn_select_music_folder.clicked.connect(self.select_music_folder)
        music_btn_layout.addWidget(self.btn_select_music_file)
        music_btn_layout.addWidget(self.btn_select_music_folder)
        music_layout.addLayout(music_btn_layout)

        self.lbl_music_status = QLabel("No music loaded")
        self.lbl_music_status.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        self.lbl_music_status.setWordWrap(True)
        music_layout.addWidget(self.lbl_music_status)

        music_opts_layout = QHBoxLayout()
        self.chk_loop_music_single = QCheckBox("Loop Single Song")
        self.chk_loop_music_seq = QCheckBox("Loop Music Sequence")
        self.chk_loop_music_seq.setChecked(True)

        music_opts_layout.addWidget(self.chk_loop_music_single)
        music_opts_layout.addWidget(self.chk_loop_music_seq)
        music_layout.addLayout(music_opts_layout)

        btn_clear_music = QPushButton("Clear Music Selection")
        btn_clear_music.setStyleSheet("font-size: 11px;")
        btn_clear_music.clicked.connect(self.clear_music)
        music_layout.addWidget(btn_clear_music)

        layout.addWidget(music_group)

        btn_start = QPushButton("Start Slideshow")
        btn_start.setStyleSheet("font-weight: bold; background-color: #0078d7; color: white; margin-top: 8px; padding: 8px; border-radius: 4px;")
        btn_start.clicked.connect(self.start_slideshow_requested.emit)
        layout.addWidget(btn_start)
        
        layout.addStretch()

        self.setWidget(content)
        self.load_config()

        self.chk_images.toggled.connect(self.save_config)
        self.chk_videos.toggled.connect(self.save_config)
        self.chk_audio.toggled.connect(self.save_config)
        self.chk_loop.toggled.connect(self.save_config)
        self.chk_mute_playlist.toggled.connect(self.save_config)
        self.spin_interval.valueChanged.connect(self.save_config)
        self.chk_enable_music.toggled.connect(self._on_music_toggle)
        self.chk_loop_music_single.toggled.connect(self._on_loop_single_toggled)
        self.chk_loop_music_seq.toggled.connect(self._on_loop_seq_toggled)

        self._update_music_ui()

    def closeEvent(self, event):
        self.closed_by_user.emit()
        super().closeEvent(event)

    def set_last_folder(self, folder_path: str):
        if folder_path and os.path.exists(folder_path):
            self.last_media_folder = os.path.abspath(folder_path)
            self.lbl_folder_status.setText(f"Folder: {os.path.basename(self.last_media_folder)}")
            self.lbl_folder_status.setToolTip(self.last_media_folder)
        else:
            self.last_media_folder = ""
            self.lbl_folder_status.setText("No folder loaded")
            self.lbl_folder_status.setToolTip("")
        self.save_config()

    def _on_music_toggle(self, checked):
        self._update_music_ui()
        self.save_config()

    def _on_loop_single_toggled(self, checked):
        if checked:
            self.chk_loop_music_seq.blockSignals(True)
            self.chk_loop_music_seq.setChecked(False)
            self.chk_loop_music_seq.blockSignals(False)
        self.save_config()

    def _on_loop_seq_toggled(self, checked):
        if checked:
            self.chk_loop_music_single.blockSignals(True)
            self.chk_loop_music_single.setChecked(False)
            self.chk_loop_music_single.blockSignals(False)
        self.save_config()

    def _update_music_ui(self):
        enabled = self.chk_enable_music.isChecked()
        self.btn_select_music_file.setEnabled(enabled)
        self.btn_select_music_folder.setEnabled(enabled)
        self.chk_loop_music_single.setEnabled(enabled)
        self.chk_loop_music_seq.setEnabled(enabled)

    def select_music_file(self):
        start_dir = self.last_media_folder if (self.last_media_folder and os.path.exists(self.last_media_folder)) else ""
        filter_str = "Audio Files (*.mp3 *.wav *.flac *.aac *.ogg *.m4a *.wma *.opus *.mka);;All Files (*)"
        file_path, _ = QFileDialog.getOpenFileName(self, "Select Music File", start_dir, filter_str)
        if file_path:
            self.music_files = [file_path]
            self.music_source_path = file_path
            self.music_source_type = "file"
            self.chk_enable_music.setChecked(True)
            self.chk_loop_music_single.setChecked(True)
            self.chk_loop_music_seq.setChecked(False)
            self.lbl_music_status.setText(f"Song: {os.path.basename(file_path)}")
            self.save_config()

    def select_music_folder(self):
        start_dir = self.last_media_folder if (self.last_media_folder and os.path.exists(self.last_media_folder)) else ""
        folder = QFileDialog.getExistingDirectory(self, "Select Music Folder", start_dir)
        if folder:
            files = []
            for root, _, fs in os.walk(folder):
                for f in fs:
                    ext = os.path.splitext(f)[1].lower()
                    if ext in AUDIO_EXTENSIONS:
                        files.append(os.path.join(root, f))
            files.sort()
            if files:
                self.music_files = files
                self.music_source_path = folder
                self.music_source_type = "folder"
                self.chk_enable_music.setChecked(True)
                self.chk_loop_music_single.setChecked(False)
                self.chk_loop_music_seq.setChecked(True)
                self.lbl_music_status.setText(f"Folder: {os.path.basename(folder)} ({len(files)} tracks)")
            else:
                QMessageBox.information(self, "No Audio", "No supported audio files found in selected folder.")
                self.lbl_music_status.setText("No audio found in folder")
            self.save_config()

    def clear_music(self):
        self.music_files = []
        self.music_source_path = ""
        self.music_source_type = "none"
        self.chk_enable_music.setChecked(False)
        self.lbl_music_status.setText("No music loaded")
        self.save_config()

    def load_config(self):
        if not os.path.exists(CONFIG_FILE):
            return
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)

            for w in [self.chk_images, self.chk_videos, self.chk_audio, self.chk_loop, 
                      self.chk_mute_playlist, self.spin_interval, self.chk_enable_music, 
                      self.chk_loop_music_single, self.chk_loop_music_seq]:
                w.blockSignals(True)

            self.chk_images.setChecked(data.get("include_images", True))
            self.chk_videos.setChecked(data.get("include_videos", True))
            self.chk_audio.setChecked(data.get("include_audio", True))
            self.chk_loop.setChecked(data.get("loop", data.get("loop_playlist", True)))
            self.chk_mute_playlist.setChecked(data.get("mute_playlist", data.get("mute_audio", False)))
            self.spin_interval.setValue(data.get("interval", 3))
            
            self.chk_enable_music.setChecked(data.get("enable_music", False))
            self.chk_loop_music_single.setChecked(data.get("loop_music_single", False))
            self.chk_loop_music_seq.setChecked(data.get("loop_music_seq", True))
            self.music_source_path = data.get("music_source_path", "")
            self.music_source_type = data.get("music_source_type", "none")

            for w in [self.chk_images, self.chk_videos, self.chk_audio, self.chk_loop, 
                      self.chk_mute_playlist, self.spin_interval, self.chk_enable_music, 
                      self.chk_loop_music_single, self.chk_loop_music_seq]:
                w.blockSignals(False)
            
            saved_folder = data.get("last_media_folder", data.get("last_folder_path", ""))
            resolved_folder = resolve_cross_platform_path(saved_folder) if saved_folder else ""
            if resolved_folder and os.path.exists(resolved_folder):
                self.last_media_folder = resolved_folder
                self.lbl_folder_status.setText(f"Folder: {os.path.basename(resolved_folder)}")
                self.lbl_folder_status.setToolTip(resolved_folder)
            else:
                self.last_media_folder = ""
                self.lbl_folder_status.setText("No folder loaded")
                self.lbl_folder_status.setToolTip("")

            resolved_source = resolve_cross_platform_path(self.music_source_path)
            if self.music_source_type == "file" and resolved_source and os.path.exists(resolved_source):
                self.music_files = [resolved_source]
                self.lbl_music_status.setText(f"Song: {os.path.basename(resolved_source)}")
            elif self.music_source_type == "folder" and resolved_source and os.path.exists(resolved_source):
                files = []
                try:
                    for entry in os.scandir(resolved_source):
                        if entry.is_file() and os.path.splitext(entry.name)[1].lower() in AUDIO_EXTENSIONS:
                            files.append(entry.path)
                except Exception:
                    pass
                self.music_files = sorted(files)
                self.lbl_music_status.setText(f"Folder: {os.path.basename(resolved_source)} ({len(self.music_files)} tracks)")
            else:
                self.music_files = []
                self.lbl_music_status.setText("No music loaded")
        except Exception:
            self.chk_images.setChecked(True)
            self.chk_videos.setChecked(True)
            self.chk_audio.setChecked(True)
            self.chk_loop.setChecked(True)
            self.chk_mute_playlist.setChecked(False)
            self.spin_interval.setValue(3)
            self.last_media_folder = ""

    def save_config(self):
        try:
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump({
                    "include_images": self.chk_images.isChecked(),
                    "include_videos": self.chk_videos.isChecked(),
                    "include_audio": self.chk_audio.isChecked(),
                    "loop": self.chk_loop.isChecked(),
                    "loop_playlist": self.chk_loop.isChecked(),
                    "mute_playlist": self.chk_mute_playlist.isChecked(),
                    "mute_audio": self.chk_mute_playlist.isChecked(),
                    "interval": self.spin_interval.value(),
                    "enable_music": self.chk_enable_music.isChecked(),
                    "loop_music_single": self.chk_loop_music_single.isChecked(),
                    "loop_music_seq": self.chk_loop_music_seq.isChecked(),
                    "music_source_path": self.music_source_path,
                    "music_source_type": self.music_source_type,
                    "last_media_folder": self.last_media_folder,
                    "last_folder_path": self.last_media_folder
                }, f, indent=4)
        except Exception:
            pass


class CutManagerDock(QDockWidget):
    cuts_updated = Signal(list)
    seek_requested = Signal(int)
    play_chapter_requested = Signal(str, int)
    play_cut_isolated_requested = Signal(str, int, int, str, bool)
    skip_cuts_toggled = Signal(bool)
    closed_by_user = Signal()

    def __init__(self, parent=None):
        super().__init__("Cut Manager", parent)
        self.setObjectName("CutManagerDock")
        self.toggleViewAction().setText("Cut Manager")
        self.setStyleSheet(build_dock_style())

        self.cuts_data = {}
        self.video_paths = {}
        self.custom_playlist = []
        self.current_filepath = ""
        self.current_filename = ""
        self.saved_selected_range = ""
        self.parent_window = parent
        
        self.thumb_signals = ThumbnailSignals()
        self.thumb_signals.thumbnail_ready.connect(self._on_thumbnail_ready)
        self.thread_pool = QThreadPool.globalInstance()
        self._pending_thumbs = set()

        self.history = []
        self.history_index = -1

        saved_auto_play = True
        saved_skip_cuts = False
        saved_scope_idx = 0
        if os.path.exists(CUT_FILE):
            try:
                with open(CUT_FILE, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                    saved_auto_play = bool(raw.get("__auto_play__", True))
                    saved_skip_cuts = bool(raw.get("__skip_cuts__", False))
                    saved_scope_idx = int(raw.get("__scope_index__", 0))
                    self.saved_selected_range = raw.get("__selected_range__", "")
            except Exception:
                pass

        self.load_all_cuts()

        content = QWidget()
        content.setObjectName("DockContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        
        scope_layout = QHBoxLayout()
        scope_layout.addWidget(QLabel("<b>View:</b>"))
        self.combo_scope = QComboBox()
        self.combo_scope.addItems(["Current Video", "All Videos (Chapter Library)", "Custom Playlist"])
        if 0 <= saved_scope_idx < self.combo_scope.count():
            self.combo_scope.setCurrentIndex(saved_scope_idx)
        self.combo_scope.currentIndexChanged.connect(self.refresh_list)
        self.combo_scope.currentIndexChanged.connect(lambda: self.save_all_cuts(record=False))
        scope_layout.addWidget(self.combo_scope, stretch=1)
        layout.addLayout(scope_layout)

        self.cut_list = QListWidget()
        self.cut_list.setIconSize(QSize(100, 56))
        self.cut_list.setSpacing(4)
        self.cut_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.cut_list.setDefaultDropAction(Qt.MoveAction)
        self.cut_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.cut_list.itemClicked.connect(self.on_item_clicked)
        self.cut_list.itemDoubleClicked.connect(lambda: self.play_selected_cut(enter_fullscreen=True))
        self.cut_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cut_list.customContextMenuRequested.connect(self.show_context_menu)
        self.cut_list.itemSelectionChanged.connect(lambda: self.save_all_cuts(record=False))
        
        self.cut_list.model().rowsMoved.connect(self.on_rows_reordered)
        layout.addWidget(self.cut_list, stretch=1)

        btn_play_cut = QPushButton("Play Cut (Fullscreen)")
        btn_play_cut.setIcon(svg_icon("play"))
        btn_play_cut.setStyleSheet("font-weight: bold; background-color: #0078d7; color: white; padding: 7px; font-size: 13px; border-radius: 4px;")
        btn_play_cut.clicked.connect(lambda: self.play_selected_cut(enter_fullscreen=True))
        layout.addWidget(btn_play_cut)

        playlist_btn_layout = QHBoxLayout()
        btn_save_playlist = QPushButton("Save Playlist...")
        btn_save_playlist.setIcon(svg_icon("save"))
        btn_save_playlist.setToolTip("Save the current list of cuts to a reusable playlist file")
        btn_save_playlist.clicked.connect(self.save_playlist)

        btn_load_playlist = QPushButton("Load Playlist...")
        btn_load_playlist.setIcon(svg_icon("folder"))
        btn_load_playlist.setToolTip("Load a saved cut playlist from any videos")
        btn_load_playlist.clicked.connect(self.load_playlist)

        playlist_btn_layout.addWidget(btn_save_playlist)
        playlist_btn_layout.addWidget(btn_load_playlist)
        layout.addLayout(playlist_btn_layout)

        self.shortcut_del = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.cut_list)
        self.shortcut_del.setContext(Qt.WidgetShortcut)
        self.shortcut_del.activated.connect(self.delete_cut)

        self.shortcut_back = QShortcut(QKeySequence(Qt.Key.Key_Backspace), self.cut_list)
        self.shortcut_back.setContext(Qt.WidgetShortcut)
        self.shortcut_back.activated.connect(self.delete_cut)

        self.shortcut_enter = QShortcut(QKeySequence(Qt.Key.Key_Return), self.cut_list)
        self.shortcut_enter.setContext(Qt.WidgetShortcut)
        self.shortcut_enter.activated.connect(lambda: self.play_selected_cut(enter_fullscreen=True))

        form = QFormLayout()
        self.edit_name = QLineEdit()
        self.edit_name.setPlaceholderText("e.g. Moon Jump (optional)")
        self.edit_name.returnPressed.connect(self.add_manual_cut)
        lbl_name = QLabel("Name:")
        form.addRow(lbl_name, self.edit_name)

        self.edit_range = QLineEdit()
        self.edit_range.setPlaceholderText("e.g. 0-10:30 or 10:34-21:02")
        self.edit_range.returnPressed.connect(self.add_manual_cut)
        lbl_range = QLabel("Range:")
        form.addRow(lbl_range, self.edit_range)
        layout.addLayout(form)

        btn_layout = QHBoxLayout()
        btn_add = QPushButton("Add/Update")
        btn_add.setStyleSheet("font-weight: bold; background-color: #2e7d32; color: white;")
        btn_add.clicked.connect(self.add_manual_cut)

        btn_delete = QPushButton("Delete")
        btn_delete.setStyleSheet("background-color: #c62828; color: white;")
        btn_delete.clicked.connect(self.delete_cut)

        btn_layout.addWidget(btn_add)
        btn_layout.addWidget(btn_delete)
        layout.addLayout(btn_layout)

        btn_capture_current = QPushButton("Cut Marker from Current Time")
        btn_capture_current.setIcon(svg_icon("marker"))
        btn_capture_current.clicked.connect(self.add_cut_from_current_time)
        layout.addWidget(btn_capture_current)

        opt_layout = QHBoxLayout()
        self.chk_auto_play = QCheckBox("Auto-Play Chapters")
        self.chk_auto_play.setChecked(saved_auto_play)
        self.chk_auto_play.toggled.connect(lambda: self.save_all_cuts(record=False))
        
        self.chk_skip_cuts = QCheckBox("Skip Cuts")
        self.chk_skip_cuts.setChecked(saved_skip_cuts)
        self.chk_skip_cuts.toggled.connect(self.skip_cuts_toggled.emit)
        self.chk_skip_cuts.toggled.connect(lambda: self.save_all_cuts(record=False))
        
        opt_layout.addWidget(self.chk_auto_play)
        opt_layout.addWidget(self.chk_skip_cuts)
        layout.addLayout(opt_layout)

        lbl_hint = QLabel("<small style='color: #888888;'>Double-click/Enter: Play Cut Fullscreen<br>Click: Jump to Start | Ctrl+Click: Jump to End</small>")
        lbl_hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(lbl_hint)

        self.setWidget(content)

    def closeEvent(self, event):
        self.closed_by_user.emit()
        super().closeEvent(event)

    def _on_thumbnail_ready(self, file_path: str, ms: int, image: QImage):
        self._pending_thumbs.discard((file_path, ms))
        for idx in range(self.cut_list.count()):
            item = self.cut_list.item(idx)
            item_data = item.data(Qt.UserRole)
            if item_data and item_data.get("file_path") == file_path and item_data.get("start_ms") == ms:
                item.setIcon(QIcon(QPixmap.fromImage(image)))

    def resolve_target_file(self, file_path: str, hint_filename: str = "", prompt_if_missing: bool = True) -> str:
        extra_dirs = [os.path.dirname(self.current_filepath)] if self.current_filepath else []
        resolved = resolve_cross_platform_path(file_path, hint_filename, extra_dirs)
        
        if resolved and os.path.exists(resolved):
            fname = hint_filename or os.path.basename(resolved)
            if fname and fname not in self.video_paths:
                self.video_paths[fname] = resolved
            return resolved

        if prompt_if_missing:
            fname = hint_filename or os.path.basename(file_path)
            res, _ = QFileDialog.getOpenFileName(
                self, f"Locate Media File: {fname}", "", 
                "Media Files (*.mp4 *.avi *.mov *.mkv *.wmv *.flv *.webm *.mp3 *.wav *.flac *.aac *.ogg *.m4a *.jpg *.png);;All Files (*)"
            )
            if res and os.path.exists(res):
                resolved_name = os.path.basename(res)
                self.video_paths[resolved_name] = res
                if fname != resolved_name:
                    self.video_paths[fname] = res
                self.save_all_cuts(record=False)
                return os.path.abspath(res)

        return ""

    def record_state(self):
        self.history = self.history[:self.history_index + 1]
        self.history.append({
            "cuts_data": copy.deepcopy(self.cuts_data),
            "custom_playlist": copy.deepcopy(self.custom_playlist)
        })
        self.history_index += 1
        if len(self.history) > 100:
            self.history.pop(0)
            self.history_index -= 1

    def undo(self):
        if self.history_index > 0:
            self.history_index -= 1
            snapshot = self.history[self.history_index]
            self.cuts_data = copy.deepcopy(snapshot.get("cuts_data", {}))
            self.custom_playlist = copy.deepcopy(snapshot.get("custom_playlist", []))
            self.save_all_cuts(record=False)
            self.refresh_list()

    def redo(self):
        if self.history_index < len(self.history) - 1:
            self.history_index += 1
            snapshot = self.history[self.history_index]
            self.cuts_data = copy.deepcopy(snapshot.get("cuts_data", {}))
            self.custom_playlist = copy.deepcopy(snapshot.get("custom_playlist", []))
            self.save_all_cuts(record=False)
            self.refresh_list()

    def load_all_cuts(self):
        if os.path.exists(CUT_FILE):
            try:
                with open(CUT_FILE, "r", encoding="utf-8") as f:
                    raw_data = json.load(f)
                
                self.cuts_data = {}
                for key, items in raw_data.items():
                    if key == "__video_paths__":
                        self.video_paths = items
                        continue
                    if key in ("__auto_play__", "__skip_cuts__", "__scope_index__", "__selected_range__"):
                        continue
                    if key == "__custom_playlist__":
                        self.custom_playlist = items
                        continue
                    
                    norm_items = []
                    if isinstance(items, list):
                        for entry in items:
                            if isinstance(entry, dict):
                                norm_items.append(entry)
                            elif isinstance(entry, str):
                                s_ms, e_ms = self.extract_range_ms(entry)
                                name = ""
                                if ":" in entry and not entry.replace(":", "").replace("-", "").strip().isdigit():
                                    name = entry.split(":", 1)[0].strip()
                                norm_items.append({
                                    "name": name,
                                    "range": self.clean_range_str(entry),
                                    "start_ms": s_ms if s_ms is not None else 0,
                                    "end_ms": e_ms if e_ms is not None else 0,
                                    "file_path": self.video_paths.get(key, "")
                                })
                    self.cuts_data[key] = norm_items
            except Exception:
                self.cuts_data = {}
                self.video_paths = {}
        
        self.history = [{
            "cuts_data": copy.deepcopy(self.cuts_data),
            "custom_playlist": copy.deepcopy(self.custom_playlist)
        }]
        self.history_index = 0

    def save_all_cuts(self, record=True):
        try:
            payload = dict(self.cuts_data)
            payload["__video_paths__"] = self.video_paths
            payload["__custom_playlist__"] = self.custom_playlist
            if hasattr(self, 'chk_auto_play'):
                payload["__auto_play__"] = self.chk_auto_play.isChecked()
            if hasattr(self, 'chk_skip_cuts'):
                payload["__skip_cuts__"] = self.chk_skip_cuts.isChecked()
            if hasattr(self, 'combo_scope'):
                payload["__scope_index__"] = self.combo_scope.currentIndex()
            
            curr_item = self.cut_list.currentItem()
            if curr_item:
                curr_data = curr_item.data(Qt.UserRole)
                if curr_data and "range" in curr_data:
                    payload["__selected_range__"] = curr_data["range"]
            elif self.saved_selected_range:
                payload["__selected_range__"] = self.saved_selected_range

            with open(CUT_FILE, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=4)
        except Exception:
            pass

        if record:
            self.record_state()

    def load_video_cuts(self, filepath: str):
        self.current_filepath = filepath
        self.current_filename = os.path.basename(filepath)
        if filepath:
            self.video_paths[self.current_filename] = filepath
            self.save_all_cuts(record=False)
        self.refresh_list()

    def refresh_list(self):
        v_scroll = self.cut_list.verticalScrollBar().value()
        h_scroll = self.cut_list.horizontalScrollBar().value()
        curr_row = self.cut_list.currentRow()
        curr_data = self.cut_list.currentItem().data(Qt.UserRole) if self.cut_list.currentItem() else None

        self.cut_list.blockSignals(True)
        self.cut_list.clear()
        
        scope_idx = self.combo_scope.currentIndex()
        active_cuts = []

        def setup_item(name, r_str, fname, fpath, raw_fpath, s_ms, e_ms, idx):
            display_text = f" {name}\n {r_str} • {fname}" if (scope_idx != 0 and fname) else (f" {name}\n {r_str}" if name else f" {r_str}")
            cache_key = (fpath, s_ms)
            if cache_key in THUMB_CACHE:
                item = QListWidgetItem(QIcon(QPixmap.fromImage(THUMB_CACHE[cache_key])), display_text)
            else:
                item = QListWidgetItem(display_text)
                if fpath and os.path.exists(fpath) and cache_key not in self._pending_thumbs:
                    self._pending_thumbs.add(cache_key)
                    task = ThumbnailTask(fpath, s_ms, self.thumb_signals)
                    self.thread_pool.start(task)

            item.setData(Qt.UserRole, {
                "filename": fname,
                "file_path": fpath,
                "raw_path": raw_fpath,
                "start_ms": s_ms,
                "end_ms": e_ms,
                "name": name,
                "range": r_str,
                "index": idx
            })
            self.cut_list.addItem(item)

        if scope_idx == 2:
            for idx, cut in enumerate(self.custom_playlist):
                s_ms = cut.get("start_ms", 0)
                e_ms = cut.get("end_ms", 0)
                raw_fpath = cut.get("file_path", "")
                fname = os.path.basename(raw_fpath) if raw_fpath else "Unknown"
                fpath = self.resolve_target_file(raw_fpath, fname, prompt_if_missing=False) or raw_fpath
                name = cut.get("name") or f"Cut {idx + 1}"
                r_str = cut.get("range", f"{self.ms_to_time(s_ms)}-{self.ms_to_time(e_ms)}")
                setup_item(name, r_str, fname, fpath, raw_fpath, s_ms, e_ms, idx)
                if self.current_filepath and fpath and os.path.abspath(fpath) == os.path.abspath(self.current_filepath) and s_ms < e_ms:
                    active_cuts.append((s_ms, e_ms))

        elif scope_idx == 1:
            for fname, items in self.cuts_data.items():
                raw_fpath = self.video_paths.get(fname, "")
                fpath = self.resolve_target_file(raw_fpath, fname, prompt_if_missing=False) or raw_fpath
                for idx, cut in enumerate(items):
                    s_ms = cut.get("start_ms", 0)
                    e_ms = cut.get("end_ms", 0)
                    name = cut.get("name") or f"Chapter {idx + 1}"
                    r_str = cut.get("range", f"{self.ms_to_time(s_ms)}-{self.ms_to_time(e_ms)}")
                    setup_item(name, r_str, fname, fpath, raw_fpath, s_ms, e_ms, idx)
        else:
            if self.current_filename and self.current_filename in self.cuts_data:
                items = self.cuts_data[self.current_filename]
                fpath = self.current_filepath
                for idx, cut in enumerate(items):
                    s_ms = cut.get("start_ms", 0)
                    e_ms = cut.get("end_ms", 0)
                    if s_ms < e_ms:
                        active_cuts.append((s_ms, e_ms))
                    name = cut.get("name")
                    r_str = cut.get("range", f"{self.ms_to_time(s_ms)}-{self.ms_to_time(e_ms)}")
                    setup_item(name, r_str, self.current_filename, fpath, cut.get("file_path", fpath), s_ms, e_ms, idx)

        restored = False
        target_range = curr_data.get("range") if curr_data else self.saved_selected_range
        if target_range:
            for idx in range(self.cut_list.count()):
                it = self.cut_list.item(idx)
                it_d = it.data(Qt.UserRole)
                if it_d and it_d.get("range") == target_range:
                    self.cut_list.setCurrentRow(idx)
                    restored = True
                    break
        if not restored and 0 <= curr_row < self.cut_list.count():
            self.cut_list.setCurrentRow(curr_row)

        self.cut_list.verticalScrollBar().setValue(v_scroll)
        self.cut_list.horizontalScrollBar().setValue(h_scroll)
        self.cut_list.blockSignals(False)

        self.cuts_updated.emit(active_cuts)

    def save_playlist(self):
        count = self.cut_list.count()
        if count == 0:
            QMessageBox.information(self, "Empty List", "There are no cuts in the current view to save.")
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Cut Playlist", "", "Cut Playlist JSON (*.cutlist.json *.json)"
        )
        if not file_path:
            return

        if not file_path.endswith(".json"):
            file_path += ".cutlist.json"

        playlist_items = []
        for idx in range(count):
            data = self.cut_list.item(idx).data(Qt.UserRole)
            if data:
                playlist_items.append({
                    "name": data.get("name", ""),
                    "range": data.get("range", ""),
                    "start_ms": data.get("start_ms", 0),
                    "end_ms": data.get("end_ms", 0),
                    "file_path": data.get("file_path", "")
                })

        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump({
                    "type": "cut_playlist",
                    "items": playlist_items
                }, f, indent=4)
            QMessageBox.information(self, "Playlist Saved", f"Successfully saved {len(playlist_items)} cut chapters.")
        except Exception as e:
            QMessageBox.warning(self, "Save Error", f"Could not save playlist:\n{e}")

    def load_playlist(self, file_path: str = None):
        if not file_path:
            file_path, _ = QFileDialog.getOpenFileName(
                self, "Load Cut Playlist", "", "Cut Playlist JSON (*.cutlist.json *.json);;All Files (*)"
            )
        if not file_path or not os.path.exists(file_path):
            return

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                payload = json.load(f)

            if isinstance(payload, dict) and "items" in payload:
                items = payload["items"]
            elif isinstance(payload, list):
                items = payload
            else:
                QMessageBox.warning(self, "Invalid Format", "Selected file is not a valid cut playlist.")
                return

            self.custom_playlist = []
            for entry in items:
                if isinstance(entry, dict):
                    self.custom_playlist.append({
                        "name": entry.get("name", ""),
                        "range": entry.get("range", ""),
                        "start_ms": entry.get("start_ms", 0),
                        "end_ms": entry.get("end_ms", 0),
                        "file_path": entry.get("file_path", "")
                    })

            self.save_all_cuts(record=True)
            self.combo_scope.setCurrentIndex(2)
            self.refresh_list()
        except Exception as e:
            QMessageBox.warning(self, "Load Error", f"Failed to load cut playlist:\n{e}")

    def play_relative_chapter(self, delta: int, enter_fullscreen: bool = None) -> bool:
        count = self.cut_list.count()
        if count == 0:
            return False

        curr_row = self.cut_list.currentRow()
        if curr_row == -1:
            curr_row = 0 if delta > 0 else count - 1
        else:
            curr_row += delta

        loop_enabled = True
        if self.parent_window and hasattr(self.parent_window, 'slideshow_dock'):
            loop_enabled = self.parent_window.slideshow_dock.chk_loop.isChecked()

        if loop_enabled:
            next_row = curr_row % count
        else:
            if curr_row < 0 or curr_row >= count:
                return False
            next_row = curr_row

        self.cut_list.setCurrentRow(next_row)
        item = self.cut_list.item(next_row)
        if item:
            item_data = item.data(Qt.UserRole)
            if item_data:
                s_ms = item_data.get("start_ms", 0)
                e_ms = item_data.get("end_ms", 0)
                name = item_data.get("name", "")
                raw_path = item_data.get("file_path", self.current_filepath)
                fname = item_data.get("filename", "")
                resolved_path = self.resolve_target_file(raw_path, fname, prompt_if_missing=True)
                
                if resolved_path and s_ms < e_ms:
                    is_fs = self.parent_window.isFullScreen() if self.parent_window else False
                    fs_flag = is_fs if enter_fullscreen is None else enter_fullscreen
                    self.play_cut_isolated_requested.emit(resolved_path, s_ms, e_ms, name, fs_flag)
                    return True
        return False

    def on_rows_reordered(self, parent, start, end, destination, row):
        scope_idx = self.combo_scope.currentIndex()
        if scope_idx == 1:
            return

        reordered = []
        for i in range(self.cut_list.count()):
            item_data = self.cut_list.item(i).data(Qt.UserRole)
            if item_data:
                reordered.append({
                    "name": item_data.get("name", ""),
                    "range": item_data.get("range", ""),
                    "start_ms": item_data.get("start_ms", 0),
                    "end_ms": item_data.get("end_ms", 0),
                    "file_path": item_data.get("file_path", self.current_filepath)
                })
        
        if scope_idx == 2:
            self.custom_playlist = reordered
        else:
            if not self.current_filename:
                return
            self.cuts_data[self.current_filename] = reordered

        self.save_all_cuts(record=True)
        active_cuts = [(c["start_ms"], c["end_ms"]) for c in reordered if c["start_ms"] < c["end_ms"] and c["file_path"] == self.current_filepath]
        self.cuts_updated.emit(active_cuts)

    def extract_range_ms(self, text: str):
        match = re.search(r'([0-9:]+)\s*-\s*([0-9:]+)', text)
        if match:
            s_ms = self.parse_time_token(match.group(1))
            e_ms = self.parse_time_token(match.group(2))
            return s_ms, e_ms
        return None, None

    def clean_range_str(self, text: str) -> str:
        match = re.search(r'([0-9:]+)\s*-\s*([0-9:]+)', text)
        return f"{match.group(1)}-{match.group(2)}" if match else text

    def add_cut(self, start_ms: int, end_ms: int, name: str = ""):
        if not self.current_filepath:
            return

        if start_ms > end_ms:
            start_ms, end_ms = end_ms, start_ms

        start_str = self.ms_to_time(start_ms)
        end_str = self.ms_to_time(end_ms)
        range_str = f"{start_str}-{end_str}"
        
        if self.combo_scope.currentIndex() == 2:
            self.custom_playlist.append({
                "name": name,
                "range": range_str,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "file_path": self.current_filepath
            })
        else:
            if self.current_filename not in self.cuts_data:
                self.cuts_data[self.current_filename] = []

            existing = False
            for cut in self.cuts_data[self.current_filename]:
                if cut.get("range") == range_str:
                    cut["name"] = name
                    cut["start_ms"] = start_ms
                    cut["end_ms"] = end_ms
                    cut["file_path"] = self.current_filepath
                    existing = True
                    break

            if not existing:
                self.cuts_data[self.current_filename].append({
                    "name": name,
                    "range": range_str,
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "file_path": self.current_filepath
                })

        self.save_all_cuts(record=True)
        self.refresh_list()
        self.edit_name.clear()
        self.edit_range.setText(range_str)

    def add_manual_cut(self):
        if not self.current_filepath:
            QMessageBox.warning(self, "No Video", "Please load a video first to add cut markers.")
            return

        range_text = self.edit_range.text().strip().strip("()")
        name_text = self.edit_name.text().strip()

        if not range_text:
            if self.parent_window and hasattr(self.parent_window, "engine"):
                curr = self.parent_window.engine.get_position()
                self.add_cut(curr, curr + 5000, name=name_text)
            return

        if "-" in range_text:
            s_str, e_str = range_text.split("-", 1)
            s_ms = self.parse_time_token(s_str)
            e_ms = self.parse_time_token(e_str)
        else:
            target_ms = self.parse_time_token(range_text)
            if self.parent_window and hasattr(self.parent_window, "engine"):
                curr = self.parent_window.engine.get_position()
                if curr < target_ms:
                    s_ms, e_ms = curr, target_ms
                else:
                    s_ms, e_ms = 0, target_ms
            else:
                s_ms, e_ms = 0, target_ms

        if s_ms >= e_ms:
            e_ms = s_ms + 5000

        self.add_cut(s_ms, e_ms, name=name_text)

    def add_cut_from_current_time(self):
        if self.parent_window and hasattr(self.parent_window, "toggle_cut"):
            self.parent_window.toggle_cut()

    def delete_cut(self):
        item = self.cut_list.currentItem()
        if not item:
            return

        item_data = item.data(Qt.UserRole)
        if not item_data:
            return

        target_file = item_data.get("filename", self.current_filename)
        target_range = item_data.get("range", "")
        target_path = item_data.get("file_path", "")

        if self.combo_scope.currentIndex() == 2:
            self.custom_playlist = [
                c for c in self.custom_playlist
                if not (c.get("range") == target_range
                        and c.get("file_path") in (target_path, item_data.get("raw_path")))
            ]
        else:
            if target_file in self.cuts_data:
                self.cuts_data[target_file] = [
                    c for c in self.cuts_data[target_file] if c.get("range") != target_range
                ]

        self.save_all_cuts(record=True)
        self.refresh_list()

    def on_item_clicked(self, item):
        item_data = item.data(Qt.UserRole)
        if not item_data:
            return

        s_ms = item_data.get("start_ms", 0)
        e_ms = item_data.get("end_ms", 0)
        name = item_data.get("name", "")
        range_str = item_data.get("range", "")
        raw_path = item_data.get("file_path", "")
        fname = item_data.get("filename", "")

        self.saved_selected_range = range_str
        self.save_all_cuts(record=False)

        resolved_path = self.resolve_target_file(raw_path, fname, prompt_if_missing=True)
        if not resolved_path:
            return

        self.edit_name.setText(name)
        self.edit_range.setText(range_str)

        modifiers = QApplication.keyboardModifiers()
        target_time = e_ms if (modifiers & Qt.ControlModifier) else s_ms

        if not self.current_filepath or os.path.abspath(resolved_path) != os.path.abspath(self.current_filepath):
            self.play_chapter_requested.emit(resolved_path, target_time)
        else:
            self.seek_requested.emit(target_time)

    def play_selected_cut(self, enter_fullscreen: bool = True):
        item = self.cut_list.currentItem()
        if not item:
            if self.cut_list.count() > 0:
                item = self.cut_list.item(0)
                self.cut_list.setCurrentItem(item)
            else:
                return

        item_data = item.data(Qt.UserRole)
        if not item_data:
            return

        s_ms = item_data.get("start_ms", 0)
        e_ms = item_data.get("end_ms", 0)
        name = item_data.get("name", "")
        raw_path = item_data.get("file_path", self.current_filepath)
        fname = item_data.get("filename", "")

        resolved_path = self.resolve_target_file(raw_path, fname, prompt_if_missing=True)
        if not resolved_path:
            return

        if s_ms < e_ms:
            self.play_cut_isolated_requested.emit(resolved_path, s_ms, e_ms, name, enter_fullscreen)

    def show_context_menu(self, pos):
        item = self.cut_list.itemAt(pos)
        if not item:
            return

        menu = QMenu(self)
        action_play_fs = menu.addAction(svg_icon("play"), "Play Cut (Fullscreen)")
        action_play_fs.triggered.connect(lambda: self.play_selected_cut(enter_fullscreen=True))
        
        action_play_win = menu.addAction(svg_icon("play"), "Play Cut (Windowed)")
        action_play_win.triggered.connect(lambda: self.play_selected_cut(enter_fullscreen=False))
        
        menu.addSeparator()
        action_delete = menu.addAction(svg_icon("clear"), "Delete Cut")
        action_delete.triggered.connect(self.delete_cut)
        menu.exec(self.cut_list.mapToGlobal(pos))

    @classmethod
    def parse_time_token(cls, token: str) -> int:
        cleaned = token.strip().strip("()")
        if not cleaned:
            return 0
        parts = cleaned.split(':')
        try:
            if len(parts) == 3:
                return int(parts[0]) * 3600000 + int(parts[1]) * 60000 + int(float(parts[2]) * 1000)
            elif len(parts) == 2:
                return int(parts[0]) * 60000 + int(float(parts[1]) * 1000)
            elif len(parts) == 1:
                return int(float(parts[0]) * 1000)
        except Exception:
            return 0
        return 0

    @staticmethod
    def ms_to_time(ms: int) -> str:
        s = (ms // 1000) % 60
        m = (ms // 60000) % 60
        h = (ms // 3600000) % 24
        return f"{h:02}:{m:02}:{s:02}" if h > 0 else f"{m:02}:{s:02}"
