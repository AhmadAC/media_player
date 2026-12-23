# build.py
"""Builds the one-dir executable:  python build.py"""
import ast
import importlib.util
import shutil
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent
NAME = "MrCoopersMediaPlayer"
APP_DIR = ROOT / "dist" / NAME
ASSETS = ("play.ico", "play.png", "checkmark.png", "requirements.txt")
BUILD_ONLY = {"build.py", "launcher.py"}

# Not used today, but bundled so that later script edits can import them
EXTRA_MODULES = {
    "collections", "concurrent.futures", "configparser", "csv", "dataclasses",
    "datetime", "enum", "glob", "hashlib", "itertools", "logging", "math",
    "pathlib", "queue", "random", "shutil", "sqlite3", "traceback", "typing",
    "urllib.parse", "urllib.request", "uuid", "zipfile",
}


def exists(module):
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def find_imports(scripts):
    """PyInstaller never reads the loose scripts, so list their imports for it."""
    local = {p.stem for p in scripts}
    found = set(EXTRA_MODULES)
    for script in scripts:
        for node in ast.walk(ast.parse(script.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Import):
                found.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                found.add(node.module)
                # "from PIL import Image" imports a submodule
                found.update(f"{node.module}.{a.name}" for a in node.names
                             if node.module.split(".")[0] not in local
                             and exists(f"{node.module}.{a.name}"))
    return sorted(m for m in found if m.split(".")[0] not in local and exists(m))


def main():
    scripts = [p for p in ROOT.glob("*.py") if p.name not in BUILD_ONLY]

    args = [
        str(ROOT / "launcher.py"),
        "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", NAME,
        "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        "--collect-all", "pillow_heif",
        "--hidden-import", "_pillow_heif",
    ]
    if (ROOT / "play.ico").is_file():
        args += ["--icon", str(ROOT / "play.ico")]
    for module in find_imports(scripts):
        args += ["--hidden-import", module]

    PyInstaller.__main__.run(args)

    # Place the editable scripts and assets beside the executable
    for path in scripts + [ROOT / a for a in ASSETS]:
        if path.is_file():
            shutil.copy2(path, APP_DIR / path.name)


if __name__ == "__main__":
    main()
