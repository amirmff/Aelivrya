"""Window icon handling: title bar, taskbar and Alt-Tab.

The icon ships in ``assets/``. PyInstaller puts bundled data in a temp directory
(onefile) or ``_internal`` (onedir), so the path is resolved at runtime instead of
being hardcoded.
"""

import logging
import sys
from pathlib import Path
from typing import Optional

logger = logging.getLogger("aelivrya")

APP_ID = "amirmff.Aelivrya"


def asset_path(name: str) -> Optional[Path]:
    """Locate a bundled asset next to the source, the exe, or inside the bundle."""
    candidates: list[Path] = []

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / name)

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "assets" / name)
        candidates.append(exe_dir / "_internal" / "assets" / name)

    candidates.append(Path(__file__).resolve().parents[2] / "assets" / name)

    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def apply_window_icon(window) -> None:
    """Set the window icon, silently keeping the default if anything fails."""
    icon = asset_path("app.ico")
    if icon is not None:
        try:
            window.iconbitmap(str(icon))
            logger.debug("Window icon set from %s", icon)
        except Exception as exc:  # pragma: no cover - platform specific
            logger.debug("Could not set the window icon: %s", exc)
    else:
        logger.debug("app.ico not found - keeping the default window icon")

    # some shells take the window icon from iconphoto rather than iconbitmap
    png = asset_path("icon-56.png")
    if png is not None:
        try:
            import tkinter as tk

            photo = tk.PhotoImage(file=str(png))
            window.iconphoto(True, photo)
            window._icon_photo = photo  # keep a reference
        except Exception:
            logger.debug("iconphoto unavailable", exc_info=True)


def set_app_user_model_id(app_id: str = APP_ID) -> None:
    """Make Windows group the taskbar entry under Aelivrya instead of python.exe."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:  # pragma: no cover - best effort
        logger.debug("Could not set the AppUserModelID")
