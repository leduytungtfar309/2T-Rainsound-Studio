"""Animated luminous symmetric audio waveform visualizer (blue -> violet -> pink) with right-click export volume control."""
import math
import os
from typing import Optional

from PySide6.QtCore import Qt, QPoint, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget


class AudioWaveformBarWidget(QWidget):
    """
    Hoạt ảnh chạy động sóng nhạc đối xứng (tím/xanh/hồng phát sáng):
    - Biên độ phản ánh trực tiếp mức âm lượng gốc video xuất (10% - 150%).
    - Nhấp chuột trái: phát / dừng nghe thử nhanh âm thanh.
    - Nhấp chuột phải: mở menu tùy chỉnh tăng/giảm âm lượng gốc cho video xuất.
    - Cuộn chuột: tăng/giảm nhanh âm lượng ±5%.
    """

    volume_changed = Signal(int)
    toggle_play_requested = Signal()
    context_menu_requested = Signal(QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("audioWaveformBar")
        self.setMinimumSize(150, 30)
        self.setMaximumHeight(32)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._volume_pct: int = 100
        self._playing: bool = False
        self._phase: float = 0.0
        self._hovered: bool = False

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(40)  # ~25 FPS nhẹ nhàng khi chờ, 22ms (~45 FPS) khi đang phát
        self._anim_timer.timeout.connect(self._on_tick)

        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            self._anim_timer.start()

        self.setToolTip(
            "Sóng nhạc âm thanh xuất (100%)\n"
            "• Click chuột trái: Nghe thử / Dừng âm thanh (6s)\n"
            "• Click chuột phải: Tùy chỉnh tăng/giảm âm lượng gốc cho video xuất (10% – 150%)\n"
            "• Cuộn con lăn chuột: Tăng/giảm nhanh ±5%"
        )

    def volume_pct(self) -> int:
        return self._volume_pct

    def set_volume_pct(self, pct: int, emit_signal: bool = False):
        clamped = max(10, min(150, int(pct)))
        if clamped != self._volume_pct:
            self._volume_pct = clamped
            self.setToolTip(
                f"Sóng nhạc âm thanh gốc video xuất: {clamped}%\n"
                "• Click chuột trái: Nghe thử / Dừng âm thanh (6s)\n"
                "• Click chuột phải: Tùy chỉnh tăng/giảm âm lượng gốc cho video xuất (10% – 150%)\n"
                "• Cuộn con lăn chuột: Tăng/giảm nhanh ±5%"
            )
            self.update()
            if emit_signal:
                self.volume_changed.emit(clamped)

    def is_playing(self) -> bool:
        return self._playing

    def set_playing(self, playing: bool):
        self._playing = bool(playing)
        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            self._anim_timer.setInterval(24 if self._playing else 48)
            if self.isVisible() and not self._anim_timer.isActive():
                self._anim_timer.start()
        self.update()

    def _on_tick(self):
        speed = 0.24 if self._playing else 0.075
        self._phase = (self._phase + speed) % (math.pi * 200.0)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen" and not self._anim_timer.isActive():
            self._anim_timer.start()

    def hideEvent(self, event):
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        super().hideEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        win = self.window()
        if win is not None and win.isMinimized():
            if self._anim_timer.isActive():
                self._anim_timer.stop()
        elif self.isVisible() and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            if not self._anim_timer.isActive():
                self._anim_timer.start()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_play_requested.emit()
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.context_menu_requested.emit(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta != 0:
            step = 5 if delta > 0 else -5
            self.set_volume_pct(self._volume_pct + step, emit_signal=True)
            event.accept()
            return
        super().wheelEvent(event)

    def paintEvent(self, event):
        w = float(self.width())
        h = float(self.height())
        if w < 16 or h < 10:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        outer = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        clip_path = QPainterPath()
        clip_path.addRoundedRect(outer, 9.0, 9.0)
        p.setClipPath(clip_path)

        # Nền tím-xanh sâu chuẩn sóng nhạc phát sáng
        bg_grad = QRadialGradient(w * 0.52, h * 0.5, max(w * 0.55, 60.0))
        if self._playing:
            bg_grad.setColorAt(0.0, QColor(76, 29, 149, 175))
            bg_grad.setColorAt(0.55, QColor(30, 19, 68, 210))
            bg_grad.setColorAt(1.0, QColor(10, 15, 34, 235))
        else:
            bg_grad.setColorAt(0.0, QColor(59, 25, 118, 125))
            bg_grad.setColorAt(0.6, QColor(18, 20, 48, 205))
            bg_grad.setColorAt(1.0, QColor(8, 13, 28, 230))
        p.fillRect(outer, bg_grad)

        # Đường trục trung tâm sáng mịn
        cy = h * 0.5
        axis_grad = QLinearGradient(8.0, cy, w - 8.0, cy)
        axis_grad.setColorAt(0.0, QColor(56, 189, 248, 25))
        axis_grad.setColorAt(0.25, QColor(147, 197, 253, 185 if self._playing else 120))
        axis_grad.setColorAt(0.62, QColor(244, 114, 182, 210 if self._playing else 135))
        axis_grad.setColorAt(1.0, QColor(139, 92, 246, 25))
        p.setPen(QPen(axis_grad, 1.15))
        p.drawLine(int(8), int(cy), int(w - 8), int(cy))

        # Sóng nhạc đối xứng nhiều thanh dọc phát sáng (xanh dương -> tím -> hồng neon)
        pad_x = 10.0
        usable_w = max(20.0, w - pad_x * 2.0)
        step_x = 4.2
        bar_count = max(16, int(usable_w / step_x))
        actual_step = usable_w / float(bar_count)
        vol_scale = max(0.18, min(1.22, self._volume_pct / 100.0))
        max_half_h = (h * 0.44) * vol_scale

        # Gradient màu sóng chuẩn ảnh mẫu (xanh dương -> tím sáng -> hồng -> tím)
        wave_grad = QLinearGradient(pad_x, 0.0, w - pad_x, 0.0)
        wave_grad.setColorAt(0.0, QColor(99, 102, 241, 210))
        wave_grad.setColorAt(0.28, QColor(56, 189, 248, 245))
        wave_grad.setColorAt(0.54, QColor(192, 132, 252, 250))
        wave_grad.setColorAt(0.76, QColor(244, 114, 182, 250))
        wave_grad.setColorAt(1.0, QColor(139, 92, 246, 210))

        glow_pen = QPen(wave_grad, 3.2)
        glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        core_pen = QPen(wave_grad, 1.7)
        core_pen.setCapStyle(Qt.PenCapStyle.RoundCap)

        ph = self._phase
        energy_boost = 1.0 if self._playing else 0.58

        for i in range(bar_count):
            t = i / float(max(1, bar_count - 1))
            # Đường bao hình thoi mượt (nhỏ ở 2 đầu, cao ở giữa giống ảnh sóng nhạc)
            envelope = math.sin(t * math.pi) ** 0.72
            # Hòa âm nhiều tần số tạo chuyển động sóng nhạc tự nhiên
            w1 = 0.50 + 0.50 * math.sin(t * 14.0 - ph * 1.45)
            w2 = 0.50 + 0.50 * math.sin(t * 29.0 + ph * 2.15 + 1.1)
            w3 = 0.50 + 0.50 * math.cos(t * 47.0 - ph * 3.1 + 2.4)
            amp = (0.22 + 0.44 * w1 + 0.24 * w2 + 0.16 * w3) * envelope * energy_boost
            half_h = max(1.6, min(h * 0.44, amp * max_half_h))

            x = pad_x + (i + 0.5) * actual_step
            # Lớp hào quang mềm
            p.setOpacity(0.32 if self._playing else 0.20)
            p.setPen(glow_pen)
            p.drawLine(int(round(x)), int(round(cy - half_h)), int(round(x)), int(round(cy + half_h)))
            # Lõi sáng sắc nét
            p.setOpacity(0.95 if self._playing else 0.80)
            p.setPen(core_pen)
            p.drawLine(int(round(x)), int(round(cy - half_h)), int(round(x)), int(round(cy + half_h)))

        p.setOpacity(1.0)
        p.setClipping(False)
        border_col = (
            QColor(168, 85, 247, 195)
            if self._playing
            else (QColor(56, 189, 248, 155) if self._hovered else QColor(99, 102, 241, 88))
        )
        p.setPen(QPen(border_col, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(outer, 9.0, 9.0)
        p.end()
