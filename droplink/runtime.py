"""Paths for source launches and a portable PyInstaller executable."""

import sys
from pathlib import Path


def app_directory():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_path(name):
    bundled_root = Path(getattr(sys, "_MEIPASS", app_directory()))
    return str(bundled_root / name)
