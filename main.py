# main.py
import ctypes
import os
import sys

# Resolve base executable directory vs source directory
if getattr(sys, "frozen", False):
    base_dir = os.path.dirname(os.path.abspath(sys.executable))
else:
    base_dir = os.path.dirname(os.path.abspath(__file__))

# Setup safe streams for windowless PyInstaller execution
from player_utils import LooseScriptFinder, SafeStream

if sys.stdout is None:
    try:
        sys.stdout = open(os.devnull, "w", encoding="utf-8", errors="replace")
    except Exception:
        sys.stdout = SafeStream()

if sys.stderr is None:
    try:
        sys.stderr = open(os.devnull, "w", encoding="utf-8", errors="replace")
    except Exception:
        sys.stderr = SafeStream()

if sys.stdin is None:
    try:
        sys.stdin = open(os.devnull, "r", encoding="utf-8", errors="replace")
    except Exception:
        pass

# Hot-reload loose Python scripts
_search_dirs = [
    base_dir,
    os.path.join(base_dir, "_internal"),
    os.path.join(base_dir, "media_player"),
    os.path.join(base_dir, "Tools", "media_player"),
    os.path.dirname(os.path.abspath(__file__)),
]
sys.meta_path.insert(0, LooseScriptFinder(_search_dirs))

# Windows AppUserModelID
if sys.platform.startswith("win"):
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("mrcooper.suite.mediaplayer.1.0")
    except Exception:
        pass

# Backend & Logging environment configuration
os.environ["QT_MEDIA_BACKEND"] = "ffmpeg"
os.environ["LIBVA_MESSAGING_LEVEL"] = "0"
os.environ["QT_FFMPEG_LOG_LEVEL"] = "error"
os.environ["AV_LOG_FORCE_NOCOLOR"] = "1"

if sys.platform.startswith("linux"):
    os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"
    os.environ["QT_IM_MODULE"] = "ibus"
    os.environ["XMODIFIERS"] = "@im=ibus"

from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtWidgets import QApplication

from player_utils import (
    apply_global_dark_theme,
    block_av1_spam,
    install_global_ampersand_fix,
)

# Install the global mnemonic ampersand fix globally for all UI modules
install_global_ampersand_fix()

from svg_icons import svg_icon
from unified_player import UnifiedPlayer


def main():
    qInstallMessageHandler(block_av1_spam)

    app = QApplication.instance()
    is_new = False
    if not app:
        app = QApplication(sys.argv)
        is_new = True

    apply_global_dark_theme(app)

    app.setApplicationName("MrCooperMediaPlayer")
    if sys.platform.startswith("linux"):
        app.setDesktopFileName("media_player")

    app.setWindowIcon(svg_icon("app", size=256))

    window = UnifiedPlayer(base_dir)
    window.showMaximized()

    if is_new:
        sys.exit(app.exec())


if __name__ == "__main__":
    main()