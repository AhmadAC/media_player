# custom_controls.py
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QPushButton, QSlider,
                               QLabel, QComboBox, QSizePolicy)
from PySide6.QtCore import Qt, Signal, QRect
from PySide6.QtGui import QPainter, QColor

from svg_icons import arrow_style, svg_icon

SPEED_PRESETS = [0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 3.0, 4.0]


class ClickableSlider(QSlider):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cuts = []
        self.pending_cut_start = None

    def set_cuts(self, cuts, pending_start):
        self.cuts = cuts
        self.pending_cut_start = pending_start
        self.update()

    def mousePressEvent(self, event):
        if self.isEnabled() and event.button() == Qt.LeftButton and self.width() > 0:
            val = self.minimum() + ((self.maximum() - self.minimum()) * event.position().x()) / self.width()
            val = max(self.minimum(), min(self.maximum(), int(val)))
            self.setValue(val)
            self.sliderMoved.emit(val)
        super().mousePressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        dur = self.maximum()
        if dur <= 0:
            return

        for start, end in self.cuts:
            x1 = int(self.width() * (start / dur))
            x2 = int(self.width() * (end / dur))
            rect = QRect(x1, 0, max(2, x2 - x1), self.height())
            painter.fillRect(rect, QColor(255, 80, 80, 120))

        if self.pending_cut_start is not None:
            x = int(self.width() * (self.pending_cut_start / dur))
            painter.setBrush(QColor(255, 0, 0))
            painter.drawEllipse(x - 5, self.height() // 2 - 5, 10, 10)


class BottomControls(QWidget):
    play_pause_requested = Signal()
    prev_requested = Signal()
    next_requested = Signal()
    seek_relative_requested = Signal(int)
    cut_requested = Signal()
    seek_requested = Signal(int)
    volume_changed = Signal(int)
    speed_changed = Signal(float)
    slider_interaction = Signal(bool)
    fullscreen_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("BottomControls")
        self.setAttribute(Qt.WA_StyledBackground, True)

        self.isolated_start = None
        self.isolated_end = None
        self.current_speed = 1.0
        self.last_volume = 100

        self.setStyleSheet("""
            QWidget#BottomControls {
                background-color: rgba(24, 24, 24, 204);
                border: 1px solid rgba(255, 255, 255, 45);
                border-radius: 10px;
                color: #ffffff;
            }
            QLabel {
                background-color: transparent;
                color: #f0f0f0;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton {
                background-color: rgba(58, 58, 58, 204);
                color: #ffffff;
                border: 1px solid rgba(255, 255, 255, 45);
                border-radius: 5px;
                padding: 4px 8px;
                min-height: 28px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: rgba(82, 82, 82, 220);
            }
            QPushButton:pressed {
                background-color: rgba(34, 34, 34, 220);
            }
            QPushButton:disabled {
                background-color: rgba(45, 45, 45, 140);
                color: rgba(255, 255, 255, 100);
            }
            QComboBox {
                background-color: rgba(45, 45, 45, 204);
                color: #ffffff;
                border: 1px solid rgba(255, 255, 255, 45);
                border-radius: 5px;
                padding: 2px 4px;
                min-height: 28px;
                font-size: 12px;
            }
            QComboBox QAbstractItemView {
                background-color: rgba(32, 32, 32, 235);
                color: #ffffff;
                selection-background-color: #0078d7;
            }
            QComboBox QAbstractItemView::item {
                min-height: 28px;
                padding: 4px 8px;
            }
            QSlider {
                background-color: transparent;
            }
            QSlider::groove:horizontal {
                height: 8px;
                background: rgba(80, 80, 80, 204);
                border-radius: 4px;
            }
            QSlider::sub-page:horizontal {
                background: rgba(0, 120, 215, 220);
                border-radius: 4px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                border: 1px solid #777777;
                width: 18px;
                margin-top: -5px;
                margin-bottom: -5px;
                border-radius: 9px;
            }
        """ + arrow_style())

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 8, 12, 8)
        main_layout.setSpacing(6)

        # Top row: Timeline slider and labels
        self.time_label = QLabel("00:00")
        self.slider = ClickableSlider(Qt.Horizontal)
        self.slider.setMinimumHeight(24)
        self.duration_label = QLabel("00:00")

        top_row = QHBoxLayout()
        top_row.setSpacing(10)
        top_row.addWidget(self.time_label)
        top_row.addWidget(self.slider)
        top_row.addWidget(self.duration_label)

        # Bottom row: playback controls & tools
        self.prev_btn = QPushButton()
        self.prev_btn.setIcon(svg_icon("prev"))
        self.prev_btn.setToolTip("Skip Previous")
        self.prev_btn.setFixedWidth(36)

        self.seek_back_btn = QPushButton("-10s")
        self.seek_back_btn.setIcon(svg_icon("seek_back"))
        self.seek_back_btn.setToolTip("Jump Back 10 Seconds (Left Arrow)")
        self.seek_back_btn.setMinimumWidth(58)

        self.play_btn = QPushButton()
        self.play_btn.setIcon(svg_icon("play"))
        self.play_btn.setToolTip("Play / Pause (Space)")
        self.play_btn.setFixedWidth(44)

        self.seek_fwd_btn = QPushButton("+10s")
        self.seek_fwd_btn.setIcon(svg_icon("seek_fwd"))
        self.seek_fwd_btn.setToolTip("Jump Forward 10 Seconds (Right Arrow)")
        self.seek_fwd_btn.setMinimumWidth(58)

        self.next_btn = QPushButton()
        self.next_btn.setIcon(svg_icon("next"))
        self.next_btn.setToolTip("Skip Next")
        self.next_btn.setFixedWidth(36)

        self.cut_btn = QPushButton("Cut Marker (Alt+S)")

        self.speed_down_btn = QPushButton()
        self.speed_down_btn.setIcon(svg_icon("minus"))
        self.speed_down_btn.setToolTip("Slow Down Playback")
        self.speed_down_btn.setFixedWidth(28)

        self.speed_combo = QComboBox()
        self.speed_combo.setEditable(True)
        self.speed_combo.setInsertPolicy(QComboBox.NoInsert)
        self.speed_combo.addItems([f"{s:g}x" if s != 1.0 else "1.0x" for s in SPEED_PRESETS])
        self.speed_combo.setCurrentText("1.0x")
        self.speed_combo.setFixedWidth(74)
        self.speed_combo.setToolTip("Playback Speed: choose preset or type custom speed (e.g. 0.2, 0.5, 1, 2, 3, 4)")
        if self.speed_combo.lineEdit():
            self.speed_combo.lineEdit().setAlignment(Qt.AlignCenter)

        self.speed_up_btn = QPushButton()
        self.speed_up_btn.setIcon(svg_icon("plus"))
        self.speed_up_btn.setToolTip("Speed Up Playback")
        self.speed_up_btn.setFixedWidth(28)

        self.mute_btn = QPushButton()
        self.mute_btn.setIcon(svg_icon("volume"))
        self.mute_btn.setToolTip("Mute / Unmute (M)")
        self.mute_btn.setFixedWidth(34)
        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(100)
        self.vol_slider.setFixedWidth(85)
        self.vol_slider.setMinimumHeight(24)

        self.info_label = QLabel("Queue: 0")
        self.info_label.setMinimumWidth(0)
        self.info_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.info_label.setStyleSheet("background-color: transparent; color: #cccccc; font-size: 12px;")

        self.fullscreen_btn = QPushButton()
        self.fullscreen_btn.setIcon(svg_icon("fullscreen"))
        self.fullscreen_btn.setToolTip("Enter Fullscreen (F)")
        self.fullscreen_btn.setFixedWidth(36)

        bot_row = QHBoxLayout()
        bot_row.setSpacing(6)
        bot_row.addWidget(self.prev_btn)
        bot_row.addWidget(self.seek_back_btn)
        bot_row.addWidget(self.play_btn)
        bot_row.addWidget(self.seek_fwd_btn)
        bot_row.addWidget(self.next_btn)
        bot_row.addWidget(self.cut_btn)
        bot_row.addSpacing(8)
        bot_row.addWidget(QLabel("Speed:"))
        bot_row.addWidget(self.speed_down_btn)
        bot_row.addWidget(self.speed_combo)
        bot_row.addWidget(self.speed_up_btn)
        bot_row.addSpacing(8)
        bot_row.addWidget(self.mute_btn)
        bot_row.addWidget(self.vol_slider)
        bot_row.addStretch()
        bot_row.addWidget(self.info_label)
        bot_row.addWidget(self.fullscreen_btn)

        main_layout.addLayout(top_row)
        main_layout.addLayout(bot_row)

        self.prev_btn.clicked.connect(self.prev_requested.emit)
        self.seek_back_btn.clicked.connect(lambda: self.seek_relative_requested.emit(-10000))
        self.play_btn.clicked.connect(self.play_pause_requested.emit)
        self.seek_fwd_btn.clicked.connect(lambda: self.seek_relative_requested.emit(10000))
        self.next_btn.clicked.connect(self.next_requested.emit)
        self.cut_btn.clicked.connect(self.cut_requested.emit)
        self.slider.sliderMoved.connect(self._on_slider_moved)
        self.slider.sliderPressed.connect(lambda: self.slider_interaction.emit(True))
        self.slider.sliderReleased.connect(lambda: self.slider_interaction.emit(False))
        self.vol_slider.valueChanged.connect(self._on_vol_changed)
        self.vol_slider.sliderPressed.connect(lambda: self.slider_interaction.emit(True))
        self.vol_slider.sliderReleased.connect(lambda: self.slider_interaction.emit(False))
        self.speed_down_btn.clicked.connect(lambda: self.step_speed(-1))
        self.speed_up_btn.clicked.connect(lambda: self.step_speed(1))
        self.speed_combo.currentIndexChanged.connect(self._on_combo_index_changed)
        if self.speed_combo.lineEdit():
            self.speed_combo.lineEdit().editingFinished.connect(self._on_speed_entered)
        self.mute_btn.clicked.connect(self.toggle_mute)
        self.fullscreen_btn.clicked.connect(self.fullscreen_requested.emit)

    def set_fullscreen_state(self, is_fullscreen: bool):
        self.fullscreen_btn.setIcon(svg_icon("exit_fullscreen" if is_fullscreen else "fullscreen"))
        self.fullscreen_btn.setToolTip("Exit Fullscreen (Esc / F)" if is_fullscreen else "Enter Fullscreen (F)")

    def _on_vol_changed(self, val):
        if val == 0:
            self.mute_btn.setIcon(svg_icon("muted"))
        else:
            self.mute_btn.setIcon(svg_icon("volume"))
            self.last_volume = val
        self.volume_changed.emit(val)

    def set_volume_silently(self, vol: int):
        vol = max(0, min(100, int(vol)))
        self.vol_slider.blockSignals(True)
        self.vol_slider.setValue(vol)
        self.vol_slider.blockSignals(False)
        if vol == 0:
            self.mute_btn.setIcon(svg_icon("muted"))
        else:
            self.mute_btn.setIcon(svg_icon("volume"))
            self.last_volume = vol

    def set_isolated_range(self, start_ms: int, end_ms: int):
        self.isolated_start = start_ms
        self.isolated_end = end_ms
        self.slider.set_cuts([], None)
        cut_duration = max(0, end_ms - start_ms)
        self.slider.setRange(0, cut_duration)
        self.slider.setValue(0)
        self.time_label.setText(self.format_time(0))
        self.duration_label.setText(self.format_time(cut_duration))
        self.cut_btn.setEnabled(False)
        self.prev_btn.setToolTip("Previous Chapter")
        self.next_btn.setToolTip("Next Chapter")

    def clear_isolated_range(self):
        self.isolated_start = None
        self.isolated_end = None
        self.cut_btn.setEnabled(True)
        self.prev_btn.setToolTip("Skip Previous")
        self.next_btn.setToolTip("Skip Next")

    def _on_slider_moved(self, value):
        if self.isolated_start is not None:
            actual_pos = self.isolated_start + value
            self.seek_requested.emit(actual_pos)
        else:
            self.seek_requested.emit(value)

    def step_speed(self, direction: int):
        if direction < 0:
            lower = [s for s in SPEED_PRESETS if s < self.current_speed - 1e-4]
            target = max(lower) if lower else max(0.1, round(self.current_speed - 0.05, 2))
        else:
            higher = [s for s in SPEED_PRESETS if s > self.current_speed + 1e-4]
            target = min(higher) if higher else min(16.0, round(self.current_speed + 0.5, 2))
        if abs(target - self.current_speed) > 1e-5:
            self.set_speed_value(target)
            self.speed_changed.emit(self.current_speed)

    def _apply_speed_text(self, text: str):
        cleaned = text.lower().replace("x", "").strip()
        try:
            val = float(cleaned)
            if val <= 0:
                return
            val = round(max(0.05, min(val, 16.0)), 4)
            formatted = "1.0x" if val == 1.0 else f"{val:g}x"
            self.speed_combo.blockSignals(True)
            self.speed_combo.setCurrentText(formatted)
            self.speed_combo.blockSignals(False)
            if abs(self.current_speed - val) > 1e-5:
                self.current_speed = val
                self.speed_changed.emit(val)
        except (ValueError, TypeError):
            self.speed_combo.blockSignals(True)
            self.speed_combo.setCurrentText("1.0x" if self.current_speed == 1.0 else f"{self.current_speed:g}x")
            self.speed_combo.blockSignals(False)

    def _on_speed_entered(self):
        self._apply_speed_text(self.speed_combo.currentText())
        if self.speed_combo.lineEdit():
            self.speed_combo.lineEdit().clearFocus()
        self.speed_combo.clearFocus()

    def _on_combo_index_changed(self, index: int):
        if index >= 0:
            self._apply_speed_text(self.speed_combo.itemText(index))

    def set_speed_value(self, speed: float):
        try:
            val = round(max(0.05, min(speed, 16.0)), 4)
            self.current_speed = val
            formatted = "1.0x" if val == 1.0 else f"{val:g}x"
            idx = self.speed_combo.findText(formatted)
            self.speed_combo.blockSignals(True)
            if idx >= 0:
                self.speed_combo.setCurrentIndex(idx)
            else:
                self.speed_combo.setCurrentText(formatted)
            self.speed_combo.blockSignals(False)
        except (ValueError, TypeError):
            pass

    def set_muted(self, muted: bool):
        if muted:
            if self.vol_slider.value() > 0:
                self.last_volume = self.vol_slider.value()
            self.vol_slider.setValue(0)
            self.mute_btn.setIcon(svg_icon("muted"))
        else:
            if self.vol_slider.value() == 0:
                self.vol_slider.setValue(max(10, self.last_volume))
            self.mute_btn.setIcon(svg_icon("volume"))

    def toggle_mute(self):
        if self.vol_slider.value() > 0:
            self.set_muted(True)
        else:
            self.set_muted(False)

    def change_volume(self, delta):
        self.vol_slider.setValue(max(0, min(100, self.vol_slider.value() + delta)))

    def update_times(self, pos, dur=None):
        if self.isolated_start is not None and self.isolated_end is not None:
            cut_duration = max(0, self.isolated_end - self.isolated_start)
            rel_pos = max(0, min(pos - self.isolated_start, cut_duration))
            if not self.slider.isSliderDown():
                self.slider.setValue(rel_pos)
            self.time_label.setText(self.format_time(rel_pos))
            self.duration_label.setText(self.format_time(cut_duration))
        else:
            if dur is not None:
                self.slider.setRange(0, dur)
                self.duration_label.setText(self.format_time(dur))
            if not self.slider.isSliderDown():
                self.slider.setValue(pos)
            self.time_label.setText(self.format_time(pos))

    @staticmethod
    def format_time(ms):
        s, m = (ms // 1000) % 60, (ms // 60000) % 60
        h = (ms // 3600000) % 24
        return f"{h:02}:{m:02}:{s:02}" if h > 0 else f"{m:02}:{s:02}"