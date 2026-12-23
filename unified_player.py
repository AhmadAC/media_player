# unified_player.py
import os
import subprocess
import sys
import time

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QMessageBox, QVBoxLayout, QWidget

from custom_controls import BottomControls
from media_engine import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, MediaEngine
from player_settings import PlayerSettingsManager
from queue_manager import MediaQueueManager
from side_panels import CutManagerDock, SlideshowDock, resolve_cross_platform_path
from svg_icons import svg_icon
import window_geometry

AUTO_HIDE_TIMEOUT_MS = 2000


class UnifiedPlayer(QMainWindow):
    """Facade orchestrating MediaEngine, BottomControls, side docks, and settings."""
    def __init__(self, base_dir: str):
        super().__init__()
        self.base_dir = base_dir
        self.setWindowTitle("Unified Media Player")
        self.setAcceptDrops(True)

        self.setWindowIcon(svg_icon("app", size=256))

        self.engine = MediaEngine()
        self.controls = BottomControls()
        self.slideshow_dock = SlideshowDock(self)
        self.cut_dock = CutManagerDock(self)
        self.slideshow_player = None

        self.pending_cut_start = None
        self.cursor_hidden = False
        self.pre_fullscreen_state = {}
        self.active_isolated_cut = None
        self.last_media_folder = ""
        self.is_ui_auto_hidden = False
        self.is_loading_settings = True
        self.is_programmatic_ui_change = False
        self.is_closing = False
        self.media_cleared = False
        self.fullscreen_controls_enabled = True
        self._last_global_mouse_pos = QCursor.pos()
        self._menu_close_grace_until = 0.0

        self.pref_slideshow_visible = True
        self.pref_cut_visible = True
        self.pref_controls_visible = True
        self.pref_menu_visible = True
        self.pref_auto_hide = False

        self.settings_manager = PlayerSettingsManager(os.path.join(self.base_dir, "player_config.json"))
        self.queue_manager = MediaQueueManager(self)

        self.mouse_idle_timer = QTimer(self)
        self.mouse_idle_timer.setSingleShot(True)
        self.mouse_idle_timer.timeout.connect(self.on_mouse_idle)

        self.init_ui()
        self.setup_menu()
        self.setup_shortcuts()
        self.setup_connections()
        self.load_settings()
        self.position_floating_controls()

        app = QApplication.instance()
        if app:
            app.installEventFilter(self)
        if self.pref_auto_hide or self.isFullScreen():
            self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)

    def init_ui(self):
        self.central_widget = QWidget(self)
        self.setCentralWidget(self.central_widget)
        self.central_widget.setStyleSheet("background-color: #000000;")

        self.main_layout = QVBoxLayout(self.central_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        self.media_container = QWidget()
        self.media_container.setStyleSheet("background-color: #000000;")
        self.media_layout = QVBoxLayout(self.media_container)
        self.media_layout.setContentsMargins(0, 0, 0, 0)
        self.media_layout.addWidget(self.engine.video_container)
        self.media_layout.addWidget(self.engine.image_label)
        self.engine.image_label.hide()
        self.main_layout.addWidget(self.media_container, stretch=1)

        # Floating 80% opacity overlay panel (outside layouts so video never resizes)
        self.controls_wrapper = QWidget(self.media_container)
        self.controls_wrapper.setObjectName("ControlsWrapper")
        self.controls_wrapper.setAttribute(Qt.WA_NoSystemBackground, True)
        self.controls_wrapper.setStyleSheet("background: transparent; border: none;")
        wrapper_layout = QVBoxLayout(self.controls_wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.addWidget(self.controls)

        self.slideshow_dock.setObjectName("SlideshowDock")
        self.cut_dock.setObjectName("CutManagerDock")
        self.addDockWidget(Qt.LeftDockWidgetArea, self.slideshow_dock)
        self.addDockWidget(Qt.RightDockWidgetArea, self.cut_dock)

        self.toggle_slideshow_action = QAction("Slideshow && Music Settings", self)
        self.toggle_slideshow_action.setCheckable(True)
        self.toggle_slideshow_action.setChecked(True)
        self.toggle_slideshow_action.toggled.connect(self.set_slideshow_dock_visible)

        self.toggle_cut_action = QAction("Cut Manager", self)
        self.toggle_cut_action.setCheckable(True)
        self.toggle_cut_action.setChecked(True)
        self.toggle_cut_action.toggled.connect(self.set_cut_dock_visible)

        self.toggle_controls_action = QAction("Bottom Controls", self)
        self.toggle_controls_action.setCheckable(True)
        self.toggle_controls_action.setChecked(True)
        self.toggle_controls_action.toggled.connect(self.on_controls_toggled)

        self.auto_hide_action = QAction("Auto-hide Controls", self)
        self.auto_hide_action.setCheckable(True)
        self.auto_hide_action.toggled.connect(self.on_auto_hide_toggled)

        self.toggle_menu_action = QAction("Menu Bar", self)
        self.toggle_menu_action.setCheckable(True)
        self.toggle_menu_action.setChecked(True)
        self.toggle_menu_action.toggled.connect(self.on_menu_toggled)

        self.slideshow_dock.closed_by_user.connect(self.on_slideshow_dock_closed_by_user)
        self.cut_dock.closed_by_user.connect(self.on_cut_dock_closed_by_user)

        for w in (
            self, self.central_widget, self.media_container, self.controls_wrapper, self.controls,
            self.engine.video_container, self.engine.standard_widget,
            self.engine.player.qt_widget, self.engine.player.h264_widget,
            self.engine.image_label,
        ):
            w.setMouseTracking(True)

    def position_floating_controls(self):
        host_w = self.media_container.width()
        host_h = self.media_container.height()
        if host_w <= 0 or host_h <= 0:
            return
        margin_x = 16
        margin_bottom = 16
        max_w = max(200, host_w - margin_x * 2)
        preferred_w = max(820, int(host_w * 0.90))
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

    def set_slideshow_dock_visible(self, checked):
        if self.is_loading_settings or self.is_closing:
            return
        self.pref_slideshow_visible = checked
        self.is_programmatic_ui_change = True
        self.slideshow_dock.setVisible(checked)
        self.is_programmatic_ui_change = False
        self.save_settings()

    def set_cut_dock_visible(self, checked):
        if self.is_loading_settings or self.is_closing:
            return
        self.pref_cut_visible = checked
        self.is_programmatic_ui_change = True
        self.cut_dock.setVisible(checked)
        self.is_programmatic_ui_change = False
        self.save_settings()

    def on_slideshow_dock_closed_by_user(self):
        if self.is_loading_settings or self.is_programmatic_ui_change or self.is_closing or self.isFullScreen() or not self.isVisible():
            return
        self.pref_slideshow_visible = False
        self.toggle_slideshow_action.blockSignals(True)
        self.toggle_slideshow_action.setChecked(False)
        self.toggle_slideshow_action.blockSignals(False)
        self.save_settings()

    def on_cut_dock_closed_by_user(self):
        if self.is_loading_settings or self.is_programmatic_ui_change or self.is_closing or self.isFullScreen() or not self.isVisible():
            return
        self.pref_cut_visible = False
        self.toggle_cut_action.blockSignals(True)
        self.toggle_cut_action.setChecked(False)
        self.toggle_cut_action.blockSignals(False)
        self.save_settings()

    def on_controls_toggled(self, checked):
        if self.is_loading_settings or self.is_programmatic_ui_change or self.is_closing:
            self.controls_wrapper.setVisible(checked)
            if checked:
                self.position_floating_controls()
            return

        if self.isFullScreen():
            self.fullscreen_controls_enabled = bool(checked)
            if checked:
                self.show_fullscreen_controls()
                self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
            else:
                self.mouse_idle_timer.stop()
                self.controls_wrapper.hide()
                self.is_ui_auto_hidden = True
            return

        self.pref_controls_visible = bool(checked)
        self.save_settings()
        self.controls_wrapper.setVisible(checked)
        if checked:
            self.position_floating_controls()
            self.is_ui_auto_hidden = False
            if self.pref_auto_hide:
                self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
        else:
            self.mouse_idle_timer.stop()

    def on_menu_toggled(self, checked):
        if not self.is_loading_settings and not self.is_programmatic_ui_change and not self.isFullScreen() and not self.is_closing:
            self.pref_menu_visible = checked
            self.save_settings()
        self.menuBar().setVisible(checked)

    def on_auto_hide_toggled(self, checked):
        if not self.is_loading_settings and not self.is_closing:
            self.pref_auto_hide = checked
            self.save_settings()
        if checked:
            self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
        else:
            if not self.isFullScreen():
                self.mouse_idle_timer.stop()
            if self.cursor_hidden:
                self.setCursor(Qt.ArrowCursor)
                self.cursor_hidden = False
            if self.pref_controls_visible:
                self.position_floating_controls()
                self.controls_wrapper.show()
                self.controls_wrapper.raise_()
            self.is_ui_auto_hidden = False

    def setup_connections(self):
        self.engine.position_changed.connect(lambda p: self.controls.update_times(p))
        self.engine.duration_changed.connect(lambda d: self.controls.update_times(self.engine.get_position(), d))
        self.engine.media_finished.connect(self.play_next)
        self.engine.isolated_cut_finished.connect(self.on_isolated_cut_completed)
        self.engine.media_started.connect(self.on_media_started)
        self.engine.history_updated.connect(self.update_recent_menu)
        self.engine.external_playback_required.connect(self.handle_external_playback)

        self.controls.prev_requested.connect(self.play_previous)
        self.controls.play_pause_requested.connect(self.toggle_play_pause)
        self.controls.next_requested.connect(self.play_next)
        self.controls.seek_requested.connect(self.engine.set_position)
        self.controls.seek_relative_requested.connect(self.engine.seek_relative)
        self.controls.volume_changed.connect(self.engine.set_volume)
        self.controls.volume_changed.connect(lambda v: self.save_settings())
        self.controls.speed_changed.connect(self.engine.set_speed)
        self.controls.speed_changed.connect(lambda s: self.save_settings())
        self.controls.cut_requested.connect(self.toggle_cut)
        self.controls.fullscreen_requested.connect(self.toggle_fullscreen)
        self.controls.slider_interaction.connect(
            lambda pressed: self.mouse_idle_timer.stop() if pressed else self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
        )

        self.slideshow_dock.load_media_requested.connect(self.load_media)
        self.slideshow_dock.reload_folder_requested.connect(self.reload_last_folder)
        self.slideshow_dock.start_slideshow_requested.connect(self.start_slideshow_mode)
        self.slideshow_dock.clear_media_requested.connect(self.clear_loaded_media)
        self.engine.set_mute_video_audio(self.slideshow_dock.chk_mute_playlist.isChecked())
        self.slideshow_dock.chk_mute_playlist.toggled.connect(self.engine.set_mute_video_audio)

        self.cut_dock.cuts_updated.connect(self.on_cuts_parsed)
        self.cut_dock.seek_requested.connect(self.engine.set_position)
        self.cut_dock.play_chapter_requested.connect(self.play_chapter)
        self.cut_dock.play_cut_isolated_requested.connect(self.play_cut_isolated)
        self.cut_dock.skip_cuts_toggled.connect(self.engine.set_skip_cuts)
        self.engine.set_skip_cuts(self.cut_dock.chk_skip_cuts.isChecked())

    def set_last_media_folder(self, folder: str): self.queue_manager.set_last_media_folder(folder)
    def populate_queue_from_folder(self, folder, auto_play=False, target_file=None, seek_ms=0):
        self.queue_manager.populate_queue_from_folder(folder, auto_play, target_file, seek_ms)
    def reload_last_folder(self): self.queue_manager.reload_last_folder()
    def resolve_valid_file_path(self, path: str): return self.queue_manager.resolve_valid_file_path(path)
    def smart_open_media(self): self.queue_manager.smart_open_media()
    def load_media(self, is_folder=False): self.queue_manager.load_media(is_folder)
    def filter_and_queue(self, paths, auto_play=True, target_file=None, seek_ms=0):
        self.queue_manager.filter_and_queue(paths, auto_play, target_file, seek_ms)
    def play_from_history(self, path): self.queue_manager.play_from_history(path)

    def load_settings(self): self.settings_manager.load(self)
    def save_settings(self): self.settings_manager.save(self)

    def snap_window_left(self): window_geometry.snap_window_left(self)
    def snap_window_right(self): window_geometry.snap_window_right(self)
    def snap_window_up(self): window_geometry.snap_window_up(self)
    def snap_window_down(self): window_geometry.snap_window_down(self)

    def play_chapter(self, file_path: str, start_ms: int):
        resolved_path = self.resolve_valid_file_path(file_path)
        if not resolved_path or not os.path.exists(resolved_path):
            QMessageBox.warning(self, "File Not Found", f"Cannot find video file:\n{file_path}")
            return
        self.exit_isolated_cut_mode()
        if not self.engine.current_filepath or os.path.abspath(self.engine.current_filepath) != os.path.abspath(resolved_path):
            self.engine.session_queue = [resolved_path]
            self.engine.current_index = 0
            self.play_current()
            QTimer.singleShot(250, lambda: self.engine.set_position(start_ms))
        else:
            self.engine.set_position(start_ms)

    def play_cut_isolated(self, file_path: str, start_ms: int, end_ms: int, name: str = "", enter_fullscreen: bool = True):
        resolved_path = self.resolve_valid_file_path(file_path)
        if not resolved_path or not os.path.exists(resolved_path):
            QMessageBox.warning(self, "File Not Found", f"Cannot find video file:\n{file_path}")
            return
        self.active_isolated_cut = (start_ms, end_ms)
        self.engine.active_cut_range = (start_ms, end_ms)
        self.controls.set_isolated_range(start_ms, end_ms)

        if not self.engine.current_filepath or os.path.abspath(self.engine.current_filepath) != os.path.abspath(resolved_path):
            self.engine.session_queue = [resolved_path]
            self.engine.current_index = 0
            self.play_current()
            QTimer.singleShot(250, lambda: self.engine.set_position(start_ms))
        else:
            self.engine.set_position(start_ms)
            if self.engine.player.playbackState() != self.engine.player.PlaybackState.PlayingState:
                self.engine.player.play()

        if enter_fullscreen and not self.isFullScreen():
            self.toggle_fullscreen()

    def on_isolated_cut_completed(self):
        if self.cut_dock.chk_auto_play.isChecked() and self.cut_dock.play_relative_chapter(1):
            return
        self.engine.player.pause()
        self.exit_isolated_cut_mode()
        self.exit_fullscreen()
        self.cut_dock.show()
        self.cut_dock.raise_()

    def exit_isolated_cut_mode(self):
        self.active_isolated_cut = None
        self.engine.active_cut_range = None
        self.controls.clear_isolated_range()
        self.controls.update_times(self.engine.get_position(), self.engine.player.duration())

    def start_slideshow_mode(self):
        if not self.engine.session_queue:
            QMessageBox.warning(self, "Empty Queue", "Please load media files first.")
            return

        inc_img = self.slideshow_dock.chk_images.isChecked()
        inc_vid = self.slideshow_dock.chk_videos.isChecked()
        ordered_media = []
        for p in self.engine.session_queue:
            resolved = resolve_cross_platform_path(p) or p
            ext = os.path.splitext(resolved)[1].lower()
            if (inc_img and ext in IMAGE_EXTENSIONS) or (inc_vid and ext in VIDEO_EXTENSIONS):
                if resolved not in ordered_media:
                    ordered_media.append(resolved)

        if not ordered_media:
            QMessageBox.warning(self, "No Valid Media", "No media matches the current filter settings.")
            return

        current_file = self.engine.current_filepath
        if not current_file or current_file not in ordered_media:
            idx = self.engine.current_index
            current_file = self.engine.session_queue[idx] if (0 <= idx < len(self.engine.session_queue) and self.engine.session_queue[idx] in ordered_media) else ordered_media[0]

        self.is_programmatic_ui_change = True
        self.engine.player.stop()
        self.hide()
        self.is_programmatic_ui_change = False

        from slideshow import PlayerWindow
        self.slideshow_player = PlayerWindow(
            video_files=[f for f in ordered_media if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS],
            image_files=[f for f in ordered_media if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS],
            image_interval=self.slideshow_dock.spin_interval.value(),
            loop_enabled=self.slideshow_dock.chk_loop.isChecked(),
            mute_enabled=self.slideshow_dock.chk_mute_playlist.isChecked() or (self.controls.vol_slider.value() == 0),
            parent_gui=self,
            music_files=self.slideshow_dock.music_files if self.slideshow_dock.chk_enable_music.isChecked() else [],
            loop_music_single=self.slideshow_dock.chk_loop_music_single.isChecked(),
            loop_music_seq=self.slideshow_dock.chk_loop_music_seq.isChecked(),
            start_file=current_file,
            playlist=ordered_media
        )
        self.slideshow_player.show()

    def show_from_slideshow(self):
        self.show()
        if self.isFullScreen():
            if self.fullscreen_controls_enabled:
                self.show_fullscreen_controls()
        else:
            self.show_all_ui()
        self.raise_()
        self.activateWindow()

    def handle_external_playback(self, path):
        self.engine.player.stop()
        self.engine.video_container.hide()
        self.engine.image_label.setText(f"Playing externally...\n\n{os.path.basename(path)}")
        self.engine.image_label.setStyleSheet("background-color: black; color: white; font-size: 16pt;")
        self.engine.image_label.show()
        self.setWindowTitle(f"Playing externally: {os.path.basename(path)}")
        self.controls.slider.setEnabled(False)
        self.controls.cut_btn.setEnabled(False)
        try:
            if os.name == 'nt':
                os.startfile(path)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', path])
            else:
                subprocess.Popen(['xdg-open', path])
        except Exception as e:
            QMessageBox.warning(self, "External Playback Failed", f"Could not launch external player:\n{e}")

    def is_ui_interaction_active(self) -> bool:
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return True
        if self.controls.slider.isSliderDown() or self.controls.vol_slider.isSliderDown():
            return True
        return False

    def hide_all_ui(self):
        if not self.is_ui_auto_hidden:
            self.is_programmatic_ui_change = True
            self.controls_wrapper.hide()
            self.slideshow_dock.hide()
            self.cut_dock.hide()
            self.menuBar().hide()
            self.is_programmatic_ui_change = False
            self.setCursor(Qt.BlankCursor)
            self.cursor_hidden = True
            self.is_ui_auto_hidden = True

    def show_fullscreen_controls(self):
        if self.cursor_hidden:
            self.setCursor(Qt.ArrowCursor)
            self.cursor_hidden = False
        if not self.fullscreen_controls_enabled:
            return
        self.position_floating_controls()
        self.is_programmatic_ui_change = True
        self.controls_wrapper.show()
        self.controls_wrapper.raise_()
        self.is_programmatic_ui_change = False
        self.is_ui_auto_hidden = False

    def show_all_ui(self):
        if self.cursor_hidden:
            self.setCursor(Qt.ArrowCursor)
            self.cursor_hidden = False
        self.is_programmatic_ui_change = True
        if self.pref_controls_visible:
            self.position_floating_controls()
            self.controls_wrapper.show()
            self.controls_wrapper.raise_()
        if self.pref_menu_visible:
            self.menuBar().show()
        if self.pref_slideshow_visible:
            self.slideshow_dock.show()
        if self.pref_cut_visible:
            self.cut_dock.show()
        self.is_programmatic_ui_change = False
        self.is_ui_auto_hidden = False

    def createPopupMenu(self):
        menu = QMenu(self)
        menu.addAction("Stop Playback", self.stop_playback)
        menu.addSeparator()
        for action, pref in [
            (self.toggle_slideshow_action, self.pref_slideshow_visible),
            (self.toggle_cut_action, self.pref_cut_visible),
        ]:
            action.blockSignals(True)
            action.setChecked(pref)
            action.blockSignals(False)
            menu.addAction(action)
        menu.addSeparator()

        controls_checked = self.controls_wrapper.isVisible() if self.isFullScreen() else self.pref_controls_visible
        for action, pref in [
            (self.toggle_controls_action, controls_checked),
            (self.auto_hide_action, self.pref_auto_hide),
            (self.toggle_menu_action, self.pref_menu_visible),
        ]:
            action.blockSignals(True)
            action.setChecked(pref)
            action.blockSignals(False)
            menu.addAction(action)
        return menu

    def contextMenuEvent(self, event):
        if self.cursor_hidden:
            self.setCursor(Qt.ArrowCursor)
            self.cursor_hidden = False
        self.show_global_context_menu(event.globalPos())
        event.accept()

    def show_global_context_menu(self, global_pos=None):
        if self.cursor_hidden:
            self.setCursor(Qt.ArrowCursor)
            self.cursor_hidden = False
        self.mouse_idle_timer.stop()
        menu = self.createPopupMenu()
        if menu:
            menu.exec(global_pos or QCursor.pos())
        self._last_global_mouse_pos = QCursor.pos()
        self._menu_close_grace_until = time.monotonic() + 0.3
        if (self.isFullScreen() or self.pref_auto_hide) and self.controls_wrapper.isVisible():
            self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)

    def closeEvent(self, event):
        self.is_closing = True
        self.is_programmatic_ui_change = True
        app = QApplication.instance()
        if app:
            app.removeEventFilter(self)
        self.mouse_idle_timer.stop()
        if self.isFullScreen():
            self.exit_fullscreen()
        if self.is_ui_auto_hidden:
            self.show_all_ui()
        self.save_settings()
        self.slideshow_dock.save_config()
        self.cut_dock.save_all_cuts(record=False)
        self.engine.shutdown()
        super().closeEvent(event)

    def setup_menu(self):
        menubar = self.menuBar()
        menubar.setNativeMenuBar(False)
        file_menu = menubar.addMenu("File")
        file_menu.addAction("Open Media / Folder...\tCtrl+O", self.smart_open_media)
        file_menu.addAction("Open Files...", lambda: self.load_media(False))
        file_menu.addAction("Open Folder...\tCtrl+Shift+O", lambda: self.load_media(True))
        file_menu.addAction("Reload Remembered Folder\tF5", self.reload_last_folder)
        file_menu.addAction("Clear Loaded Media", self.clear_loaded_media)
        file_menu.addSeparator()
        file_menu.addAction("Add Music File...", self.slideshow_dock.select_music_file)
        file_menu.addAction("Add Music Folder...", self.slideshow_dock.select_music_folder)
        file_menu.addSeparator()
        file_menu.addAction("Save Cut Playlist...", self.cut_dock.save_playlist)
        file_menu.addAction("Load Cut Playlist...", self.cut_dock.load_playlist)
        file_menu.addSeparator()
        self.recent_menu = file_menu.addMenu("Recent Media")
        self.update_recent_menu(self.engine.history)
        file_menu.addSeparator()
        file_menu.addAction("Stop Playback\tEsc", self.stop_playback)
        file_menu.addAction("Exit", self.close)

        edit_menu = menubar.addMenu("Edit")
        edit_menu.addAction("Undo\tCtrl+Z", self.cut_dock.undo)
        edit_menu.addAction("Redo\tCtrl+Y", self.cut_dock.redo)

        view_menu = menubar.addMenu("View")
        view_menu.addAction("Toggle Fullscreen\tF", self.toggle_fullscreen)
        view_menu.addAction("Snap Window Left\tMeta+Left", self.snap_window_left)
        view_menu.addAction("Snap Window Right\tMeta+Right", self.snap_window_right)
        view_menu.addSeparator()
        view_menu.addAction(self.toggle_slideshow_action)
        view_menu.addAction(self.toggle_cut_action)
        view_menu.addSeparator()
        view_menu.addAction(self.toggle_controls_action)
        view_menu.addAction(self.auto_hide_action)
        view_menu.addAction(self.toggle_menu_action)

    def setup_shortcuts(self):
        QShortcut(QKeySequence("Ctrl+O"), self).activated.connect(self.smart_open_media)
        QShortcut(QKeySequence("Ctrl+Shift+O"), self).activated.connect(lambda: self.load_media(True))
        QShortcut(QKeySequence(Qt.Key_Space), self).activated.connect(self.toggle_play_pause)
        QShortcut(QKeySequence(Qt.Key_F), self).activated.connect(self.toggle_fullscreen)
        QShortcut(QKeySequence(Qt.Key_Escape), self).activated.connect(self.handle_escape)
        QShortcut(QKeySequence("Alt+S"), self).activated.connect(self.toggle_cut)
        QShortcut(QKeySequence(Qt.Key_Left), self).activated.connect(lambda: self.engine.seek_relative(-5000))
        QShortcut(QKeySequence(Qt.Key_Right), self).activated.connect(lambda: self.engine.seek_relative(5000))
        QShortcut(QKeySequence(Qt.Key_Up), self).activated.connect(lambda: self.controls.change_volume(10))
        QShortcut(QKeySequence(Qt.Key_Down), self).activated.connect(lambda: self.controls.change_volume(-10))
        QShortcut(QKeySequence(Qt.Key_M), self).activated.connect(self.controls.toggle_mute)
        QShortcut(QKeySequence(Qt.Key_F5), self).activated.connect(self.reload_last_folder)
        QShortcut(QKeySequence("Meta+Left"), self).activated.connect(self.snap_window_left)
        QShortcut(QKeySequence("Meta+Right"), self).activated.connect(self.snap_window_right)
        QShortcut(QKeySequence("Meta+Up"), self).activated.connect(self.snap_window_up)
        QShortcut(QKeySequence("Meta+Down"), self).activated.connect(self.snap_window_down)
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(self.cut_dock.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self).activated.connect(self.cut_dock.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self).activated.connect(self.cut_dock.redo)

    def handle_escape(self):
        if self.active_isolated_cut is not None:
            self.exit_isolated_cut_mode()
            self.exit_fullscreen()
            self.cut_dock.show()
        elif self.isFullScreen():
            self.exit_fullscreen()
        else:
            self.stop_playback()

    def clear_loaded_media(self):
        """Empties the queue and forgets the remembered folder. Files stay on disk."""
        self.stop_playback()
        self.cut_dock.load_video_cuts("")
        self.last_media_folder = ""
        self.slideshow_dock.set_last_folder("")
        self.media_cleared = True
        self.save_settings()

    def stop_playback(self):
        self.exit_isolated_cut_mode()
        self.engine.stop_all()
        self.setWindowTitle("Unified Media Player")
        self.controls.slider.setEnabled(False)
        self.controls.cut_btn.setEnabled(False)
        self.controls.update_times(0, 0)
        self.controls.play_btn.setIcon(svg_icon("play"))
        self.controls.info_label.setText("Queue: 0")
        self.pending_cut_start = None
        self.controls.cut_btn.setText("Cut Marker (Alt+S)")

    def eventFilter(self, obj, event):
        if not self.isVisible() or not isinstance(obj, QWidget):
            return super().eventFilter(obj, event)

        etype = event.type()
        if obj is self.media_container and etype == QEvent.Resize:
            self.position_floating_controls()

        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return super().eventFilter(obj, event)
        if not (obj is self or self.isAncestorOf(obj)):
            return super().eventFilter(obj, event)

        if etype == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
            if obj in (self.media_container, self.central_widget) or self.media_container.isAncestorOf(obj):
                self.toggle_fullscreen()
                return True
        elif etype in (QEvent.TouchBegin, QEvent.TouchUpdate):
            if time.monotonic() >= self._menu_close_grace_until:
                self.handle_user_activity(is_touch_or_press=True)
        elif etype == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            if time.monotonic() >= self._menu_close_grace_until:
                self.handle_user_activity(is_touch_or_press=True)
        elif etype == QEvent.MouseMove:
            if time.monotonic() >= self._menu_close_grace_until:
                pos = QCursor.pos()
                if pos != self._last_global_mouse_pos:
                    self._last_global_mouse_pos = pos
                    self.handle_user_activity(is_touch_or_press=False)
        elif etype == QEvent.KeyPress and (event.modifiers() & Qt.MetaModifier):
            if event.key() == Qt.Key_Left: self.snap_window_left(); return True
            elif event.key() == Qt.Key_Right: self.snap_window_right(); return True
            elif event.key() == Qt.Key_Up: self.snap_window_up(); return True
            elif event.key() == Qt.Key_Down: self.snap_window_down(); return True
        return super().eventFilter(obj, event)

    def handle_mouse_move(self):
        self.handle_user_activity(is_touch_or_press=False)

    def handle_user_activity(self, is_touch_or_press: bool = False):
        if self.cursor_hidden:
            self.setCursor(Qt.ArrowCursor)
            self.cursor_hidden = False

        if self.isFullScreen():
            if not self.fullscreen_controls_enabled:
                return
            if self.is_ui_auto_hidden or not self.controls_wrapper.isVisible():
                self.show_fullscreen_controls()
            self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
        else:
            if not self.pref_controls_visible:
                return
            if self.is_ui_auto_hidden or not self.controls_wrapper.isVisible():
                self.position_floating_controls()
                self.controls_wrapper.show()
                self.controls_wrapper.raise_()
                self.is_ui_auto_hidden = False
            if self.pref_auto_hide:
                self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)

    def on_mouse_idle(self):
        if not self.isVisible():
            return
        if self.is_ui_interaction_active():
            self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
            return
        if self.isFullScreen():
            self.hide_all_ui()
        elif self.pref_auto_hide and not self.is_ui_auto_hidden:
            self.controls_wrapper.hide()
            self.setCursor(Qt.BlankCursor)
            self.cursor_hidden = True
            self.is_ui_auto_hidden = True

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls(): event.acceptProposedAction()

    def dropEvent(self, event):
        paths, folder_found = [], None
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if os.path.isdir(path):
                if not folder_found: folder_found = path
                paths.extend([os.path.join(r, f) for r, _, fs in os.walk(path) for f in fs])
            elif path.endswith(".json"):
                self.cut_dock.load_playlist(path)
                return
            elif os.path.isfile(path):
                paths.append(path)

        if folder_found:
            self.set_last_media_folder(folder_found)
            self.filter_and_queue(paths, auto_play=True)
        elif paths:
            folder = os.path.dirname(paths[0])
            self.set_last_media_folder(folder)
            if len(paths) == 1:
                fps = [os.path.join(r, f) for r, _, fs in os.walk(folder) for f in fs]
                fps.sort()
                self.filter_and_queue(fps, auto_play=True, target_file=paths[0])
            else:
                self.filter_and_queue(paths, auto_play=True, target_file=paths[0])

    def play_current(self):
        q, idx = self.engine.session_queue, self.engine.current_index
        if idx < 0 or idx >= len(q):
            if self.slideshow_dock.chk_loop.isChecked() and q:
                self.engine.current_index = 0
                self.play_current()
            return
        target = resolve_cross_platform_path(q[idx]) or q[idx]
        self.engine.image_interval = self.slideshow_dock.spin_interval.value() * 1000
        self.engine.play_media(target)

    def play_previous(self):
        if self.active_isolated_cut is not None and self.cut_dock.play_relative_chapter(-1):
            return
        self.exit_isolated_cut_mode()
        if self.engine.session_queue:
            if self.engine.current_index > 0: self.engine.current_index -= 1
            elif self.slideshow_dock.chk_loop.isChecked(): self.engine.current_index = len(self.engine.session_queue) - 1
            self.play_current()

    def play_next(self):
        if self.active_isolated_cut is not None and self.cut_dock.play_relative_chapter(1):
            return
        self.exit_isolated_cut_mode()
        if self.engine.session_queue:
            if self.engine.current_index + 1 < len(self.engine.session_queue):
                self.engine.current_index += 1
                self.play_current()
            elif self.slideshow_dock.chk_loop.isChecked():
                self.engine.current_index = 0
                self.play_current()

    def toggle_play_pause(self):
        if not self.engine.current_filepath or self.engine.player.source().isEmpty():
            if self.engine.session_queue: self.play_current()
            return
        is_playing = self.engine.toggle_play_pause()
        self.controls.play_btn.setIcon(svg_icon("pause" if is_playing else "play"))
        if is_playing and self.engine.current_filepath:
            self.setWindowTitle(f"Playing: {os.path.basename(self.engine.current_filepath)}")

    def on_media_started(self, path, is_seekable):
        self.media_cleared = False
        self.save_settings()
        self.setWindowTitle(f"Playing: {os.path.basename(path)}")
        self.controls.play_btn.setIcon(svg_icon("pause"))
        is_video = os.path.splitext(path)[1].lower() in VIDEO_EXTENSIONS
        self.controls.slider.setEnabled(is_seekable)
        self.controls.cut_btn.setEnabled(is_video)
        self.pending_cut_start = None
        self.controls.cut_btn.setText("Cut Marker (Alt+S)")
        self.cut_dock.load_video_cuts(path if is_video else "")
        if self.controls_wrapper.isVisible():
            self.controls_wrapper.raise_()

    def on_cuts_parsed(self, cuts):
        self.engine.current_cuts = cuts
        if self.active_isolated_cut is None:
            self.controls.slider.set_cuts(cuts, self.pending_cut_start)

    def toggle_cut(self):
        pos = self.engine.get_position()
        if self.pending_cut_start is None:
            self.pending_cut_start = pos
            self.controls.cut_btn.setText("Save Cut (Alt+S)")
        else:
            self.cut_dock.add_cut(min(self.pending_cut_start, pos), max(self.pending_cut_start, pos))
            self.pending_cut_start = None
            self.controls.cut_btn.setText("Cut Marker (Alt+S)")
        self.controls.slider.set_cuts(self.engine.current_cuts, self.pending_cut_start)

    def update_recent_menu(self, history):
        self.recent_menu.clear()
        for item in history:
            path = item if isinstance(item, str) else (item.get("file_path") or item.get("path") or item.get("root_filename") if isinstance(item, dict) else None)
            if not path or not isinstance(path, str): continue
            action = QAction(os.path.basename(path.rstrip("\\/")) or path, self)
            action.triggered.connect(lambda checked, p=path: self.play_from_history(p))
            self.recent_menu.addAction(action)

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.exit_fullscreen()
        else:
            self.pre_fullscreen_state = {
                'slideshow': self.pref_slideshow_visible,
                'cut': self.pref_cut_visible,
                'controls': self.pref_controls_visible,
                'menu': self.pref_menu_visible,
            }
            self.fullscreen_controls_enabled = True
            self.is_programmatic_ui_change = True
            self.slideshow_dock.hide()
            self.cut_dock.hide()
            self.menuBar().hide()
            self.controls_wrapper.show()
            self.is_programmatic_ui_change = False
            self.is_ui_auto_hidden = False
            self.controls.set_fullscreen_state(True)
            self.showFullScreen()
            self.position_floating_controls()
            self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)

    def exit_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.show_all_ui()
            self.controls.set_fullscreen_state(False)
            if self.cursor_hidden:
                self.setCursor(Qt.ArrowCursor)
                self.cursor_hidden = False
            if self.pref_auto_hide:
                self.mouse_idle_timer.start(AUTO_HIDE_TIMEOUT_MS)
            else:
                self.mouse_idle_timer.stop()