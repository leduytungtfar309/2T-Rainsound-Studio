"""Các điều khiển Kính Lỏng macOS Tahoe (Liquid Glass) trong suốt & hoạt ảnh 60 FPS:
- TahoeLiquidSlider: Thanh phát & tua video kính mờ trong suốt, vạch chia Intro/Cảnh chính, ống kính phản xạ & preview timecode.
- TahoeLiquidProgressBar: Thanh tiến độ % kính mờ trong suốt với sóng ánh sáng chuyển động và hiệu ứng mượt 60 FPS.
"""
import math
import os
import time
from typing import Callable, Optional

from PySide6.QtCore import Qt, QPointF, QRectF, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QProgressBar, QSlider, QToolTip

from app.widgets.display_sync import get_display_sync


class TahoeLiquidSlider(QSlider):
    """
    Thanh phát & tua video Kính Lỏng macOS Tahoe (macOS 26):
    - Rãnh kính trong suốt nhìn xuyên nền sóng Tahoe, viền khúc xạ quang học phía trên.
    - Hiển thị trực quan phân đoạn Intro (ánh xanh băng) vs Cảnh chính + vạch mốc chuyển cảnh.
    - Nút kéo dạng viên thuốc kính lỏng (Liquid Glass Lens) tự phóng to & phát sáng mượt khi rê/kéo.
    - Click bất kỳ vị trí nào để tua tức thì + hiện tooltip thời gian chính xác khi rê chuột.
    """

    def __init__(self, orientation=Qt.Orientation.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(26)

        self._split_fraction: float = 0.0  # Vị trí chia Intro -> Cảnh chính (0..1)
        self._hover_level: float = 0.0     # 0..1 hoạt ảnh phóng mượt khi rê chuột
        self._hover_target: float = 0.0
        self._hover_frac: Optional[float] = None
        self._dragging: bool = False
        self._playing: bool = False
        self._shimmer_phase: float = 0.0
        self._timecode_formatter: Optional[Callable[[int], str]] = None

        self._anim_timer = QTimer(self)
        self._last_tick_ts: float = time.perf_counter()
        self._sync = get_display_sync()
        self._sync.configure_timer(self._anim_timer, backdrop=False)
        self._sync.refresh_rate_changed.connect(self._on_refresh_changed)
        self._anim_timer.timeout.connect(self._on_anim_tick)

    def _on_refresh_changed(self, _fps: int):
        self._sync.configure_timer(self._anim_timer, backdrop=False)

    def set_split_fraction(self, frac: float):
        clamped = max(0.0, min(1.0, float(frac)))
        if abs(clamped - self._split_fraction) > 1e-4:
            self._split_fraction = clamped
            self.update()

    def set_playing(self, playing: bool):
        self._playing = bool(playing)
        self._ensure_timer()
        self.update()

    def set_timecode_formatter(self, formatter: Optional[Callable[[int], str]]):
        self._timecode_formatter = formatter

    def _ensure_timer(self):
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if is_offscreen:
            self._hover_level = self._hover_target
            return
        need = self._playing or abs(self._hover_level - self._hover_target) > 0.008
        if need and not self._anim_timer.isActive():
            self._last_tick_ts = time.perf_counter()
            self._anim_timer.start()
        elif not need and self._anim_timer.isActive():
            self._anim_timer.stop()

    def _on_anim_tick(self):
        now = time.perf_counter()
        dt = max(0.002, min(0.06, now - self._last_tick_ts))
        self._last_tick_ts = now

        changed = False
        diff = self._hover_target - self._hover_level
        if abs(diff) > 0.006:
            self._hover_level += diff * self._sync.damp_factor(17.0, dt)
            changed = True
        else:
            self._hover_level = self._hover_target

        if self._playing:
            self._shimmer_phase = (self._shimmer_phase + 1.8 * dt) % 1.0
            changed = True

        if changed:
            self.update()
        self._ensure_timer()

    def _track_rect(self) -> QRectF:
        pad_x = 13.0
        track_h = 8.5 + 1.8 * self._hover_level
        cy = self.height() / 2.0
        return QRectF(pad_x, cy - track_h / 2.0, max(12.0, self.width() - pad_x * 2.0), track_h)

    def _pos_to_value(self, x: float) -> int:
        tr = self._track_rect()
        if tr.width() <= 1.0:
            return self.minimum()
        frac = max(0.0, min(1.0, (x - tr.left()) / tr.width()))
        return int(round(self.minimum() + frac * (self.maximum() - self.minimum())))

    def _value_fraction(self) -> float:
        span = max(1, self.maximum() - self.minimum())
        return max(0.0, min(1.0, (self.value() - self.minimum()) / float(span)))

    def enterEvent(self, event):
        self._hover_target = 1.0
        self._ensure_timer()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover_target = 0.0 if not self._dragging else 1.0
        self._hover_frac = None
        self._ensure_timer()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._hover_target = 1.0
            self._ensure_timer()
            val = self._pos_to_value(event.position().x())
            self.setSliderDown(True)
            self.sliderPressed.emit()
            self.setValue(val)
            self.sliderMoved.emit(val)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        tr = self._track_rect()
        x = event.position().x()
        if tr.width() > 1.0:
            self._hover_frac = max(0.0, min(1.0, (x - tr.left()) / tr.width()))
        if self._dragging:
            val = self._pos_to_value(x)
            self.setValue(val)
            self.sliderMoved.emit(val)
        if self._timecode_formatter is not None and self._hover_frac is not None:
            hv = self._pos_to_value(x)
            tip = self._timecode_formatter(hv)
            if tip:
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setSliderDown(False)
            self.sliderReleased.emit()
            if not self.rect().contains(event.position().toPoint()):
                self._hover_target = 0.0
                self._hover_frac = None
            self._ensure_timer()
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        tr = self._track_rect()
        radius = tr.height() / 2.0
        val_frac = self._value_fraction()

        # 1. Rãnh kính lỏng trong suốt (Translucent Tahoe Glass Groove)
        track_path = QPainterPath()
        track_path.addRoundedRect(tr, radius, radius)

        groove_grad = QLinearGradient(tr.left(), tr.top(), tr.left(), tr.bottom())
        groove_grad.setColorAt(0.0, QColor(255, 255, 255, 34))
        groove_grad.setColorAt(0.32, QColor(18, 28, 48, 72))
        groove_grad.setColorAt(0.75, QColor(10, 18, 34, 84))
        groove_grad.setColorAt(1.0, QColor(255, 255, 255, 24))
        painter.fillPath(track_path, groove_grad)

        # 2. Vùng nhận diện phân đoạn Intro (ánh xanh băng trong suốt) + hover preview ghost
        painter.save()
        painter.setClipPath(track_path)

        if 0.02 < self._split_fraction < 0.98:
            intro_w = tr.width() * self._split_fraction
            intro_rect = QRectF(tr.left(), tr.top(), intro_w, tr.height())
            painter.fillRect(intro_rect, QColor(56, 189, 248, 36))

        if self._hover_frac is not None and self._hover_frac > val_frac:
            hx = tr.left() + tr.width() * val_frac
            hw = tr.width() * (self._hover_frac - val_frac)
            painter.fillRect(QRectF(hx, tr.top(), hw, tr.height()), QColor(255, 255, 255, 34))

        # 3. Dải màu kính lỏng đã phát (Luminous Translucent Liquid Fill)
        fill_w = tr.width() * val_frac
        if fill_w > 1.0:
            fill_rect = QRectF(tr.left(), tr.top(), fill_w, tr.height())
            fill_grad = QLinearGradient(tr.left(), tr.top(), tr.left() + max(24.0, fill_w), tr.top())
            fill_grad.setColorAt(0.0, QColor(45, 212, 191, 198))
            fill_grad.setColorAt(0.48, QColor(56, 189, 248, 218))
            fill_grad.setColorAt(1.0, QColor(10, 132, 255, 230))
            painter.fillRect(fill_rect, fill_grad)

            # Lớp phản quang kính trắng mờ ở nửa trên dải đã phát
            gloss_rect = QRectF(tr.left(), tr.top(), fill_w, tr.height() * 0.46)
            gloss_grad = QLinearGradient(0, tr.top(), 0, tr.top() + tr.height() * 0.46)
            gloss_grad.setColorAt(0.0, QColor(255, 255, 255, 118))
            gloss_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(gloss_rect, gloss_grad)

            # Sóng ánh sáng mượt khi đang phát (Playing Liquid Shimmer)
            if self._playing and fill_w > 20.0:
                sx = tr.left() + (fill_w + 60.0) * self._shimmer_phase - 30.0
                sh_grad = QLinearGradient(sx - 28.0, 0, sx + 28.0, 0)
                sh_grad.setColorAt(0.0, QColor(255, 255, 255, 0))
                sh_grad.setColorAt(0.5, QColor(255, 255, 255, 110))
                sh_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
                painter.fillRect(fill_rect, sh_grad)

        # Vạch mốc chuyển cảnh Intro -> Cảnh chính
        if 0.02 < self._split_fraction < 0.98:
            tick_x = tr.left() + tr.width() * self._split_fraction
            painter.setPen(QPen(QColor(224, 242, 254, 190), 1.6))
            painter.drawLine(QPointF(tick_x, tr.top() + 0.5), QPointF(tick_x, tr.bottom() - 0.5))

        painter.restore()

        # 4. Viền kính quang học bên ngoài rãnh (Crisp Optical Specular Rim)
        rim_grad = QLinearGradient(0, tr.top(), 0, tr.bottom())
        rim_grad.setColorAt(0.0, QColor(255, 255, 255, int(92 + 44 * self._hover_level)))
        rim_grad.setColorAt(0.5, QColor(186, 230, 253, int(48 + 30 * self._hover_level)))
        rim_grad.setColorAt(1.0, QColor(255, 255, 255, 42))
        painter.setPen(QPen(rim_grad, 1.0))
        painter.drawPath(track_path)

        # 5. Nút kéo Kính Lỏng dạng viên thuốc quang học (Apple Tahoe Liquid Glass Lens Thumb)
        knob_x = tr.left() + tr.width() * val_frac
        knob_y = tr.center().y()
        kw = 18.0 + 5.0 * self._hover_level
        kh = 13.0 + 3.0 * self._hover_level

        # Vầng hào quang kính mềm phía sau nút
        halo_r = max(kw, kh) * 0.95
        halo = QRadialGradient(QPointF(knob_x, knob_y), halo_r)
        halo.setColorAt(0.0, QColor(100, 210, 255, int(72 + 65 * self._hover_level)))
        halo.setColorAt(1.0, QColor(10, 132, 255, 0))
        painter.fillRect(
            QRectF(knob_x - halo_r, knob_y - halo_r, halo_r * 2.0, halo_r * 2.0),
            halo,
        )

        knob_rect = QRectF(knob_x - kw / 2.0, knob_y - kh / 2.0, kw, kh)
        knob_r = kh / 2.0
        knob_path = QPainterPath()
        knob_path.addRoundedRect(knob_rect, knob_r, knob_r)

        knob_grad = QLinearGradient(knob_rect.left(), knob_rect.top(), knob_rect.left(), knob_rect.bottom())
        knob_grad.setColorAt(0.0, QColor(255, 255, 255, 245))
        knob_grad.setColorAt(0.45, QColor(214, 240, 255, 195))
        knob_grad.setColorAt(1.0, QColor(175, 222, 255, 225))
        painter.fillPath(knob_path, knob_grad)

        # Viền khúc xạ tinh thể của nút kéo
        painter.setPen(QPen(QColor(255, 255, 255, 235), 1.25))
        painter.drawPath(knob_path)

        # Điểm sáng specular bên trong nút kính
        inner_gloss = QRectF(knob_rect.left() + 3.0, knob_rect.top() + 1.8, kw - 6.0, kh * 0.36)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 170))
        painter.drawRoundedRect(inner_gloss, inner_gloss.height() / 2.0, inner_gloss.height() / 2.0)

        painter.end()


