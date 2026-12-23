# slideshow_settings.py
"""Standalone slideshow settings window."""
import json
import os
import sys

from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
                               QPushButton, QLabel, QFileDialog, QCheckBox,
                               QSpinBox, QMessageBox, QGroupBox, QComboBox)
from PySide6.QtGui import QGuiApplication

from image_loader import IMAGE_EXTENSIONS, dialog_patterns
from slideshow_common import (AUDIO_EXTENSIONS, CONFIG_FILE, VIDEO_EXTENSIONS,
                              ensure_check_icon, get_play_icon)
from slideshow_window import PlayerWindow
from svg_icons import arrow_style


class SettingsWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Slideshow Settings")
        self.resize(440, 520)
        
        icon = get_play_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        
        self.selected_files = []
        self.selection_mode = None 
        self.last_folder_path = "" 

        self.music_files = []
        self.music_source_path = ""
        self.music_source_type = "none"

        check_icon = ensure_check_icon()
        self.setStyleSheet(f"""
            QWidget {{
                background-color: #1a1a1a;
                color: #ffffff;
            }}
            QLabel {{
                color: #e0e0e0;
                font-size: 12px;
            }}
            QCheckBox {{
                color: #ffffff;
                spacing: 6px;
            }}
            QCheckBox::indicator {{
                width: 16px;
                height: 16px;
                background-color: #2d2d2d;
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
            QPushButton {{
                background-color: #383838;
                color: #ffffff;
                border: 1px solid #555555;
                padding: 6px;
                border-radius: 4px;
            }}
            QPushButton:hover {{
                background-color: #4a4a4a;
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
                padding: 0 5px;
            }}
            QSpinBox, QComboBox {{
                background-color: #2b2b2b;
                color: #ffffff;
                border: 1px solid #555555;
                padding: 4px;
                border-radius: 4px;
            }}
        """ + arrow_style())
        
        layout = QVBoxLayout()
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        
        self.info_label = QLabel("No files selected")
        self.info_label.setWordWrap(True)
        
        btn_files = QPushButton("Select Files (Images/Videos)")
        btn_files.clicked.connect(self.select_files)
        
        btn_folder = QPushButton("Select Folder")
        btn_folder.clicked.connect(self.select_folder)
        
        options_layout = QVBoxLayout()
        checks_layout = QHBoxLayout()
        self.chk_images = QCheckBox("Include Images")
        self.chk_images.setChecked(True) 
        self.chk_videos = QCheckBox("Include Videos")
        self.chk_videos.setChecked(True) 
        checks_layout.addWidget(self.chk_images)
        checks_layout.addWidget(self.chk_videos)
        
        playback_layout = QHBoxLayout()
        self.chk_loop = QCheckBox("Loop Media Playlist")
        self.chk_loop.setChecked(True)
        self.chk_mute = QCheckBox("Mute Playlist")
        self.chk_mute.setChecked(False)
        playback_layout.addWidget(self.chk_loop)
        playback_layout.addWidget(self.chk_mute)

        options_layout.addLayout(checks_layout)
        options_layout.addLayout(playback_layout)
        
        interval_layout = QHBoxLayout()
        interval_label = QLabel("Image Interval (seconds):")
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(1, 600)
        self.spin_interval.setValue(3) 
        interval_layout.addWidget(interval_label)
        interval_layout.addWidget(self.spin_interval)

        screen_choice_layout = QHBoxLayout()
        screen_choice_label = QLabel("Target Display:")
        self.combo_screen = QComboBox()
        self.refresh_screen_list()
        screen_choice_layout.addWidget(screen_choice_label)
        screen_choice_layout.addWidget(self.combo_screen)

        music_group = QGroupBox("Background Music")
        music_vbox = QVBoxLayout(music_group)
        self.chk_enable_music = QCheckBox("Enable Background Music")
        self.chk_enable_music.setChecked(False)
        music_vbox.addWidget(self.chk_enable_music)

        m_btn_row = QHBoxLayout()
        btn_m_file = QPushButton("Select Song / Music File...")
        btn_m_file.clicked.connect(self.select_music_file)
        btn_m_folder = QPushButton("Select Music Folder...")
        btn_m_folder.clicked.connect(self.select_music_folder)
        m_btn_row.addWidget(btn_m_file)
        m_btn_row.addWidget(btn_m_folder)
        music_vbox.addLayout(m_btn_row)

        self.lbl_music_info = QLabel("No music loaded")
        self.lbl_music_info.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        music_vbox.addWidget(self.lbl_music_info)

        m_loop_row = QHBoxLayout()
        self.chk_loop_music_single = QCheckBox("Loop Single Song")
        self.chk_loop_music_seq = QCheckBox("Loop Music Sequence")
        self.chk_loop_music_seq.setChecked(True)

        self.chk_loop_music_single.toggled.connect(lambda c: self.chk_loop_music_seq.setChecked(False) if c else None)
        self.chk_loop_music_seq.toggled.connect(lambda c: self.chk_loop_music_single.setChecked(False) if c else None)

        m_loop_row.addWidget(self.chk_loop_music_single)
        m_loop_row.addWidget(self.chk_loop_music_seq)
        music_vbox.addLayout(m_loop_row)
        
        self.btn_start = QPushButton("OK - Start Slideshow")
        self.btn_start.setFixedHeight(40)
        self.btn_start.setStyleSheet("font-weight: bold; background-color: #0078d7; color: white;")
        self.btn_start.clicked.connect(self.start_slideshow)
        
        layout.addWidget(QLabel("1. Select Content:"))
        layout.addWidget(btn_files)
        layout.addWidget(btn_folder)
        layout.addWidget(self.info_label)
        layout.addSpacing(10)
        layout.addWidget(QLabel("2. Settings:"))
        layout.addLayout(options_layout)
        layout.addLayout(interval_layout)
        layout.addLayout(screen_choice_layout)
        layout.addWidget(music_group)
        layout.addStretch()
        layout.addWidget(self.btn_start)
        
        self.setLayout(layout)
        self.load_settings()

    def refresh_screen_list(self):
        self.combo_screen.clear()
        screens = QApplication.screens()
        primary = QGuiApplication.primaryScreen()
        for idx, s in enumerate(screens, 1):
            is_pri = (s == primary)
            tag = " (Main / Primary)" if is_pri else f" (External Screen {idx})"
            geo = s.geometry()
            self.combo_screen.addItem(f"{s.name()} [{geo.width()}x{geo.height()}]{tag}", s)

    def select_music_file(self):
        start_dir = self.last_folder_path if (self.last_folder_path and os.path.exists(self.last_folder_path)) else ""
        file_path, _ = QFileDialog.getOpenFileNames(
            self, "Select Song / Music", start_dir, 
            "Audio Files (*.mp3 *.wav *.flac *.aac *.ogg *.m4a *.wma *.opus *.mka);;All Files (*)"
        )
        if file_path:
            self.music_files = file_path
            self.music_source_path = file_path[0]
            self.music_source_type = "file"
            self.chk_enable_music.setChecked(True)
            self.chk_loop_music_single.setChecked(True)
            self.chk_loop_music_seq.setChecked(False)
            self.lbl_music_info.setText(f"Song: {os.path.basename(file_path[0])}")

    def select_music_folder(self):
        start_dir = self.last_folder_path if (self.last_folder_path and os.path.exists(self.last_folder_path)) else ""
        folder = QFileDialog.getExistingDirectory(self, "Select Music Folder", start_dir)
        if folder:
            files = []
            for root, dirs, fnames in os.walk(folder):
                for f in fnames:
                    if os.path.splitext(f)[1].lower() in AUDIO_EXTENSIONS:
                        files.append(os.path.join(root, f))
            files.sort()
            if files:
                self.music_files = files
                self.music_source_path = folder
                self.music_source_type = "folder"
                self.chk_enable_music.setChecked(True)
                self.chk_loop_music_single.setChecked(False)
                self.chk_loop_music_seq.setChecked(True)
                self.lbl_music_info.setText(f"Folder: {os.path.basename(folder)} ({len(files)} tracks)")
            else:
                QMessageBox.information(self, "No Audio", "No supported audio files found in selected folder.")

    def select_files(self):
        start_dir = self.last_folder_path if (self.last_folder_path and os.path.exists(self.last_folder_path)) else ""
        media_exts = dialog_patterns(IMAGE_EXTENSIONS + VIDEO_EXTENSIONS)
        files, _ = QFileDialog.getOpenFileNames(
            self, 
            "Select Media", 
            start_dir, 
            f"Media Files ({media_exts});;All Files (*)"
        )
        if files:
            self.selected_files = files
            self.selection_mode = 'files'
            self.last_folder_path = os.path.dirname(files[0])
            self.info_label.setText(f"{len(files)} specific files selected.")
            
            has_vid = any(os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS for f in files)
            has_img = any(os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS for f in files)
            if has_vid:
                self.chk_videos.setChecked(True)
            if has_img:
                self.chk_images.setChecked(True)

    def select_folder(self):
        start_dir = self.last_folder_path if (self.last_folder_path and os.path.exists(self.last_folder_path)) else ""
        folder = QFileDialog.getExistingDirectory(self, "Select Folder", start_dir)
        if folder:
            self.process_folder_selection(folder)

    def process_folder_selection(self, folder):
        self.last_folder_path = folder
        self.selected_files = []
        for root, dirs, files in os.walk(folder):
            for file in files:
                self.selected_files.append(os.path.join(root, file))
        
        self.selection_mode = 'folder'
        self.info_label.setText(f"Folder selected: {folder}\n({len(self.selected_files)} potential files found)")
        
        has_vid = any(os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS for f in self.selected_files)
        has_img = any(os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS for f in self.selected_files)
        if has_vid and not self.chk_videos.isChecked() and not has_img:
            self.chk_videos.setChecked(True)

    def start_slideshow(self):
        if not self.selected_files:
            QMessageBox.warning(self, "No Files", "Please select files or a folder first.")
            return

        play_images = self.chk_images.isChecked()
        play_videos = self.chk_videos.isChecked()
        
        if not play_images and not play_videos:
            QMessageBox.warning(self, "Selection Error", "Please check at least one media type.")
            return

        final_media = []
        for f in self.selected_files:
            ext = os.path.splitext(f)[1].lower()
            if (play_images and ext in IMAGE_EXTENSIONS) or (play_videos and ext in VIDEO_EXTENSIONS):
                final_media.append(os.path.abspath(f))

        if not final_media:
            QMessageBox.warning(self, "No Valid Media", "No files matching your selection were found.")
            return

        final_media.sort()
        self.save_settings()

        music_to_play = self.music_files if self.chk_enable_music.isChecked() else []
        chosen_screen = self.combo_screen.currentData()

        self.hide()
        self.player_window = PlayerWindow(
            video_files=[f for f in final_media if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS], 
            image_files=[f for f in final_media if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS], 
            image_interval=self.spin_interval.value(),
            loop_enabled=self.chk_loop.isChecked(),
            mute_enabled=self.chk_mute.isChecked(),
            parent_gui=self,
            music_files=music_to_play,
            loop_music_single=self.chk_loop_music_single.isChecked(),
            loop_music_seq=self.chk_loop_music_seq.isChecked(),
            target_screen=chosen_screen,
            start_file=final_media[0],
            playlist=final_media
        )
        self.player_window.show()

    def save_settings(self):
        data = {
            "include_images": self.chk_images.isChecked(),
            "include_videos": self.chk_videos.isChecked(),
            "loop_playlist": self.chk_loop.isChecked(),
            "mute_playlist": self.chk_mute.isChecked(),
            "mute_audio": self.chk_mute.isChecked(),
            "interval": self.spin_interval.value(),
            "selection_mode": self.selection_mode,
            "last_folder_path": self.last_folder_path,
            "last_media_folder": self.last_folder_path,
            "specific_files": self.selected_files if self.selection_mode == 'files' else [],
            "enable_music": self.chk_enable_music.isChecked(),
            "loop_music_single": self.chk_loop_music_single.isChecked(),
            "loop_music_seq": self.chk_loop_music_seq.isChecked(),
            "music_source_path": self.music_source_path,
            "music_source_type": self.music_source_type
        }
        try:
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            if sys.stdout:
                sys.stdout.write(f"Failed to save settings: {e}\n")

    def load_settings(self):
        if not os.path.exists(CONFIG_FILE):
            return
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
            self.chk_images.setChecked(data.get("include_images", True))
            self.chk_videos.setChecked(data.get("include_videos", True))
            self.chk_loop.setChecked(data.get("loop_playlist", True))
            self.chk_mute.setChecked(data.get("mute_playlist", data.get("mute_audio", False)))
            self.spin_interval.setValue(data.get("interval", 3))
            self.selection_mode = data.get("selection_mode")
            self.last_folder_path = data.get("last_folder_path", data.get("last_media_folder", ""))
            
            self.chk_enable_music.setChecked(data.get("enable_music", False))
            self.chk_loop_music_single.setChecked(data.get("loop_music_single", False))
            self.chk_loop_music_seq.setChecked(data.get("loop_music_seq", True))
            self.music_source_path = data.get("music_source_path", "")
            self.music_source_type = data.get("music_source_type", "none")

            if self.music_source_type == "file" and os.path.exists(self.music_source_path):
                self.music_files = [self.music_source_path]
                self.lbl_music_info.setText(f"Song: {os.path.basename(self.music_source_path)}")
            elif self.music_source_type == "folder" and os.path.exists(self.music_source_path):
                files = []
                for root, dirs, fnames in os.walk(self.music_source_path):
                    for f in fnames:
                        if os.path.splitext(f)[1].lower() in AUDIO_EXTENSIONS:
                            files.append(os.path.join(root, f))
                files.sort()
                self.music_files = files
                self.lbl_music_info.setText(f"Folder: {os.path.basename(self.music_source_path)} ({len(files)} tracks)")

            if self.selection_mode == 'folder' and self.last_folder_path:
                if os.path.exists(self.last_folder_path):
                    self.process_folder_selection(self.last_folder_path)
            elif self.selection_mode == 'files':
                saved_files = data.get("specific_files", [])
                valid_files = [f for f in saved_files if os.path.exists(f)]
                if valid_files:
                    self.selected_files = valid_files
                    self.info_label.setText(f"{len(valid_files)} files restored.")
        except Exception as e:
            if sys.stdout:
                sys.stdout.write(f"Failed to load settings: {e}\n")
