"""Màn hình Mô Phỏng Video Thời Gian Thực (Live Interactive 16:9 Cinema Player) với OpenGL 3D MSAA 2x, chỉnh cỡ chữ, vị trí X/Y & kéo thả Icon."""
import os
import time
import winsound
from pathlib import Path
from typing import Dict, Optional, Tuple
import qtawesome as qta
from PySide6.QtCore import Qt, QPointF, QRect, QRectF, QSize, QThread, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QFrame,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QSlider,
    QPushButton,
    QComboBox,
    QSpinBox,
    QColorDialog,
    QSizePolicy,
)
try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget as _QtOpenGLWidget
except Exception:
    _QtOpenGLWidget = None
from PIL import Image, ImageDraw

from core.project_model import VideoRowConfig
from engines.render.gpu_accelerator import get_gl_msaa_format
from engines.visual.intro_renderer import IntroRenderer
from engines.visual.rain_visual_generator import RainVisualGenerator
from engines.visual.video_source import (
    compute_intro_video_strip_rect,
    extract_blurred_video_strip_frames,
    extract_blurred_video_strip_preview,
    normalize_intro_video_params,
    probe_intro_video_metadata,
)
from engines.visual.motion_video_engine import (
    extract_motion_preview_frame,
    extract_motion_preview_strip,
    get_cached_motion_video_metadata,
    probe_motion_video_metadata,
)
from app.widgets.display_sync import get_display_sync
from engines.audio.audio_library import AudioLibraryManager
from engines.audio.audio_engine import AudioEngine
from app.widgets.flow_layout import FlowLayout
from app.widgets.studio_ux import AsyncAudioPreviewPlayer
from app.widgets.tahoe_controls import TahoeLiquidSlider

_USE_GL_3D_CANVAS = (
    _QtOpenGLWidget is not None
    and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
)
_CanvasBaseWidget = _QtOpenGLWidget if _USE_GL_3D_CANVAS else QWidget


TEXT_ELEMENT_ROLES = ("title", "subtitle", "countdown", "lower1", "lower2")
DRAGGABLE_TEXT_ROLES = ("title", "subtitle", "countdown", "lower1", "lower2")
ICON_ELEMENT_KEYS = ("left_icon", "right_icon")
DRAGGABLE_ELEMENTS = DRAGGABLE_TEXT_ROLES + ICON_ELEMENT_KEYS

ELEMENT_LABELS_VN = {
    "title": "Tiêu đề trên",
    "subtitle": "Phụ đề trên",
    "lower1": "Chữ dưới 1",
    "lower2": "Chữ dưới 2",
    "countdown": "Số đếm ngược",
    "left_icon": "Icon trái",
    "right_icon": "Icon phải",
}

DEFAULT_TEXT_Y_FRAC = {
    "title": 0.15,
    "subtitle": 0.25,
    "countdown": 0.44,
    "lower1": 0.62,
    "lower2": 0.71,
}


class _Aspect16x9Canvas(_CanvasBaseWidget):
    """Khung vẽ 16:9 kết xuất OpenGL 3D phần cứng (MSAA 2x trên Windows Desktop), kéo thả X/Y & cuộn cỡ chữ/Icon."""

    element_selected = Signal(str)  # role or icon key, or "" to clear
    element_drag_started = Signal(str)  # any key in DRAGGABLE_ELEMENTS
    element_drag_moved = Signal(str, float, float, bool)  # (key, dx_1080, dy_1080, shift_held)
    element_drag_finished = Signal(str)  # key
    element_double_clicked = Signal(str)  # reset single text or icon position
    element_nudge_requested = Signal(str, int, int)  # (key, dx_1080, dy_1080)
    text_wheel_resized = Signal(str, int)  # (role, delta_px)
    icon_wheel_resized = Signal(str, int)  # (icon_key, delta_px)
    toggle_play_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._gl_3d_active: bool = False
        if _USE_GL_3D_CANVAS and hasattr(self, "setFormat"):
            self.setFormat(get_gl_msaa_format(samples=2))
            self._gl_3d_active = True
        self._pixmap: Optional[QPixmap] = None
        self._frame_w: int = 960
        self._frame_h: int = 540
        self._hit_boxes: Dict[str, Tuple[int, int, int, int]] = {}
        self._interactive: bool = True
        self._selected_element: Optional[str] = None
        self._hover_element: Optional[str] = None
        self._dragging_element: Optional[str] = None
        self._drag_origin_frame: Optional[QPointF] = None
        self._drag_did_move: bool = False
        self._selection_badge: str = ""
        self._snap_guide_x: Optional[float] = None
        self._snap_guide_y: Optional[float] = None

        self.setMinimumSize(128, 54)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def setPixmap(self, pixmap: Optional[QPixmap]):
        self._pixmap = pixmap
        if pixmap is not None and not pixmap.isNull():
            self._frame_w = max(1, pixmap.width())
            self._frame_h = max(1, pixmap.height())
        self.update()

    def pixmap(self) -> Optional[QPixmap]:
        return self._pixmap

    def set_interactive_state(
        self,
        interactive: bool,
        hit_boxes: Optional[Dict[str, Tuple[int, int, int, int]]] = None,
    ):
        self._interactive = interactive
        self._hit_boxes = dict(hit_boxes) if hit_boxes else {}
        if not interactive:
            self._hover_element = None
            self._dragging_element = None
            self._drag_did_move = False
            self._snap_guide_x = None
            self._snap_guide_y = None
            self.unsetCursor()
        self.update()

    def set_selected_element(self, element: Optional[str], badge_text: str = ""):
        self._selected_element = element or None
        self._selection_badge = badge_text
        self.update()

    def set_snap_guides(self, snap_x: Optional[float], snap_y: Optional[float]):
        self._snap_guide_x = snap_x
        self._snap_guide_y = snap_y
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(480, 270)

    def minimumSizeHint(self) -> QSize:
        return QSize(128, 54)

    def _compute_frame_rect(self) -> QRect:
        avail_w = max(16, self.width() - 4)
        avail_h = max(9, self.height() - 4)
        target_w = avail_w
        target_h = int(round(target_w * 9.0 / 16.0))
        if target_h > avail_h:
            target_h = avail_h
            target_w = int(round(target_h * 16.0 / 9.0))
        x = (self.width() - target_w) // 2
        y = (self.height() - target_h) // 2
        return QRect(x, y, target_w, target_h)

    def _compute_draw_rect(self) -> QRect:
        frame_rect = self._compute_frame_rect()
        inner = frame_rect.adjusted(2, 2, -2, -2)
        if self._pixmap is None or self._pixmap.isNull():
            return inner
        scaled_sz = self._pixmap.size().scaled(inner.size(), Qt.AspectRatioMode.KeepAspectRatio)
        px = inner.x() + (inner.width() - scaled_sz.width()) // 2
        py = inner.y() + (inner.height() - scaled_sz.height()) // 2
        return QRect(px, py, scaled_sz.width(), scaled_sz.height())

    def _widget_to_frame(self, pt: QPointF) -> Optional[QPointF]:
        dr = self._compute_draw_rect()
        if dr.width() <= 2 or dr.height() <= 2:
            return None
        fx = (pt.x() - dr.x()) * (self._frame_w / float(dr.width()))
        fy = (pt.y() - dr.y()) * (self._frame_h / float(dr.height()))
        return QPointF(fx, fy)

    def _frame_rect_to_widget(self, box: Tuple[int, int, int, int]) -> QRectF:
        dr = self._compute_draw_rect()
        sx = dr.width() / float(self._frame_w)
        sy = dr.height() / float(self._frame_h)
        x, y, w, h = box
        return QRectF(dr.x() + x * sx, dr.y() + y * sy, w * sx, h * sy)

    def _hit_test(self, frame_pt: Optional[QPointF]) -> Optional[str]:
        if not self._interactive or frame_pt is None:
            return None
        fx, fy = frame_pt.x(), frame_pt.y()
        if fx < -10 or fy < -10 or fx > self._frame_w + 10 or fy > self._frame_h + 10:
            return None

        # Check icons first with comfortable hit padding
        for key in ICON_ELEMENT_KEYS:
            box = self._hit_boxes.get(key)
            if box:
                x, y, w, h = box
                pad = 8
                if (x - pad) <= fx <= (x + w + pad) and (y - pad) <= fy <= (y + h + pad):
                    return key

        # Then check text lines
        for key in TEXT_ELEMENT_ROLES:
            box = self._hit_boxes.get(key)
            if box:
                x, y, w, h = box
                pad_x, pad_y = 14, 8
                if (x - pad_x) <= fx <= (x + w + pad_x) and (y - pad_y) <= fy <= (y + h + pad_y):
                    return key
        return None

    def mouseMoveEvent(self, event):
        if not self._interactive:
            return super().mouseMoveEvent(event)

        fpt = self._widget_to_frame(event.position())
        if self._dragging_element is not None and self._drag_origin_frame is not None and fpt is not None:
            scale_to_1080 = 1080.0 / float(self._frame_h)
            dx_1080 = (fpt.x() - self._drag_origin_frame.x()) * scale_to_1080
            dy_1080 = (fpt.y() - self._drag_origin_frame.y()) * scale_to_1080
            if not self._drag_did_move and (abs(dx_1080) >= 2.0 or abs(dy_1080) >= 2.0):
                self._drag_did_move = True
                self.setCursor(QCursor(Qt.CursorShape.ClosedHandCursor))
            if self._drag_did_move:
                shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                self.element_drag_moved.emit(self._dragging_element, dx_1080, dy_1080, shift_held)
            event.accept()
            return

        hit = self._hit_test(fpt)
        if hit != self._hover_element:
            self._hover_element = hit
            if hit in ICON_ELEMENT_KEYS:
                self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
                self.setToolTip(
                    f"{ELEMENT_LABELS_VN[hit]}: Kéo di chuyển X/Y • Cuộn chuột tăng/giảm cỡ Icon • Giữ Shift kéo đối xứng • Nháy đúp đặt lại"
                )
            elif hit in DRAGGABLE_TEXT_ROLES:
                self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
                self.setToolTip(
                    f"{ELEMENT_LABELS_VN[hit]}: Click chọn • Kéo di chuyển X/Y • Cuộn chuột chỉnh cỡ • Nháy đúp đặt lại vị trí"
                )
            else:
                self.unsetCursor()
                self.setToolTip("Kéo trực tiếp chữ, Số đếm ngược hoặc Icon để chỉnh X/Y • Cuộn chuột chỉnh cỡ • Space Phát/Dừng")
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._dragging_element is None and self._hover_element is not None:
            self._hover_element = None
            self.unsetCursor()
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if not self._interactive or event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)

        fpt = self._widget_to_frame(event.position())
        hit = self._hit_test(fpt)
        if hit in DRAGGABLE_ELEMENTS and fpt is not None:
            self._dragging_element = hit
            self._drag_origin_frame = fpt
            self._drag_did_move = False
            self._selected_element = hit
            self.element_selected.emit(hit)
            self.element_drag_started.emit(hit)
            self.update()
            event.accept()
            return

        if hit in TEXT_ELEMENT_ROLES:
            self._selected_element = hit
            self.element_selected.emit(hit)
            self.update()
            event.accept()
            return

        if self._selected_element is not None:
            self._selected_element = None
            self._selection_badge = ""
            self.element_selected.emit("")
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragging_element is not None and event.button() == Qt.MouseButton.LeftButton:
            dragged = self._dragging_element
            did_move = self._drag_did_move
            self._dragging_element = None
            self._drag_origin_frame = None
            self._drag_did_move = False
            self._snap_guide_x = None
            self._snap_guide_y = None
            self.setCursor(QCursor(Qt.CursorShape.OpenHandCursor))
            if did_move:
                self.element_drag_finished.emit(dragged)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if not self._interactive or event.button() != Qt.MouseButton.LeftButton:
            return super().mouseDoubleClickEvent(event)
        fpt = self._widget_to_frame(event.position())
        hit = self._hit_test(fpt)
        if hit in DRAGGABLE_ELEMENTS:
            self._dragging_element = None
            self._drag_origin_frame = None
            self._drag_did_move = False
            self.element_double_clicked.emit(hit)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            event.ignore()
            return
        if not self._interactive:
            return super().wheelEvent(event)
        dy = event.angleDelta().y()
        if dy == 0:
            return super().wheelEvent(event)

        fpt = self._widget_to_frame(event.position())
        hit = self._hit_test(fpt)
        shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

        # 1. Prioritize hovered icon or hovered text under cursor
        if hit in ICON_ELEMENT_KEYS:
            step = 14 if shift_held else 6
            self.icon_wheel_resized.emit(hit, step if dy > 0 else -step)
            event.accept()
            return
        if hit in TEXT_ELEMENT_ROLES:
            step = 4 if shift_held else 2
            self.text_wheel_resized.emit(hit, step if dy > 0 else -step)
            event.accept()
            return

        # 2. Fallback to currently selected icon or text
        if self._selected_element in ICON_ELEMENT_KEYS:
            step = 14 if shift_held else 6
            self.icon_wheel_resized.emit(self._selected_element, step if dy > 0 else -step)
            event.accept()
            return
        if self._selected_element in TEXT_ELEMENT_ROLES:
            step = 4 if shift_held else 2
            self.text_wheel_resized.emit(self._selected_element, step if dy > 0 else -step)
            event.accept()
            return

        super().wheelEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Space:
            self.toggle_play_requested.emit()
            event.accept()
            return
        if key == Qt.Key.Key_Escape and self._selected_element is not None:
            self._selected_element = None
            self._selection_badge = ""
            self.element_selected.emit("")
            self.update()
            event.accept()
            return
        if self._interactive and self._selected_element in DRAGGABLE_ELEMENTS:
            step = 2 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 8
            if key == Qt.Key.Key_Left:
                self.element_nudge_requested.emit(self._selected_element, -step, 0)
                event.accept()
                return
            if key == Qt.Key.Key_Right:
                self.element_nudge_requested.emit(self._selected_element, step, 0)
                event.accept()
                return
            if key == Qt.Key.Key_Up:
                self.element_nudge_requested.emit(self._selected_element, 0, -step)
                event.accept()
                return
            if key == Qt.Key.Key_Down:
                self.element_nudge_requested.emit(self._selected_element, 0, step)
                event.accept()
                return
        super().keyPressEvent(event)

    if _USE_GL_3D_CANVAS:
        def paintGL(self):
            self._paint_canvas()
    else:
        def paintEvent(self, event):
            self._paint_canvas()

    def _paint_canvas(self):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self._gl_3d_active:
            painter.fillRect(self.rect(), QColor(12, 18, 32, 255))

        frame_rect = self._compute_frame_rect()
        draw_rect = self._compute_draw_rect()

        clip_path = QPainterPath()
        clip_path.addRoundedRect(frame_rect.adjusted(1, 1, -1, -1), 8.0, 8.0)
        painter.save()
        painter.setClipPath(clip_path)
        painter.fillRect(frame_rect, QColor("#000000"))

        if self._pixmap is not None and not self._pixmap.isNull():
            painter.drawPixmap(draw_rect, self._pixmap)

        if self._interactive and draw_rect.width() > 40:
            # 1. Alignment snap guide lines while dragging any text or icon
            if self._dragging_element is not None and self._drag_did_move:
                guide_pen = QPen(QColor(56, 189, 248, 135), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(guide_pen)
                if self._snap_guide_x is not None:
                    gx = draw_rect.x() + (self._snap_guide_x / float(self._frame_w)) * draw_rect.width()
                    painter.drawLine(QPointF(gx, draw_rect.top()), QPointF(gx, draw_rect.bottom()))
                if self._snap_guide_y is not None:
                    gy = draw_rect.y() + (self._snap_guide_y / float(self._frame_h)) * draw_rect.height()
                    painter.drawLine(QPointF(draw_rect.left(), gy), QPointF(draw_rect.right(), gy))

            # 2. Hover highlight box
            if (
                self._hover_element
                and self._hover_element != self._selected_element
                and self._hover_element in self._hit_boxes
            ):
                hr = self._frame_rect_to_widget(self._hit_boxes[self._hover_element]).adjusted(-4, -3, 4, 3)
                hover_pen = QPen(QColor(56, 189, 248, 150), 1.2, Qt.PenStyle.DashLine)
                painter.setPen(hover_pen)
                painter.setBrush(QColor(56, 189, 248, 18))
                painter.drawRoundedRect(hr, 4.0, 4.0)

            # 3. Active selection box + corner handles + floating info badge
            if self._selected_element and self._selected_element in self._hit_boxes:
                sr = self._frame_rect_to_widget(self._hit_boxes[self._selected_element]).adjusted(-5, -3, 5, 3)
                sel_pen = QPen(QColor("#38BDF8"), 1.6, Qt.PenStyle.SolidLine)
                painter.setPen(sel_pen)
                painter.setBrush(QColor(56, 189, 248, 22))
                painter.drawRoundedRect(sr, 4.0, 4.0)

                painter.setBrush(QColor("#F8FAFC"))
                painter.setPen(QPen(QColor("#0284C7"), 1.0))
                hs = 4.5
                for cx, cy in (
                    (sr.left(), sr.top()),
                    (sr.right(), sr.top()),
                    (sr.left(), sr.bottom()),
                    (sr.right(), sr.bottom()),
                ):
                    painter.drawRect(QRectF(cx - hs / 2, cy - hs / 2, hs, hs))

                badge = self._selection_badge
                if badge:
                    f = QFont("SF Pro Text", 8)
                    f.setBold(True)
                    painter.setFont(f)
                    fm = painter.fontMetrics()
                    bw = fm.horizontalAdvance(badge) + 14
                    bh = fm.height() + 5
                    bx = max(
                        float(draw_rect.left() + 4),
                        min(float(draw_rect.right() - bw - 4), sr.center().x() - bw / 2.0),
                    )
                    by = sr.top() - bh - 5
                    if by < draw_rect.top() + 4:
                        by = sr.bottom() + 5
                    badge_rect = QRectF(bx, by, bw, bh)
                    painter.setPen(QPen(QColor("#38BDF8"), 1.0))
                    painter.setBrush(QColor(15, 23, 42, 228))
                    painter.drawRoundedRect(badge_rect, 4.0, 4.0)
                    painter.setPen(QColor("#E0F2FE"))
                    painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge)

        painter.restore()

        border_col = QColor("#38BDF8") if (self._dragging_element and self._drag_did_move) else QColor("#24324A")
        pen = QPen(border_col, 2)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame_rect.adjusted(1, 1, -1, -1), 8.0, 8.0)
        painter.end()


