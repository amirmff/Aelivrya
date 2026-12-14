"""Make the process DPI-aware before Tk creates a window.

Without this, Windows renders the app at 96 DPI and scales the whole bitmap up on a
125%/150% display, which softens every glyph and image. customtkinter then scales its
widgets correctly from the real display DPI.
"""

import ctypes
import sys


def enable() -> None:
    if sys.platform != "win32":
        return
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE (Windows 8.1+)
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def display_scale(window) -> float:
    """Effective scale for a window once it exists (1.0, 1.25, 1.5, ...)."""
    if sys.platform != "win32":
        return 1.0
    try:
        dpi = ctypes.windll.user32.GetDpiForWindow(window.winfo_id())
        if dpi:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0
