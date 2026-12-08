"""Hiệu ứng Kính Lỏng macOS Tahoe (macOS 26 Liquid Glass) chuẩn Studio cho Windows 10/11 & Cửa sổ Đa Nhiệm nổi."""
import ctypes
import math
import os
import sys
import time
from typing import Optional
import qtawesome as qta
from PySide6.QtCore import (
    Qt,
    QParallelAnimationGroup,
    QPointF,
    QRect,
    QTimer,
    QEasingCurve,
    QPropertyAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from app.widgets.display_sync import get_display_sync
from app.widgets.glass_lens import LiquidGlassOpticalController


def apply_windows_glass_frame(widget: QWidget, enable_backdrop: bool = True) -> bool:
    """
    Áp dụng khung cửa sổ Dark Mode + Bo góc + Viền ánh kính macOS Tahoe + Acrylic Backdrop (Windows 11)
    an toàn qua DWM API chuẩn của Windows (không can thiệp tệp hệ thống, an toàn trên Win 10/11 & offscreen).
    """
    if sys.platform != "win32":
        return False
    if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
        return False
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return False
        dwmapi = ctypes.windll.dwmapi
        byref = ctypes.byref
        c_int = ctypes.c_int
        sizeof = ctypes.sizeof

        # 1. Dark immersive titlebar (Windows 10 20H1+ & Windows 11)
        dark_val = c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, byref(dark_val), sizeof(dark_val))

        # 2. Rounded corners (Windows 11: DWMWCP_ROUND = 2)
        corner_val = c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, 33, byref(corner_val), sizeof(corner_val))

        # 3. Luminous Tahoe sapphire-silver glass border tint (COLORREF 0x00BBGGRR for #3D6A9E)
        border_col = c_int(0x009E6A3D)
        dwmapi.DwmSetWindowAttribute(hwnd, 34, byref(border_col), sizeof(border_col))

        # 4. System Backdrop Type (Windows 11 22H2+: 3 = Acrylic / TransientWindow)
        if enable_backdrop:
            backdrop_val = c_int(3)
            dwmapi.DwmSetWindowAttribute(hwnd, 38, byref(backdrop_val), sizeof(backdrop_val))
        return True
    except Exception:
        return False


