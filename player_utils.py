# player_utils.py
import functools
import importlib.abc
import importlib.util
import os
import re
import sys

from PySide6.QtGui import QAction, QColor, QIcon, QImage, QPalette
from PySide6.QtWidgets import QApplication, QMenu, QMenuBar


class SafeStream:
    """Guards against stdout/stderr handle errors in windowless environments."""
    def write(self, data):
        pass

    def flush(self):
        pass


class LooseScriptFinder(importlib.abc.MetaPathFinder):
    """Allows dropping updated .py files next to frozen executables without rebuilding."""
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


def _clean_action_text(text: str) -> str:
    """
    Ensures action and menu text displays literal ampersands in Qt:
    - Preserves escaped '&&' as '&&' so Qt displays an actual '&'.
    - Escapes standalone ' & ' to ' && ' so Qt does not consume it as a mnemonic accelerator ('_').
    - Strips mnemonic shortcut prefixes (e.g. '&File' -> 'File').
    """
    if not isinstance(text, str):
        return text

    token = "__LITERAL_AMP_TOKEN__"
    s = text.replace("&&", token)
    s = re.sub(r'&(?=\s|$)', token, s)
    s = re.sub(r'&(?=\S)', '', s)
    return s.replace(token, "&&")


def install_global_ampersand_fix():
    """Globally hooks QAction, QMenu, and QMenuBar methods to ensure literal ampersands render properly."""
    orig_qaction_set_text = QAction.setText

    @functools.wraps(orig_qaction_set_text)
    def patched_qaction_set_text(self, text: str):
        return orig_qaction_set_text(self, _clean_action_text(text))

    QAction.setText = patched_qaction_set_text

    orig_qaction_init = QAction.__init__

    @functools.wraps(orig_qaction_init)
    def patched_qaction_init(self, *args, **kwargs):
        if args:
            args_list = list(args)
            if isinstance(args_list[0], str):
                args_list[0] = _clean_action_text(args_list[0])
            elif len(args_list) > 1 and isinstance(args_list[1], str):
                args_list[1] = _clean_action_text(args_list[1])
            args = tuple(args_list)
        if "text" in kwargs and isinstance(kwargs["text"], str):
            kwargs["text"] = _clean_action_text(kwargs["text"])
        return orig_qaction_init(self, *args, **kwargs)

    QAction.__init__ = patched_qaction_init

    orig_qmenu_add_action = QMenu.addAction

    @functools.wraps(orig_qmenu_add_action)
    def patched_qmenu_add_action(self, *args, **kwargs):
        if args:
            args_list = list(args)
            if isinstance(args_list[0], str):
                args_list[0] = _clean_action_text(args_list[0])
            elif len(args_list) > 1 and isinstance(args_list[1], str):
                args_list[1] = _clean_action_text(args_list[1])
            elif isinstance(args_list[0], QAction):
                act = args_list[0]
                cur_text = act.text()
                if cur_text:
                    cleaned = _clean_action_text(cur_text)
                    if cur_text != cleaned:
                        act.setText(cleaned)
            args = tuple(args_list)
        if "text" in kwargs and isinstance(kwargs["text"], str):
            kwargs["text"] = _clean_action_text(kwargs["text"])
        return orig_qmenu_add_action(self, *args, **kwargs)

    QMenu.addAction = patched_qmenu_add_action

    orig_qmenu_set_title = QMenu.setTitle

    @functools.wraps(orig_qmenu_set_title)
    def patched_qmenu_set_title(self, title: str):
        return orig_qmenu_set_title(self, _clean_action_text(title))

    QMenu.setTitle = patched_qmenu_set_title

    orig_qmenu_add_menu = QMenu.addMenu

    @functools.wraps(orig_qmenu_add_menu)
    def patched_qmenu_add_menu(self, *args, **kwargs):
        if args:
            args_list = list(args)
            if isinstance(args_list[0], str):
                args_list[0] = _clean_action_text(args_list[0])
            elif isinstance(args_list[0], QMenu):
                cur_title = args_list[0].title()
                if cur_title:
                    args_list[0].setTitle(_clean_action_text(cur_title))
            args = tuple(args_list)
        if "title" in kwargs and isinstance(kwargs["title"], str):
            kwargs["title"] = _clean_action_text(kwargs["title"])
        return orig_qmenu_add_menu(self, *args, **kwargs)

    QMenu.addMenu = patched_qmenu_add_menu

    orig_qmenubar_add_action = QMenuBar.addAction

    @functools.wraps(orig_qmenubar_add_action)
    def patched_qmenubar_add_action(self, *args, **kwargs):
        if args:
            args_list = list(args)
            if isinstance(args_list[0], str):
                args_list[0] = _clean_action_text(args_list[0])
            elif len(args_list) > 1 and isinstance(args_list[1], str):
                args_list[1] = _clean_action_text(args_list[1])
            elif isinstance(args_list[0], QAction):
                act = args_list[0]
                cur_text = act.text()
                if cur_text:
                    cleaned = _clean_action_text(cur_text)
                    if cur_text != cleaned:
                        act.setText(cleaned)
            args = tuple(args_list)
        if "text" in kwargs and isinstance(kwargs["text"], str):
            kwargs["text"] = _clean_action_text(kwargs["text"])
        return orig_qmenubar_add_action(self, *args, **kwargs)

    QMenuBar.addAction = patched_qmenubar_add_action

    orig_qmenubar_add_menu = QMenuBar.addMenu

    @functools.wraps(orig_qmenubar_add_menu)
    def patched_qmenubar_add_menu(self, *args, **kwargs):
        if args:
            args_list = list(args)
            if isinstance(args_list[0], str):
                args_list[0] = _clean_action_text(args_list[0])
            elif isinstance(args_list[0], QMenu):
                cur_title = args_list[0].title()
                if cur_title:
                    args_list[0].setTitle(_clean_action_text(cur_title))
            args = tuple(args_list)
        if "title" in kwargs and isinstance(kwargs["title"], str):
            kwargs["title"] = _clean_action_text(kwargs["title"])
        return orig_qmenubar_add_menu(self, *args, **kwargs)

    QMenuBar.addMenu = patched_qmenubar_add_menu


