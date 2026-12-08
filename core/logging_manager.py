"""Logging manager for application and per-row batch rendering logs (Thread-safe)."""
import logging
import sys
from pathlib import Path
from datetime import datetime
from typing import Callable, List, Optional
from PySide6.QtCore import QObject, Signal


class _LogSignalBridge(QObject):
    log_signal = Signal(str)


class LoggingManager:
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self._bridge = _LogSignalBridge()
        self.logger = logging.getLogger("AutoRainASMR")
        self.logger.setLevel(logging.DEBUG)
        self.logger.handlers.clear()

        formatter = logging.Formatter(
            "[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
        )
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(formatter)
        self.logger.addHandler(console)

    def add_ui_callback(self, callback: Callable[[str], None]):
        # Qt queued connection ensures thread-safe UI updates from background worker threads
        self._bridge.log_signal.connect(callback)

    def log(self, message: str, level: str = "INFO", log_file: Optional[Path] = None):
        ts = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{ts}] [{level}] {message}"
        if level == "ERROR":
            self.logger.error(message)
        elif level == "WARNING":
            self.logger.warning(message)
        else:
            self.logger.info(message)

        if log_file is not None:
            try:
                log_file.parent.mkdir(parents=True, exist_ok=True)
                with open(log_file, "a", encoding="utf-8") as f:
                    f.write(formatted + "\n")
            except Exception:
                pass

        try:
            self._bridge.log_signal.emit(formatted)
        except Exception:
            pass
