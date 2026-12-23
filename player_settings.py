# player_settings.py
import json
import os

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtWidgets import QApplication
from side_panels import resolve_cross_platform_path


class PlayerSettingsManager:
    """Encapsulates persistent settings loading and saving."""
    def __init__(self, settings_file: str):
        self.settings_file = settings_file

    def load(self, player):
        player.is_loading_settings = True
        data = {}
        if os.path.exists(self.settings_file):
            try:
                with open(self.settings_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}

        ui_data = data.get("ui", {})
        playback_data = data.get("playback", {})
        media_data = data.get("media", {})

        player.pref_slideshow_visible = bool(ui_data.get("slideshow_visible", True))
        player.pref_cut_visible = bool(ui_data.get("cut_visible", True))
        player.pref_controls_visible = bool(ui_data.get("controls_enabled", True))
        player.pref_menu_visible = bool(ui_data.get("menu_visible", True))
        player.pref_auto_hide = bool(ui_data.get("auto_hide", False))

        geom_hex = ui_data.get("geometry_hex", "")
        geometry_restored = False
        if geom_hex:
            try:
                geometry_restored = player.restoreGeometry(QByteArray.fromHex(geom_hex.encode("ascii")))
            except Exception:
                geometry_restored = False

        screens = QApplication.screens()
        window_in_bounds = any(s.availableGeometry().intersects(player.geometry()) for s in screens)

        if not geometry_restored or not window_in_bounds:
            primary = QApplication.primaryScreen()
            if primary:
                avail = primary.availableGeometry()
                w = max(800, int(avail.width() * 0.8))
                h = max(600, int(avail.height() * 0.8))
                x = avail.x() + (avail.width() - w) // 2
                y = avail.y() + (avail.height() - h) // 2
                player.setGeometry(x, y, w, h)

        player.setWindowState(
            (player.windowState() & ~(Qt.WindowMinimized | Qt.WindowFullScreen))
            | Qt.WindowMaximized
        )

        player.is_programmatic_ui_change = True
        player.slideshow_dock.setVisible(player.pref_slideshow_visible)
        player.cut_dock.setVisible(player.pref_cut_visible)
        player.controls_wrapper.setVisible(player.pref_controls_visible)
        player.menuBar().setVisible(player.pref_menu_visible)
        player.is_programmatic_ui_change = False

        for action, state in [
            (player.toggle_slideshow_action, player.pref_slideshow_visible),
            (player.toggle_cut_action, player.pref_cut_visible),
            (player.toggle_controls_action, player.pref_controls_visible),
            (player.toggle_menu_action, player.pref_menu_visible),
            (player.auto_hide_action, player.pref_auto_hide),
        ]:
            action.blockSignals(True)
            action.setChecked(state)
            action.blockSignals(False)

        try:
            vol_int = int(playback_data.get("volume", 100))
            player.controls.vol_slider.setValue(max(0, min(100, vol_int)))
            if bool(playback_data.get("muted", False)):
                player.controls.set_muted(True)
                player.engine.set_volume(0)
            else:
                player.engine.set_volume(vol_int)
        except (ValueError, TypeError):
            pass

        try:
            speed_val = float(str(playback_data.get("speed", "1.0x")).lower().replace("x", "").strip())
            player.controls.set_speed_value(speed_val)
            player.engine.set_speed(speed_val)
        except (ValueError, TypeError):
            player.controls.set_speed_value(1.0)
            player.engine.set_speed(1.0)

        saved_folder = str(media_data.get("last_folder", ""))
        saved_file = str(media_data.get("last_file", ""))
        saved_pos = media_data.get("last_position", 0)

        player.media_cleared = bool(media_data.get("cleared", False))

        if not player.media_cleared and not saved_file and player.engine.history:
            first_h = player.engine.history[0]
            saved_file = first_h if isinstance(first_h, str) else first_h.get("file_path", "")

        if not player.media_cleared and not saved_folder and hasattr(player.slideshow_dock, "last_media_folder"):
            saved_folder = player.slideshow_dock.last_media_folder
        if not saved_folder and saved_file:
            saved_folder = os.path.dirname(saved_file)

        resolved_folder = resolve_cross_platform_path(saved_folder) if saved_folder else ""
        resolved_file = resolve_cross_platform_path(saved_file) if saved_file else ""
        if resolved_folder and os.path.exists(resolved_folder):
            player.last_media_folder = resolved_folder
            player.slideshow_dock.set_last_folder(resolved_folder)
            try:
                pos_int = int(saved_pos)
            except (ValueError, TypeError):
                pos_int = 0
            QTimer.singleShot(0, lambda: player.populate_queue_from_folder(
                resolved_folder, auto_play=False, target_file=resolved_file, seek_ms=pos_int
            ))
        else:
            player.last_media_folder = ""

        player.is_loading_settings = False

    def save(self, player):
        if getattr(player, "is_loading_settings", False):
            return

        geom_hex = ""
        try:
            geom_hex = player.saveGeometry().toHex().data().decode("ascii")
        except Exception:
            pass

        data = {
            "ui": {
                "slideshow_visible": player.pref_slideshow_visible,
                "cut_visible": player.pref_cut_visible,
                "controls_enabled": player.pref_controls_visible,
                "menu_visible": player.pref_menu_visible,
                "auto_hide": player.pref_auto_hide,
                "is_maximized": player.isMaximized(),
                "geometry_hex": geom_hex,
            },
            "playback": {
                "volume": player.controls.vol_slider.value(),
                "muted": (player.controls.vol_slider.value() == 0),
                "speed": player.controls.speed_combo.currentText(),
            },
            "media": {
                "cleared": player.media_cleared,
                "last_folder": player.last_media_folder,
                "last_file": player.engine.current_filepath or "",
                "last_position": player.engine.get_position() if player.engine.current_filepath else 0,
            },
        }

        try:
            with open(self.settings_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
        except Exception:
            pass