class LiquidGlassBackdrop(QWidget):
    """
    Nền sóng kính lỏng macOS Tahoe (macOS 26 Glass Waves) hiệu năng siêu mượt:
    - Kết xuất lưới sóng kính emerald-aqua → cobalt-sapphire → twilight-violet lên bộ đệm nhỏ 320x180
      rồi phóng mượt bằng SmoothPixmapTransform (~36x nhẹ hơn vẽ trực tiếp 1080p, <0.5ms/khung hình).
    - Tần số hoạt ảnh 30 FPS cực êm, phản xạ ánh sáng theo con trỏ chuột tức thì.
    """

    _BUF_W = 320
    _BUF_H = 180

    def __init__(self, parent=None, glass_enabled: bool = True, animate: bool = True):
        super().__init__(parent)
        self._glass_enabled = glass_enabled
        self._phase: float = 0.42
        self._intensity: float = 1.0
        self._buf_w: int = self._BUF_W
        self._buf_h: int = self._BUF_H
        self._pointer_norm: Optional[QPointF] = None
        self._mesh_img: Optional[QImage] = None
        self._mesh_pixmap: Optional[QPixmap] = None
        self._mesh_dirty: bool = True
        self.setMouseTracking(True)
        self._timer = QTimer(self)
        self._last_tick_ts: float = time.perf_counter()
        self._sync = get_display_sync()
        self._sync.configure_timer(self._timer, backdrop=True)
        self._sync.refresh_rate_changed.connect(self._on_refresh_changed)
        self._timer.timeout.connect(self._on_tick)

        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if animate and glass_enabled and not is_offscreen:
            self._timer.start()

    def _on_refresh_changed(self, _fps: int):
        self._sync.configure_timer(self._timer, backdrop=True)

    def set_glass_enabled(self, enabled: bool, intensity: float = 1.0):
        self._glass_enabled = bool(enabled)
        self._intensity = max(0.0, min(1.35, float(intensity)))
        self._mesh_dirty = True
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if self._glass_enabled and self._intensity > 0.05 and not is_offscreen:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def is_glass_enabled(self) -> bool:
        return self._glass_enabled

    def pause_animation(self):
        self._timer.stop()

    def resume_animation(self):
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if self._glass_enabled and self._intensity > 0.05 and not is_offscreen:
            if not self._timer.isActive():
                self._timer.start()

    def _on_tick(self):
        if not self.isVisible():
            return
        now = time.perf_counter()
        dt = max(0.004, min(0.08, now - self._last_tick_ts))
        self._last_tick_ts = now
        self._phase = (self._phase + 0.42 * dt) % math.tau
        self._mesh_dirty = True
        self.update()

    def mouseMoveEvent(self, event):
        if self._glass_enabled and self.width() > 10 and self.height() > 10:
            p = event.position()
            self._pointer_norm = QPointF(p.x() / float(self.width()), p.y() / float(self.height()))
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._pointer_norm is not None:
            self._pointer_norm = None
            self.update()
        super().leaveEvent(event)

    def set_buffer_resolution(self, width: int, height: int):
        """Chỉnh độ phân giải lưới sóng kính GPU (160x90 Cơ bản, 240x135 Mượt, 320x180 Turbo)."""
        nw = max(96, min(480, int(width)))
        nh = max(54, min(270, int(height)))
        if nw != self._buf_w or nh != self._buf_h:
            self._buf_w = nw
            self._buf_h = nh
            self._mesh_img = None
            self._mesh_pixmap = None
            self._mesh_dirty = True
            self.update()

    def _rebuild_mesh_buffer(self) -> QImage:
        bw, bh = self._buf_w, self._buf_h
        if self._mesh_img is None or self._mesh_img.width() != bw or self._mesh_img.height() != bh:
            self._mesh_img = QImage(bw, bh, QImage.Format.Format_RGB32)

        painter = QPainter(self._mesh_img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Nền tối obsidian-midnight chuẩn macOS Tahoe Dark (BlurMica tone)
        base_grad = QLinearGradient(0, 0, bw, bh)
        base_grad.setColorAt(0.0, QColor("#040914"))
        base_grad.setColorAt(0.45, QColor("#071429"))
        base_grad.setColorAt(0.78, QColor("#0A1333"))
        base_grad.setColorAt(1.0, QColor("#040712"))
        painter.fillRect(0, 0, bw, bh, base_grad)

        if self._glass_enabled and self._intensity > 0.02:
            k = self._intensity
            p = self._phase

            # 1. Vùng sáng Ngọc Bích - Xanh Băng (macOS Tahoe upper-left emerald/aqua wave)
            g1 = QRadialGradient(
                QPointF(bw * (0.14 + 0.05 * math.sin(p)), bh * (0.16 + 0.04 * math.cos(p * 0.8))),
                bw * 0.56,
            )
            g1.setColorAt(0.0, QColor(45, 212, 191, int(min(255, 74 * k))))
            g1.setColorAt(0.42, QColor(56, 189, 248, int(min(255, 42 * k))))
            g1.setColorAt(1.0, QColor(14, 165, 233, 0))
            painter.fillRect(0, 0, bw, bh, g1)

            # 2. Vùng sáng Cobalt-Sapphire đặc trưng hình nền macOS Tahoe (right-center)
            g2 = QRadialGradient(
                QPointF(bw * (0.82 + 0.05 * math.cos(p * 0.7)), bh * (0.36 + 0.06 * math.sin(p * 0.85))),
                bw * 0.54,
            )
            g2.setColorAt(0.0, QColor(37, 99, 235, int(min(255, 96 * k))))
            g2.setColorAt(0.45, QColor(99, 102, 241, int(min(255, 48 * k))))
            g2.setColorAt(1.0, QColor(79, 70, 229, 0))
            painter.fillRect(0, 0, bw, bh, g2)

            # 3. Dải sóng kính cong đặc trưng macOS Tahoe (Curved Translucent Glass Wave Ribbon)
            wave1 = QPainterPath()
            dy1 = bh * 0.05 * math.sin(p * 0.9)
            dy2 = bh * 0.05 * math.cos(p * 0.7)
            wave1.moveTo(0, bh * 0.94 + dy1)
            wave1.cubicTo(
                bw * 0.34, bh * 0.78 + dy2,
                bw * 0.44, bh * 0.16 + dy1,
                bw * 0.74, 0,
            )
            wave1.lineTo(bw, 0)
            wave1.lineTo(bw, bh)
            wave1.lineTo(0, bh)
            wave1.closeSubpath()

            wgrad1 = QLinearGradient(bw * 0.25, bh * 0.9, bw * 0.95, bh * 0.12)
            wgrad1.setColorAt(0.0, QColor(15, 23, 62, int(min(255, 118 * k))))
            wgrad1.setColorAt(0.48, QColor(37, 99, 235, int(min(255, 86 * k))))
            wgrad1.setColorAt(1.0, QColor(129, 140, 248, int(min(255, 62 * k))))
            painter.fillPath(wave1, wgrad1)

            # Viền khúc xạ quang học dọc mép sóng kính 1
            rim_pen1 = QPen(QColor(186, 230, 253, int(min(255, 68 * k))), 1.1)
            painter.setPen(rim_pen1)
            painter.drawPath(wave1)

            # 4. Dải sóng kính thứ 2 giao cắt tạo hiệu ứng lăng kính Tahoe
            wave2 = QPainterPath()
            wave2.moveTo(bw * 0.26, bh)
            wave2.cubicTo(
                bw * 0.46, bh * 0.56 - dy1,
                bw * 0.66, bh * 0.38 + dy2,
                bw * 0.88, 0,
            )
            wave2.lineTo(bw, 0)
            wave2.lineTo(bw, bh)
            wave2.closeSubpath()

            wgrad2 = QLinearGradient(bw * 0.35, bh * 0.75, bw * 0.95, bh * 0.22)
            wgrad2.setColorAt(0.0, QColor(56, 189, 248, int(min(255, 36 * k))))
            wgrad2.setColorAt(0.55, QColor(99, 102, 241, int(min(255, 68 * k))))
            wgrad2.setColorAt(1.0, QColor(167, 139, 250, int(min(255, 44 * k))))
            painter.fillPath(wave2, wgrad2)

            rim_pen2 = QPen(QColor(224, 242, 254, int(min(255, 48 * k))), 0.9)
            painter.setPen(rim_pen2)
            painter.drawPath(wave2)

            # 5. Ánh phản xạ xanh ngọc đáy cửa sổ
            g3 = QRadialGradient(
                QPointF(bw * (0.36 + 0.06 * math.sin(p * 0.65 + 1.1)), bh * 0.94),
                bw * 0.44,
            )
            g3.setColorAt(0.0, QColor(34, 211, 238, int(min(255, 58 * k))))
            g3.setColorAt(0.50, QColor(52, 211, 153, int(min(255, 22 * k))))
            g3.setColorAt(1.0, QColor(34, 211, 238, 0))
            painter.fillRect(0, 0, bw, bh, g3)

        painter.end()
        self._mesh_pixmap = QPixmap.fromImage(self._mesh_img)
        self._mesh_dirty = False
        return self._mesh_img

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        w = max(1, self.width())
        h = max(1, self.height())

        if self._mesh_dirty or self._mesh_pixmap is None:
            self._rebuild_mesh_buffer()

        if self._mesh_pixmap is not None and not self._mesh_pixmap.isNull():
            painter.drawPixmap(self.rect(), self._mesh_pixmap)
        elif self._mesh_img is not None:
            painter.drawImage(self.rect(), self._mesh_img)

        if self._glass_enabled and self._intensity > 0.02:
            k = self._intensity
            # Dynamic Pointer Specular Refraction (chỉ vẽ 1 vùng nhỏ nhẹ theo con trỏ chuột)
            if self._pointer_norm is not None:
                px = self._pointer_norm.x() * w
                py = self._pointer_norm.y() * h
                rp = min(w, h) * 0.34
                gp = QRadialGradient(QPointF(px, py), rp)
                gp.setColorAt(0.0, QColor(255, 255, 255, int(min(255, 36 * k))))
                gp.setColorAt(0.45, QColor(125, 211, 252, int(min(255, 16 * k))))
                gp.setColorAt(1.0, QColor(100, 210, 255, 0))
                painter.fillRect(
                    int(max(0, px - rp)),
                    int(max(0, py - rp)),
                    int(min(w, rp * 2 + 2)),
                    int(min(h, rp * 2 + 2)),
                    gp,
                )

            # macOS Tahoe Dual-Layer Refractive Top Specular Lens Rim
            shimmer = QLinearGradient(0, 0, w, 0)
            shimmer.setColorAt(0.0, QColor(255, 255, 255, 0))
            shimmer.setColorAt(0.24, QColor(186, 230, 253, int(min(255, 62 * k))))
            shimmer.setColorAt(0.50, QColor(255, 255, 255, int(min(255, 102 * k))))
            shimmer.setColorAt(0.76, QColor(199, 210, 254, int(min(255, 62 * k))))
            shimmer.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setPen(QPen(shimmer, 1.2))
            painter.drawLine(0, 0, w, 0)

        painter.end()


class LiquidGlassToolWindow(QDialog):
    """
    Cửa sổ đa nhiệm hiệu ứng Kính Lỏng (Liquid Glass):
    - Nền kính lỏng ánh sáng chuyển động + khung kính Windows 11 Acrylic.
    - Thanh điều khiển đa nhiệm ngay trên đỉnh: Ghim nổi trên cùng (Always on Top) & Thanh chỉnh Độ trong suốt Kính.
    - Hoạt ảnh mở cửa sổ fade-in mượt mà (OutCubic), tự báo trạng thái mở/đóng cho thanh Header chính.
    """

    visibility_changed = Signal(bool)

    def __init__(
        self,
        title: str,
        icon_name: str,
        content_widget: QWidget,
        parent=None,
        default_opacity: float = 0.96,
        glass_enabled: bool = True,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowIcon(qta.icon(icon_name, color="#38BDF8"))
        self.setModal(False)
        self._target_opacity = max(0.76, min(1.0, float(default_opacity)))
        self._animation_scale = 0.75  # 0.5x .. 1.0x
        self._pinned = False
        self._dwm_applied = False
        self._fade_anim: Optional[QPropertyAnimation] = None
        self._win_anim_group: Optional[QParallelAnimationGroup] = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.backdrop = LiquidGlassBackdrop(self, glass_enabled=glass_enabled, animate=True)
        outer.addWidget(self.backdrop)

        inner = QVBoxLayout(self.backdrop)
        inner.setContentsMargins(12, 10, 12, 12)
        inner.setSpacing(8)

        # Thanh đa nhiệm Kính Lỏng trên đỉnh cửa sổ phụ
        mt_bar = QFrame()
        mt_bar.setObjectName("glassMultitaskBar")
        mt_lay = QHBoxLayout(mt_bar)
        mt_lay.setContentsMargins(10, 5, 10, 5)
        mt_lay.setSpacing(8)

        ic_lbl = QLabel()
        ic_lbl.setPixmap(qta.icon(icon_name, color="#38BDF8").pixmap(16, 16))
        mt_lay.addWidget(ic_lbl)

        title_lbl = QLabel(title.upper())
        title_lbl.setObjectName("cardHeaderTitle")
        mt_lay.addWidget(title_lbl)

        glass_pill = QLabel("● TAHOE LIQUID GLASS • ĐA NHIỆM")
        glass_pill.setObjectName("glassPillBadge")
        mt_lay.addWidget(glass_pill)

        mt_lay.addStretch()

        self.snap_left_btn = QPushButton(" Trái")
        self.snap_left_btn.setObjectName("ghostBtn")
        self.snap_left_btn.setAutoDefault(False)
        self.snap_left_btn.setIcon(qta.icon("mdi6.dock-left", color="#7DD3FC"))
        self.snap_left_btn.setToolTip("Chia đôi màn hình: ghim cửa sổ này sang nửa Trái (macOS Tahoe Tiling)")
        self.snap_left_btn.clicked.connect(lambda: self.snap_to_side("left"))
        mt_lay.addWidget(self.snap_left_btn)

        self.snap_right_btn = QPushButton(" Phải")
        self.snap_right_btn.setObjectName("ghostBtn")
        self.snap_right_btn.setAutoDefault(False)
        self.snap_right_btn.setIcon(qta.icon("mdi6.dock-right", color="#7DD3FC"))
        self.snap_right_btn.setToolTip("Chia đôi màn hình: ghim cửa sổ này sang nửa Phải (macOS Tahoe Tiling)")
        self.snap_right_btn.clicked.connect(lambda: self.snap_to_side("right"))
        mt_lay.addWidget(self.snap_right_btn)

        op_lbl = QLabel("Độ trong kính:")
        op_lbl.setObjectName("fieldLabel")
        mt_lay.addWidget(op_lbl)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(76, 100)
        self.opacity_slider.setValue(int(round(self._target_opacity * 100)))
        self.opacity_slider.setFixedWidth(84)
        self.opacity_slider.setToolTip("Chỉnh độ trong suốt cửa sổ kính lỏng để nhìn xuyên xuống Màn hình Mô phỏng")
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        mt_lay.addWidget(self.opacity_slider)

        self.opacity_pct_lbl = QLabel(f"{self.opacity_slider.value()}%")
        self.opacity_pct_lbl.setObjectName("fieldLabel")
        self.opacity_pct_lbl.setFixedWidth(34)
        mt_lay.addWidget(self.opacity_pct_lbl)

        self.pin_btn = QPushButton(" Ghim nổi")
        self.pin_btn.setObjectName("viewToggleBtn")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(False)
        self.pin_btn.setAutoDefault(False)
        self.pin_btn.setIcon(qta.icon("mdi6.pin-outline", color="#38BDF8"))
        self.pin_btn.setToolTip("Ghim cửa sổ này nổi trên cùng để thao tác song song với cửa sổ chính")
        self.pin_btn.toggled.connect(self.set_pinned)
        mt_lay.addWidget(self.pin_btn)

        inner.addWidget(mt_bar)
        inner.addWidget(content_widget, stretch=1)
        self.content_widget = content_widget
        self._geom_anim: Optional[QPropertyAnimation] = None

        # Lớp thấu kính quang học khúc xạ ánh sáng cho thanh đa nhiệm & nội dung cửa sổ nổi
        self.glass_controller = LiquidGlassOpticalController(
            self, backdrop=self.backdrop, enabled=glass_enabled
        )
        self.glass_controller.register_card(mt_bar, corner_radius=14.0)
        self.glass_controller.register_card(content_widget, corner_radius=16.0)

    def set_glass_mode(
        self,
        enabled: bool,
        intensity: float = 1.0,
        refraction_enabled: Optional[bool] = None,
        buffer_resolution: Optional[tuple] = None,
    ):
        if buffer_resolution is not None and len(buffer_resolution) == 2:
            self.backdrop.set_buffer_resolution(buffer_resolution[0], buffer_resolution[1])
        self.backdrop.set_glass_enabled(enabled, intensity=intensity)
        if hasattr(self, "glass_controller"):
            refr = enabled if refraction_enabled is None else bool(refraction_enabled)
            self.glass_controller.set_enabled(refr)

    def set_animation_scale(self, scale: float):
        """Thiết lập tỷ lệ hoạt ảnh mở/đóng cửa sổ từ 0.5x đến 1.0x."""
        self._animation_scale = max(0.5, min(1.0, float(scale)))

    def animation_scale(self) -> float:
        return self._animation_scale

    def snap_to_side(self, side: str = "right"):
        """Chia đôi màn hình kiểu macOS Tahoe Window Tiling (nửa Trái hoặc nửa Phải)."""
        screen = self.screen() or QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1440, 900)
        if avail.width() < 800 or avail.height() < 500:
            avail = QRect(0, 0, 1440, 900)
        margin = 10
        half_w = max(560, (avail.width() - margin * 3) // 2)
        target_h = max(480, avail.height() - margin * 2)
        if side == "left":
            target_x = avail.x() + margin
        else:
            target_x = avail.x() + avail.width() - half_w - margin
        target_y = avail.y() + margin
        target_rect = QRect(target_x, target_y, half_w, target_h)

        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if self.isVisible() and not is_offscreen:
            self._geom_anim = QPropertyAnimation(self, b"geometry", self)
            self._geom_anim.setDuration(max(95, int(round(220 * self._animation_scale))))
            self._geom_anim.setStartValue(self.geometry())
            self._geom_anim.setEndValue(target_rect)
            self._geom_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._geom_anim.start()
        else:
            self.setGeometry(target_rect)

    def _on_opacity_changed(self, pct: int):
        self._target_opacity = max(0.76, min(1.0, pct / 100.0))
        self.opacity_pct_lbl.setText(f"{pct}%")
        self.setWindowOpacity(self._target_opacity)

    def set_pinned(self, pinned: bool):
        self._pinned = bool(pinned)
        was_visible = self.isVisible()
        geom = self.geometry()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._pinned)
        if self._pinned:
            self.pin_btn.setText(" Đang ghim")
            self.pin_btn.setIcon(qta.icon("mdi6.pin", color="#FFFFFF"))
        else:
            self.pin_btn.setText(" Ghim nổi")
            self.pin_btn.setIcon(qta.icon("mdi6.pin-outline", color="#38BDF8"))
        if was_visible:
            self.setGeometry(geom)
            self.show()
            apply_windows_glass_frame(self, enable_backdrop=True)
            self.raise_()

    def show_animated(self):
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if self._win_anim_group is not None:
            self._win_anim_group.stop()
        if not self.isVisible() and not is_offscreen:
            dur = max(100, int(round(240 * self._animation_scale)))
            self.setWindowOpacity(0.0)
            self.show()
            if not self._dwm_applied:
                self._dwm_applied = apply_windows_glass_frame(self, enable_backdrop=True)
            end_rect = self.geometry()
            start_rect = QRect(end_rect.x(), end_rect.y() + 14, end_rect.width(), end_rect.height())
            self.setGeometry(start_rect)

            grp = QParallelAnimationGroup(self)
            fade = QPropertyAnimation(self, b"windowOpacity", grp)
            fade.setDuration(dur)
            fade.setStartValue(0.0)
            fade.setEndValue(self._target_opacity)
            fade.setEasingCurve(QEasingCurve.Type.OutCubic)

            glide = QPropertyAnimation(self, b"geometry", grp)
            glide.setDuration(dur)
            glide.setStartValue(start_rect)
            glide.setEndValue(end_rect)
            glide.setEasingCurve(QEasingCurve.Type.OutCubic)

            grp.addAnimation(fade)
            grp.addAnimation(glide)
            self._win_anim_group = grp
            grp.start()
        else:
            self.setWindowOpacity(self._target_opacity)
            self.show()
            if not self._dwm_applied:
                self._dwm_applied = apply_windows_glass_frame(self, enable_backdrop=True)
        self.raise_()
        self.activateWindow()

    def close_animated(self):
        """Đóng/ẩn cửa sổ với hoạt ảnh trượt mờ mượt mà theo tỷ lệ 0.5x–1.0x."""
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
        if not self.isVisible() or is_offscreen:
            self.hide()
            return
        if self._win_anim_group is not None:
            self._win_anim_group.stop()
        dur = max(85, int(round(180 * self._animation_scale)))
        start_rect = self.geometry()
        end_rect = QRect(start_rect.x(), start_rect.y() + 10, start_rect.width(), start_rect.height())

        grp = QParallelAnimationGroup(self)
        fade = QPropertyAnimation(self, b"windowOpacity", grp)
        fade.setDuration(dur)
        fade.setStartValue(self.windowOpacity())
        fade.setEndValue(0.0)
        fade.setEasingCurve(QEasingCurve.Type.InOutCubic)

        glide = QPropertyAnimation(self, b"geometry", grp)
        glide.setDuration(dur)
        glide.setStartValue(start_rect)
        glide.setEndValue(end_rect)
        glide.setEasingCurve(QEasingCurve.Type.InOutCubic)

        grp.addAnimation(fade)
        grp.addAnimation(glide)

        def _finish():
            self.hide()
            self.setGeometry(start_rect)
            self.setWindowOpacity(self._target_opacity)

        grp.finished.connect(_finish)
        self._win_anim_group = grp
        grp.start()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._dwm_applied:
            self._dwm_applied = apply_windows_glass_frame(self, enable_backdrop=True)
        self.backdrop.resume_animation()
        self.visibility_changed.emit(True)

    def hideEvent(self, event):
        self.backdrop.pause_animation()
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def closeEvent(self, event):
        self.backdrop.pause_animation()
        if hasattr(self, "glass_controller"):
            self.glass_controller.detach()
        super().closeEvent(event)
        self.visibility_changed.emit(False)
