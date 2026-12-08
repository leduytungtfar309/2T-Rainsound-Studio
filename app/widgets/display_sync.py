"""Bộ đồng bộ tần số quét màn hình 30–120 Hz/FPS (Display Sync & Delta-Time Precision Pacing):
- Tự động nhận diện tần số quét thực tế của màn hình (vd: 60Hz, 75Hz, 100Hz, 120Hz, 144Hz -> kẹp mượt 30–120 FPS).
- Cho phép tùy chọn thủ công 30 / 60 / 90 / 120 Hz/FPS hoặc Tự động theo màn hình.
- Sử dụng Qt.TimerType.PreciseTimer kết hợp chuẩn hóa theo delta-time (dt) giúp mọi hoạt ảnh kính lỏng,
  khúc xạ quang học, thanh phát và thanh tiến độ chạy mượt tuyệt đối ở đúng tốc độ màn hình.
"""
import math
from typing import Union

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QWidget

VALID_REFRESH_MODES = ("auto", 30, 60, 90, 120)


class DisplayRefreshController(QObject):
    """Điều phối tần số quét hoạt ảnh toàn ứng dụng (30–120 Hz/FPS)."""

    refresh_rate_changed = Signal(int)  # Phát tín hiệu target_fps mới (30..120)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mode: Union[str, int] = "auto"
        self._detected_hz: int = 60
        self._target_fps: int = 60
        self.refresh_detected_screen_hz()

    def refresh_detected_screen_hz(self, widget: QWidget = None) -> int:
        hz = 60.0
        try:
            screen = widget.screen() if widget is not None else None
            if screen is None:
                app = QApplication.instance()
                screen = app.primaryScreen() if app is not None else None
            if screen is not None:
                raw = float(screen.refreshRate() or 60.0)
                if 24.0 <= raw <= 480.0:
                    hz = raw
        except Exception:
            hz = 60.0
        self._detected_hz = max(30, min(120, int(round(hz))))
        self._recompute_target()
        return self._detected_hz

    def detected_screen_hz(self) -> int:
        return self._detected_hz

    def mode(self) -> Union[str, int]:
        return self._mode

    def target_fps(self) -> int:
        return self._target_fps

    def frame_interval_ms(self) -> int:
        """Chu kỳ timer chính xác cho hoạt ảnh tương tác (8ms ở 120Hz, 11ms ở 90Hz, 16ms ở 60Hz, 33ms ở 30Hz)."""
        return max(8, int(round(1000.0 / max(30, min(120, self._target_fps)))))

    def backdrop_interval_ms(self) -> int:
        """Chu kỳ timer cho nền sóng kính Tahoe (tối đa 60 FPS ở màn hình 90–120Hz để cực mượt mà vẫn nhẹ GPU/CPU)."""
        bd_fps = max(30, min(60, self._target_fps))
        return max(16, int(round(1000.0 / bd_fps)))

    def set_mode(self, mode: Union[str, int]) -> int:
        if isinstance(mode, str):
            low = mode.strip().lower()
            if low == "auto":
                self._mode = "auto"
            else:
                try:
                    val = int(low)
                    self._mode = max(30, min(120, val))
                except ValueError:
                    self._mode = "auto"
        else:
            try:
                self._mode = max(30, min(120, int(mode)))
            except Exception:
                self._mode = "auto"
        prev = self._target_fps
        self._recompute_target()
        if self._target_fps != prev:
            self.refresh_rate_changed.emit(self._target_fps)
        return self._target_fps

    def _recompute_target(self):
        if self._mode == "auto":
            self._target_fps = max(30, min(120, self._detected_hz))
        else:
            self._target_fps = max(30, min(120, int(self._mode)))

    def configure_timer(self, timer: QTimer, backdrop: bool = False):
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setInterval(self.backdrop_interval_ms() if backdrop else self.frame_interval_ms())

    @staticmethod
    def damp_factor(rate_per_sec: float, dt_sec: float) -> float:
        """Hệ số nội suy hàm mũ bất biến theo tốc độ khung hình (30Hz, 60Hz, 90Hz, 120Hz mượt như nhau)."""
        dt = max(0.001, min(0.08, float(dt_sec)))
        return 1.0 - math.exp(-float(rate_per_sec) * dt)


_GLOBAL_DISPLAY_SYNC: DisplayRefreshController = None


def _clear_global_display_sync(*_args):
    global _GLOBAL_DISPLAY_SYNC
    _GLOBAL_DISPLAY_SYNC = None


def get_display_sync() -> DisplayRefreshController:
    global _GLOBAL_DISPLAY_SYNC
    if _GLOBAL_DISPLAY_SYNC is None:
        app = QApplication.instance()
        _GLOBAL_DISPLAY_SYNC = DisplayRefreshController(parent=app)
        if app is not None:
            _GLOBAL_DISPLAY_SYNC.destroyed.connect(_clear_global_display_sync)
    return _GLOBAL_DISPLAY_SYNC
