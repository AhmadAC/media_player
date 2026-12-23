# image_view.py
"""Image display widget for still images, animated GIF/WebP and SVG files."""
import os

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QImageReader, QMovie, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QSizePolicy

from image_loader import ANIMATED_EXTENSIONS, SVG_EXTENSIONS, load_image

MAX_HOLD_MS = 60000
MAX_MEASURED_FRAMES = 3000
SVG_FRAMES_PER_SECOND = 30


def _animation_duration_ms(path: str) -> int:
    """Length of one animation loop, capped at MAX_HOLD_MS."""
    reader = QImageReader(path)
    total = 0
    for _ in range(MAX_MEASURED_FRAMES):
        if reader.read().isNull():
            break
        total += max(0, reader.nextImageDelay())
        if total >= MAX_HOLD_MS:
            return MAX_HOLD_MS
    return total


class ImageView(QLabel):
    """A QLabel that keeps its picture fitted to the widget and plays animations."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._movie = None
        self._svg = None
        self._still = None
        self._duration_ms = 0
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(1, 1)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)

    def show_file(self, path: str) -> str:
        """Displays the file. Returns an empty string, or the reason it failed."""
        self.clear()
        ext = os.path.splitext(path)[1].lower()

        if ext in SVG_EXTENSIONS:
            return self._show_svg(path)

        if ext in ANIMATED_EXTENSIONS and self._show_movie(path):
            return ""

        image, error = load_image(path)
        if image.isNull():
            return error or "Unsupported or damaged image"
        self._still = QPixmap.fromImage(image)
        self._refresh()
        return ""

    def hold_ms(self, interval_ms: int) -> int:
        """Slide duration: never cuts an animation off before one full loop."""
        return max(interval_ms, self._duration_ms)

    def set_paused(self, paused: bool):
        if self._movie is not None:
            self._movie.setPaused(paused)
        if self._svg is not None and self._svg.animated():
            self._svg.setFramesPerSecond(0 if paused else SVG_FRAMES_PER_SECOND)

    def setPixmap(self, pixmap: QPixmap):
        self._release()
        super().setPixmap(pixmap)

    def setText(self, text: str):
        self._release()
        super().setText(text)

    def clear(self):
        self._release()
        super().clear()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()

    def _show_movie(self, path: str) -> bool:
        reader = QImageReader(path)
        if not reader.supportsAnimation() or reader.imageCount() == 1:
            return False
        movie = QMovie(path, QByteArray(), self)
        if not movie.isValid():
            movie.deleteLater()
            return False
        self._movie = movie
        self._duration_ms = _animation_duration_ms(path)
        movie.frameChanged.connect(self._refresh)
        # Files authored to play once are restarted while they stay on screen
        movie.finished.connect(movie.start)
        movie.start()
        return True

    def _show_svg(self, path: str) -> str:
        renderer = QSvgRenderer(path, self)
        if not renderer.isValid():
            renderer.deleteLater()
            return "Invalid or unsupported SVG file"
        renderer.setAspectRatioMode(Qt.KeepAspectRatio)
        self._svg = renderer
        if renderer.animated():
            renderer.setFramesPerSecond(SVG_FRAMES_PER_SECOND)
            renderer.repaintNeeded.connect(self._refresh)
        self._refresh()
        return ""

    def _release(self):
        if self._movie is not None:
            self._movie.frameChanged.disconnect()
            self._movie.finished.disconnect()
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None
        if self._svg is not None:
            if self._svg.animated():
                self._svg.repaintNeeded.disconnect()
                self._svg.setFramesPerSecond(0)
            self._svg.deleteLater()
            self._svg = None
        self._still = None
        self._duration_ms = 0

    def _refresh(self, *_):
        if self.width() <= 0 or self.height() <= 0:
            return
        if self._svg is not None:
            super().setPixmap(self._render_svg())
            return
        source = self._movie.currentPixmap() if self._movie is not None else self._still
        if source is not None and not source.isNull():
            super().setPixmap(source.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _render_svg(self) -> QPixmap:
        natural = self._svg.defaultSize()
        if natural.isEmpty():
            natural = QSize(self.size())
        target = natural.scaled(self.size(), Qt.KeepAspectRatio).expandedTo(QSize(1, 1))
        ratio = self.devicePixelRatioF()
        pixmap = QPixmap(target * ratio)
        pixmap.setDevicePixelRatio(ratio)
        # White backing keeps dark line art visible on the black player background
        pixmap.fill(Qt.white)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.Antialiasing)
        self._svg.render(painter, QRectF(0, 0, target.width(), target.height()))
        painter.end()
        return pixmap
