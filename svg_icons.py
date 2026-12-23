# svg_icons.py
"""Inline SVG icons used in place of emoji characters."""
import os
import tempfile

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_PATHS = {
    "file": '<path d="M6 2h8l5 5v15H6z"/><path d="M14 2v5h5"/>',
    "folder": '<path d="M3 6h6l2 3h10v11H3z"/>',
    "external": '<rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
    "laptop": '<rect x="5" y="5" width="14" height="10" rx="1"/><path d="M2 19h20"/>',
    "screens": '<rect x="2" y="7" width="13" height="10" rx="1"/><path d="M9 7V4h13v10h-7"/>',
    "window": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18"/>',
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    'play': '<path d="M7 4l13 8-13 8z" fill="currentColor" stroke="none"/>',
    'pause': '<path d="M6 4h4v16H6zM14 4h4v16h-4z" fill="currentColor" stroke="none"/>',
    'prev': '<path d="M11 6l-8 6 8 6zM21 6l-8 6 8 6z" fill="currentColor" stroke="none"/>',
    'next': '<path d="M3 6l8 6-8 6zM13 6l8 6-8 6z" fill="currentColor" stroke="none"/>',
    'seek_back': '<path d="M3 12a9 9 0 103.2-6.9L3 8"/><path d="M3 3v5h5"/>',
    'seek_fwd': '<path d="M21 12a9 9 0 11-3.2-6.9L21 8"/><path d="M21 3v5h-5"/>',
    'fullscreen': '<path d="M8 3H5a2 2 0 00-2 2v3m18 0V5a2 2 0 00-2-2h-3m0 18h3a2 2 0 002-2v-3M3 16v3a2 2 0 002 2h3"/>',
    'exit_fullscreen': '<path d="M8 3v3a2 2 0 01-2 2H3m18 0h-3a2 2 0 01-2-2V3m0 18v-3a2 2 0 012-2h3M3 16h3a2 2 0 012 2v3"/>',
    'minus': '<path d="M5 12h14"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'volume': '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M16 9a4 4 0 010 6M19 6a8 8 0 010 12"/>',
    'muted': '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M16 9l6 6M22 9l-6 6"/>',
    'reload': '<path d="M20 11a8 8 0 10-2 6.5M20 4v7h-7"/>',
    'save': '<path d="M4 4h13l3 3v13H4z"/><path d="M8 4v5h8V4M8 20v-6h8v6"/>',
    'marker': '<path d="M12 22s7-7 7-12a7 7 0 10-14 0c0 5 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/>',
    'clear': '<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6M14 11v6"/>',
    'app': '<circle cx="12" cy="12" r="10"/><path d="M10 8l6 4-6 4z"/>',
    'check': '<path d="M4 12.5l5 5L20 6" stroke-width="3.5"/>',
    'close': '<path d="M6 6l12 12M18 6L6 18"/>',
    'float': '<path d="M8 8V4h12v12h-4M4 8h12v12H4z"/>',
    'up': '<path d="M5 15l7-7 7 7" stroke-width="3"/>',
    'down': '<path d="M5 9l7 7 7-7" stroke-width="3"/>',
}


def _svg_source(name: str, color: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f'{_PATHS[name].replace("currentColor", color)}</svg>'
    )


def _renderer(name: str, color: str) -> QSvgRenderer:
    return QSvgRenderer(QByteArray(_svg_source(name, color).encode("utf-8")))


def svg_file(name: str, color: str = "#f0f0f0") -> str:
    """Writes the icon to an .svg file, for use in stylesheet url() rules."""
    folder = os.path.join(tempfile.gettempdir(), "unified_media_player_icons")
    path = os.path.join(folder, f"{name}_{color.lstrip('#')}.svg")
    try:
        os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(_svg_source(name, color))
    except OSError:
        pass
    return path.replace("\\", "/")


def arrow_style() -> str:
    """SVG arrows for spin boxes and combo boxes."""
    up, down = svg_file("up"), svg_file("down")
    return f"""
QSpinBox::up-button, QSpinBox::down-button {{
    subcontrol-origin: border; width: 20px; border: none; background: transparent;
}}
QSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-arrow {{ image: url("{up}"); width: 10px; height: 10px; }}
QSpinBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}
"""


def svg_icon(name: str, color: str = "#f0f0f0", size: int = 64) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    _renderer(name, color).render(painter)
    painter.end()
    return QIcon(pixmap)


def audio_placeholder(filename: str, color: str = "#4fc3f7") -> QPixmap:
    """Music note icon with a caption, shown while audio-only files play."""
    width, height = 640, 240
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    _renderer("music", color).render(painter, QRectF((width - 96) / 2, 8, 96, 96))

    font = QFont(painter.font())
    font.setPointSize(18)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(QRectF(0, 120, width, 40), Qt.AlignCenter, "Audio Playback")
    name = painter.fontMetrics().elidedText(filename, Qt.ElideMiddle, width - 20)
    painter.drawText(QRectF(10, 170, width - 20, 40), Qt.AlignCenter, name)
    painter.end()
    return pixmap