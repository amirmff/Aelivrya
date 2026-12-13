"""Aelivrya — share a VPN connection over a Wi-Fi hotspot on Windows."""

import sys
from pathlib import Path


def app_root() -> Path:
    """Directory that data files (logs/, config.json) belong to.

    Frozen builds unpack into a temp dir, so anchor on the real executable
    instead of this module's location.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


APP_ROOT = app_root()