class TahoeLiquidProgressBar(QProgressBar):
    """
    Thanh chạy % Kính Lỏng macOS Tahoe (Liquid Glass Progress Bar):
    - Rãnh kính trong suốt hơn hẳn, nhìn xuyên ánh sáng nền Tahoe với viền sáng quang học 2 lớp.
    - Chuyển động % êm ái 60 FPS (smooth easing) + dải ánh sáng lỏng chạy dọc thanh khi đang xuất.
    - Trực quan ở cả trạng thái chờ 0% (viền kính mờ sáng + chữ sắc nét) lẫn đang xuất 1–100%.
    """

    def __init__(self, accent: str = "cyan", parent=None):
        super().__init__(parent)
        self._accent = accent  # "cyan" (Video) hoặc "emerald" (Tổng lô)
        self._display_value: float = 0.0
        self._shimmer_phase: float = 0.0
        self.setFixedHeight(24)
        self.setTextVisible(True)

        self._anim_timer = QTimer(self)
        self._last_tick_ts: float = time.perf_counter()
        self._sync = get_display_sync()
        self._sync.configure_timer(self._anim_timer, backdrop=False)
        self._sync.refresh_rate_changed.connect(self._on_refresh_changed)
        self._anim_timer.timeout.connect(self._on_anim_tick)

    def _on_refresh_changed(self, _fps: int):
        self._sync.configure_timer(self._anim_timer, backdrop=False)

    def setValue(self, value: int):
        super().setValue(value)
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if is_offscreen:
            self._display_value = float(self.value())
            self.update()
            return
        if value <= self.minimum():
            self._display_value = float(self.minimum())
        self._ensure_timer()
        self.update()

    def _fraction(self) -> float:
        span = max(1.0, float(self.maximum() - self.minimum()))
        return max(0.0, min(1.0, (self._display_value - self.minimum()) / span))

    def _ensure_timer(self):
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if is_offscreen:
            return
        target = float(self.value())
        active_fill = self.minimum() < self.value() < self.maximum()
        easing = abs(target - self._display_value) > 0.08
        if (active_fill or easing) and not self._anim_timer.isActive():
            self._last_tick_ts = time.perf_counter()
            self._anim_timer.start()
        elif not (active_fill or easing) and self._anim_timer.isActive():
            self._anim_timer.stop()

    def _on_anim_tick(self):
        now = time.perf_counter()
        dt = max(0.002, min(0.06, now - self._last_tick_ts))
        self._last_tick_ts = now

        target = float(self.value())
        diff = target - self._display_value
        if abs(diff) > 0.08:
            self._display_value += diff * self._sync.damp_factor(15.0, dt)
        else:
            self._display_value = target

        if self.minimum() < self.value() < self.maximum():
            self._shimmer_phase = (self._shimmer_phase + 1.35 * dt) % 1.0

        self.update()
        self._ensure_timer()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        radius = rect.height() / 2.0
        clip_path = QPainterPath()
        clip_path.addRoundedRect(rect, radius, radius)

        # 1. Rãnh kính mờ trong suốt chuẩn macOS Tahoe (Clear Frosted Glass Track)
        bg_grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
        bg_grad.setColorAt(0.0, QColor(255, 255, 255, 34))
        bg_grad.setColorAt(0.24, QColor(24, 38, 66, 62))
        bg_grad.setColorAt(0.76, QColor(14, 24, 44, 72))
        bg_grad.setColorAt(1.0, QColor(255, 255, 255, 22))
        painter.fillPath(clip_path, bg_grad)

        painter.save()
        painter.setClipPath(clip_path)

        # Ánh phản xạ nhẹ ở góc trên trái của kính ngay cả khi 0% (trực quan & có chiều sâu)
        idle_sheen = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.top() + rect.height() * 0.45)
        idle_sheen.setColorAt(0.0, QColor(255, 255, 255, 32))
        idle_sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(QRectF(rect.left(), rect.top(), rect.width(), rect.height() * 0.45), idle_sheen)

        # Vạch chia mức trực quan siêu mảnh (25% / 50% / 75%) bên trong rãnh kính
        painter.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
        for q in (0.25, 0.50, 0.75):
            qx = rect.left() + rect.width() * q
            painter.drawLine(QPointF(qx, rect.top() + 5.0), QPointF(qx, rect.bottom() - 5.0))

        # 2. Phần % đã chạy bằng chất lỏng kính phát sáng (Luminous Liquid Glass Fill)
        frac = self._fraction()
        fill_w = rect.width() * frac
        if fill_w > 1.5:
            fill_rect = QRectF(rect.left(), rect.top(), fill_w, rect.height())
            fill_grad = QLinearGradient(rect.left(), 0, rect.left() + max(32.0, fill_w), 0)
            if self._accent == "emerald":
                fill_grad.setColorAt(0.0, QColor(45, 212, 191, 178))
                fill_grad.setColorAt(0.52, QColor(34, 211, 238, 196))
                fill_grad.setColorAt(1.0, QColor(59, 130, 246, 208))
            else:
                fill_grad.setColorAt(0.0, QColor(56, 189, 248, 186))
                fill_grad.setColorAt(0.55, QColor(10, 132, 255, 206))
                fill_grad.setColorAt(1.0, QColor(99, 102, 241, 204))
            painter.fillRect(fill_rect, fill_grad)

            # Lớp kính bóng specular ở nửa trên phần đang chạy
            top_gloss = QLinearGradient(0, rect.top(), 0, rect.top() + rect.height() * 0.48)
            top_gloss.setColorAt(0.0, QColor(255, 255, 255, 112))
            top_gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(QRectF(rect.left(), rect.top(), fill_w, rect.height() * 0.48), top_gloss)

            # Sóng ánh sáng lỏng chạy lướt qua thanh khi đang xuất (0 < % < 100)
            if 0.01 < frac < 0.995:
                sx = rect.left() + (fill_w + 90.0) * self._shimmer_phase - 45.0
                wave_g = QLinearGradient(sx - 40.0, 0, sx + 40.0, 0)
                wave_g.setColorAt(0.0, QColor(255, 255, 255, 0))
                wave_g.setColorAt(0.5, QColor(255, 255, 255, 108))
                wave_g.setColorAt(1.0, QColor(255, 255, 255, 0))
                painter.fillRect(fill_rect, wave_g)

                # Viền sáng hội tụ (meniscus glow) ngay đầu thanh %
                tip_x = rect.left() + fill_w
                tip_glow = QRadialGradient(QPointF(tip_x, rect.center().y()), rect.height() * 0.9)
                tip_glow.setColorAt(0.0, QColor(255, 255, 255, 170))
                tip_glow.setColorAt(0.5, QColor(186, 230, 253, 80))
                tip_glow.setColorAt(1.0, QColor(186, 230, 253, 0))
                painter.fillRect(fill_rect, tip_glow)

        painter.restore()

        # 3. Viền quang học 2 lớp bên ngoài (Tahoe Refractive Specular Border)
        border_grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        border_grad.setColorAt(0.0, QColor(255, 255, 255, 138))
        border_grad.setColorAt(0.45, QColor(186, 230, 253, 68))
        border_grad.setColorAt(1.0, QColor(255, 255, 255, 44))
        painter.setPen(QPen(border_grad, 1.0))
        painter.drawPath(clip_path)

        # 4. Chữ % SF Pro sắc nét ở chính giữa (có bóng nhẹ giúp đọc rõ 100% trên mọi nền)
        label = self.text()
        if label:
            font = QFont(self.font())
            font.setPointSizeF(9.0)
            font.setWeight(QFont.Weight.DemiBold)
            painter.setFont(font)
            painter.setPen(QColor(4, 10, 22, 165))
            painter.drawText(rect.translated(0.0, 1.0), Qt.AlignmentFlag.AlignCenter, label)
            painter.setPen(QColor(248, 252, 255, 245))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

        painter.end()
