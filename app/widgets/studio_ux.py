"""Tiện ích đa nhiệm & hoạt ảnh mượt cho Studio: Toast nổi fade mượt và trình nghe thử âm thanh đa luồng không đơ UI."""
import copy
import os
import time
import winsound
from pathlib import Path
from typing import Optional
import qtawesome as qta
import soundfile as sf
from PySide6.QtCore import (
    Qt,
    QEvent,
    QObject,
    QPoint,
    QThread,
    QTimer,
    QEasingCurve,
    QPropertyAnimation,
    QParallelAnimationGroup,
    Signal,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QFrame,
    QHBoxLayout,
    QLabel,
    QWidget,
    QGraphicsOpacityEffect,
)

from app.widgets.display_sync import get_display_sync

from core.project_model import VideoRowConfig
from engines.audio.audio_library import AudioLibraryManager
from engines.audio.audio_engine import AudioEngine
from engines.audio.mixer import HybridAudioMixer


class StudioToastOverlay(QFrame):
    """Thông báo nổi Kính Lỏng (Liquid Glass Toast) với hoạt ảnh trượt lên + fade mượt, không cản chuột."""

    _STYLES = {
        "info": (
            "qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,44), stop:0.18 rgba(18,38,70,210), stop:1 rgba(10,22,44,225))",
            "rgba(125, 211, 252, 165)",
            "#F0F9FF",
            "mdi6.information-outline",
        ),
        "success": (
            "qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,44), stop:0.18 rgba(10,56,44,210), stop:1 rgba(6,34,28,225))",
            "rgba(52, 211, 153, 175)",
            "#ECFDF5",
            "mdi6.check-circle-outline",
        ),
        "warning": (
            "qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,255,255,44), stop:0.18 rgba(62,38,10,214), stop:1 rgba(38,22,6,228))",
            "rgba(251, 191, 36, 175)",
            "#FFFBEB",
            "mdi6.alert-outline",
        ),
    }

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setObjectName("studioToast")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 9, 18, 9)
        lay.setSpacing(8)

        self._icon_lbl = QLabel()
        lay.addWidget(self._icon_lbl)

        self._text_lbl = QLabel("")
        self._text_lbl.setStyleSheet("background: transparent; font-weight: 600; font-size: 12px;")
        lay.addWidget(self._text_lbl)

        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)

        self._fade_anim = QPropertyAnimation(self._opacity, b"opacity", self)
        self._pos_anim = QPropertyAnimation(self, b"pos", self)
        self._anim_group = QParallelAnimationGroup(self)
        self._anim_group.addAnimation(self._fade_anim)
        self._anim_group.addAnimation(self._pos_anim)
        self._anim_group.finished.connect(self._on_anim_finished)
        self._fading_out = False
        self._animation_scale = 0.75

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._fade_out)

        self.hide()

    def set_animation_scale(self, scale: float):
        self._animation_scale = max(0.5, min(1.0, float(scale)))

    def _target_pos(self) -> QPoint:
        p = self.parentWidget()
        if p is None:
            return QPoint(0, 0)
        w = min(self.sizeHint().width(), max(180, p.width() - 40))
        h = self.sizeHint().height()
        self.resize(w, h)
        x = (p.width() - w) // 2
        y = max(56, p.height() - h - 78)
        return QPoint(x, y)

    def show_message(self, message: str, kind: str = "info", duration_ms: int = 2300):
        bg, border, fg, ic_name = self._STYLES.get(kind, self._STYLES["info"])
        ic_hex = "#38BDF8" if kind == "info" else ("#34D399" if kind == "success" else "#FBBF24")
        self.setStyleSheet(
            f"QFrame#studioToast {{"
            f"  background-color: {bg};"
            f"  border: 1px solid {border};"
            f"  border-top: 1px solid rgba(255, 255, 255, 195);"
            f"  border-radius: 14px;"
            f"}}"
        )
        self._icon_lbl.setPixmap(qta.icon(ic_name, color=ic_hex).pixmap(16, 16))
        self._text_lbl.setStyleSheet(
            f"background: transparent; color: {fg}; font-weight: 600; font-size: 12px;"
        )
        self._text_lbl.setText(message)
        self.adjustSize()
        end_pt = self._target_pos()
        start_pt = QPoint(end_pt.x(), end_pt.y() + 14)

        self._hide_timer.stop()
        self._anim_group.stop()
        self._fading_out = False
        self.move(start_pt)
        self.show()
        self.raise_()

        dur_in = max(90, int(round(200 * self._animation_scale)))
        self._fade_anim.setDuration(dur_in)
        self._fade_anim.setStartValue(self._opacity.opacity())
        self._fade_anim.setEndValue(0.97)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._pos_anim.setDuration(dur_in)
        self._pos_anim.setStartValue(start_pt)
        self._pos_anim.setEndValue(end_pt)
        self._pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._anim_group.start()
        self._hide_timer.start(max(600, int(duration_ms)))

    def reposition(self):
        if self.parentWidget() is None:
            return
        self.move(self._target_pos())

    def _fade_out(self):
        self._fading_out = True
        self._anim_group.stop()
        cur_pt = self.pos()
        dur_out = max(100, int(round(240 * self._animation_scale)))
        self._fade_anim.setDuration(dur_out)
        self._fade_anim.setStartValue(self._opacity.opacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.InCubic)

        self._pos_anim.setDuration(dur_out)
        self._pos_anim.setStartValue(cur_pt)
        self._pos_anim.setEndValue(QPoint(cur_pt.x(), cur_pt.y() + 10))
        self._pos_anim.setEasingCurve(QEasingCurve.Type.InCubic)
        self._anim_group.start()

    def _on_anim_finished(self):
        if self._fading_out and self._opacity.opacity() <= 0.02:
            self.hide()


