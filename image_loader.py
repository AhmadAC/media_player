# image_loader.py
"""Shared image discovery and decoding, including HEIC/HEIF via pillow-heif."""
import os
import sys

from PySide6.QtGui import QColorSpace, QImage, QImageReader

HEIF_EXTENSIONS = ('.heic', '.heif', '.hif')
SVG_EXTENSIONS = ('.svg', '.svgz')
ANIMATED_EXTENSIONS = ('.gif', '.webp')
IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.bmp', '.gif', '.tiff', '.webp') + SVG_EXTENSIONS + HEIF_EXTENSIONS

HEIF_INSTALL_HINT = "HEIC support requires: pip install pillow pillow-heif"

_heif_checked = False
_heif_modules = None


def _get_heif():
    """Lazily imports Pillow and pillow-heif and registers the HEIF opener once."""
    global _heif_checked, _heif_modules
    if not _heif_checked:
        _heif_checked = True
        try:
            from PIL import Image, ImageOps
            from pillow_heif import register_heif_opener
            register_heif_opener()
            _heif_modules = (Image, ImageOps)
        except ImportError:
            _heif_modules = None
    return _heif_modules


def is_image_file(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS


def dialog_patterns(extensions) -> str:
    """Builds a file dialog pattern list in both cases (IMG_0001.HEIC on Linux)."""
    patterns = []
    for ext in extensions:
        patterns.append(f"*{ext}")
        patterns.append(f"*{ext.upper()}")
    return " ".join(patterns)


def _load_with_pillow(path: str) -> QImage:
    modules = _get_heif()
    if modules is None:
        return QImage()
    Image, ImageOps = modules
    with Image.open(path) as source:
        icc_profile = source.info.get("icc_profile")
        rgba = ImageOps.exif_transpose(source).convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    image = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888).copy()

    # iPhone photos are usually Display P3; convert so colours are not washed out
    if icc_profile:
        space = QColorSpace.fromIccProfile(icc_profile)
        if space.isValid():
            image.setColorSpace(space)
            image.convertToColorSpace(QColorSpace(QColorSpace.SRgb))
    return image


def load_image(path: str):
    """Returns (QImage, error_text). The QImage is null when decoding failed."""
    is_heif = os.path.splitext(path)[1].lower() in HEIF_EXTENSIONS
    error = ""
    if is_heif:
        try:
            image = _load_with_pillow(path)
            if not image.isNull():
                return image, ""
        except Exception as exc:
            error = str(exc)
            if sys.stdout:
                sys.stdout.write(f"HEIF decode error for {path}: {exc}\n")

    reader = QImageReader(path)
    reader.setAutoTransform(True)
    image = reader.read()
    if not image.isNull():
        return image, ""

    if is_heif and _get_heif() is None:
        return image, HEIF_INSTALL_HINT
    return image, error or reader.errorString()