class _MotionStripLoaderThread(QThread):
    """Luồng nền trích xuất khung hình đầu + dải khung hình xem trước 16:9 bằng GPU Decode (NVDEC/D3D11VA) không gây đơ UI."""

    first_frame_ready = Signal(tuple, object, dict)  # (cache_key, pil_image, metadata_dict)
    strip_ready = Signal(tuple, list, float)  # (cache_key, frames_list, duration_sec)

    def __init__(self, cache_key: tuple, video_path: str, fit_mode: str, parent=None):
        super().__init__(parent)
        self.cache_key = cache_key
        self.video_path = video_path
        self.fit_mode = fit_mode

    def run(self):
        try:
            meta = probe_motion_video_metadata(self.video_path)
            if not meta.get("valid"):
                return
            first = extract_motion_preview_frame(
                self.video_path, width=960, height=540, timestamp_sec=0.2, fit_mode=self.fit_mode
            )
            if first is not None:
                self.first_frame_ready.emit(self.cache_key, first, meta)
            frames, dur = extract_motion_preview_strip(
                self.video_path, width=640, height=360, fit_mode=self.fit_mode, max_frames=24
            )
            if frames:
                self.strip_ready.emit(self.cache_key, frames, float(dur))
        except Exception:
            pass


class _IntroVideoStripLoaderThread(QThread):
    """Luồng nền giải mã video mờ đáy Intro bằng đúng chuỗi filter FFmpeg của video xuất để phát đồng bộ 30 FPS không giật UI."""

    first_frame_ready = Signal(tuple, object, dict)  # (cache_key, pil_strip_img, metadata_dict)
    strip_ready = Signal(tuple, list, float)  # (cache_key, pil_frames_list, effective_clip_dur_sec)

    def __init__(
        self,
        cache_key: tuple,
        video_path: str,
        strip_w: int,
        strip_h: int,
        blur_sigma: float,
        opacity: float,
        fit_mode: str,
        max_duration_sec: float,
        parent=None,
    ):
        super().__init__(parent)
        self.cache_key = cache_key
        self.video_path = video_path
        self.strip_w = int(strip_w)
        self.strip_h = int(strip_h)
        self.blur_sigma = float(blur_sigma)
        self.opacity = float(opacity)
        self.fit_mode = str(fit_mode or "crop")
        self.max_duration_sec = max(2.0, float(max_duration_sec))

    def run(self):
        try:
            meta = probe_intro_video_metadata(self.video_path)
            if not meta.get("valid"):
                return
            first = extract_blurred_video_strip_preview(
                video_path=self.video_path,
                target_width=self.strip_w,
                strip_height=self.strip_h,
                blur_radius=self.blur_sigma,
                opacity=self.opacity,
                fit_mode=self.fit_mode,
                timestamp_sec=0.0,
            )
            if first is not None:
                self.first_frame_ready.emit(self.cache_key, first, meta)
            frames, eff_dur = extract_blurred_video_strip_frames(
                video_path=self.video_path,
                target_width=self.strip_w,
                strip_height=self.strip_h,
                blur_radius=self.blur_sigma,
                opacity=self.opacity,
                fit_mode=self.fit_mode,
                max_frames=60,
                max_duration_sec=self.max_duration_sec,
            )
            if frames:
                self.strip_ready.emit(self.cache_key, frames, max(0.25, float(eff_dur)))
        except Exception:
            pass


