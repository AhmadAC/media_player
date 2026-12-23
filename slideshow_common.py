# slideshow_common.py
"""Constants and helpers shared by the slideshow modules."""
import os
import sys

from svg_icons import svg_file, svg_icon

if getattr(sys, "frozen", False):
    base_dir = os.path.dirname(os.path.abspath(sys.executable))
else:
    base_dir = os.path.dirname(os.path.abspath(__file__))

def ensure_check_icon() -> str:
    """Path of the white SVG checkmark used by checkbox stylesheets."""
    return svg_file("check", "#ffffff")

VIDEO_EXTENSIONS = ('.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.av1')
AUDIO_EXTENSIONS = ('.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a', '.wma', '.opus', '.mka')

CONFIG_FILE = os.path.join(base_dir, "slideshow_config.json")
HISTORY_FILE = os.path.join(base_dir, "history.json")

def get_play_icon():
    return svg_icon("app", size=256)
