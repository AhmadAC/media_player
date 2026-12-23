# slideshow_window.py
"""Fullscreen slideshow playback window."""
import json
import os
import sys
import time
from datetime import datetime

from PySide6.QtWidgets import (QApplication, QWidget, QFileDialog,
                               QStackedLayout, QVBoxLayout, QMenu, QInputDialog,
                               QHBoxLayout, QLabel, QSlider, QWidgetAction)
from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QPalette, QColor, QAction, QCursor, QGuiApplication
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput

from custom_controls import BottomControls
from h264_player import HybridPlayer
from image_loader import IMAGE_EXTENSIONS, dialog_patterns
from image_view import ImageView
from slideshow_common import HISTORY_FILE, VIDEO_EXTENSIONS, get_play_icon
from svg_icons import svg_icon

# Shared with the main player, so both use the same saved volume
PLAYER_CONFIG_FILE = os.path.join(os.path.dirname(HISTORY_FILE), "player_config.json")
AUTO_HIDE_TIMEOUT_MS = 2000


class PlayerWindow(QWidget):
    def __init__(self, video_files, image_files, image_interval, loop_enabled, mute_enabled, parent_gui,
                 music_files=None, loop_music_single=False, loop_music_seq=True, target_screen=None,
                 start_file=None, playlist=None):
        super().__init__()
        self.parent_gui = parent_gui
        self.setAcceptDrops(True)

        if playlist:
            self.playlist = [os.path.abspath(p) for p in playlist if os.path.exists(p)]
        else:
            self.playlist = [os.path.abspath(p) for p in (video_files + image_files) if os.path.exists(p)]

        self.video_files = [f for f in self.playlist if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS]
        self.image_files = [f for f in self.playlist if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS]

        self.image_interval = image_interval * 1000
        self.loop_enabled = loop_enabled
        self.mute_enabled = mute_enabled
        self.current_speed = 1.0
        self.controls_enabled = True
        self.auto_hide_controls = True
        self.cursor_hidden = False
        self._last_global_mouse_pos = QCursor.pos()
        self._startup_grace_until = time.monotonic() + 0.5
        self._menu_close_grace_until = 0.0

        # Volume (0-100) comes from the main player, or from its saved settings
        self.main_controls = getattr(parent_gui, "controls", None)
        self.volume = self.load_volume()
        self.last_volume = self.volume or getattr(self.main_controls, "last_volume", 100)
        self.volume_edited = False

        # The main player also passes mute_enabled=True when its slider is at 0.
        # Volume 0 already covers that, so only the checkbox should mute here.
        dock = getattr(parent_gui, "slideshow_dock", None)
        if self.volume == 0 and hasattr(dock, "chk_mute_playlist"):
            self.mute_enabled = dock.chk_mute_playlist.isChecked()

        self.music_files = [m for m in (music_files or []) if os.path.exists(m)]
        self.loop_music_single = loop_music_single
        self.loop_music_seq = loop_music_seq
        self.current_music_index = 0

        self.current_playlist_index = 0
        if start_file:
            abs_start = os.path.abspath(start_file)
            for idx, p in enumerate(self.playlist):
                if os.path.abspath(p) == abs_start:
                    self.current_playlist_index = idx
                    break

        self.setWindowTitle("Media Player - Slideshow")

        icon = get_play_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)

        palette = self.palette()
        palette.setColor(QPalette.Window, QColor(0, 0, 0))
        palette.setColor(QPalette.WindowText, QColor(255, 255, 255))
        self.setPalette(palette)
        self.setAutoFillBackground(True)

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        self.root_layout.setSpacing(0)

        self.media_host = QWidget(self)
        self.media_host.setStyleSheet("background-color: #000000;")
        self.layout = QStackedLayout(self.media_host)
        self.layout.setStackingMode(QStackedLayout.StackOne)
        self.layout.setContentsMargins(0, 0, 0, 0)

        self.player = HybridPlayer()  # H.264 and AV1 are decoded internally
        self.video_widget = self.player.video_widget
        self.audio_output = QAudioOutput()

        self.player.setAudioOutput(self.audio_output)

        self.music_player = QMediaPlayer()
        self.music_audio = QAudioOutput()
        self.music_player.setAudioOutput(self.music_audio)
        self.music_player.mediaStatusChanged.connect(self.handle_music_status)
        self.music_player.errorOccurred.connect(lambda err, msg="": sys.stdout.write(f"Music error: {err} {msg}\n") if sys.stdout else None)

        self.update_mute_state()

        # Follow the main window's slider if it is changed during the slideshow
        if self.main_controls:
            self.main_controls.volume_changed.connect(self.set_volume)

        self.player.positionChanged.connect(self.on_player_position_changed)
        self.player.durationChanged.connect(self.on_player_duration_changed)
        self.player.mediaStatusChanged.connect(self.handle_media_status)
        self.player.errorOccurred.connect(self.handle_player_error)

        self.image_label = ImageView()
        self.image_label.setStyleSheet("background-color: black; color: white;")

        self.image_timer = QTimer()
        self.image_timer.timeout.connect(self.next_media)

        self.layout.addWidget(self.video_widget)
        self.layout.addWidget(self.image_label)
        self.root_layout.addWidget(self.media_host, stretch=1)

        # Floating overlay controls (child of media_host, outside layouts so video never resizes)
        self.controls = BottomControls()
        self.controls.cut_btn.hide()
        self.controls.set_fullscreen_state(True)
        self.controls.set_volume_silently(self.volume)
        self.controls.play_pause_requested.connect(self.toggle_play_pause)
        self.controls.prev_requested.connect(self.previous_media)
        self.controls.next_requested.connect(self.next_media)
        self.controls.seek_requested.connect(self.seek_to)
        self.controls.seek_relative_requested.connect(self.seek_relative)
        self.controls.speed_changed.connect(self.set_speed)
        self.controls.volume_changed.connect(self.change_volume_from_menu)
        self.controls.fullscreen_requested.connect(self.close_player)
        self.controls.slider_interaction.connect(self.on_slider_interaction)

        self.controls_wrapper = QWidget(self.media_host)
        self.controls_wrapper.setAttribute(Qt.WA_NoSystemBackground, True)
        self.controls_wrapper.setStyleSheet("background: transparent; border: none;")
        cw_layout = QVBoxLayout(self.controls_wrapper)
        cw_layout.setContentsMargins(0, 0, 0, 0)
        cw_layout.addWidget(self.controls)
        self.controls_wrapper.hide()

        self.idle_timer = QTimer(self)
        self.idle_timer.setSingleShot(True)
        self.idle_timer.timeout.connect(self.hide_controls)

        for w in (
            self, self.media_host, self.video_widget,
            self.player.qt_widget, self.player.h264_widget,
            self.image_label, self.controls_wrapper, self.controls,
        ):
            w.setMouseTracking(True)

        app = QApplication.instance()
        if app:
            app.installEventFilter(self)

        self.is_playing_video = False

        if target_screen:
            self.move_to_screen(target_screen)
        else:
            self.showFullScreen()

        self._last_global_mouse_pos = QCursor.pos()
        self._startup_grace_until = time.monotonic() + 0.5
        self.position_floating_controls()

        if self.music_files:
            self.play_current_music()

        if self.playlist:
            self.play_media_at_index(self.current_playlist_index)
        else:
            self.close_player()

    def position_floating_controls(self):
        host_w = self.media_host.width()
        host_h = self.media_host.height()
        if host_w <= 0 or host_h <= 0:
            return
        margin_x = 16
        margin_bottom = 18
        max_w = max(200, host_w - margin_x * 2)
        preferred_w = max(780, int(host_w * 0.88))
        panel_w = min(max_w, preferred_w)
        panel_h = max(78, self.controls.sizeHint().height())
        x = (host_w - panel_w) // 2
        y = max(8, host_h - panel_h - margin_bottom)
        self.controls_wrapper.setGeometry(x, y, panel_w, panel_h)
        if self.controls_wrapper.isVisible():
            self.controls_wrapper.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.position_floating_controls()

    def showEvent(self, event):
        super().showEvent(event)
        self.position_floating_controls()

    def is_ui_interaction_active(self) -> bool:
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return True
        if self.controls.slider.isSliderDown() or self.controls.vol_slider.isSliderDown():
            return True
        return False

    def show_controls(self, timeout_ms: int = AUTO_HIDE_TIMEOUT_MS):
        if self.cursor_hidden:
            self.setCursor(Qt.ArrowCursor)
            self.cursor_hidden = False
        if not self.controls_enabled:
            return
        self.position_floating_controls()
        if not self.controls_wrapper.isVisible():
            self.controls_wrapper.show()
        self.controls_wrapper.raise_()
        if self.auto_hide_controls:
            self.idle_timer.start(timeout_ms)
        else:
            self.idle_timer.stop()

    def hide_controls(self, force: bool = False):
        if not self.isVisible():
            return
        if not force:
            if not self.auto_hide_controls:
                return
            if self.is_ui_interaction_active():
                self.idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
                return
        if self.controls_wrapper.isVisible():
            self.controls_wrapper.hide()
        if (self.auto_hide_controls or not self.controls_enabled) and not self.cursor_hidden and QApplication.activePopupWidget() is None:
            self.setCursor(Qt.BlankCursor)
            self.cursor_hidden = True

    def toggle_controls_visibility(self, checked: bool = None):
        if checked is None:
            checked = not self.controls_wrapper.isVisible()
        self.controls_enabled = bool(checked)
        if self.controls_enabled:
            self.show_controls(timeout_ms=AUTO_HIDE_TIMEOUT_MS)
        else:
            self.idle_timer.stop()
            self.hide_controls(force=True)

    def toggle_auto_hide_controls(self, checked: bool):
        self.auto_hide_controls = bool(checked)
        if self.auto_hide_controls:
            if self.controls_wrapper.isVisible():
                self.idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
        else:
            self.idle_timer.stop()
            if self.cursor_hidden:
                self.setCursor(Qt.ArrowCursor)
                self.cursor_hidden = False
            self.controls_enabled = True
            self.position_floating_controls()
            if not self.controls_wrapper.isVisible():
                self.controls_wrapper.show()
            self.controls_wrapper.raise_()

    def on_slider_interaction(self, pressed: bool):
        if pressed:
            self.idle_timer.stop()
        elif self.auto_hide_controls and self.controls_enabled:
            self.idle_timer.start(AUTO_HIDE_TIMEOUT_MS)

    def eventFilter(self, obj, event):
        if not self.isVisible() or not isinstance(obj, QWidget):
            return super().eventFilter(obj, event)

        etype = event.type()
        if obj is self.media_host and etype == QEvent.Resize:
            self.position_floating_controls()

        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return super().eventFilter(obj, event)
        if not (obj is self or self.isAncestorOf(obj)):
            return super().eventFilter(obj, event)

        now = time.monotonic()
        if now < self._menu_close_grace_until:
            return super().eventFilter(obj, event)

        if etype in (QEvent.TouchBegin, QEvent.TouchUpdate):
            self.show_controls(timeout_ms=AUTO_HIDE_TIMEOUT_MS)
        elif etype == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.show_controls(timeout_ms=AUTO_HIDE_TIMEOUT_MS)
        elif etype == QEvent.MouseMove:
            if now >= self._startup_grace_until:
                pos = QCursor.pos()
                if pos != self._last_global_mouse_pos:
                    self._last_global_mouse_pos = pos
                    self.show_controls(timeout_ms=AUTO_HIDE_TIMEOUT_MS)

        return super().eventFilter(obj, event)

    def on_player_position_changed(self, pos: int):
        if self.is_playing_video:
            self.controls.update_times(pos)

    def on_player_duration_changed(self, dur: int):
        if self.is_playing_video:
            self.controls.update_times(self.player.position(), dur)

    def seek_to(self, ms: int):
        if not self.is_playing_video:
            return
        dur = self.player.duration()
        target = max(0, int(ms))
        if dur > 0:
            target = min(dur, target)
        self.player.setPosition(target)
        self.controls.update_times(target, dur if dur > 0 else None)

    def seek_relative(self, delta_ms: int):
        if not self.is_playing_video:
            return
        self.seek_to(self.player.position() + delta_ms)

    def set_speed(self, speed: float):
        self.current_speed = speed
        self.player.setPlaybackRate(speed)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = []
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if os.path.isdir(path):
                for r, _, fs in os.walk(path):
                    for f in fs:
                        paths.append(os.path.join(r, f))
            elif os.path.isfile(path):
                paths.append(path)
        if paths:
            self.load_new_media(paths[0], new_queue=paths)

    def load_new_media(self, target_file: str, new_queue: list = None):
        if not target_file or not os.path.exists(target_file):
            return

        abs_target = os.path.abspath(target_file)

        if new_queue:
            valid = []
            for p in new_queue:
                ext = os.path.splitext(p)[1].lower()
                if ext in VIDEO_EXTENSIONS or ext in IMAGE_EXTENSIONS:
                    valid.append(os.path.abspath(p))
            if valid:
                self.playlist = valid
                self.video_files = [f for f in self.playlist if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS]
                self.image_files = [f for f in self.playlist if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS]

        found_idx = -1
        for idx, p in enumerate(self.playlist):
            if os.path.abspath(p) == abs_target:
                found_idx = idx
                break

        if found_idx == -1:
            self.playlist.insert(0, abs_target)
            ext = os.path.splitext(abs_target)[1].lower()
            if ext in VIDEO_EXTENSIONS:
                self.video_files.insert(0, abs_target)
            else:
                self.image_files.insert(0, abs_target)
            self.current_playlist_index = 0
        else:
            self.current_playlist_index = found_idx

        self.play_media_at_index(self.current_playlist_index)

    def play_media_at_index(self, index: int):
        if not self.playlist:
            self.close_player()
            return

        if index < 0 or index >= len(self.playlist):
            if self.loop_enabled and self.playlist:
                self.current_playlist_index = 0
                index = 0
            else:
                self.close_player()
                return

        self.current_playlist_index = index
        file_path = self.playlist[index]
        self.log_history(file_path)

        name = os.path.basename(file_path)
        if len(name) > 40:
            name = name[:37] + "..."
        self.controls.info_label.setText(f"{index + 1} / {len(self.playlist)} • {name}")

        ext = os.path.splitext(file_path)[1].lower()
        if ext in VIDEO_EXTENSIONS:
            self.image_timer.stop()
            self.image_label.clear()
            self.is_playing_video = True
            self.layout.setCurrentWidget(self.video_widget)
            self.controls.slider.setEnabled(True)
            self.controls.seek_back_btn.setEnabled(True)
            self.controls.seek_fwd_btn.setEnabled(True)
            self.controls.update_times(0, 0)
            self.controls.play_btn.setIcon(svg_icon("pause"))
            self.update_mute_state()
            self.player.setSource(QUrl.fromLocalFile(file_path))
            self.player.setPlaybackRate(self.current_speed)
            self.player.play()
        elif ext in IMAGE_EXTENSIONS:
            self.player.stop()
            self.is_playing_video = False
            self.layout.setCurrentWidget(self.image_label)
            self.controls.slider.setEnabled(False)
            self.controls.seek_back_btn.setEnabled(False)
            self.controls.seek_fwd_btn.setEnabled(False)
            self.controls.update_times(0, 0)
            self.controls.play_btn.setIcon(svg_icon("pause"))
            self.show_image_file(file_path)
            self.image_timer.start(self.image_label.hold_ms(self.image_interval))
        else:
            self.next_media()

        if self.controls_wrapper.isVisible():
            self.controls_wrapper.raise_()

    def show_image_file(self, file_path: str = None):
        if not file_path:
            if 0 <= self.current_playlist_index < len(self.playlist):
                file_path = self.playlist[self.current_playlist_index]
            else:
                return

        error = self.image_label.show_file(file_path)
        if error:
            if sys.stdout:
                sys.stdout.write(f"Failed to load image: {file_path}: {error}\n")
            # Show the reason and let the image timer advance, which avoids
            # endless recursion when every file in a looping playlist fails.
            self.image_label.setText(f"Cannot display {os.path.basename(file_path)}\n\n{error}")

    def handle_player_error(self, error=None, error_string=""):
        err_msg = error_string or self.player.errorString()
        if sys.stdout:
            sys.stdout.write(f"Error playing video: {err_msg}\n")
        self.next_media()

    def move_to_screen(self, target_screen):
        if not target_screen:
            return

        primary = QGuiApplication.primaryScreen()
        is_moving_to_external = (target_screen != primary)

        self.showNormal()
        QApplication.processEvents()

        if self.windowHandle():
            self.windowHandle().setScreen(target_screen)
        self.setScreen(target_screen)

        geo = target_screen.geometry()
        self.move(geo.topLeft())
        self.setGeometry(geo)

        self.showFullScreen()
        QApplication.processEvents()
        self.position_floating_controls()

        if is_moving_to_external and self.parent_gui:
            self.show_main_app_window()

    def show_main_app_window(self):
        if not self.parent_gui:
            return
        primary = QGuiApplication.primaryScreen()
        if primary and hasattr(self.parent_gui, 'setScreen'):
            self.parent_gui.setScreen(primary)
            if hasattr(self.parent_gui, 'windowHandle') and self.parent_gui.windowHandle():
                self.parent_gui.windowHandle().setScreen(primary)
        if hasattr(self.parent_gui, 'show_from_slideshow'):
            self.parent_gui.show_from_slideshow()
        else:
            self.parent_gui.show()
            self.parent_gui.raise_()
            self.parent_gui.activateWindow()

    def toggle_screen_display(self):
        screens = QApplication.screens()
        if len(screens) <= 1:
            return
        curr_screen = self.screen() or QGuiApplication.primaryScreen()
        try:
            curr_idx = screens.index(curr_screen)
            next_idx = (curr_idx + 1) % len(screens)
            self.move_to_screen(screens[next_idx])
        except (ValueError, IndexError):
            self.move_to_screen(screens[1])

    def play_current_music(self):
        if not self.music_files:
            return
        if 0 <= self.current_music_index < len(self.music_files):
            track_path = self.music_files[self.current_music_index]
            self.music_player.setSource(QUrl.fromLocalFile(track_path))
            self.music_player.play()

    def handle_music_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            if self.loop_music_single:
                self.music_player.setPosition(0)
                self.music_player.play()
            else:
                next_music_idx = self.current_music_index + 1
                if next_music_idx < len(self.music_files):
                    self.current_music_index = next_music_idx
                    self.play_current_music()
                elif self.loop_music_seq and self.music_files:
                    self.current_music_index = 0
                    self.play_current_music()
                else:
                    self.music_player.stop()

    def log_history(self, file_path):
        try:
            full_path = os.path.abspath(file_path)
            filename = os.path.basename(file_path)
            now = datetime.now()
            entry = {
                "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M:%S"),
                "root_filename": filename,
                "file_path": full_path
            }

            history_data = []
            if os.path.exists(HISTORY_FILE):
                try:
                    with open(HISTORY_FILE, 'r', encoding='utf-8') as f:
                        history_data = json.load(f)
                        if not isinstance(history_data, list):
                            history_data = []
                except (json.JSONDecodeError, ValueError):
                    history_data = []

            history_data.append(entry)
            with open(HISTORY_FILE, 'w', encoding='utf-8') as f:
                json.dump(history_data, f, indent=4)

        except Exception as e:
            if sys.stdout:
                sys.stdout.write(f"Error logging history: {e}\n")

    def contextMenuEvent(self, event):
        if self.cursor_hidden:
            self.setCursor(Qt.ArrowCursor)
            self.cursor_hidden = False
        self.idle_timer.stop()

        menu = QMenu(self)

        action_open_file = QAction(svg_icon("file"), "Load Media File...", self)
        action_open_file.triggered.connect(self.prompt_open_file)
        menu.addAction(action_open_file)

        action_open_folder = QAction(svg_icon("folder"), "Load Media Folder...", self)
        action_open_folder.triggered.connect(self.prompt_open_folder)
        menu.addAction(action_open_folder)

        menu.addSeparator()

        screens = QApplication.screens()
        primary = QGuiApplication.primaryScreen()
        curr_screen = self.screen() or primary

        if len(screens) > 1:
            external_screen = None
            for s in screens:
                if s != primary:
                    external_screen = s
                    break

            if curr_screen == primary and external_screen:
                ext_name = external_screen.name() or "External Display"
                action_ext = QAction(svg_icon("external"), f"Show on External Screen ({ext_name})", self)
                action_ext.triggered.connect(lambda: self.move_to_screen(external_screen))
                menu.addAction(action_ext)
            elif curr_screen != primary and primary:
                action_main = QAction(svg_icon("laptop"), "Move Back to Main Screen", self)
                action_main.triggered.connect(lambda: self.move_to_screen(primary))
                menu.addAction(action_main)

            screen_menu = menu.addMenu("Select Display / Screen")
            screen_menu.setIcon(svg_icon("screens"))
            for idx, s in enumerate(screens, 1):
                geo = s.geometry()
                is_pri = (s == primary)
                tag = " [Main Screen]" if is_pri else " [External]"
                title = f"Screen {idx}: {s.name()} ({geo.width()}x{geo.height()}){tag}"
                s_action = QAction(title, self)
                s_action.setCheckable(True)
                s_action.setChecked(s == curr_screen)
                s_action.triggered.connect(lambda checked, target=s: self.move_to_screen(target))
                screen_menu.addAction(s_action)
        else:
            action_ext = QAction(svg_icon("external"), "Show on External Screen (No external display found)", self)
            action_ext.setEnabled(False)
            menu.addAction(action_ext)

        menu.addSeparator()

        if self.parent_gui:
            if self.parent_gui.isVisible():
                action_toggle_parent = QAction("Hide Main Control Window", self)
                action_toggle_parent.triggered.connect(self.parent_gui.hide)
            else:
                action_toggle_parent = QAction(svg_icon("window"), "Show Main Window on Main Screen", self)
                action_toggle_parent.triggered.connect(self.show_main_app_window)
            menu.addAction(action_toggle_parent)
            menu.addSeparator()

        action_show_controls = QAction("Show Media Controls", self)
        action_show_controls.setCheckable(True)
        action_show_controls.setChecked(self.controls_wrapper.isVisible())
        action_show_controls.triggered.connect(self.toggle_controls_visibility)
        menu.addAction(action_show_controls)

        action_auto_hide = QAction("Auto-hide Media Controls", self)
        action_auto_hide.setCheckable(True)
        action_auto_hide.setChecked(self.auto_hide_controls)
        action_auto_hide.triggered.connect(self.toggle_auto_hide_controls)
        menu.addAction(action_auto_hide)

        menu.addSeparator()

        self.add_volume_slider(menu)

        mute_text = "Unmute Playlist" if self.mute_enabled else "Mute Playlist"
        action_mute = QAction(mute_text, self)
        action_mute.triggered.connect(self.toggle_mute)
        menu.addAction(action_mute)

        action_time = QAction("Adjust Slideshow Time", self)
        action_time.triggered.connect(self.adjust_slideshow_time)
        menu.addAction(action_time)

        menu.addSeparator()

        action_exit = QAction("Exit Slideshow (Esc)", self)
        action_exit.triggered.connect(self.close_player)
        menu.addAction(action_exit)

        menu.exec(event.globalPos())

        self._last_global_mouse_pos = QCursor.pos()
        self._menu_close_grace_until = time.monotonic() + 0.3
        if self.auto_hide_controls and self.controls_enabled and self.controls_wrapper.isVisible():
            self.idle_timer.start(AUTO_HIDE_TIMEOUT_MS)

    def prompt_open_file(self):
        curr_dir = os.path.dirname(self.playlist[self.current_playlist_index]) if self.playlist else ""
        all_exts = dialog_patterns(VIDEO_EXTENSIONS + IMAGE_EXTENSIONS)
        files, _ = QFileDialog.getOpenFileNames(self, "Load Media File into Slideshow", curr_dir, f"Media Files ({all_exts});;All Files (*)")
        if files:
            folder = os.path.dirname(files[0])
            all_in_folder = []
            for r, _, fs in os.walk(folder):
                for f in fs:
                    all_in_folder.append(os.path.join(r, f))
            all_in_folder.sort()
            self.load_new_media(files[0], new_queue=all_in_folder)
            if self.parent_gui and hasattr(self.parent_gui, 'filter_and_queue'):
                self.parent_gui.set_last_media_folder(folder)
                self.parent_gui.filter_and_queue(all_in_folder, auto_play=False, target_file=files[0])

    def prompt_open_folder(self):
        curr_dir = os.path.dirname(self.playlist[self.current_playlist_index]) if self.playlist else ""
        folder = QFileDialog.getExistingDirectory(self, "Load Media Folder into Slideshow", curr_dir)
        if folder:
            paths = []
            for r, _, fs in os.walk(folder):
                for f in fs:
                    paths.append(os.path.join(r, f))
            paths.sort()
            if paths:
                self.load_new_media(paths[0], new_queue=paths)
                if self.parent_gui and hasattr(self.parent_gui, 'filter_and_queue'):
                    self.parent_gui.set_last_media_folder(folder)
                    self.parent_gui.filter_and_queue(paths, auto_play=False, target_file=paths[0])

    def load_volume(self) -> int:
        if self.main_controls:
            return self.main_controls.vol_slider.value()
        try:
            with open(PLAYER_CONFIG_FILE, "r", encoding="utf-8") as f:
                volume = int(json.load(f)["playback"]["volume"])
            return max(0, min(100, volume))
        except (OSError, ValueError, TypeError, KeyError):
            return 100

    def save_volume(self):
        """Only needed without the main player, which saves its own slider."""
        try:
            data = {}
            if os.path.exists(PLAYER_CONFIG_FILE):
                with open(PLAYER_CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
            playback = data.setdefault("playback", {})
            playback["volume"] = self.volume
            playback["muted"] = self.volume == 0
            with open(PLAYER_CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            if sys.stdout:
                sys.stdout.write(f"Error saving volume: {e}\n")

    def set_volume(self, volume: int):
        self.volume = max(0, min(100, volume))
        if self.volume:
            self.last_volume = self.volume
        self.update_mute_state()
        self.controls.set_volume_silently(self.volume)

    def change_volume_from_menu(self, volume: int):
        if volume and self.mute_enabled:
            self.toggle_mute()  # raising the slider unmutes the playlist
        self.set_volume(volume)
        self.volume_edited = True
        if self.main_controls:
            # Keeps the main window's slider and saved settings in step
            self.main_controls.vol_slider.setValue(volume)

    def add_volume_slider(self, menu: QMenu):
        row = QWidget(menu)
        # Stops clicks beside the slider from closing the menu
        row.setAttribute(Qt.WA_NoMousePropagation)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 6, 12, 6)

        slider = QSlider(Qt.Horizontal)
        slider.setRange(0, 100)
        slider.setValue(self.volume)
        slider.setMinimumWidth(160)

        value_label = QLabel(f"{self.volume}%")
        value_label.setMinimumWidth(value_label.fontMetrics().horizontalAdvance("100%"))

        slider.valueChanged.connect(lambda v: value_label.setText(f"{v}%"))
        slider.valueChanged.connect(self.change_volume_from_menu)

        layout.addWidget(QLabel("Volume"))
        layout.addWidget(slider)
        layout.addWidget(value_label)

        action = QWidgetAction(menu)
        action.setDefaultWidget(row)
        menu.addAction(action)

    def update_mute_state(self):
        level = self.volume / 100.0
        # "Mute Playlist" silences video audio only; background music stays audible
        self.audio_output.setVolume(0 if self.mute_enabled else level)
        self.music_audio.setVolume(level)

    def toggle_mute(self):
        self.mute_enabled = not self.mute_enabled
        if not self.mute_enabled and self.volume == 0:
            self.change_volume_from_menu(self.last_volume or 10)
        self.update_mute_state()
        if hasattr(self.parent_gui, "slideshow_dock") and hasattr(self.parent_gui.slideshow_dock, "chk_mute_playlist"):
            self.parent_gui.slideshow_dock.chk_mute_playlist.setChecked(self.mute_enabled)
        elif hasattr(self.parent_gui, "chk_mute"):
            self.parent_gui.chk_mute.setChecked(self.mute_enabled)

    def adjust_slideshow_time(self):
        was_running = self.image_timer.isActive()
        if was_running:
            self.image_timer.stop()

        current_sec = int(self.image_interval / 1000)

        new_interval, ok = QInputDialog.getInt(
            self, "Slideshow Interval",
            "Seconds per image:",
            current_sec, 1, 3600, 1
        )

        if ok:
            self.image_interval = new_interval * 1000

        if was_running and not self.is_playing_video:
            self.image_timer.start(self.image_label.hold_ms(self.image_interval))

    def handle_media_status(self, status):
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            if abs(self.player.playbackRate() - self.current_speed) > 1e-5:
                self.player.setPlaybackRate(self.current_speed)
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.next_media()

    def next_media(self):
        if not self.playlist:
            self.close_player()
            return

        next_idx = self.current_playlist_index + 1
        if next_idx < len(self.playlist):
            self.play_media_at_index(next_idx)
        else:
            if self.loop_enabled:
                self.play_media_at_index(0)
            else:
                self.close_player()

    def previous_media(self):
        if not self.playlist:
            return

        prev_idx = self.current_playlist_index - 1
        if prev_idx >= 0:
            self.play_media_at_index(prev_idx)
        else:
            if self.loop_enabled:
                self.play_media_at_index(len(self.playlist) - 1)

    def toggle_play_pause(self):
        if self.is_playing_video:
            if self.player.playbackState() == QMediaPlayer.PlayingState:
                self.player.pause()
                self.controls.play_btn.setIcon(svg_icon("play"))
            else:
                self.player.play()
                self.controls.play_btn.setIcon(svg_icon("pause"))
        else:
            if self.image_timer.isActive():
                self.image_timer.stop()
                self.image_label.set_paused(True)
                self.controls.play_btn.setIcon(svg_icon("play"))
            else:
                self.image_label.set_paused(False)
                self.image_timer.start(self.image_label.hold_ms(self.image_interval))
                self.controls.play_btn.setIcon(svg_icon("pause"))

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_Escape:
            self.close_player()
        elif key in (Qt.Key_D, Qt.Key_Right):
            self.next_media()
        elif key in (Qt.Key_A, Qt.Key_Left):
            self.previous_media()
        elif key == Qt.Key_Space:
            self.toggle_play_pause()
        elif key == Qt.Key_F11:
            self.toggle_screen_display()
        elif key == Qt.Key_O and (event.modifiers() & Qt.ControlModifier):
            self.prompt_open_file()
        else:
            super().keyPressEvent(event)

    def close_player(self):
        self.close()

    def closeEvent(self, event):
        app = QApplication.instance()
        if app:
            app.removeEventFilter(self)
        self.idle_timer.stop()
        if self.cursor_hidden:
            self.setCursor(Qt.ArrowCursor)
            self.cursor_hidden = False
        if self.main_controls:
            try:
                self.main_controls.volume_changed.disconnect(self.set_volume)
            except (RuntimeError, TypeError):
                pass
            self.main_controls = None
            self.volume_edited = False
        elif self.volume_edited:
            self.save_volume()
            self.volume_edited = False
        self.player.stop()
        self.music_player.stop()
        self.image_timer.stop()
        self.image_label.clear()
        super().closeEvent(event)
        if self.parent_gui and not getattr(self.parent_gui, "is_closing", False):
            if hasattr(self.parent_gui, 'show_from_slideshow'):
                self.parent_gui.show_from_slideshow()
            else:
                self.parent_gui.show()
                self.parent_gui.raise_()
                self.parent_gui.activateWindow()