class TahoeSmoothScroller(QObject):
    """
    Bộ lọc cuộn quán tính mượt chuẩn macOS Tahoe đồng bộ DisplayRefreshSync (30–120Hz):
    - Cài trực tiếp lên QScrollArea / QTableWidget / QListWidget (viewport) để cuộn bánh xe mượt không giật cục.
    - Bỏ qua khi giữ Ctrl (bảo toàn 100% tính năng Ctrl+Wheel Zoom từng ô) hoặc Shift.
    - Tự động tắt khi chạy offscreen hoặc ở cấu hình Cơ bản để ưu tiên độ trễ tối thiểu.
    """

    def __init__(self, scroll_area: QAbstractScrollArea, enabled: bool = True, parent: Optional[QObject] = None):
        super().__init__(parent or scroll_area)
        self._area = scroll_area
        self._enabled = bool(enabled)
        self._target_val: float = 0.0
        self._current_val: float = 0.0
        self._last_ts: float = time.perf_counter()
        self._timer = QTimer(self)
        self._sync = get_display_sync()
        self._sync.configure_timer(self._timer, backdrop=False)
        self._sync.refresh_rate_changed.connect(self._on_refresh_changed)
        self._timer.timeout.connect(self._on_tick)
        if self._area is not None and self._area.viewport() is not None:
            self._area.viewport().installEventFilter(self)

    def _on_refresh_changed(self, _fps: int):
        self._sync.configure_timer(self._timer, backdrop=False)

    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)
        if not self._enabled and self._timer.isActive():
            self._timer.stop()

    def eventFilter(self, obj, event):
        if not self._enabled or event.type() != QEvent.Type.Wheel:
            return super().eventFilter(obj, event)
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return super().eventFilter(obj, event)
        mods = event.modifiers()
        if mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return super().eventFilter(obj, event)
        dy = event.angleDelta().y()
        if dy == 0:
            return super().eventFilter(obj, event)
        bar = self._area.verticalScrollBar()
        if bar is None or bar.maximum() <= bar.minimum():
            return super().eventFilter(obj, event)

        step = max(24, bar.singleStep() * 3) if bar.singleStep() > 1 else 64
        delta_px = -(dy / 120.0) * float(step)
        if not self._timer.isActive():
            self._current_val = float(bar.value())
            self._target_val = self._current_val
            self._last_ts = time.perf_counter()
        self._target_val = max(
            float(bar.minimum()),
            min(float(bar.maximum()), self._target_val + delta_px),
        )
        if not self._timer.isActive():
            self._timer.start()
        event.accept()
        return True

    def _on_tick(self):
        bar = self._area.verticalScrollBar()
        if bar is None or not self._area.isVisible():
            self._timer.stop()
            return
        now = time.perf_counter()
        dt = max(0.004, min(0.05, now - self._last_ts))
        self._last_ts = now
        diff = self._target_val - self._current_val
        if abs(diff) <= 0.6:
            self._current_val = self._target_val
            bar.setValue(int(round(self._current_val)))
            self._timer.stop()
            return
        # Exponential spring-damper smoothing (~16 rad/s -> crisp & silky at 60/90/120Hz)
        alpha = 1.0 - (2.718281828 ** (-16.5 * dt))
        self._current_val += diff * alpha
        bar.setValue(int(round(self._current_val)))


