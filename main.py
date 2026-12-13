"""Aelivrya entry point."""

import faulthandler
import logging
import sys
import threading
from pathlib import Path

# Frozen (PyInstaller) builds run from a temp extraction dir; anchor data files
# next to the real executable so logs/ and config.json persist between runs.
if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import os

os.chdir(ROOT)

from src.admin import is_admin, relaunch_as_admin
from src.logger import setup_logging
from src.ui.app import run_app

def _install_crash_logging() -> None:
    log = logging.getLogger("aelivrya")

    def excepthook(exc_type, exc, tb):
        log.critical("Unhandled exception", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = excepthook

    if hasattr(threading, "excepthook"):
        def thread_hook(args):
            log.critical("Unhandled thread exception in %s", args.thread.name, exc_info=args.exc_value)
        threading.excepthook = thread_hook

    crash_log = ROOT / "logs" / "crash.log"
    crash_log.parent.mkdir(exist_ok=True)
    try:
        faulthandler.enable(open(crash_log, "a", encoding="utf-8"))
    except OSError:
        pass

def main() -> None:
    if not is_admin():
        relaunch_as_admin()
        return

    setup_logging()
    _install_crash_logging()
    run_app()

if __name__ == "__main__":
    main()
