"""Thanh Tiến Độ Xuất Video, Bộ Đếm Thời Gian Hoàn Thành (Elapsed + ETA) & Nhật Ký đặt ở đáy màn hình."""
import time
from typing import Optional
import qtawesome as qta
from PySide6.QtCore import Qt, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from app.widgets.tahoe_controls import TahoeLiquidProgressBar

STATUS_VN = {
    "Pending": "Chờ xuất",
    "Validating": "Đang kiểm tra",
    "Rendering Audio": "Tạo âm thanh",
    "Rendering Intro": "Tạo Intro",
    "Rendering Main": "Tạo cảnh chính",
    "Encoding": "Đóng gói H.265",
    "Verifying": "Kiểm định",
    "Completed": "Hoàn tất",
    "Failed": "Lỗi",
    "Cancelled": "Đã hủy",
}


def format_duration_hms(seconds: float) -> str:
    """Định dạng thời gian gọn gàng chuẩn MM:SS hoặc HH:MM:SS (vd: 00:14, 02:35, 1:04:12)."""
    sec = max(0, int(round(seconds)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


class CircularProgressRingWidget(QWidget):
    """Vòng tròn tiến độ % hoạt ảnh động đồng bộ với thanh trạng thái xuất video."""

    def __init__(self, size: int = 28, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._pct: float = 0.0
        self._state: str = "idle"  # "idle" | "active" | "done" | "warn"
        self._phase: float = 0.0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(40)
        self._anim_timer.timeout.connect(self._on_tick)

    def set_progress(self, pct: float, state: str = "active"):
        self._pct = max(0.0, min(100.0, float(pct)))
        self._state = state
        if state == "active":
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            if self._anim_timer.isActive():
                self._anim_timer.stop()
        self.update()

    def _on_tick(self):
        self._phase = (self._phase + 14.0) % 360.0
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(3.0, 3.0, self.width() - 6.0, self.height() - 6.0)

        p.setPen(QPen(QColor("#243247"), 3.0))
        p.setBrush(QColor(8, 14, 28, 200))
        p.drawEllipse(rect)

        txt = f"{int(round(self._pct))}%"
        txt_col = QColor("#94A3B8")
        if self._state == "done":
            pen = QPen(QColor("#22C55E"), 3.1)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect, 90 * 16, -360 * 16)
            txt = "100"
            txt_col = QColor("#34D399")
        elif self._state == "warn":
            pen = QPen(QColor("#F59E0B"), 3.0)
            p.setPen(pen)
            p.drawArc(rect, 90 * 16, -int((self._pct / 100.0) * 360.0 * 16))
            txt_col = QColor("#FBBF24")
        elif self._state == "active":
            span = max(8.0, (self._pct / 100.0) * 360.0)
            pen = QPen(QColor("#38BDF8"), 3.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect, 90 * 16, int(-span * 16))

            glow = QPen(QColor(224, 242, 254, 215), 2.2)
            glow.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(glow)
            p.drawArc(rect, int((90.0 - self._phase) * 16), -42 * 16)
            txt_col = QColor("#F8FAFC")

        f = QFont(self.font())
        f.setBold(True)
        f.setPixelSize(8 if len(txt) >= 3 else 9)
        p.setFont(f)
        p.setPen(txt_col)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)
        p.end()


class ProgressPanelWidget(QFrame):
    log_toggled = Signal(bool)

    _TIMER_STYLE_IDLE = (
        "QFrame#exportTimerPill {"
        "  background: rgba(15, 23, 42, 0.55);"
        "  border: 1px solid rgba(148, 163, 184, 0.25);"
        "  border-radius: 8px;"
        "}"
    )
    _TIMER_STYLE_ACTIVE = (
        "QFrame#exportTimerPill {"
        "  background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba(14,165,233,0.22), stop:1 rgba(56,189,248,0.14));"
        "  border: 1px solid rgba(56, 189, 248, 0.62);"
        "  border-radius: 8px;"
        "}"
    )
    _TIMER_STYLE_DONE = (
        "QFrame#exportTimerPill {"
        "  background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba(16,185,129,0.26), stop:1 rgba(52,211,153,0.14));"
        "  border: 1px solid rgba(52, 211, 153, 0.72);"
        "  border-radius: 8px;"
        "}"
    )
    _TIMER_STYLE_WARN = (
        "QFrame#exportTimerPill {"
        "  background: rgba(180, 83, 9, 0.24);"
        "  border: 1px solid rgba(251, 191, 36, 0.65);"
        "  border-radius: 8px;"
        "}"
    )

    def __init__(self, parent=None, external_log_view: QPlainTextEdit = None):
        super().__init__(parent)
        self.setObjectName("bottomBar")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # Trạng thái bộ đếm thời gian xuất video & ước tính hoàn thành (ETA)
        self._export_running: bool = False
        self._export_start_ts: float = 0.0
        self._export_elapsed_sec: float = 0.0
        self._total_videos: int = 0
        self._done_videos: int = 0
        self._overall_pct: float = 0.0
        self._video_pct: float = 0.0
        self._smoothed_eta_sec: Optional[float] = None

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(500)
        self._clock_timer.timeout.connect(self._on_clock_tick)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(6)

        p_row = QHBoxLayout()
        p_row.setSpacing(8)

        self.status_ring = CircularProgressRingWidget(size=28, parent=self)
        p_row.addWidget(self.status_ring)

        self.queue_label = QLabel("Sẵn sàng xuất video")
        self.queue_label.setMinimumWidth(130)
        self.queue_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.queue_label.setStyleSheet("font-weight: 700; color: #38BDF8;")
        p_row.addWidget(self.queue_label)

        lbl_v = QLabel("Video:")
        lbl_v.setObjectName("fieldLabel")
        p_row.addWidget(lbl_v)

        self.video_bar = TahoeLiquidProgressBar(accent="cyan")
        self.video_bar.setRange(0, 100)
        self.video_bar.setValue(0)
        self.video_bar.setMinimumWidth(90)
        p_row.addWidget(self.video_bar, stretch=1)

        lbl_b = QLabel("Tổng lô:")
        lbl_b.setObjectName("fieldLabel")
        p_row.addWidget(lbl_b)

        self.batch_bar = TahoeLiquidProgressBar(accent="emerald")
        self.batch_bar.setRange(0, 100)
        self.batch_bar.setValue(0)
        self.batch_bar.setMinimumWidth(90)
        p_row.addWidget(self.batch_bar, stretch=1)

        # Bộ đếm thời gian hoàn thành xuất video (Đã chạy + Dự kiến còn lại / Tổng thời gian hoàn tất)
        self.export_timer_pill = QFrame()
        self.export_timer_pill.setObjectName("exportTimerPill")
        self.export_timer_pill.setStyleSheet(self._TIMER_STYLE_IDLE)
        self.export_timer_pill.setToolTip(
            "Bộ đếm thời gian xuất video trực tiếp: hiển thị thời gian đã chạy, ước tính còn lại (ETA) và tổng thời gian hoàn thành"
        )
        t_lay = QHBoxLayout(self.export_timer_pill)
        t_lay.setContentsMargins(9, 3, 10, 3)
        t_lay.setSpacing(5)

        self.timer_icon_lbl = QLabel()
        self.timer_icon_lbl.setStyleSheet("background: transparent;")
        self.timer_icon_lbl.setPixmap(qta.icon("mdi6.timer-outline", color="#94A3B8").pixmap(15, 15))
        t_lay.addWidget(self.timer_icon_lbl)

        self.timer_label = QLabel("00:00")
        self.timer_label.setObjectName("exportTimerLabel")
        self.timer_label.setStyleSheet(
            "background: transparent; color: #CBD5E1; font-weight: 700; font-size: 12px; "
            "font-family: 'Consolas', 'Cascadia Mono', monospace;"
        )
        t_lay.addWidget(self.timer_label)
        p_row.addWidget(self.export_timer_pill)

        self.toggle_log_btn = QPushButton(" Nhật ký")
        self.toggle_log_btn.setObjectName("ghostBtn")
        self.toggle_log_btn.setIcon(qta.icon("mdi6.console", color="#94A3B8"))
        self.toggle_log_btn.setCheckable(True)
        self.toggle_log_btn.setChecked(False)
        self.toggle_log_btn.toggled.connect(self._on_toggle_log)
        p_row.addWidget(self.toggle_log_btn)

        layout.addLayout(p_row)

        self._external_log = external_log_view is not None
        if external_log_view is not None:
            self.log_view = external_log_view
        else:
            self.log_view = QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setMaximumBlockCount(1500)
            self.log_view.setFixedHeight(110)
            self.log_view.setVisible(False)
            layout.addWidget(self.log_view)

    def _on_toggle_log(self, checked: bool):
        if not self._external_log:
            self.log_view.setVisible(checked)
        self.log_toggled.emit(checked)

    def append_log(self, msg: str):
        self.log_view.appendPlainText(msg)

    # ------------------------------------------------------------------
    # Bộ đếm thời gian hoàn thành xuất video (Elapsed + ETA + Summary)
    # ------------------------------------------------------------------
    def start_export_timer(self, total_videos: int = 1):
        """Bắt đầu đếm thời gian ngay khi khởi chạy xuất 1 video hoặc cả lô."""
        self._export_running = True
        self._export_start_ts = time.perf_counter()
        self._export_elapsed_sec = 0.0
        self._total_videos = max(1, int(total_videos))
        self._done_videos = 0
        self._overall_pct = 0.0
        self._video_pct = 0.0
        self._smoothed_eta_sec = None

        self.export_timer_pill.setStyleSheet(self._TIMER_STYLE_ACTIVE)
        self.timer_icon_lbl.setPixmap(qta.icon("mdi6.timer-sand", color="#38BDF8").pixmap(15, 15))
        self.timer_label.setStyleSheet(
            "background: transparent; color: #E0F2FE; font-weight: 700; font-size: 12px; "
            "font-family: 'Consolas', 'Cascadia Mono', monospace;"
        )
        self.timer_label.setText("00:00 • Đang ước tính...")
        self.status_ring.set_progress(0.0, state="active")
        self._clock_timer.start()

    def _compute_effective_progress_pct(self) -> float:
        """Tính % tiến độ tổng hợp mịn (kết hợp tổng lô + tiến độ video đang xuất) để tính ETA chính xác."""
        if self._total_videos <= 1:
            return max(self._overall_pct, self._video_pct)
        blended = ((self._done_videos + max(0.0, min(100.0, self._video_pct)) / 100.0) / self._total_videos) * 100.0
        return max(self._overall_pct, min(99.5, blended))

    def _on_clock_tick(self):
        if not self._export_running:
            return
        elapsed = max(0.0, time.perf_counter() - self._export_start_ts)
        self._export_elapsed_sec = elapsed
        eff_pct = self._compute_effective_progress_pct()

        elapsed_str = format_duration_hms(elapsed)
        if eff_pct >= 2.0 and elapsed >= 1.0 and eff_pct < 99.8:
            raw_eta = elapsed * ((100.0 - eff_pct) / eff_pct)
            if self._smoothed_eta_sec is None:
                self._smoothed_eta_sec = raw_eta
            else:
                # Làm mượt EMA giúp bộ đếm ngược ETA ổn định, không nhảy số đột ngột
                self._smoothed_eta_sec = 0.72 * self._smoothed_eta_sec + 0.28 * raw_eta
            eta_str = format_duration_hms(max(1.0, self._smoothed_eta_sec))
            self.timer_label.setText(f"{elapsed_str} • Còn ~{eta_str}")
        else:
            self.timer_label.setText(f"{elapsed_str} • Đang ước tính...")

    def finish_export_timer(self, succeeded: int = 0, failed: int = 0) -> float:
        """Dừng bộ đếm khi xuất xong và hiển thị tổng thời gian hoàn thành ngay trên thanh thông báo."""
        self._clock_timer.stop()
        if self._export_running and self._export_start_ts > 0.0:
            self._export_elapsed_sec = max(0.0, time.perf_counter() - self._export_start_ts)
        self._export_running = False
        dur_str = format_duration_hms(self._export_elapsed_sec)

        if succeeded > 0 and failed == 0:
            self.export_timer_pill.setStyleSheet(self._TIMER_STYLE_DONE)
            self.timer_icon_lbl.setPixmap(qta.icon("mdi6.timer-check-outline", color="#34D399").pixmap(15, 15))
            self.timer_label.setStyleSheet(
                "background: transparent; color: #ECFDF5; font-weight: 700; font-size: 12px; "
                "font-family: 'Consolas', 'Cascadia Mono', monospace;"
            )
            self.timer_label.setText(f"Hoàn thành: {dur_str}")
            self.queue_label.setText(f"Hoàn tất {succeeded} video ({dur_str})")
            self.queue_label.setStyleSheet("font-weight: 700; color: #34D399;")
            self.status_ring.set_progress(100.0, state="done")
        else:
            self.export_timer_pill.setStyleSheet(self._TIMER_STYLE_WARN)
            self.timer_icon_lbl.setPixmap(qta.icon("mdi6.timer-alert-outline", color="#FBBF24").pixmap(15, 15))
            self.timer_label.setStyleSheet(
                "background: transparent; color: #FEF3C7; font-weight: 700; font-size: 12px; "
                "font-family: 'Consolas', 'Cascadia Mono', monospace;"
            )
            self.timer_label.setText(f"Dừng: {dur_str}")
            self.queue_label.setText(f"Xong {succeeded} • Lỗi/Hủy {failed} ({dur_str})")
            self.queue_label.setStyleSheet("font-weight: 700; color: #FBBF24;")
            self.status_ring.set_progress(self._overall_pct, state="warn")
        return self._export_elapsed_sec

    def elapsed_export_seconds(self) -> float:
        if self._export_running and self._export_start_ts > 0.0:
            return max(0.0, time.perf_counter() - self._export_start_ts)
        return self._export_elapsed_sec

    def set_video_progress(self, status: str, pct: float):
        st_vn = STATUS_VN.get(status, status)
        self._video_pct = max(0.0, min(100.0, float(pct)))
        self.video_bar.setValue(int(round(pct)))
        self.video_bar.setFormat(f"{st_vn} — {pct:.0f}%")
        ring_st = "done" if status == "Completed" else ("warn" if status in ("Failed", "Cancelled") else ("idle" if status == "Pending" else "active"))
        self.status_ring.set_progress(self._video_pct, state=ring_st)
        if self._export_running:
            self._on_clock_tick()

    def set_batch_progress(self, done_count: int, total_count: int, overall_pct: float, current_name: str):
        self._done_videos = max(0, int(done_count))
        self._total_videos = max(1, int(total_count))
        self._overall_pct = max(0.0, min(100.0, float(overall_pct)))
        self.queue_label.setStyleSheet("font-weight: 700; color: #38BDF8;")
        self.queue_label.setText(f"Đang xuất: {done_count}/{total_count}  •  {current_name}")
        self.batch_bar.setValue(int(round(overall_pct)))
        self.batch_bar.setFormat(f"{overall_pct:.1f}% ({done_count}/{total_count} video)")
        if self._export_running:
            self._on_clock_tick()

    def reset_queue(self):
        self._clock_timer.stop()
        self._export_running = False
        self._export_elapsed_sec = 0.0
        self._smoothed_eta_sec = None
        self._overall_pct = 0.0
        self._video_pct = 0.0
        self.queue_label.setText("Sẵn sàng xuất video")
        self.queue_label.setStyleSheet("font-weight: 700; color: #38BDF8;")
        self.status_ring.set_progress(0.0, state="idle")
        self.video_bar.setValue(0)
        self.video_bar.setFormat("%p%")
        self.batch_bar.setValue(0)
        self.batch_bar.setFormat("%p%")
        self.export_timer_pill.setStyleSheet(self._TIMER_STYLE_IDLE)
        self.timer_icon_lbl.setPixmap(qta.icon("mdi6.timer-outline", color="#94A3B8").pixmap(15, 15))
        self.timer_label.setStyleSheet(
            "background: transparent; color: #CBD5E1; font-weight: 700; font-size: 12px; "
            "font-family: 'Consolas', 'Cascadia Mono', monospace;"
        )
        self.timer_label.setText("00:00")
