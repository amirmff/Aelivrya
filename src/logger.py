import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from src import APP_ROOT

LOG_DIR = APP_ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

_ui_callback: Optional[Callable[[str], None]] = None


def set_ui_callback(callback: Optional[Callable[[str], None]]) -> None:
    global _ui_callback
    _ui_callback = callback


class _UiLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if _ui_callback is None:
            return
        try:
            msg = self.format(record)
            _ui_callback(msg)
        except Exception:
            self.handleError(record)


class _FlushingFileHandler(logging.FileHandler):
    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        self.flush()


def setup_logging() -> logging.Logger:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOG_DIR / f"aelivrya_{timestamp}.log"

    logger = logging.getLogger("aelivrya")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = _FlushingFileHandler(log_file, encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    ui_handler = _UiLogHandler()
    ui_handler.setLevel(logging.INFO)
    ui_handler.setFormatter(formatter)
    logger.addHandler(ui_handler)

    logger.debug("Log file: %s", log_file)
    return logger


def get_latest_log_path() -> Optional[Path]:
    logs = sorted(LOG_DIR.glob("aelivrya_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    return logs[0] if logs else None
