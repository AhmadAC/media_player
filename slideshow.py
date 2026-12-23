# slideshow.py
import sys
import os
import importlib.util
import importlib.abc

class _SafeStream:
    def write(self, data):
        pass
    def flush(self):
        pass

if sys.stdout is None:
    try:
        sys.stdout = open(os.devnull, "w", encoding="utf-8", errors="replace")
    except Exception:
        sys.stdout = _SafeStream()

if sys.stderr is None:
    try:
        sys.stderr = open(os.devnull, "w", encoding="utf-8", errors="replace")
    except Exception:
        sys.stderr = _SafeStream()

if sys.stdin is None:
    try:
        sys.stdin = open(os.devnull, "r", encoding="utf-8", errors="replace")
    except Exception:
        pass

if getattr(sys, "frozen", False):
    base_dir = os.path.dirname(os.path.abspath(sys.executable))
else:
    base_dir = os.path.dirname(os.path.abspath(__file__))

class _LooseScriptFinder(importlib.abc.MetaPathFinder):
    def __init__(self, search_directories):
        self.search_directories = [d for d in search_directories if d and os.path.isdir(d)]

    def find_spec(self, fullname, path, target=None):
        if "." in fullname:
            return None
        for d in self.search_directories:
            candidate = os.path.join(d, f"{fullname}.py")
            if os.path.isfile(candidate):
                try:
                    spec = importlib.util.spec_from_file_location(fullname, candidate)
                    if spec and spec.loader:
                        return spec
                except Exception:
                    pass
        return None

_script_search_dirs = [
    base_dir,
    os.path.join(base_dir, "_internal"),
    os.path.join(base_dir, "media_player"),
    os.path.join(base_dir, "Tools", "media_player"),
    os.path.dirname(os.path.abspath(__file__))
]
sys.meta_path.insert(0, _LooseScriptFinder(_script_search_dirs))

if sys.platform.startswith("linux"):
    os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"
    os.environ["QT_IM_MODULE"] = "ibus"
    os.environ["XMODIFIERS"] = "@im=ibus"

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPalette, QColor

from slideshow_common import (AUDIO_EXTENSIONS, CONFIG_FILE, HISTORY_FILE, VIDEO_EXTENSIONS,
                              ensure_check_icon, get_play_icon)
from image_loader import IMAGE_EXTENSIONS
from slideshow_window import PlayerWindow
from slideshow_settings import SettingsWindow

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(26, 26, 26))
    palette.setColor(QPalette.WindowText, QColor(240, 240, 240))
    palette.setColor(QPalette.Base, QColor(18, 18, 18))
    palette.setColor(QPalette.Text, QColor(240, 240, 240))
    palette.setColor(QPalette.Button, QColor(42, 42, 42))
    palette.setColor(QPalette.ButtonText, QColor(240, 240, 240))
    palette.setColor(QPalette.Highlight, QColor(0, 120, 215))
    palette.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    app.setPalette(palette)
    
    window = SettingsWindow()
    window.show()
    sys.exit(app.exec())
