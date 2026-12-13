import ctypes
import sys
from pathlib import Path


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> None:
    """Re-launch the current script with UAC elevation."""
    if is_admin():
        return

    params = " ".join(f'"{arg}"' for arg in sys.argv[1:])

    # Frozen build: the executable is its own entry point, so elevate it directly
    # instead of passing it to itself as a script argument.
    if getattr(sys, "frozen", False):
        ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            sys.executable,
            params.strip(),
            None,
            1,
        )
        sys.exit(0)

    script = Path(__file__).resolve().parent.parent / "main.py"
    ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        sys.executable,
        f'"{script}" {params}'.strip(),
        None,
        1,
    )
    sys.exit(0)