class IntroPreviewWidget(QFrame):
    capture_thumbnail_requested = Signal()
    row_style_changed = Signal()

    QUICK_TEXT_COLORS = [
        ("#FFFFFF", "Trắng thuần (#FFFFFF)"),
        ("#FDE047", "Vàng ấm (#FDE047)"),
        ("#7DD3FC", "Xanh băng (#7DD3FC)"),
        ("#6EE7B7", "Xanh ngọc (#6EE7B7)"),
        ("#FCA5A5", "Hồng phấn (#FCA5A5)"),
        ("#CBD5E1", "Bạc dịu (#CBD5E1)"),
    ]

    """
    Trình phát mô phỏng trực tiếp 16:9:
    - Chỉnh trực tiếp cỡ chữ, màu sắc & vị trí trục X/Y (kéo thả trực tiếp hoặc nhập số X/Y) cho Tiêu đề trên, Phụ đề trên, Chữ dưới 1, Chữ dưới 2.
    - Kéo thả trực tiếp 2 Icon (Tự do / Đối xứng), phím mũi tên tinh chỉnh, nháy đúp hoặc Reset VT.
    """

    def __init__(self, base_dir: Path, library: Optional[AudioLibraryManager] = None, parent=None):
        super().__init__(parent)
        self.setObjectName("previewDeckCard")
        self.base_dir = base_dir
        self.library = library or AudioLibraryManager(base_dir)
        self.intro_renderer = IntroRenderer(base_dir)
        self.rain_gen = RainVisualGenerator()
        self.current_row = VideoRowConfig()

        self._last_pixmap: Optional[QPixmap] = None
        self._last_qimage_bytes: Optional[bytes] = None
        self._last_hit_boxes: Dict[str, Tuple[int, int, int, int]] = {}
        self._sim_time_sec: float = 0.0
        self._sim_total_sec: float = 20.0
        self._is_playing: bool = False
        self._rain_phase: float = 0.0
        self._syncing_style_ui: bool = False
        self._active_pos_target: str = "title"
        self._drag_base_xy: Tuple[int, int] = (0, 0)
        self._audio_player = AsyncAudioPreviewPlayer(base_dir, self.library, self)

        self._play_timer = QTimer(self)
        self._play_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._last_play_tick_ts: float = time.perf_counter()
        self._sync = get_display_sync()
        self._sync_play_timer_rate()
        self._sync.refresh_rate_changed.connect(lambda _fps: self._sync_play_timer_rate())
        self._play_timer.timeout.connect(self._on_play_tick)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(32)
        self._debounce.timeout.connect(self._render_frame_at_current_time)
        self._motion_strip_cache: Dict[tuple, Tuple[list, float]] = {}
        self._motion_first_cache: Dict[tuple, Image.Image] = {}
        self._motion_loader: Optional[_MotionStripLoaderThread] = None
        self._motion_loading_key: Optional[tuple] = None
        self._pending_motion_req: Optional[Tuple[tuple, str, str]] = None

        self._intro_video_strip_cache: Dict[tuple, Tuple[list, float]] = {}
        self._intro_video_first_cache: Dict[tuple, Image.Image] = {}
        self._intro_video_loader: Optional[_IntroVideoStripLoaderThread] = None
        self._intro_video_loading_key: Optional[tuple] = None
        self._pending_intro_video_req: Optional[tuple] = None

        self.setMinimumSize(360, 212)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(4)

        # 1. Header của Monitor
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        ic_lbl = QLabel()
        ic_lbl.setPixmap(qta.icon("mdi6.television-play", color="#38BDF8").pixmap(17, 17))
        hdr.addWidget(ic_lbl)

        self.monitor_title_lbl = QLabel("MÀN HÌNH MÔ PHỎNG TƯƠNG TÁC (16:9)")
        self.monitor_title_lbl.setObjectName("cardHeaderTitle")
        self.monitor_title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.monitor_title_lbl.setMinimumWidth(90)
        hdr.addWidget(self.monitor_title_lbl, stretch=1)

        self.scene_badge = QLabel("INTRO")
        self.scene_badge.setObjectName("badgeGreen")
        hdr.addWidget(self.scene_badge)

        self.timecode_lbl = QLabel("00:00.0 / 00:20.0")
        self.timecode_lbl.setObjectName("timecodeLabel")
        hdr.addWidget(self.timecode_lbl)
        layout.addLayout(hdr)

        # 2. Khung hình 16:9 Cinema tương tác trực tiếp (Kéo thả X/Y chữ & Icon, cuộn cỡ chữ)
        self.canvas_wrap = QFrame()
        self.canvas_wrap.setStyleSheet("background-color: transparent; border: none;")
        self.canvas_wrap.setMinimumSize(128, 54)
        self.canvas_wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        wrap_lay = QVBoxLayout(self.canvas_wrap)
        wrap_lay.setContentsMargins(0, 0, 0, 0)

        self.canvas_label = _Aspect16x9Canvas(self.canvas_wrap)
        self.canvas_label.element_selected.connect(self._on_canvas_element_selected)
        self.canvas_label.element_drag_started.connect(self._on_canvas_element_drag_started)
        self.canvas_label.element_drag_moved.connect(self._on_canvas_element_drag_moved)
        self.canvas_label.element_drag_finished.connect(self._on_canvas_element_drag_finished)
        self.canvas_label.element_double_clicked.connect(self._on_canvas_element_reset_single)
        self.canvas_label.element_nudge_requested.connect(self._on_canvas_element_nudge)
        self.canvas_label.text_wheel_resized.connect(self._on_canvas_text_wheel)
        self.canvas_label.icon_wheel_resized.connect(self._on_canvas_icon_wheel)
        self.canvas_label.toggle_play_requested.connect(self.toggle_playback)
        wrap_lay.addWidget(self.canvas_label, stretch=1)
        layout.addWidget(self.canvas_wrap, stretch=1)

        # 2b. Thanh chỉnh trực tiếp Cỡ chữ + Vị trí X;Y + Màu + Căn lề + Icon (ẩn hoàn toàn ở chế độ Motion)
        self.style_bar_frame = QFrame()
        self.style_bar_frame.setObjectName("previewToolbarStrip")
        self.style_bar_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        style_bar = FlowLayout(self.style_bar_frame, margin=4, h_spacing=5, v_spacing=3)

        # Nhóm A: Chọn vùng chữ & Cỡ chữ trực tiếp
        text_size_grp = QWidget()
        text_size_grp.setStyleSheet("background: transparent;")
        ts_lay = QHBoxLayout(text_size_grp)
        ts_lay.setContentsMargins(0, 0, 0, 0)
        ts_lay.setSpacing(3)

        self.color_target_combo = QComboBox()
        self.color_target_combo.setFixedWidth(110)
        self.color_target_combo.setFixedHeight(24)
        self.color_target_combo.addItem("Tiêu đề trên", "title")
        self.color_target_combo.addItem("Phụ đề trên", "subtitle")
        self.color_target_combo.addItem("Chữ dưới 1", "lower1")
        self.color_target_combo.addItem("Chữ dưới 2", "lower2")
        self.color_target_combo.addItem("Số đếm ngược", "countdown")
        self.color_target_combo.addItem("Tất cả chữ", "all")
        self.color_target_combo.setToolTip(
            "Chọn vùng chữ cần chỉnh Cỡ chữ, Vị trí X/Y & Màu sắc (hoặc click/kéo trực tiếp trên màn hình mô phỏng)"
        )
        self.color_target_combo.currentIndexChanged.connect(self._on_target_role_changed)
        ts_lay.addWidget(self.color_target_combo)

        self.font_dec_btn = QPushButton("A-")
        self.font_dec_btn.setObjectName("miniToolBtn")
        self.font_dec_btn.setFixedSize(24, 24)
        self.font_dec_btn.setToolTip("Giảm cỡ chữ vùng đang chọn (-2 px)")
        self.font_dec_btn.clicked.connect(lambda: self.adjust_text_font_size(-2))
        ts_lay.addWidget(self.font_dec_btn)

        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(18, 220)
        self.font_size_spin.setSingleStep(2)
        self.font_size_spin.setSuffix("px")
        self.font_size_spin.setFixedWidth(84)
        self.font_size_spin.setFixedHeight(24)
        self.font_size_spin.setToolTip("Cỡ chữ vùng đang chọn (18 - 220 px ở 1080p) • Cuộn chuột trực tiếp trên chữ")
        self.font_size_spin.valueChanged.connect(self._on_font_size_spin_changed)
        ts_lay.addWidget(self.font_size_spin)

        self.font_inc_btn = QPushButton("A+")
        self.font_inc_btn.setObjectName("miniToolBtn")
        self.font_inc_btn.setFixedSize(24, 24)
        self.font_inc_btn.setToolTip("Tăng cỡ chữ vùng đang chọn (+2 px)")
        self.font_inc_btn.clicked.connect(lambda: self.adjust_text_font_size(2))
        ts_lay.addWidget(self.font_inc_btn)

        style_bar.addWidget(text_size_grp)

        # Nhóm A2: Tùy chỉnh vị trí trục X ; Y trực tiếp cho 4 dòng chữ (và Icon đang chọn)
        pos_xy_grp = QWidget()
        pos_xy_grp.setStyleSheet("background: transparent;")
        xy_lay = QHBoxLayout(pos_xy_grp)
        xy_lay.setContentsMargins(0, 0, 0, 0)
        xy_lay.setSpacing(3)

        x_lbl = QLabel("X:")
        x_lbl.setObjectName("fieldLabel")
        xy_lay.addWidget(x_lbl)

        self.pos_x_spin = QSpinBox()
        self.pos_x_spin.setRange(-900, 900)
        self.pos_x_spin.setSingleStep(5)
        self.pos_x_spin.setFixedWidth(72)
        self.pos_x_spin.setFixedHeight(24)
        self.pos_x_spin.setToolTip("Dịch chuyển vị trí trục ngang X (px ở 1080p) cho dòng chữ hoặc Icon đang chọn")
        self.pos_x_spin.valueChanged.connect(self._on_pos_xy_spin_changed)
        xy_lay.addWidget(self.pos_x_spin)

        y_lbl = QLabel("Y:")
        y_lbl.setObjectName("fieldLabel")
        xy_lay.addWidget(y_lbl)

        self.pos_y_spin = QSpinBox()
        self.pos_y_spin.setRange(-500, 500)
        self.pos_y_spin.setSingleStep(5)
        self.pos_y_spin.setFixedWidth(72)
        self.pos_y_spin.setFixedHeight(24)
        self.pos_y_spin.setToolTip("Dịch chuyển vị trí trục dọc Y (px ở 1080p) cho dòng chữ hoặc Icon đang chọn")
        self.pos_y_spin.valueChanged.connect(self._on_pos_xy_spin_changed)
        xy_lay.addWidget(self.pos_y_spin)

        style_bar.addWidget(pos_xy_grp)

        # Nhóm B: Màu sắc & Bảng chọn nhanh
        color_grp = QWidget()
        color_grp.setStyleSheet("background: transparent;")
        col_lay = QHBoxLayout(color_grp)
        col_lay.setContentsMargins(0, 0, 0, 0)
        col_lay.setSpacing(3)

        self.color_pick_btn = QPushButton(" #FFFFFF")
        self.color_pick_btn.setFixedHeight(24)
        self.color_pick_btn.setIcon(qta.icon("mdi6.palette-outline", color="#38BDF8"))
        self.color_pick_btn.setToolTip("Mở bảng chọn màu sắc bất kỳ cho vùng chữ đang chọn")
        self.color_pick_btn.clicked.connect(self._on_pick_text_color)
        col_lay.addWidget(self.color_pick_btn)

        self._swatch_buttons = []
        for hex_col, tip in self.QUICK_TEXT_COLORS:
            sw = QPushButton()
            sw.setFixedSize(18, 18)
            sw.setToolTip(tip)
            sw.setStyleSheet(
                f"QPushButton {{ background-color: {hex_col}; border: 1px solid #475569; border-radius: 9px; padding: 0px; min-height: 0px; }}"
                f"QPushButton:hover {{ border: 2px solid #38BDF8; }}"
            )
            sw.clicked.connect(lambda _, c=hex_col: self.apply_text_color(c))
            col_lay.addWidget(sw)
            self._swatch_buttons.append(sw)

        style_bar.addWidget(color_grp)

        # Nhóm C: Căn lề & Lề ngang
        align_grp = QWidget()
        align_grp.setStyleSheet("background: transparent;")
        al_lay = QHBoxLayout(align_grp)
        al_lay.setContentsMargins(0, 0, 0, 0)
        al_lay.setSpacing(3)

        self.align_left_btn = QPushButton()
        self.align_left_btn.setCheckable(True)
        self.align_left_btn.setFixedSize(24, 24)
        self.align_left_btn.setIcon(qta.icon("mdi6.format-align-left", color="#E2E8F0"))
        self.align_left_btn.setToolTip("Căn lề trái cho chữ trên màn hình Intro")
        self.align_left_btn.clicked.connect(lambda: self.set_text_alignment("left"))

        self.align_center_btn = QPushButton()
        self.align_center_btn.setCheckable(True)
        self.align_center_btn.setFixedSize(24, 24)
        self.align_center_btn.setIcon(qta.icon("mdi6.format-align-center", color="#E2E8F0"))
        self.align_center_btn.setToolTip("Căn lề giữa cho chữ trên màn hình Intro")
        self.align_center_btn.clicked.connect(lambda: self.set_text_alignment("center"))

        self.align_right_btn = QPushButton()
        self.align_right_btn.setCheckable(True)
        self.align_right_btn.setFixedSize(24, 24)
        self.align_right_btn.setIcon(qta.icon("mdi6.format-align-right", color="#E2E8F0"))
        self.align_right_btn.setToolTip("Căn lề phải cho chữ trên màn hình Intro")
        self.align_right_btn.clicked.connect(lambda: self.set_text_alignment("right"))

        al_lay.addWidget(self.align_left_btn)
        al_lay.addWidget(self.align_center_btn)
        al_lay.addWidget(self.align_right_btn)

        m_lbl = QLabel("Lề:")
        m_lbl.setObjectName("fieldLabel")
        al_lay.addWidget(m_lbl)

        self.margin_spin = QSpinBox()
        self.margin_spin.setRange(20, 420)
        self.margin_spin.setSingleStep(10)
        self.margin_spin.setSuffix("px")
        self.margin_spin.setFixedWidth(84)
        self.margin_spin.setFixedHeight(24)
        self.margin_spin.setToolTip("Khoảng cách lề ngang của chữ (px ở 1080p)")
        self.margin_spin.valueChanged.connect(self._on_margin_changed)
        al_lay.addWidget(self.margin_spin)

        style_bar.addWidget(align_grp)

        # Nhóm D: Đối xứng Icon & Đặt lại toàn bộ vị trí (Text + Icon)
        icon_pos_grp = QWidget()
        icon_pos_grp.setStyleSheet("background: transparent;")
        ip_lay = QHBoxLayout(icon_pos_grp)
        ip_lay.setContentsMargins(0, 0, 0, 0)
        ip_lay.setSpacing(3)

        self.icon_sync_btn = QPushButton(" Đối xứng")
        self.icon_sync_btn.setObjectName("viewToggleBtn")
        self.icon_sync_btn.setCheckable(True)
        self.icon_sync_btn.setChecked(False)
        self.icon_sync_btn.setFixedHeight(24)
        self.icon_sync_btn.setIcon(qta.icon("mdi6.flip-horizontal", color="#38BDF8"))
        self.icon_sync_btn.setToolTip(
            "Bật: Kéo 1 Icon sẽ tự động di chuyển đối xứng Icon còn lại (hoặc giữ Shift khi kéo)"
        )
        ip_lay.addWidget(self.icon_sync_btn)

        self.reset_icon_pos_btn = QPushButton(" Reset VT")
        self.reset_icon_pos_btn.setObjectName("ghostBtn")
        self.reset_icon_pos_btn.setFixedHeight(24)
        self.reset_icon_pos_btn.setIcon(qta.icon("mdi6.restore", color="#94A3B8"))
        self.reset_icon_pos_btn.setToolTip("Đặt lại toàn bộ vị trí X/Y của 4 dòng chữ, Số đếm ngược & 2 Icon về mặc định")
        self.reset_icon_pos_btn.clicked.connect(self.reset_all_positions)
        ip_lay.addWidget(self.reset_icon_pos_btn)

        style_bar.addWidget(icon_pos_grp)

        layout.addWidget(self.style_bar_frame)

        # 3. Thanh điều khiển Transport (Play/Pause + Timeline Scrubber + Quick Jump Intro / Main)
        transport = QHBoxLayout()
        transport.setSpacing(6)

        self.play_btn = QPushButton(" Phát")
        self.play_btn.setObjectName("playTransportBtn")
        self.play_btn.setMinimumHeight(28)
        self.play_btn.setIcon(qta.icon("mdi6.play", color="#FFFFFF"))
        self.play_btn.setToolTip("Phát / Tạm dừng mô phỏng hình ảnh & âm thanh mưa")
        self.play_btn.clicked.connect(self.toggle_playback)
        transport.addWidget(self.play_btn)

        self.jump_intro_btn = QPushButton(" Intro")
        self.jump_intro_btn.setObjectName("ghostBtn")
        self.jump_intro_btn.setMinimumHeight(28)
        self.jump_intro_btn.setIcon(qta.icon("mdi6.skip-backward", color="#94A3B8"))
        self.jump_intro_btn.setToolTip("Nhảy về đầu Intro (số 10)")
        self.jump_intro_btn.clicked.connect(lambda: self.seek_to_seconds(0.0))
        transport.addWidget(self.jump_intro_btn)

        self.timeline_slider = TahoeLiquidSlider(Qt.Orientation.Horizontal)
        self.timeline_slider.setRange(0, 200)
        self.timeline_slider.setValue(0)
        self.timeline_slider.setMinimumWidth(60)
        self.timeline_slider.set_timecode_formatter(self._format_slider_hover_tip)
        self.timeline_slider.valueChanged.connect(self._on_slider_scrubbed)
        transport.addWidget(self.timeline_slider, stretch=1)

        self.jump_main_btn = QPushButton(" Cảnh Chính")
        self.jump_main_btn.setObjectName("ghostBtn")
        self.jump_main_btn.setMinimumHeight(28)
        self.jump_main_btn.setIcon(qta.icon("mdi6.weather-night", color="#94A3B8"))
        self.jump_main_btn.setToolTip("Xem trước Cảnh Chính sau khi hết đếm ngược")
        self.jump_main_btn.clicked.connect(self._jump_to_main_scene)
        transport.addWidget(self.jump_main_btn)

        self.capture_thumb_btn = QPushButton(" Thumbnail")
        self.capture_thumb_btn.setObjectName("ghostBtn")
        self.capture_thumb_btn.setMinimumHeight(28)
        self.capture_thumb_btn.setIcon(qta.icon("mdi6.camera-outline", color="#38BDF8"))
        self.capture_thumb_btn.setToolTip("Chụp khung hình đầu độ phân giải gốc (1080p/4K) để làm Thumbnail YouTube")
        self.capture_thumb_btn.clicked.connect(self.capture_thumbnail_requested.emit)
        transport.addWidget(self.capture_thumb_btn)

        layout.addLayout(transport)

        # 4. Dòng thông số tóm tắt dưới đáy monitor
        self.info_label = QLabel("")
        self.info_label.setObjectName("fieldLabel")
        self.info_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.info_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.info_label.setMinimumHeight(16)
        layout.addWidget(self.info_label)

    # ------------------------------------------------------------------
    # Đồng bộ trạng thái hàng video & điều khiển trực tiếp
    # ------------------------------------------------------------------
    def _sync_mode_chrome(self):
        """Ẩn thanh căn chỉnh chữ/icon/Intro khi ở chế độ Motion để tập trung hoàn toàn vào khung hình 16:9."""
        is_motion = bool(self.current_row is not None and self.current_row.is_motion_mode)
        self.style_bar_frame.setVisible(not is_motion)
        self.jump_intro_btn.setVisible(not is_motion)
        self.jump_main_btn.setVisible(not is_motion)
        if is_motion:
            self.monitor_title_lbl.setText("MÀN HÌNH MÔ PHỎNG MOTION (16:9)")
            self.capture_thumb_btn.setToolTip(
                "Chụp khung hình 16:9 độ phân giải gốc (1080p/4K) từ video Motion để làm Thumbnail YouTube"
            )
        else:
            self.monitor_title_lbl.setText("MÀN HÌNH MÔ PHỎNG TƯƠNG TÁC (16:9)")
            self.capture_thumb_btn.setToolTip(
                "Chụp khung hình đầu độ phân giải gốc (1080p/4K) để làm Thumbnail YouTube"
            )

    def _motion_cache_key(self, row: VideoRowConfig) -> Optional[tuple]:
        mpath = (getattr(row, "motion_video_path", "") or "").strip()
        if not mpath:
            return None
        p = Path(mpath)
        if not p.is_file():
            return None
        try:
            st = p.stat()
            return (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size), getattr(row, "motion_video_fit", "cover") or "cover")
        except Exception:
            return None

    def _sync_play_timer_rate(self):
        # 30 FPS mượt mà ở cấu hình Mượt/Turbo (>= 60Hz), 15 FPS nhẹ nhàng ở Cơ bản (30Hz)
        fps = self._sync.target_fps()
        self._play_timer.setInterval(33 if fps >= 60 else 65)

    def _ensure_motion_strip_async(self, row: VideoRowConfig):
        key = self._motion_cache_key(row)
        if key is None or key in self._motion_strip_cache:
            return
        if self._motion_loading_key == key and self._motion_loader is not None and self._motion_loader.isRunning():
            return
        vpath = row.motion_video_path.strip()
        fit = getattr(row, "motion_video_fit", "cover") or "cover"
        if self._motion_loader is not None and self._motion_loader.isRunning():
            # Xếp hàng video mới nhất để tải ngay khi luồng trước hoàn tất (không bị rớt khi click nhanh nhiều dòng)
            self._pending_motion_req = (key, vpath, fit)
            return
        self._start_motion_loader(key, vpath, fit)

    def _start_motion_loader(self, key: tuple, video_path: str, fit_mode: str):
        self._motion_loading_key = key
        self._pending_motion_req = None
        loader = _MotionStripLoaderThread(
            cache_key=key,
            video_path=video_path,
            fit_mode=fit_mode,
            parent=self,
        )
        loader.first_frame_ready.connect(self._on_motion_first_frame_loaded)
        loader.strip_ready.connect(self._on_motion_strip_loaded)
        loader.finished.connect(self._on_motion_loader_finished)
        self._motion_loader = loader
        loader.start()

    def _on_motion_first_frame_loaded(self, key: tuple, pil_img: object, _meta: dict):
        if isinstance(pil_img, Image.Image):
            if len(self._motion_first_cache) >= 8:
                self._motion_first_cache.pop(next(iter(self._motion_first_cache)))
            self._motion_first_cache[key] = pil_img
        if self.current_row is not None and self.current_row.is_motion_mode:
            if self._motion_cache_key(self.current_row) == key:
                self._sync_timeline_bounds_from_row()
                self._render_frame_at_current_time()

    def _on_motion_strip_loaded(self, key: tuple, frames: list, dur: float):
        if len(self._motion_strip_cache) >= 6:
            self._motion_strip_cache.pop(next(iter(self._motion_strip_cache)))
        self._motion_strip_cache[key] = (frames, max(0.5, float(dur)))
        if self._motion_loading_key == key:
            self._motion_loading_key = None
        if self.current_row is not None and self.current_row.is_motion_mode:
            if self._motion_cache_key(self.current_row) == key:
                self._sync_timeline_bounds_from_row()
                self._render_frame_at_current_time()

    def _on_motion_loader_finished(self):
        self._motion_loading_key = None
        if self._pending_motion_req is not None:
            key, vpath, fit = self._pending_motion_req
            self._pending_motion_req = None
            if key not in self._motion_strip_cache:
                self._start_motion_loader(key, vpath, fit)

    def _intro_video_cache_key(self, row: VideoRowConfig, pw: int = 960, ph: int = 540) -> Optional[tuple]:
        vpath = (getattr(row, "intro_video_path", "") or "").strip()
        if not vpath:
            return None
        p = Path(vpath)
        if not p.is_file():
            return None
        try:
            st = p.stat()
            _, _, sw, sh = compute_intro_video_strip_rect(pw, ph)
            fit, scaled_blur, op = normalize_intro_video_params(
                fit_mode=getattr(row, "intro_video_fit", "crop"),
                blur_radius=getattr(row, "intro_video_blur", 18.0),
                opacity=getattr(row, "intro_video_opacity", 0.35),
                canvas_height=ph,
            )
            scan_cap = round(min(25.0, max(12.0, float(row.intro_duration_seconds or 11.0))), 1)
            return (
                str(p.resolve()),
                int(st.st_mtime_ns),
                int(st.st_size),
                sw,
                sh,
                fit,
                round(scaled_blur, 2),
                round(op, 3),
                scan_cap,
            )
        except Exception:
            return None

    def _ensure_intro_video_strip_async(self, row: VideoRowConfig, pw: int = 960, ph: int = 540):
        key = self._intro_video_cache_key(row, pw, ph)
        if key is None or key in self._intro_video_strip_cache:
            return
        if (
            self._intro_video_loading_key == key
            and self._intro_video_loader is not None
            and self._intro_video_loader.isRunning()
        ):
            return
        vpath = (getattr(row, "intro_video_path", "") or "").strip()
        _, _, sw, sh = compute_intro_video_strip_rect(pw, ph)
        fit, scaled_blur, op = normalize_intro_video_params(
            fit_mode=getattr(row, "intro_video_fit", "crop"),
            blur_radius=getattr(row, "intro_video_blur", 18.0),
            opacity=getattr(row, "intro_video_opacity", 0.35),
            canvas_height=ph,
        )
        scan_cap = min(25.0, max(12.0, float(row.intro_duration_seconds or 11.0)))
        req = (key, vpath, sw, sh, scaled_blur, op, fit, scan_cap)
        if self._intro_video_loader is not None and self._intro_video_loader.isRunning():
            self._pending_intro_video_req = req
            return
        self._start_intro_video_loader(*req)

    def _start_intro_video_loader(
        self,
        key: tuple,
        video_path: str,
        sw: int,
        sh: int,
        blur_sigma: float,
        opacity: float,
        fit_mode: str,
        scan_cap: float,
    ):
        self._intro_video_loading_key = key
        self._pending_intro_video_req = None
        loader = _IntroVideoStripLoaderThread(
            cache_key=key,
            video_path=video_path,
            strip_w=sw,
            strip_h=sh,
            blur_sigma=blur_sigma,
            opacity=opacity,
            fit_mode=fit_mode,
            max_duration_sec=scan_cap,
            parent=self,
        )
        loader.first_frame_ready.connect(self._on_intro_video_first_frame_loaded)
        loader.strip_ready.connect(self._on_intro_video_strip_loaded)
        loader.finished.connect(self._on_intro_video_loader_finished)
        self._intro_video_loader = loader
        loader.start()

    def _on_intro_video_first_frame_loaded(self, key: tuple, pil_img: object, _meta: dict):
        if isinstance(pil_img, Image.Image):
            if len(self._intro_video_first_cache) >= 12:
                self._intro_video_first_cache.pop(next(iter(self._intro_video_first_cache)))
            self._intro_video_first_cache[key] = pil_img
        if self.current_row is not None and not self.current_row.is_motion_mode:
            if self._intro_video_cache_key(self.current_row) == key:
                self._render_frame_at_current_time()

    def _on_intro_video_strip_loaded(self, key: tuple, frames: list, dur: float):
        if len(self._intro_video_strip_cache) >= 8:
            self._intro_video_strip_cache.pop(next(iter(self._intro_video_strip_cache)))
        self._intro_video_strip_cache[key] = (frames, max(0.25, float(dur)))
        if self._intro_video_loading_key == key:
            self._intro_video_loading_key = None
        if self.current_row is not None and not self.current_row.is_motion_mode:
            if self._intro_video_cache_key(self.current_row) == key:
                self._render_frame_at_current_time()

    def _on_intro_video_loader_finished(self):
        self._intro_video_loading_key = None
        if self._pending_intro_video_req is not None:
            req = self._pending_intro_video_req
            self._pending_intro_video_req = None
            if req[0] not in self._intro_video_strip_cache:
                self._start_intro_video_loader(*req)

    def _get_synced_intro_video_strip_frame(
        self, row: VideoRowConfig, t: float, pw: int = 960, ph: int = 540
    ) -> Tuple[Optional[Image.Image], bool]:
        """Trả về `(frame_t, is_loading)` khớp đúng thời điểm `t % clip_dur` giống hệt video xuất."""
        key = self._intro_video_cache_key(row, pw, ph)
        if key is None:
            return None, False
        self._ensure_intro_video_strip_async(row, pw, ph)
        cached = self._intro_video_strip_cache.get(key)
        if cached is not None:
            frames, strip_dur = cached
            if frames:
                eff_t = max(0.0, float(t)) % max(0.25, float(strip_dur))
                frac = max(0.0, min(0.9999, eff_t / max(0.25, float(strip_dur))))
                f_idx = min(len(frames) - 1, int(frac * len(frames)))
                return frames[f_idx], False
        first = self._intro_video_first_cache.get(key)
        if first is not None:
            return first, False
        return None, True

    def _sync_timeline_bounds_from_row(self):
        row = self.current_row
        if row.is_motion_mode:
            meta = get_cached_motion_video_metadata(row.motion_video_path) if row.motion_video_path else None
            clip_dur = float(meta.get("duration_sec") or 30.0) if (meta and meta.get("valid")) else 30.0
            self._sim_total_sec = max(6.0, min(60.0, clip_dur))
            split_frac = 0.0
        else:
            intro_dur = row.intro_duration_seconds if row.effective_intro_enabled else 0.0
            self._sim_total_sec = max(16.0, intro_dur + 8.0)
            split_frac = (intro_dur / self._sim_total_sec) if self._sim_total_sec > 0.1 else 0.0

        self.timeline_slider.blockSignals(True)
        self.timeline_slider.setRange(0, int(round(self._sim_total_sec * 10)))
        self.timeline_slider.set_split_fraction(split_frac)
        if self._sim_time_sec > self._sim_total_sec:
            self._sim_time_sec = 0.0
        self.timeline_slider.setValue(int(round(self._sim_time_sec * 10)))
        self.timeline_slider.blockSignals(False)

    def wait_background_loaders(self, timeout_ms: int = 3000):
        if self._motion_loader is not None and self._motion_loader.isRunning():
            self._motion_loader.wait(timeout_ms)
        if self._intro_video_loader is not None and self._intro_video_loader.isRunning():
            self._intro_video_loader.wait(timeout_ms)

    def set_row(self, row: VideoRowConfig):
        if self._is_playing:
            self.stop_playback()
        self.current_row = row
        self._sync_mode_chrome()
        self._sync_timeline_bounds_from_row()
        if row.is_motion_mode:
            self._ensure_motion_strip_async(row)
        elif row.effective_intro_enabled and (row.intro_video_path or "").strip():
            self._ensure_intro_video_strip_async(row)
        self._sync_style_controls_from_row()
        self._debounce.start()

    def sync_from_row_and_refresh(self):
        self._sync_mode_chrome()
        self._sync_timeline_bounds_from_row()
        if self.current_row is not None:
            if self.current_row.is_motion_mode:
                self._ensure_motion_strip_async(self.current_row)
            elif self.current_row.effective_intro_enabled and (self.current_row.intro_video_path or "").strip():
                self._ensure_intro_video_strip_async(self.current_row)
        self._sync_style_controls_from_row()
        self._update_canvas_selection_badge()
        self.refresh_preview()

    def _get_element_xy(self, element: str) -> Tuple[int, int]:
        if element in DRAGGABLE_TEXT_ROLES:
            return self.current_row.get_text_offset(element)
        if element == "left_icon":
            return (
                int(getattr(self.current_row, "left_icon_offset_x", 0)),
                int(getattr(self.current_row, "left_icon_offset_y", 0)),
            )
        if element == "right_icon":
            return (
                int(getattr(self.current_row, "right_icon_offset_x", 0)),
                int(getattr(self.current_row, "right_icon_offset_y", 0)),
            )
        return (0, 0)

    def _sync_style_controls_from_row(self):
        self._syncing_style_ui = True
        align = (
            self.current_row.text_alignment
            if self.current_row.text_alignment in ("left", "center", "right")
            else "center"
        )
        active_css = "background-color: #1D4ED8; border: 1px solid #38BDF8; border-radius: 5px; padding: 2px;"
        idle_css = ""
        for btn, mode in (
            (self.align_left_btn, "left"),
            (self.align_center_btn, "center"),
            (self.align_right_btn, "right"),
        ):
            is_on = align == mode
            btn.setChecked(is_on)
            btn.setStyleSheet(active_css if is_on else idle_css)

        self.margin_spin.blockSignals(True)
        self.margin_spin.setValue(max(20, min(420, int(self.current_row.text_margin_x))))
        self.margin_spin.blockSignals(False)

        self._sync_font_size_spin()
        self._sync_pos_xy_spins()
        self._sync_color_button_swatch()
        self._sync_reset_pos_button_state()
        self._syncing_style_ui = False

    def _sync_font_size_spin(self):
        role = self.color_target_combo.currentData() or "title"
        size_val = self.current_row.get_font_size(role if role != "all" else "title")
        self.font_size_spin.blockSignals(True)
        self.font_size_spin.setValue(size_val)
        self.font_size_spin.blockSignals(False)

    def _sync_pos_xy_spins(self):
        target = self._active_pos_target
        editable = target in DRAGGABLE_ELEMENTS
        self.pos_x_spin.setEnabled(editable)
        self.pos_y_spin.setEnabled(editable)
        ox, oy = self._get_element_xy(target) if editable else (0, 0)
        self.pos_x_spin.blockSignals(True)
        self.pos_y_spin.blockSignals(True)
        self.pos_x_spin.setValue(ox)
        self.pos_y_spin.setValue(oy)
        self.pos_x_spin.blockSignals(False)
        self.pos_y_spin.blockSignals(False)
        if editable:
            lbl = ELEMENT_LABELS_VN.get(target, target)
            self.pos_x_spin.setToolTip(f"Vị trí trục ngang X của '{lbl}' (px ở 1080p)")
            self.pos_y_spin.setToolTip(f"Vị trí trục dọc Y của '{lbl}' (px ở 1080p)")
        else:
            tip = "Chọn Tiêu đề trên, Phụ đề trên, Chữ dưới 1, Chữ dưới 2 hoặc click Icon để chỉnh X/Y"
            self.pos_x_spin.setToolTip(tip)
            self.pos_y_spin.setToolTip(tip)

    def _sync_reset_pos_button_state(self):
        moved = self.current_row.has_custom_positions()
        self.reset_icon_pos_btn.setEnabled(moved)
        if moved:
            self.reset_icon_pos_btn.setIcon(qta.icon("mdi6.restore", color="#FBBF24"))
        else:
            self.reset_icon_pos_btn.setIcon(qta.icon("mdi6.restore", color="#64748B"))

    def _sync_color_button_swatch(self):
        role = self.color_target_combo.currentData() or "title"
        hx = self.current_row.resolve_text_color_hex(role)
        qcol = QColor(hx)
        lum = 0.299 * qcol.red() + 0.587 * qcol.green() + 0.114 * qcol.blue()
        fg = "#0F172A" if lum > 150 else "#F8FAFC"
        self.color_pick_btn.setText(f" {hx}")
        self.color_pick_btn.setStyleSheet(
            f"QPushButton {{ background-color: {hx}; color: {fg}; border: 1px solid #475569; "
            f"border-radius: 5px; padding: 2px 8px; font-weight: 700; min-height: 16px; }}"
            f"QPushButton:hover {{ border: 1px solid #38BDF8; }}"
        )

    def _update_canvas_selection_badge(self):
        sel = self.canvas_label._selected_element
        if not sel:
            self.canvas_label.set_selected_element(None, "")
            return
        if sel in DRAGGABLE_TEXT_ROLES:
            sz = self.current_row.get_font_size(sel)
            ox, oy = self.current_row.get_text_offset(sel)
            pos_str = f"  X:{ox:+d} Y:{oy:+d}" if (ox != 0 or oy != 0) else ""
            self.canvas_label.set_selected_element(sel, f"{ELEMENT_LABELS_VN[sel]} • {sz}px{pos_str}")
        elif sel == "left_icon":
            ox, oy = self._get_element_xy("left_icon")
            isz = int(getattr(self.current_row, "icon_size", 130))
            self.canvas_label.set_selected_element(sel, f"Icon Trái • {isz}px  X:{ox:+d} Y:{oy:+d}")
        elif sel == "right_icon":
            ox, oy = self._get_element_xy("right_icon")
            isz = int(getattr(self.current_row, "icon_size", 130))
            self.canvas_label.set_selected_element(sel, f"Icon Phải • {isz}px  X:{ox:+d} Y:{oy:+d}")

    def _ensure_preview_on_intro(self):
        intro_dur = self.current_row.intro_duration_seconds if self.current_row.intro_enabled else 0.0
        if self.current_row.intro_enabled and self._sim_time_sec >= intro_dur:
            self._sim_time_sec = 0.0
            self.timeline_slider.blockSignals(True)
            self.timeline_slider.setValue(0)
            self.timeline_slider.blockSignals(False)

    # ------------------------------------------------------------------
    # Tương tác trực tiếp trên màn hình mô phỏng (Chữ X/Y, Cỡ chữ & Kéo thả Icon)
    # ------------------------------------------------------------------
    def _on_target_role_changed(self):
        role = self.color_target_combo.currentData() or "title"
        self._active_pos_target = role
        self._sync_font_size_spin()
        self._sync_pos_xy_spins()
        self._sync_color_button_swatch()
        if not self._syncing_style_ui:
            if role in TEXT_ELEMENT_ROLES:
                self.canvas_label._selected_element = role
                self._update_canvas_selection_badge()
            else:
                self.canvas_label.set_selected_element(None, "")

    def _on_canvas_element_selected(self, element: str):
        if element in TEXT_ELEMENT_ROLES:
            self._active_pos_target = element
            idx = self.color_target_combo.findData(element)
            if idx >= 0:
                self._syncing_style_ui = True
                self.color_target_combo.setCurrentIndex(idx)
                self._sync_font_size_spin()
                self._sync_pos_xy_spins()
                self._sync_color_button_swatch()
                self._syncing_style_ui = False
            self._update_canvas_selection_badge()
        elif element in ICON_ELEMENT_KEYS:
            self._active_pos_target = element
            self._sync_pos_xy_spins()
            self._update_canvas_selection_badge()
        else:
            self.canvas_label.set_selected_element(None, "")

    def set_text_font_size(self, size: int, role: Optional[str] = None):
        target = role or self.color_target_combo.currentData() or "title"
        self.current_row.set_font_size(target, int(size))
        self._sync_font_size_spin()
        if target in TEXT_ELEMENT_ROLES:
            self.canvas_label._selected_element = target
            self._update_canvas_selection_badge()
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self.row_style_changed.emit()

    def adjust_text_font_size(self, delta: int, role: Optional[str] = None):
        target = role or self.color_target_combo.currentData() or "title"
        if target == "all":
            for attr in ("title_font_size", "subtitle_font_size", "lower1_font_size", "lower2_font_size"):
                cur = int(getattr(self.current_row, attr, 64))
                setattr(self.current_row, attr, max(18, min(220, cur + int(delta))))
            self._sync_font_size_spin()
        else:
            cur = self.current_row.get_font_size(target)
            self.current_row.set_font_size(target, cur + int(delta))
            self._sync_font_size_spin()
            if target in TEXT_ELEMENT_ROLES:
                self.canvas_label._selected_element = target
                self._update_canvas_selection_badge()
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self.row_style_changed.emit()

    def _on_font_size_spin_changed(self, value: int):
        if self._syncing_style_ui:
            return
        self.set_text_font_size(int(value))

    def _on_pos_xy_spin_changed(self):
        if self._syncing_style_ui:
            return
        target = self._active_pos_target
        nx = int(self.pos_x_spin.value())
        ny = int(self.pos_y_spin.value())
        if target in DRAGGABLE_TEXT_ROLES:
            self.set_text_offset(target, nx, ny, emit_change=True)
        elif target in ICON_ELEMENT_KEYS:
            self.set_icon_offset(target, nx, ny, mirror=self.icon_sync_btn.isChecked(), emit_change=True)

    def _on_canvas_text_wheel(self, role: str, delta: int):
        idx = self.color_target_combo.findData(role)
        if idx >= 0 and self.color_target_combo.currentIndex() != idx:
            self._syncing_style_ui = True
            self.color_target_combo.setCurrentIndex(idx)
            self._active_pos_target = role
            self._sync_pos_xy_spins()
            self._sync_color_button_swatch()
            self._syncing_style_ui = False
        self.adjust_text_font_size(delta, role=role)

    def _on_canvas_icon_wheel(self, icon_key: str, delta: int):
        self.adjust_icon_size(delta, selected_icon=icon_key)

    def adjust_icon_size(self, delta: int, selected_icon: Optional[str] = None):
        cur = int(getattr(self.current_row, "icon_size", 130))
        new_sz = max(40, min(320, cur + int(delta)))
        if new_sz == cur:
            return
        self.current_row.icon_size = new_sz
        if selected_icon in ICON_ELEMENT_KEYS:
            self._active_pos_target = selected_icon
            self.canvas_label._selected_element = selected_icon
            self._sync_pos_xy_spins()
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self._update_canvas_selection_badge()
        self.row_style_changed.emit()

    def _on_canvas_element_drag_started(self, key: str):
        self._active_pos_target = key
        self._drag_base_xy = self._get_element_xy(key)
        self._sync_pos_xy_spins()
        self._update_canvas_selection_badge()

    def _on_canvas_element_drag_moved(self, key: str, dx_1080: float, dy_1080: float, shift_held: bool):
        bx, by = self._drag_base_xy
        nx = max(-900, min(900, int(round(bx + dx_1080))))
        ny = max(-500, min(500, int(round(by + dy_1080))))
        snap_thresh = 10
        snap_x = None
        snap_y = None

        if abs(nx) <= snap_thresh:
            nx = 0
            snap_x = self.canvas_label._frame_w / 2.0
        if abs(ny) <= snap_thresh:
            ny = 0
            if key in DEFAULT_TEXT_Y_FRAC:
                snap_y = self.canvas_label._frame_h * DEFAULT_TEXT_Y_FRAC[key]
            else:
                snap_y = self.canvas_label._frame_h * 0.44

        if key in DRAGGABLE_TEXT_ROLES:
            self.set_text_offset(key, nx, ny, emit_change=False)
        elif key in ICON_ELEMENT_KEYS:
            mirror = self.icon_sync_btn.isChecked() or shift_held
            self.set_icon_offset(key, nx, ny, mirror=mirror, emit_change=False)

        self.canvas_label.set_snap_guides(snap_x, snap_y)

    def _on_canvas_element_drag_finished(self, _key: str):
        self.canvas_label.set_snap_guides(None, None)
        self._sync_reset_pos_button_state()
        self.row_style_changed.emit()

    def _on_canvas_element_nudge(self, key: str, dx: int, dy: int):
        ox, oy = self._get_element_xy(key)
        if key in DRAGGABLE_TEXT_ROLES:
            self.set_text_offset(key, ox + dx, oy + dy, emit_change=True)
        elif key in ICON_ELEMENT_KEYS:
            self.set_icon_offset(key, ox + dx, oy + dy, mirror=self.icon_sync_btn.isChecked(), emit_change=True)

    def _on_canvas_element_reset_single(self, key: str):
        if key in DRAGGABLE_TEXT_ROLES:
            self.set_text_offset(key, 0, 0, emit_change=True)
        elif key in ICON_ELEMENT_KEYS:
            self.set_icon_offset(key, 0, 0, mirror=self.icon_sync_btn.isChecked(), emit_change=True)

    # Backward-compatible aliases for tests & callers
    _on_canvas_icon_drag_started = _on_canvas_element_drag_started
    _on_canvas_icon_drag_moved = _on_canvas_element_drag_moved
    _on_canvas_icon_nudge = _on_canvas_element_nudge
    _on_canvas_icon_reset_single = _on_canvas_element_reset_single

    def _on_canvas_icon_drag_finished(self):
        self._on_canvas_element_drag_finished("left_icon")

    def set_text_offset(self, role: str, offset_x: int, offset_y: int, emit_change: bool = True):
        if role not in DRAGGABLE_TEXT_ROLES:
            return
        self.current_row.set_text_offset(role, offset_x, offset_y)
        self._active_pos_target = role
        self.canvas_label._selected_element = role
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self._sync_pos_xy_spins()
        self._sync_reset_pos_button_state()
        self._update_canvas_selection_badge()
        if emit_change:
            self.row_style_changed.emit()

    def set_icon_offset(
        self,
        icon_key: str,
        offset_x: int,
        offset_y: int,
        mirror: bool = False,
        emit_change: bool = True,
    ):
        nx = max(-900, min(900, int(offset_x)))
        ny = max(-500, min(500, int(offset_y)))
        if icon_key == "left_icon":
            self.current_row.left_icon_offset_x = nx
            self.current_row.left_icon_offset_y = ny
            if mirror:
                self.current_row.right_icon_offset_x = -nx
                self.current_row.right_icon_offset_y = ny
        elif icon_key == "right_icon":
            self.current_row.right_icon_offset_x = nx
            self.current_row.right_icon_offset_y = ny
            if mirror:
                self.current_row.left_icon_offset_x = -nx
                self.current_row.left_icon_offset_y = ny

        self._active_pos_target = icon_key
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self._sync_pos_xy_spins()
        self._sync_reset_pos_button_state()
        self._update_canvas_selection_badge()
        if emit_change:
            self.row_style_changed.emit()

    def reset_icon_positions(self):
        self.current_row.reset_icon_positions()
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self._sync_pos_xy_spins()
        self._sync_reset_pos_button_state()
        self._update_canvas_selection_badge()
        self.row_style_changed.emit()

    def reset_all_positions(self):
        self.current_row.reset_all_positions()
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self._sync_pos_xy_spins()
        self._sync_reset_pos_button_state()
        self._update_canvas_selection_badge()
        self.row_style_changed.emit()

    def set_text_alignment(self, alignment: str):
        if alignment not in ("left", "center", "right"):
            alignment = "center"
        self.current_row.text_alignment = alignment
        self._sync_style_controls_from_row()
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self.row_style_changed.emit()

    def _on_margin_changed(self, value: int):
        if self._syncing_style_ui:
            return
        self.current_row.text_margin_x = int(value)
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self.row_style_changed.emit()

    def apply_text_color(self, hex_color: str, role: Optional[str] = None):
        hx = (hex_color or "").strip().upper()
        if not (len(hx) == 7 and hx.startswith("#")):
            return
        target = role or self.color_target_combo.currentData() or "all"
        if target == "all":
            self.current_row.text_color = hx
            self.current_row.title_color = ""
            self.current_row.subtitle_color = ""
            self.current_row.countdown_color = ""
            self.current_row.lower1_color = ""
            self.current_row.lower2_color = ""
        elif target == "title":
            self.current_row.title_color = hx
        elif target == "subtitle":
            self.current_row.subtitle_color = hx
        elif target == "countdown":
            self.current_row.countdown_color = hx
        elif target == "lower1":
            self.current_row.lower1_color = hx
        elif target == "lower2":
            self.current_row.lower2_color = hx
        self._sync_color_button_swatch()
        self._ensure_preview_on_intro()
        self._render_frame_at_current_time()
        self.row_style_changed.emit()

    def _on_pick_text_color(self):
        role = self.color_target_combo.currentData() or "all"
        curr_hex = self.current_row.resolve_text_color_hex(role)
        chosen = QColorDialog.getColor(
            QColor(curr_hex),
            self,
            f"Chọn màu sắc cho: {self.color_target_combo.currentText()}",
        )
        if chosen.isValid():
            self.apply_text_color(chosen.name().upper(), role=role)

    # ------------------------------------------------------------------
    # Playback & Timeline
    # ------------------------------------------------------------------
    def seek_to_seconds(self, sec: float):
        self._sim_time_sec = max(0.0, min(self._sim_total_sec, sec))
        self.timeline_slider.blockSignals(True)
        self.timeline_slider.setValue(int(round(self._sim_time_sec * 10)))
        self.timeline_slider.blockSignals(False)
        self._render_frame_at_current_time()

    def _jump_to_main_scene(self):
        intro_dur = self.current_row.intro_duration_seconds if self.current_row.intro_enabled else 0.0
        self.seek_to_seconds(min(self._sim_total_sec - 1.0, intro_dur + 1.5))

    def _on_slider_scrubbed(self, slider_val: int):
        self._sim_time_sec = slider_val / 10.0
        self._debounce.start()

    def toggle_playback(self):
        if self._is_playing:
            self.stop_playback()
        else:
            self.start_playback()

    def _format_slider_hover_tip(self, slider_val: int) -> str:
        sec = max(0.0, slider_val / 10.0)
        if self.current_row.is_motion_mode:
            return f"Motion 16:9 ({sec:04.1f}s)"
        intro_dur = self.current_row.intro_duration_seconds if self.current_row.effective_intro_enabled else 0.0
        if self.current_row.effective_intro_enabled and sec < intro_dur:
            step = max(0, int(self.current_row.countdown_start) - int(sec / max(0.2, float(self.current_row.seconds_per_number))))
            return f"Intro • Đếm {step} ({sec:04.1f}s)"
        return f"Cảnh Chính ({sec:04.1f}s)"

    def start_playback(self):
        self._is_playing = True
        self.timeline_slider.set_playing(True)
        self.play_btn.setText(" Dừng")
        self.play_btn.setIcon(qta.icon("mdi6.pause", color="#FFFFFF"))
        if self._sim_time_sec >= self._sim_total_sec - 0.3:
            self._sim_time_sec = 0.0

        self._audio_player.play_row(
            self.current_row,
            duration_sec=8.0,
            loop=True,
            label=self.current_row.output_filename,
        )
        self._last_play_tick_ts = time.perf_counter()
        self._play_timer.start()

    def stop_playback(self):
        self._is_playing = False
        self.timeline_slider.set_playing(False)
        self._play_timer.stop()
        self.play_btn.setText(" Phát")
        self.play_btn.setIcon(qta.icon("mdi6.play", color="#FFFFFF"))
        self._audio_player.stop()

    def _on_play_tick(self):
        now = time.perf_counter()
        dt = max(0.015, min(0.12, now - self._last_play_tick_ts))
        self._last_play_tick_ts = now
        self._sim_time_sec += dt
        self._rain_phase = (self._rain_phase + dt * 0.28) % 1.0
        if self._sim_time_sec >= self._sim_total_sec:
            self._sim_time_sec = 0.0
        self.timeline_slider.blockSignals(True)
        self.timeline_slider.setValue(int(round(self._sim_time_sec * 10)))
        self.timeline_slider.blockSignals(False)
        self._render_frame_at_current_time()

    def refresh_preview(self):
        self._debounce.start()

    def _render_motion_frame(self, row: VideoRowConfig, pw: int, ph: int, t: float) -> Image.Image:
        mpath = (getattr(row, "motion_video_path", "") or "").strip()
        loop_v = bool(getattr(row, "motion_loop_video", True))
        loop_a = bool(getattr(row, "loop_audio", True))
        tot_s = int(round(row.total_duration_seconds))
        th, rem = divmod(tot_s, 3600)
        tm, ts = divmod(rem, 60)

        self.scene_badge.setText("MOTION 16:9 • LOOP VIDEO" if loop_v else "MOTION 16:9 • 1 LẦN")
        self.scene_badge.setStyleSheet(
            "background-color: #064E3B; color: #34D399; border: 1px solid #10B981; "
            "border-radius: 6px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
        )

        key = self._motion_cache_key(row)
        if key is None:
            canvas = Image.new("RGBA", (pw, ph), (6, 10, 18, 255))
            draw = ImageDraw.Draw(canvas)
            box_w, box_h = int(pw * 0.68), int(ph * 0.30)
            bx, by = (pw - box_w) // 2, (ph - box_h) // 2
            draw.rounded_rectangle(
                [bx, by, bx + box_w, by + box_h],
                radius=16,
                fill=(15, 23, 42, 200),
                outline=(52, 211, 153, 140),
                width=2,
            )
            f_main = self.intro_renderer._load_font("SF-Pro-Display-Bold.otf", 22)
            f_sub = self.intro_renderer._load_font("SF-Pro-Display-Semibold.otf", 14)
            msg1 = "CHẾ ĐỘ MOTION 16:9  •  CHƯA CHỌN VIDEO NGUỒN"
            msg2 = "Bấm 'Chọn Video (Ổ cứng)' ở bảng Cấu hình để nạp video (~30s, tới ~100MB+) lên khung hình này"
            bb1 = draw.textbbox((0, 0), msg1, font=f_main)
            bb2 = draw.textbbox((0, 0), msg2, font=f_sub)
            draw.text(
                ((pw - (bb1[2] - bb1[0])) // 2, by + int(box_h * 0.28) - bb1[1]),
                msg1,
                font=f_main,
                fill=(226, 232, 240, 245),
            )
            draw.text(
                ((pw - (bb2[2] - bb2[0])) // 2, by + int(box_h * 0.60) - bb2[1]),
                msg2,
                font=f_sub,
                fill=(148, 163, 184, 220),
            )
            self.info_label.setText(
                f"[MOTION] {row.output_filename}  •  Thời lượng xuất: {th:02d}g{tm:02d}p{ts:02d}s  •  Chưa chọn video nguồn"
            )
            return canvas

        self._ensure_motion_strip_async(row)
        pil_img: Optional[Image.Image] = None
        meta = get_cached_motion_video_metadata(mpath) or {}
        clip_dur = max(0.5, float(meta.get("duration_sec") or self._sim_total_sec))

        if key in self._motion_strip_cache:
            frames, strip_dur = self._motion_strip_cache[key]
            if frames:
                eff_t = (t % strip_dur) if loop_v else min(t, max(0.0, strip_dur - 0.01))
                frac = max(0.0, min(0.9999, eff_t / max(0.1, strip_dur)))
                f_idx = min(len(frames) - 1, int(frac * len(frames)))
                pil_img = frames[f_idx]
        else:
            pil_img = self._motion_first_cache.get(key)

        if pil_img is None:
            # Không gọi ffmpeg đồng bộ trên luồng UI: hiển thị thẻ kính chờ GPU giải mã mượt (~150ms)
            pil_img = Image.new("RGBA", (pw, ph), (6, 12, 22, 255))
            draw = ImageDraw.Draw(pil_img)
            bw, bh = int(pw * 0.54), int(ph * 0.22)
            bx, by = (pw - bw) // 2, (ph - bh) // 2
            draw.rounded_rectangle(
                [bx, by, bx + bw, by + bh],
                radius=14,
                fill=(15, 23, 42, 210),
                outline=(56, 189, 248, 165),
                width=2,
            )
            f_ld = self.intro_renderer._load_font("SF-Pro-Display-Semibold.otf", 17)
            msg = f"Đang giải mã GPU NVDEC 16:9: {Path(mpath).name}..."
            bb = draw.textbbox((0, 0), msg, font=f_ld)
            draw.text(
                ((pw - (bb[2] - bb[0])) // 2, by + (bh - (bb[3] - bb[1])) // 2 - bb[1]),
                msg,
                font=f_ld,
                fill=(224, 242, 254, 240),
            )
        elif pil_img.size != (pw, ph):
            pil_img = pil_img.resize((pw, ph), Image.Resampling.BILINEAR)

        loop_str = f"Loop Video: {'Bật' if loop_v else 'Tắt'} • Loop Âm: {'Bật' if loop_a else 'Tắt'}"
        self.info_label.setText(
            f"[MOTION] {row.output_filename}  •  Xuất {th:02d}g{tm:02d}p{ts:02d}s  •  "
            f"Video: {Path(mpath).name} ({clip_dur:.1f}s • {meta.get('size_mb', 0.0):.1f} MB)  •  {loop_str}"
        )
        return pil_img

    def _render_frame_at_current_time(self):
        try:
            row = self.current_row
            pw, ph = 960, 540
            t = self._sim_time_sec

            self.timecode_lbl.setText(f"00:{t:04.1f}s / 00:{self._sim_total_sec:04.1f}s")

            if row.is_motion_mode:
                pil_img = self._render_motion_frame(row, pw, ph, t)
                self._last_hit_boxes = {}
                self.canvas_label.set_interactive_state(False, {})
                self.canvas_label.set_selected_element(None, "")
                self._store_and_display(pil_img)
                return

            intro_dur = row.intro_duration_seconds if row.effective_intro_enabled else 0.0
            on_intro = bool(row.effective_intro_enabled and t < intro_dur)
            hit_boxes: Dict[str, Tuple[int, int, int, int]] = {}

            if on_intro:
                sec_per_num = max(0.1, float(row.seconds_per_number))
                step_idx = int(t / sec_per_num)
                c_val = max(0, row.countdown_start - step_idx)
                cd_style = str(getattr(row, "countdown_style", "classic") or "classic")
                if self._is_playing or t > 0.01:
                    sub_p = (t % sec_per_num) / sec_per_num
                else:
                    sub_p = 0.25 if cd_style != "classic" else 0.0
                self.scene_badge.setText(f"INTRO • ĐẾM: {c_val}")
                self.scene_badge.setStyleSheet(
                    "background-color: #1E3A8A; color: #93C5FD; border: 1px solid #3B82F6; "
                    "border-radius: 6px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
                )
                strip_frame, strip_loading = self._get_synced_intro_video_strip_frame(row, t, pw, ph)
                pil_img = self.intro_renderer.render_intro_overlay_frame(
                    row=row,
                    countdown_value=c_val,
                    width=pw,
                    height=ph,
                    transparent_for_video_composite=False,
                    include_preview_video_strip=False,
                    out_boxes=hit_boxes,
                    sub_progress=sub_p,
                    precomputed_video_strip=strip_frame,
                )
                sx, sy, sw, sh = compute_intro_video_strip_rect(pw, ph)
                raw_vid_path = (row.intro_video_path or "").strip()
                if not raw_vid_path:
                    draw = ImageDraw.Draw(pil_img)
                    draw.rounded_rectangle(
                        [sx, sy, sx + sw, sy + sh],
                        radius=8,
                        fill=(18, 25, 38, 120),
                        outline=(56, 189, 248, 85),
                        width=1,
                    )
                    f_hint = self.intro_renderer._load_font(row.font_name, 14)
                    hint = "[ Vùng hiển thị Video nền mờ tùy chọn ở đáy Intro ]"
                    bb = draw.textbbox((0, 0), hint, font=f_hint)
                    hw, hh = bb[2] - bb[0], bb[3] - bb[1]
                    draw.text(
                        (sx + (sw - hw) // 2, sy + (sh - hh) // 2 - bb[1]),
                        hint,
                        font=f_hint,
                        fill=(148, 163, 184, 175),
                    )
                elif strip_frame is None:
                    draw = ImageDraw.Draw(pil_img)
                    is_missing = not Path(raw_vid_path).is_file()
                    draw.rounded_rectangle(
                        [sx, sy, sx + sw, sy + sh],
                        radius=8,
                        fill=(38, 18, 22, 145) if is_missing else (15, 23, 42, 165),
                        outline=(248, 113, 113, 160) if is_missing else (56, 189, 248, 130),
                        width=1,
                    )
                    f_hint = self.intro_renderer._load_font(row.font_name, 13)
                    hint = (
                        f"⚠ Không tìm thấy video mờ đáy: {Path(raw_vid_path).name}"
                        if is_missing
                        else f"⏳ Đang giải mã đồng bộ video mờ đáy: {Path(raw_vid_path).name}..."
                    )
                    bb = draw.textbbox((0, 0), hint, font=f_hint)
                    hw, hh = bb[2] - bb[0], bb[3] - bb[1]
                    draw.text(
                        (sx + (sw - hw) // 2, sy + (sh - hh) // 2 - bb[1]),
                        hint,
                        font=f_hint,
                        fill=(252, 165, 165, 230) if is_missing else (186, 230, 253, 225),
                    )

                # Đồng bộ fade-in & fade-out với video xuất khi đang phát hoặc đang tua timeline
                fade_alpha = 1.0
                if (self._is_playing or t > 0.01) and row.intro_fade_in > 0.05 and t < row.intro_fade_in:
                    fade_alpha = min(fade_alpha, max(0.0, t / float(row.intro_fade_in)))
                if row.intro_fade_out > 0.05 and (intro_dur - t) < row.intro_fade_out:
                    fade_alpha = min(fade_alpha, max(0.0, (intro_dur - t) / float(row.intro_fade_out)))
                if fade_alpha < 0.999:
                    black_bg = Image.new("RGBA", (pw, ph), (0, 0, 0, 255))
                    pil_img = Image.blend(black_bg, pil_img, fade_alpha)
            else:
                if row.visual_mode == "Pure Black Screen":
                    self.scene_badge.setText("CẢNH CHÍNH • MÀN ĐEN RGB(0,0,0)")
                    self.scene_badge.setStyleSheet(
                        "background-color: #111827; color: #9CA3AF; border: 1px solid #374151; "
                        "border-radius: 6px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
                    )
                    pil_img = Image.new("RGBA", (pw, ph), (0, 0, 0, 255))
                else:
                    self.scene_badge.setText("CẢNH CHÍNH • MƯA RƠI NỀN ĐEN")
                    self.scene_badge.setStyleSheet(
                        "background-color: #064E3B; color: #34D399; border: 1px solid #059669; "
                        "border-radius: 6px; padding: 2px 9px; font-size: 11px; font-weight: 700;"
                    )
                    phase = self._rain_phase if self._is_playing else (t * 0.15) % 1.0
                    pil_img = self.rain_gen.render_preview_frame(
                        row=row, width=pw, height=ph, phase=phase
                    )

            self._last_hit_boxes = hit_boxes
            self.canvas_label.set_interactive_state(on_intro and not self._is_playing, hit_boxes)

            tot_s = int(round(row.total_duration_seconds))
            th, rem = divmod(tot_s, 3600)
            tm, ts = divmod(rem, 60)
            if on_intro:
                self.info_label.setText(
                    f"{row.output_filename}  •  Tổng {th:02d}g{tm:02d}p{ts:02d}s  •  "
                    f"Kéo chữ/Số/Icon chỉnh X/Y  •  Cuộn chuột chỉnh cỡ chữ & Icon"
                )
            else:
                self.info_label.setText(
                    f"Đang xem: {row.output_filename}  •  Intro: {intro_dur:.0f}s  •  "
                    f"Thời lượng xuất: {th:02d} giờ {tm:02d} phút {ts:02d} giây"
                )
            self._store_and_display(pil_img)
        except Exception:
            pass

    def _store_and_display(self, pil_img: Image.Image):
        rgb = pil_img.convert("RGBA")
        self._last_qimage_bytes = rgb.tobytes("raw", "RGBA")
        bytes_per_line = rgb.width * 4
        qimg = QImage(
            self._last_qimage_bytes,
            rgb.width,
            rgb.height,
            bytes_per_line,
            QImage.Format.Format_RGBA8888,
        ).copy()
        self._last_pixmap = QPixmap.fromImage(qimg)
        self._rescale_cached_pixmap()

    def _rescale_cached_pixmap(self):
        if self._last_pixmap is None:
            return
        self.canvas_label.setPixmap(self._last_pixmap)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.canvas_label.update()
