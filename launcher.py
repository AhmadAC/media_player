# launcher.py
"""Frozen entry point. Runs the loose .py files stored next to the executable.

Only this file is compiled into the .exe, so every other script can be edited
or replaced at any time without rebuilding.
"""
import os
import sys
import traceback
from datetime import datetime

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

LOG_FILE = os.path.join(APP_DIR, "error.log")

# Windowed executables start without standard streams
for _name, _mode in (("stdin", "r"), ("stdout", "w"), ("stderr", "w")):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, _mode, encoding="utf-8", errors="replace"))


def log_error(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} ---\n{text}")
    except OSError:
        pass
    sys.stderr.write(text)
    return text


def show_fatal(text):
    if sys.platform.startswith("win"):
        import ctypes
        message = f"{text[-1500:]}\nFull log: {LOG_FILE}"
        ctypes.windll.user32.MessageBoxW(None, message, "Media Player failed to start", 0x10)


def selftest():
    """Import every loose script, so the build fails if a library is missing."""
    import importlib
    sys.dont_write_bytecode = True
    failed = False
    for name in sorted(os.listdir(APP_DIR)):
        if name.endswith(".py") and name != "launcher.py":
            try:
                importlib.import_module(name[:-3])
            except Exception:
                log_error(*sys.exc_info())
                failed = True
    return 1 if failed else 0


def main():
    sys.path.insert(0, APP_DIR)
    if "--selftest" in sys.argv:
        sys.exit(selftest())

    sys.excepthook = log_error  # also records errors raised inside Qt callbacks
    try:
        import runpy
        runpy.run_path(os.path.join(APP_DIR, "main.py"), run_name="__main__")
    except Exception:
        show_fatal(log_error(*sys.exc_info()))
        sys.exit(1)


if __name__ == "__main__":
    main()
