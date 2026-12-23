# queue_manager.py
import os
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from image_loader import dialog_patterns
from media_engine import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
from side_panels import resolve_cross_platform_path
from svg_icons import svg_icon


class MediaQueueManager:
    """Handles recursive media discovery, filtering, queueing, and cross-platform resolution."""
    def __init__(self, player):
        self.player = player

    def set_last_media_folder(self, folder: str):
        if not folder or not os.path.exists(folder):
            return
        abs_folder = os.path.abspath(folder)
        self.player.media_cleared = False
        self.player.last_media_folder = abs_folder
        self.player.slideshow_dock.set_last_folder(abs_folder)
        self.player.save_settings()

    def populate_queue_from_folder(self, folder: str, auto_play: bool = False, target_file: str = None, seek_ms: int = 0):
        if not folder or not os.path.exists(folder):
            return
        paths = []
        for r, _, fs in os.walk(folder):
            for f in fs:
                paths.append(os.path.join(r, f))
        self.filter_and_queue(paths, auto_play=auto_play, target_file=target_file, seek_ms=seek_ms)

    def reload_last_folder(self):
        last_f = self.player.last_media_folder
        if last_f and os.path.exists(last_f):
            self.player.engine.session_queue.clear()
            self.populate_queue_from_folder(last_f, auto_play=False)
            QMessageBox.information(
                self.player, "Folder Reloaded",
                f"Reloaded media from:\n{last_f}\n\nQueue: {len(self.player.engine.session_queue)} items."
            )
        else:
            QMessageBox.information(self.player, "No Remembered Folder", "No remembered media folder found. Please select a folder first.")

    def resolve_valid_file_path(self, path: str) -> str:
        extra_dirs = [os.path.dirname(self.player.engine.current_filepath)] if self.player.engine.current_filepath else []
        last_f = self.player.last_media_folder
        if last_f and os.path.exists(last_f):
            extra_dirs.append(last_f)
        resolved = resolve_cross_platform_path(path, extra_search_dirs=extra_dirs)
        if resolved and os.path.exists(resolved):
            return resolved

        fname = os.path.basename(path)
        start_dir = last_f if (last_f and os.path.exists(last_f)) else ""
        all_exts = dialog_patterns(VIDEO_EXTENSIONS + IMAGE_EXTENSIONS + AUDIO_EXTENSIONS)
        res, _ = QFileDialog.getOpenFileName(
            self.player, f"Locate Media File: {fname}", start_dir,
            f"Media Files ({all_exts});;All Files (*)"
        )
        if res and os.path.exists(res):
            resolved_name = os.path.basename(res)
            self.player.cut_dock.video_paths[resolved_name] = res
            self.player.cut_dock.video_paths[fname] = res
            self.player.cut_dock.save_all_cuts(record=False)
            return os.path.abspath(res)
        return ""

    def smart_open_media(self):
        all_exts = dialog_patterns(VIDEO_EXTENSIONS + IMAGE_EXTENSIONS + AUDIO_EXTENSIONS)
        filter_str = (
            f"All Media Files ({all_exts});;Audio / Music ({dialog_patterns(AUDIO_EXTENSIONS)});;"
            f"Videos ({dialog_patterns(VIDEO_EXTENSIONS)});;Images ({dialog_patterns(IMAGE_EXTENSIONS)});;"
            "Cut Playlists (*.json);;All Files (*)"
        )
        last_f = self.player.last_media_folder
        start_dir = last_f if (last_f and os.path.exists(last_f)) else ""
        files, _ = QFileDialog.getOpenFileNames(self.player, "Open Music, Videos, Pictures, or Playlist (Ctrl+O)", start_dir, filter_str)
        if not files:
            return

        folder = os.path.dirname(files[0])
        self.set_last_media_folder(folder)

        json_files = [f for f in files if f.endswith(".json")]
        if json_files:
            self.player.cut_dock.load_playlist(json_files[0])
            return

        if len(files) == 1:
            folder_paths = [os.path.join(r, f) for r, _, fs in os.walk(folder) for f in fs]
            folder_paths.sort()
            self.filter_and_queue(folder_paths, auto_play=True, target_file=files[0])
        else:
            self.filter_and_queue(files, auto_play=True, target_file=files[0])

    def load_media(self, is_folder=False):
        last_f = self.player.last_media_folder
        start_dir = last_f if (last_f and os.path.exists(last_f)) else ""
        if is_folder:
            folder = QFileDialog.getExistingDirectory(self.player, "Select Folder", start_dir)
            if folder:
                self.set_last_media_folder(folder)
                paths = [os.path.join(r, f) for r, _, fs in os.walk(folder) for f in fs]
                self.filter_and_queue(paths, auto_play=True)
        else:
            all_exts = dialog_patterns(VIDEO_EXTENSIONS + IMAGE_EXTENSIONS + AUDIO_EXTENSIONS)
            files, _ = QFileDialog.getOpenFileNames(self.player, "Select Files", start_dir, f"Media Files ({all_exts});;All Files (*)")
            if files:
                folder = os.path.dirname(files[0])
                self.set_last_media_folder(folder)
                if len(files) == 1:
                    folder_paths = [os.path.join(r, f) for r, _, fs in os.walk(folder) for f in fs]
                    folder_paths.sort()
                    self.filter_and_queue(folder_paths, auto_play=True, target_file=files[0])
                else:
                    self.filter_and_queue(files, auto_play=True, target_file=files[0])

    def filter_and_queue(self, paths, auto_play=True, target_file=None, seek_ms=0):
        valid = []
        dock = self.player.slideshow_dock
        inc_img, inc_vid, inc_aud = dock.chk_images.isChecked(), dock.chk_videos.isChecked(), dock.chk_audio.isChecked()

        if any(os.path.splitext(p)[1].lower() in VIDEO_EXTENSIONS for p in paths) and not inc_vid:
            dock.chk_videos.setChecked(True)
            inc_vid = True
        if any(os.path.splitext(p)[1].lower() in IMAGE_EXTENSIONS for p in paths) and not inc_img:
            dock.chk_images.setChecked(True)
            inc_img = True
        if any(os.path.splitext(p)[1].lower() in AUDIO_EXTENSIONS for p in paths) and not inc_aud:
            dock.chk_audio.setChecked(True)
            inc_aud = True

        for p in paths:
            resolved = resolve_cross_platform_path(p) or p
            ext = os.path.splitext(resolved)[1].lower()
            if ((inc_img and ext in IMAGE_EXTENSIONS) or (inc_vid and ext in VIDEO_EXTENSIONS) or (inc_aud and ext in AUDIO_EXTENSIONS)):
                if resolved not in valid:
                    valid.append(resolved)
        valid.sort()
        if not valid:
            return

        resolved_target = resolve_cross_platform_path(target_file) or target_file if target_file else None
        self.player.engine.session_queue = list(valid)
        self.player.controls.info_label.setText(f"Queue: {len(self.player.engine.session_queue)}")

        chosen_file = resolved_target if (resolved_target and resolved_target in valid) else valid[0]
        try:
            self.player.engine.current_index = self.player.engine.session_queue.index(chosen_file)
        except ValueError:
            self.player.engine.current_index = 0

        if auto_play:
            self.player.play_current()
            sp = self.player.slideshow_player
            if sp and sp.isVisible():
                sp.load_new_media(chosen_file, new_queue=self.player.engine.session_queue)
        else:
            target_to_stage = self.player.engine.session_queue[self.player.engine.current_index]
            self.player.engine.prepare_media(target_to_stage)
            disp_title = os.path.basename(target_to_stage)
            self.player.setWindowTitle(f"Ready: {disp_title} ({len(self.player.engine.session_queue)} items)")
            self.player.controls.play_btn.setIcon(svg_icon("play"))
            if seek_ms > 0:
                QTimer.singleShot(300, lambda: self.player.engine.set_position(seek_ms))

    def play_from_history(self, path: str):
        resolved = resolve_cross_platform_path(path) or path
        self.player.exit_isolated_cut_mode()
        folder = os.path.dirname(resolved)
        if folder and os.path.exists(folder):
            self.set_last_media_folder(folder)
            folder_paths = [os.path.join(r, f) for r, _, fs in os.walk(folder) for f in fs]
            folder_paths.sort()
            self.filter_and_queue(folder_paths, auto_play=True, target_file=resolved)
        else:
            self.player.engine.session_queue = [resolved]
            self.player.engine.current_index = 0
            self.player.play_current()