def block_av1_spam(mode, context, message):
    ignore_list = [
        "serious error", "pixel format", "hardware", "d3d11", "0x80004001",
        "nowrapper", "av1", "vaapi", "hwaccel", "profile 100", "unref short failure",
        "h264", "mmco", "savestate", "objectname"
    ]
    if any(s in message.lower() for s in ignore_list):
        return
    if sys.stdout is not None:
        try:
            sys.stdout.write(f"[System Log] {message}\n")
            sys.stdout.flush()
        except Exception:
            pass


def resolve_player_icon(base_dir: str):
    for direct_name in ("play.png", "play.ico"):
        direct_path = os.path.join(base_dir, direct_name)
        if os.path.isfile(direct_path):
            return direct_path

    candidates = [
        os.path.normpath(os.path.join(getattr(sys, "_MEIPASS", ""), "Tools", "media_player", "play.png")) if getattr(sys, "frozen", False) else "",
        os.path.normpath(os.path.join(getattr(sys, "_MEIPASS", ""), "Tools", "media_player", "play.ico")) if getattr(sys, "frozen", False) else "",
        os.path.normpath(os.path.join(getattr(sys, "_MEIPASS", ""), "play.png")) if getattr(sys, "frozen", False) else "",
        os.path.normpath(os.path.join(getattr(sys, "_MEIPASS", ""), "play.ico")) if getattr(sys, "frozen", False) else "",
        os.path.normpath(os.path.join(base_dir, "..", "..", "Tools", "media_player", "play.png")),
        os.path.normpath(os.path.join(base_dir, "..", "..", "Tools", "media_player", "play.ico")),
        os.path.normpath(os.path.join(base_dir, "..", "..", "MrCoopersPydocs", "play.png")),
        os.path.normpath(os.path.join(base_dir, "..", "..", "MrCoopersPydocs", "play.ico")),
        os.path.normpath(os.path.join(base_dir, "..", "..", "icon.png")),
        os.path.normpath(os.path.join(base_dir, "..", "..", "icon.ico")),
    ]
    for ip in candidates:
        if ip and os.path.exists(ip):
            if sys.platform.startswith("linux") and ip.lower().endswith(".ico"):
                png_counterpart = os.path.splitext(ip)[0] + ".png"
                if os.path.exists(png_counterpart):
                    return png_counterpart
                try:
                    qimg = QImage(ip)
                    if not qimg.isNull():
                        qimg.save(png_counterpart, "PNG")
                        return png_counterpart
                except Exception:
                    pass
            return ip
    return None


def apply_global_dark_theme(app: QApplication):
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(26, 26, 26))
    palette.setColor(QPalette.WindowText, QColor(240, 240, 240))
    palette.setColor(QPalette.Base, QColor(18, 18, 18))
    palette.setColor(QPalette.AlternateBase, QColor(32, 32, 32))
    palette.setColor(QPalette.ToolTipBase, QColor(255, 255, 255))
    palette.setColor(QPalette.ToolTipText, QColor(20, 20, 20))
    palette.setColor(QPalette.Text, QColor(240, 240, 240))
    palette.setColor(QPalette.Button, QColor(42, 42, 42))
    palette.setColor(QPalette.ButtonText, QColor(240, 240, 240))
    palette.setColor(QPalette.BrightText, QColor(255, 80, 80))
    palette.setColor(QPalette.Link, QColor(42, 130, 218))
    palette.setColor(QPalette.Highlight, QColor(0, 120, 215))
    palette.setColor(QPalette.HighlightedText, QColor(255, 255, 255))
    palette.setColor(QPalette.Disabled, QPalette.Text, QColor(120, 120, 120))
    palette.setColor(QPalette.Disabled, QPalette.WindowText, QColor(120, 120, 120))
    palette.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(120, 120, 120))
    app.setPalette(palette)

    app.setStyleSheet("""
        QMainWindow { background-color: #121212; }
        QMenuBar { background-color: #1f1f1f; color: #ffffff; border-bottom: 1px solid #333333; }
        QMenuBar::item { background: transparent; padding: 4px 10px; color: #ffffff; }
        QMenuBar::item:selected { background-color: #0078d7; color: #ffffff; }
        QMenu { background-color: #242424; color: #ffffff; border: 1px solid #3d3d3d; }
        QMenu::item:selected { background-color: #0078d7; color: #ffffff; }
        QMenu::separator { height: 1px; background-color: #444444; margin: 4px 0px; }
        QToolTip { background-color: #2a2a2a; color: #ffffff; border: 1px solid #555555; padding: 4px; }
    """)