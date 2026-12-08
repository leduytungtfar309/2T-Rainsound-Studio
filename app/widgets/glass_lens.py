"""Động cơ Kính Lỏng Quang Học Không Gian (Spatial Liquid Glass Optical Refraction Engine):
- Mô phỏng vật liệu kính thật trong không gian: kết hợp độ trong, phản xạ Fresnel, tán sắc lăng kính
  (Chromatic Dispersion) và khúc xạ ánh sáng thay đổi theo màu nền thực tế phía sau từng ô.
- Hoàn toàn trong suốt với sự kiện chuột (WA_TransparentForMouseEvents=True), không cản click/kéo/cuộn,
  tự dừng timer khi nghỉ (0% CPU) và bảo vệ vùng màn hình đen 16:9 thuần tuyệt đối.
"""
import os
import time
from typing import List, Optional

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from app.widgets.display_sync import get_display_sync


class LiquidGlassLensOverlay(QWidget):
    """
    Lớp thấu kính quang học phủ mượt trên từng ô/thẻ kính của giao diện:
    - Tự lấy mẫu màu thực tế từ LiquidGlassBackdrop nằm ngay phía sau ô theo thời gian thực.
    - Khi di chuột qua ô: ánh sáng khúc xạ, hào quang kính lỏng và viền tán sắc lăng kính (trắng → cyan → tím nhạt)
      chuyển động có quán tính mượt 60 FPS bám theo con trỏ chuột.
    """

    def __init__(
        self,
        target_card: QWidget,
        backdrop=None,
        corner_radius: float = 17.0,
        exclude_widget: Optional[QWidget] = None,
    ):
        super().__init__(target_card)
        self._target = target_card
        self._backdrop = backdrop
        self._radius = float(corner_radius)
        self._exclude_widget = exclude_widget
        self._enabled = True

        self._hover_target: float = 0.0
        self._hover_level: float = 0.0
        self._target_pos: QPointF = QPointF(0.0, 0.0)
        self._smooth_pos: QPointF = QPointF(0.0, 0.0)
        self._has_pos: bool = False
        self._ambient_rgb: tuple = (56, 189, 248)

        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setGeometry(target_card.rect())
        target_card.installEventFilter(self)

        self._anim_timer = QTimer(self)
        self._last_tick_ts: float = time.perf_counter()
        self._sync = get_display_sync()
        self._sync.configure_timer(self._anim_timer, backdrop=False)
        self._sync.refresh_rate_changed.connect(self._on_refresh_rate_changed)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self.raise_()
        self.show()

    def _on_refresh_rate_changed(self, _fps: int):
        self._sync.configure_timer(self._anim_timer, backdrop=False)

    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)
        if not self._enabled:
            self._hover_target = 0.0
            self._hover_level = 0.0
            self._anim_timer.stop()
            self.hide()
        else:
            self.show()
            self.raise_()
            self.update()

    def is_lens_enabled(self) -> bool:
        return self._enabled

    def hover_level(self) -> float:
        return self._hover_level

    def ambient_color_rgb(self) -> tuple:
        return self._ambient_rgb

    def _sample_backdrop_color(self, local_pt: Optional[QPointF] = None) -> tuple:
        """Lấy mẫu màu sóng Tahoe thực tế ngay phía sau vị trí tương ứng của ô trên nền kính lỏng."""
        bd = self._backdrop
        if bd is None or not bd.isVisible():
            return (56, 189, 248)
        mesh = getattr(bd, "_mesh_img", None)
        if mesh is None or mesh.isNull():
            if hasattr(bd, "_rebuild_mesh_buffer"):
                try:
                    mesh = bd._rebuild_mesh_buffer()
                except Exception:
                    mesh = None
        if mesh is None or mesh.isNull():
            return (56, 189, 248)

        try:
            pt = local_pt if local_pt is not None else QPointF(self.width() * 0.5, self.height() * 0.5)
            global_pt = self.mapToGlobal(pt.toPoint())
            bd_pt = bd.mapFromGlobal(global_pt)
            bw = max(1, bd.width())
            bh = max(1, bd.height())
            nx = max(0.0, min(0.999, bd_pt.x() / float(bw)))
            ny = max(0.0, min(0.999, bd_pt.y() / float(bh)))
            mx = int(nx * (mesh.width() - 1))
            my = int(ny * (mesh.height() - 1))
            c = QColor(mesh.pixel(mx, my))
            # Nâng nhẹ độ sáng & độ bão hòa quang học như ánh sáng khúc xạ qua thấu kính
            r = min(255, int(c.red() * 1.65 + 48))
            g = min(255, int(c.green() * 1.65 + 58))
            b = min(255, int(c.blue() * 1.55 + 78))
            return (r, g, b)
        except Exception:
            return (56, 189, 248)

    def update_pointer_global(self, global_pos: QPoint):
        """Cập nhật tọa độ con trỏ chuột (từ bộ điều phối quang học) để phản hồi khúc xạ tức thì."""
        if not self._enabled or not self._target.isVisible():
            return
        local_pt = self._target.mapFromGlobal(global_pos)
        inside = self._target.rect().contains(local_pt)
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"

        if inside:
            self._target_pos = QPointF(float(local_pt.x()), float(local_pt.y()))
            if not self._has_pos:
                self._smooth_pos = QPointF(self._target_pos)
                self._has_pos = True
            self._hover_target = 1.0
            self._ambient_rgb = self._sample_backdrop_color(self._target_pos)
            if is_offscreen:
                self._smooth_pos = QPointF(self._target_pos)
                self._hover_level = 1.0
                self.update()
            elif not self._anim_timer.isActive():
                self._last_tick_ts = time.perf_counter()
                self._anim_timer.start()
        else:
            if self._hover_target > 0.0 or self._hover_level > 0.004:
                self._hover_target = 0.0
                if is_offscreen:
                    self._hover_level = 0.0
                    self.update()
                elif not self._anim_timer.isActive():
                    self._last_tick_ts = time.perf_counter()
                    self._anim_timer.start()

    def clear_hover(self):
        if self._hover_target > 0.0 or self._hover_level > 0.004:
            self._hover_target = 0.0
            if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
                self._hover_level = 0.0
                self.update()
            elif not self._anim_timer.isActive():
                self._last_tick_ts = time.perf_counter()
                self._anim_timer.start()

    def _on_anim_tick(self):
        now = time.perf_counter()
        dt = max(0.002, min(0.06, now - self._last_tick_ts))
        self._last_tick_ts = now

        # Nội suy mượt quán tính kính lỏng bất biến theo tần số quét 30–120Hz (dt-normalized)
        rate_h = 15.0 if self._hover_target > self._hover_level else 9.0
        ease_h = self._sync.damp_factor(rate_h, dt)
        dh = self._hover_target - self._hover_level
        if abs(dh) > 0.004:
            self._hover_level += dh * ease_h
        else:
            self._hover_level = self._hover_target

        if self._has_pos:
            ease_p = self._sync.damp_factor(20.0, dt)
            dx = self._target_pos.x() - self._smooth_pos.x()
            dy = self._target_pos.y() - self._smooth_pos.y()
            if abs(dx) > 0.3 or abs(dy) > 0.3:
                self._smooth_pos = QPointF(
                    self._smooth_pos.x() + dx * ease_p,
                    self._smooth_pos.y() + dy * ease_p,
                )
            else:
                self._smooth_pos = QPointF(self._target_pos)

        self.update()

        settled_h = abs(self._hover_target - self._hover_level) <= 0.004
        settled_p = (
            not self._has_pos
            or (
                abs(self._target_pos.x() - self._smooth_pos.x()) <= 0.4
                and abs(self._target_pos.y() - self._smooth_pos.y()) <= 0.4
            )
        )
        if settled_h and settled_p and self._hover_target == 0.0:
            self._anim_timer.stop()

    def eventFilter(self, obj, event):
        if obj is self._target:
            et = event.type()
            if et == QEvent.Type.Resize:
                self.setGeometry(self._target.rect())
                self.raise_()
            elif et == QEvent.Type.Show:
                self.setGeometry(self._target.rect())
                if self._enabled:
                    self._ambient_rgb = self._sample_backdrop_color()
                    self.raise_()
        return super().eventFilter(obj, event)

    def paintEvent(self, event):
        if not self._enabled:
            return
        w = self.width()
        h = self.height()
        if w < 12 or h < 12:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)
        r = min(self._radius, w * 0.45, h * 0.45)
        card_path = QPainterPath()
        card_path.addRoundedRect(rect, r, r)

        hl = max(0.0, min(1.0, self._hover_level))
        sr, sg, sb = self._ambient_rgb

        # ------------------------------------------------------------------
        # LỚP 1: Phản xạ bề mặt Fresnel & chiều sâu cạnh trên (tăng cường khi di chuột qua)
        # ------------------------------------------------------------------
        painter.save()
        painter.setClipPath(card_path)

        # Tránh phủ ánh sáng mờ đè lên vùng màn hình đen 16:9 thuần (#000000) của IntroPreview
        if self._exclude_widget is not None and self._exclude_widget.isVisible():
            ex_tl = self._exclude_widget.mapTo(self._target, QPoint(0, 0))
            ex_rect = QRectF(ex_tl.x(), ex_tl.y(), self._exclude_widget.width(), self._exclude_widget.height())
            if ex_rect.width() > 4 and ex_rect.height() > 4:
                ex_path = QPainterPath()
                ex_path.addRoundedRect(ex_rect.adjusted(-2, -2, 2, 2), 8.0, 8.0)
                painter.setClipPath(card_path.subtracted(ex_path))

        # Lớp kính bóng mỏng phía trên (Top Curved Glass Specular Bevel)
        top_band_h = min(44.0, h * 0.24)
        top_gloss = QLinearGradient(0.0, 0.0, 0.0, top_band_h)
        top_gloss.setColorAt(0.0, QColor(255, 255, 255, int(18 + 26 * hl)))
        top_gloss.setColorAt(0.35, QColor(sr, sg, sb, int(6 + 14 * hl)))
        top_gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(QRectF(0.0, 0.0, w, top_band_h), top_gloss)

        # ------------------------------------------------------------------
        # LỚP 2: Khúc xạ ánh sáng nội khối theo nội dung nền & con trỏ chuột
        # ------------------------------------------------------------------
        if hl > 0.01 and self._has_pos:
            px, py = self._smooth_pos.x(), self._smooth_pos.y()
            caustic_r = max(160.0, min(420.0, max(w, h) * 0.42))

            # Hào quang khúc xạ nội khối đổi màu theo sóng Tahoe phía sau
            g_inner = QRadialGradient(QPointF(px, py), caustic_r)
            g_inner.setColorAt(0.0, QColor(255, 255, 255, int(24 * hl)))
            g_inner.setColorAt(0.28, QColor(sr, sg, sb, int(30 * hl)))
            g_inner.setColorAt(0.65, QColor(sr, sg, sb, int(10 * hl)))
            g_inner.setColorAt(1.0, QColor(sr, sg, sb, 0))
            painter.fillRect(rect, g_inner)

            # Phản xạ toàn phần ngược nhẹ ở mép đối diện (Internal Bounce Reflection)
            opp_x = w - px
            opp_y = h - py
            g_opp = QRadialGradient(QPointF(opp_x, opp_y), caustic_r * 0.62)
            g_opp.setColorAt(0.0, QColor(sr, sg, sb, int(16 * hl)))
            g_opp.setColorAt(1.0, QColor(sr, sg, sb, 0))
            painter.fillRect(rect, g_opp)

        painter.restore()

        # ------------------------------------------------------------------
        # LỚP 3: Khúc xạ lăng kính & tán sắc quang học dọc viền cong (Chromatic Rim Refraction)
        # ------------------------------------------------------------------
        if hl > 0.01 and self._has_pos:
            px, py = self._smooth_pos.x(), self._smooth_pos.y()
            rim_r = max(175.0, min(440.0, max(w, h) * 0.46))

            # 3a. Tán sắc lục lam (Cyan dispersion lệch -2px)
            g_cyan = QRadialGradient(QPointF(px - 2.2, py - 1.6), rim_r * 0.92)
            g_cyan.setColorAt(0.0, QColor(103, 232, 249, int(148 * hl)))
            g_cyan.setColorAt(0.45, QColor(56, 189, 248, int(62 * hl)))
            g_cyan.setColorAt(1.0, QColor(56, 189, 248, 0))
            painter.setPen(QPen(g_cyan, 2.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(card_path)

            # 3b. Tán sắc tím lăng kính (Violet/Rose dispersion lệch +2.5px ở rìa kính)
            g_vio = QRadialGradient(QPointF(px + 2.6, py + 2.0), rim_r * 0.86)
            g_vio.setColorAt(0.0, QColor(192, 132, 252, int(112 * hl)))
            g_vio.setColorAt(0.42, QColor(129, 140, 248, int(44 * hl)))
            g_vio.setColorAt(1.0, QColor(129, 140, 248, 0))
            inner_path = QPainterPath()
            inner_path.addRoundedRect(rect.adjusted(1.0, 1.0, -1.0, -1.0), max(2.0, r - 1.0), max(2.0, r - 1.0))
            painter.setPen(QPen(g_vio, 1.25))
            painter.drawPath(inner_path)

            # 3c. Tia tụ sáng trắng tinh thể sắc nét nhất ngay sát vị trí con trỏ
            g_spec = QRadialGradient(QPointF(px, py), rim_r * 0.72)
            g_spec.setColorAt(0.0, QColor(255, 255, 255, int(238 * hl)))
            g_spec.setColorAt(0.32, QColor(224, 242, 254, int(132 * hl)))
            g_spec.setColorAt(0.68, QColor(sr, sg, sb, int(56 * hl)))
            g_spec.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setPen(QPen(g_spec, 1.5))
            painter.drawPath(card_path)

            # 3d. Phản xạ cạnh đối diện (Opposite Rim Glass Fresnel)
            opp_g = QRadialGradient(QPointF(w - px, h - py), rim_r * 0.55)
            opp_g.setColorAt(0.0, QColor(224, 242, 254, int(68 * hl)))
            opp_g.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.setPen(QPen(opp_g, 1.1))
            painter.drawPath(card_path)
        else:
            # Viền sáng phản quang thanh mảnh khi ở trạng thái nghỉ (phản ánh nhẹ màu nền phía sau)
            rest_g = QLinearGradient(0.0, 0.0, w, h)
            rest_g.setColorAt(0.0, QColor(255, 255, 255, 42))
            rest_g.setColorAt(0.5, QColor(sr, sg, sb, 28))
            rest_g.setColorAt(1.0, QColor(255, 255, 255, 22))
            painter.setPen(QPen(rest_g, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(card_path)

        painter.end()


class LiquidGlassOpticalController(QObject):
    """
    Bộ điều phối hiệu ứng Kính Lỏng Không Gian cho toàn bộ các ô trong một cửa sổ:
    - Theo dõi di chuyển chuột siêu nhẹ (O(N) trên ~6-8 ô, <0.05ms) kể cả khi trỏ vào nút/bảng con bên trong ô.
    - Quản lý bật/tắt đồng bộ và gỡ eventFilter sạch sẽ khi đóng cửa sổ.
    """

    def __init__(self, host_window: QWidget, backdrop=None, enabled: bool = True):
        super().__init__(host_window)
        self._host = host_window
        self._backdrop = backdrop
        self._enabled = bool(enabled)
        self._lenses: List[LiquidGlassLensOverlay] = []
        self._installed = False
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.installEventFilter(self)
            self._installed = True

    def register_card(
        self,
        card: QWidget,
        corner_radius: float = 17.0,
        exclude_widget: Optional[QWidget] = None,
    ) -> LiquidGlassLensOverlay:
        lens = LiquidGlassLensOverlay(
            target_card=card,
            backdrop=self._backdrop,
            corner_radius=corner_radius,
            exclude_widget=exclude_widget,
        )
        lens.set_enabled(self._enabled)
        self._lenses.append(lens)
        return lens

    @property
    def lenses(self) -> List[LiquidGlassLensOverlay]:
        return list(self._lenses)

    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)
        for lens in self._lenses:
            lens.set_enabled(self._enabled)

    def detach(self):
        if self._installed:
            app_inst = QApplication.instance()
            if app_inst is not None:
                try:
                    app_inst.removeEventFilter(self)
                except Exception:
                    pass
            self._installed = False
        for lens in self._lenses:
            lens.clear_hover()

    def eventFilter(self, obj, event):
        if not self._enabled or self._host is None:
            return False
        try:
            if not self._host.isVisible():
                return False
        except RuntimeError:
            self._installed = False
            return False
        et = event.type()
        if et == QEvent.Type.MouseMove:
            if isinstance(obj, QWidget) and obj.window() is self._host:
                gpos = event.globalPosition().toPoint()
                for lens in self._lenses:
                    lens.update_pointer_global(gpos)
        elif et == QEvent.Type.Leave and obj is self._host:
            for lens in self._lenses:
                lens.clear_hover()
        return False
