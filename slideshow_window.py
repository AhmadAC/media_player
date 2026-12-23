# slideshow_window.py
"""Fullscreen slideshow playback window."""
import json
import os
import sys
from datetime import datetime

from PySide6.QtWidgets import (QApplication, QWidget, QFileDialog,
                               QStackedLayout, QMenu, QInputDialog)
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QPalette, QColor, QAction, QGuiApplication
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput

from h264_player import HybridPlayer
from image_loader import IMAGE_EXTENSIONS, dialog_patterns
from image_view import ImageView
from slideshow_common import HISTORY_FILE, VIDEO_EXTENSIONS, get_play_icon
from svg_icons import svg_icon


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

        self.layout = QStackedLayout(self)
        self.layout.setStackingMode(QStackedLayout.StackOne)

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

        self.player.mediaStatusChanged.connect(self.handle_media_status)
        self.player.errorOccurred.connect(self.handle_player_error)

        self.image_label = ImageView()
        self.image_label.setStyleSheet("background-color: black; color: white;")

        self.image_timer = QTimer()
        self.image_timer.timeout.connect(self.next_media)

        self.layout.addWidget(self.video_widget)
        self.layout.addWidget(self.image_label)

        self.is_playing_video = False

        if target_screen:
            self.move_to_screen(target_screen)
        else:
            self.showFullScreen()

        if self.music_files:
            self.play_current_music()

        if self.playlist:
            self.play_media_at_index(self.current_playlist_index)
        else:
            self.close_player()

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

        ext = os.path.splitext(file_path)[1].lower()
        if ext in VIDEO_EXTENSIONS:
            self.image_timer.stop()
            self.image_label.clear()
            self.is_playing_video = True
            self.layout.setCurrentWidget(self.video_widget)
            self.update_mute_state()
            self.player.setSource(QUrl.fromLocalFile(file_path))
            self.player.play()
        elif ext in IMAGE_EXTENSIONS:
            self.player.stop()
            self.is_playing_video = False
            self.layout.setCurrentWidget(self.image_label)
            self.show_image_file(file_path)
            self.image_timer.start(self.image_label.hold_ms(self.image_interval))
        else:
            self.next_media()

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

    def update_mute_state(self):
        if self.mute_enabled:
            self.audio_output.setVolume(0)
        else:
            self.audio_output.setVolume(1.0)

    def toggle_mute(self):
        self.mute_enabled = not self.mute_enabled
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
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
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
            else:
                self.player.play()
        else:
            if self.image_timer.isActive():
                self.image_timer.stop()
                self.image_label.set_paused(True)
            else:
                self.image_label.set_paused(False)
                self.image_timer.start(self.image_label.hold_ms(self.image_interval))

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