class _AudioPreviewTask(QThread):
    ready = Signal(int, str, str)  # (request_id, wav_path, label)
    failed = Signal(int, str)  # (request_id, error_msg)

    def __init__(
        self,
        request_id: int,
        base_dir: Path,
        library: AudioLibraryManager,
        row: Optional[VideoRowConfig] = None,
        file_path: Optional[Path] = None,
        duration_sec: float = 6.0,
        label: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.request_id = request_id
        self.base_dir = base_dir
        self.library = library
        self.row = copy.deepcopy(row) if row is not None else None
        self.file_path = file_path
        self.duration_sec = duration_sec
        self.label = label

    def run(self):
        try:
            preview_dir = self.base_dir / "temp" / "previews"
            preview_dir.mkdir(parents=True, exist_ok=True)
            if self.row is not None:
                out_wav = preview_dir / f"preview_async_{self.row.row_id}_{self.request_id % 4}.wav"
                engine = AudioEngine(library=self.library, sample_rate=48000)
                engine.render_preview_wav(self.row, out_wav, duration_sec=self.duration_sec)
                self.ready.emit(self.request_id, str(out_wav.resolve()), self.label)
            elif self.file_path is not None:
                target = self.file_path
                if target.suffix.lower() == ".wav":
                    self.ready.emit(self.request_id, str(target.resolve()), self.label or target.name)
                    return
                mixer = HybridAudioMixer(self.library, sample_rate=48000)
                audio = mixer.load_audio_file_stereo(target, max_duration_sec=self.duration_sec)
                if audio is None or len(audio) == 0:
                    self.failed.emit(self.request_id, f"Không thể giải mã file âm thanh:\n{target}")
                    return
                out_wav = preview_dir / f"lib_preview_{self.request_id % 4}.wav"
                sf.write(str(out_wav), audio, 48000, subtype="PCM_16")
                self.ready.emit(self.request_id, str(out_wav.resolve()), self.label or target.name)
        except Exception as exc:
            self.failed.emit(self.request_id, str(exc))


class AsyncAudioPreviewPlayer(QObject):
    """Trình phát nghe thử âm thanh chạy nền (không gây đứng giao diện khi giải mã MP3/M4A hoặc mix lớp)."""

    playback_started = Signal(str)
    playback_stopped = Signal()
    playback_error = Signal(str)

    def __init__(self, base_dir: Path, library: AudioLibraryManager, parent=None):
        super().__init__(parent)
        self.base_dir = base_dir
        self.library = library
        self._req_id = 0
        self._workers = []

    def play_row(self, row: VideoRowConfig, duration_sec: float = 6.0, loop: bool = False, label: str = ""):
        self.stop()
        self._req_id += 1
        rid = self._req_id
        task = _AudioPreviewTask(
            request_id=rid,
            base_dir=self.base_dir,
            library=self.library,
            row=row,
            duration_sec=duration_sec,
            label=label or row.output_filename,
            parent=self,
        )
        task.ready.connect(lambda r, p, lbl, lp=loop: self._on_ready(r, p, lbl, lp))
        task.failed.connect(self._on_failed)
        task.finished.connect(lambda t=task: self._cleanup_worker(t))
        self._workers.append(task)
        task.start()

    def play_file(self, file_path: Path, max_duration_sec: float = 15.0):
        self.stop()
        if not file_path.exists():
            self.playback_error.emit(f"File không tồn tại trên ổ cứng:\n{file_path}")
            return
        self._req_id += 1
        rid = self._req_id
        if file_path.suffix.lower() == ".wav":
            self._on_ready(rid, str(file_path.resolve()), file_path.name, False)
            return
        task = _AudioPreviewTask(
            request_id=rid,
            base_dir=self.base_dir,
            library=self.library,
            file_path=file_path,
            duration_sec=max_duration_sec,
            label=file_path.name,
            parent=self,
        )
        task.ready.connect(lambda r, p, lbl: self._on_ready(r, p, lbl, False))
        task.failed.connect(self._on_failed)
        task.finished.connect(lambda t=task: self._cleanup_worker(t))
        self._workers.append(task)
        task.start()

    def stop(self):
        self._req_id += 1
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass
        self.playback_stopped.emit()

    def shutdown(self, timeout_ms: int = 2000):
        """Stops playback and waits cleanly for any active background preview threads before widget destruction."""
        self.stop()
        for w in list(self._workers):
            try:
                if w.isRunning():
                    w.wait(timeout_ms)
            except RuntimeError:
                pass
        self._workers.clear()

    def _on_ready(self, request_id: int, wav_path: str, label: str, loop: bool):
        if request_id != self._req_id:
            return
        try:
            flags = winsound.SND_FILENAME | winsound.SND_ASYNC
            if loop:
                flags |= winsound.SND_LOOP
            winsound.PlaySound(None, winsound.SND_PURGE)
            winsound.PlaySound(wav_path, flags)
            self.playback_started.emit(label)
        except Exception as exc:
            self.playback_error.emit(str(exc))

    def _on_failed(self, request_id: int, err: str):
        if request_id != self._req_id:
            return
        self.playback_error.emit(err)

    def _cleanup_worker(self, worker: QThread):
        if worker in self._workers:
            self._workers.remove(worker)
        worker.deleteLater()
