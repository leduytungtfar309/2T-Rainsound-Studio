"""Kho Icon & Trình Tách Nền Tự Động chuẩn Studio (Bộ Studio, Bộ Windows Fluent, Thêm ảnh Icon & Tách nền trong suốt)."""
import re
from collections import deque
from pathlib import Path
from typing import Optional
import numpy as np
import qtawesome as qta
from PIL import Image, ImageFilter
from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QWidget,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QComboBox,
    QPushButton,
    QListWidget,
    QListWidgetItem,
    QSlider,
    QFileDialog,
    QInputDialog,
    QMenu,
    QMessageBox,
    QAbstractItemView,
)

from core.project_model import STUDIO_ICON_OPTIONS, WINDOWS_ICON_OPTIONS, ICON_LABELS_VN
from engines.visual.intro_renderer import IntroRenderer
from app.widgets.liquid_glass import LiquidGlassBackdrop, apply_windows_glass_frame

_BUILTIN_ICONS = set(STUDIO_ICON_OPTIONS) | set(WINDOWS_ICON_OPTIONS)
_SAFE_STEM_RE = re.compile(r"[^a-zA-Z0-9_\-\u00C0-\u1EF9 ]+")


def _border_connected_mask(candidate_mask: np.ndarray) -> np.ndarray:
    """Returns boolean mask of candidate pixels connected to any edge of the image."""
    h, w = candidate_mask.shape
    if h == 0 or w == 0:
        return candidate_mask

    try:
        from scipy.ndimage import label as nd_label

        labeled, num_feat = nd_label(candidate_mask)
        if num_feat == 0:
            return np.zeros_like(candidate_mask, dtype=bool)
        edge_labels = set()
        edge_labels.update(int(x) for x in labeled[0, :] if x > 0)
        edge_labels.update(int(x) for x in labeled[h - 1, :] if x > 0)
        edge_labels.update(int(x) for x in labeled[:, 0] if x > 0)
        edge_labels.update(int(x) for x in labeled[:, w - 1] if x > 0)
        if not edge_labels:
            return np.zeros_like(candidate_mask, dtype=bool)
        return np.isin(labeled, list(edge_labels))
    except Exception:
        visited = np.zeros_like(candidate_mask, dtype=bool)
        q = deque()
        for x in range(w):
            if candidate_mask[0, x] and not visited[0, x]:
                visited[0, x] = True
                q.append((0, x))
            if candidate_mask[h - 1, x] and not visited[h - 1, x]:
                visited[h - 1, x] = True
                q.append((h - 1, x))
        for y in range(h):
            if candidate_mask[y, 0] and not visited[y, 0]:
                visited[y, 0] = True
                q.append((y, 0))
            if candidate_mask[y, w - 1] and not visited[y, w - 1]:
                visited[y, w - 1] = True
                q.append((y, w - 1))
        while q:
            cy, cx = q.popleft()
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and candidate_mask[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    q.append((ny, nx))
        return visited


def process_icon_image(
    src_path: Path,
    mode: str = "auto",
    tolerance: int = 38,
    feather: int = 1,
    target_size: int = 256,
) -> Image.Image:
    """
    Loads an image, removes its background according to `mode` ('auto', 'white', 'black', 'keep'),
    trims transparent margins, and centers it onto a crisp square RGBA icon (`target_size` x `target_size`).
    """
    img = Image.open(src_path).convert("RGBA")
    # Downscale huge source photos to <= 512px before processing for instant live preview speed
    max_work = 512
    if max(img.width, img.height) > max_work:
        ratio = max_work / float(max(img.width, img.height))
        img = img.resize(
            (max(1, int(round(img.width * ratio))), max(1, int(round(img.height * ratio)))),
            Image.Resampling.LANCZOS,
        )

    arr = np.array(img, dtype=np.float32)
    rgb = arr[:, :, :3]
    alpha = arr[:, :, 3].copy()
    h, w = alpha.shape
    tol = float(max(4, min(140, int(tolerance))))

    if mode != "keep":
        border_a = np.concatenate([alpha[0, :], alpha[-1, :], alpha[:, 0], alpha[:, -1]])
        already_transparent = float(np.mean(border_a < 235)) >= 0.08

        if mode == "auto" and already_transparent:
            pass  # Already transparent PNG — preserve cleanly!
        else:
            if mode == "white":
                bg_color = np.array([255.0, 255.0, 255.0], dtype=np.float32)
            elif mode == "black":
                bg_color = np.array([0.0, 0.0, 0.0], dtype=np.float32)
            else:
                border_rgb = np.concatenate(
                    [rgb[0, :, :], rgb[-1, :, :], rgb[:, 0, :], rgb[:, -1, :]], axis=0
                )
                bg_color = np.median(border_rgb, axis=0)

            dist = np.sqrt(np.sum((rgb - bg_color) ** 2, axis=2))
            bg_cand = dist <= tol

            if mode == "white":
                # For white backgrounds, also clear enclosed bright-white holes inside icons
                bg_mask = _border_connected_mask(bg_cand) | (dist <= tol * 0.72)
            else:
                bg_mask = _border_connected_mask(bg_cand)

            alpha[bg_mask] = 0.0

            # Soft anti-aliased edge feathering near the removed background
            if feather > 0 and np.any(bg_mask):
                soft_band = (~bg_mask) & (dist <= tol + float(feather) * 16.0)
                if np.any(soft_band):
                    t_norm = np.clip((dist[soft_band] - tol) / max(1.0, float(feather) * 16.0), 0.0, 1.0)
                    alpha[soft_band] = np.minimum(alpha[soft_band], t_norm * 255.0)

        out_arr = np.clip(arr, 0, 255).astype(np.uint8)
        out_arr[:, :, 3] = np.clip(alpha, 0, 255).astype(np.uint8)
        img = Image.fromarray(out_arr, mode="RGBA")
        if feather >= 2:
            a_ch = img.getchannel("A").filter(ImageFilter.GaussianBlur(radius=0.55))
            img.putalpha(a_ch)

    # Auto-crop to tight non-transparent bounding box
    alpha_mask = img.getchannel("A").point(lambda p: 255 if p > 12 else 0)
    bbox = alpha_mask.getbbox()
    if bbox:
        img = img.crop(bbox)

    # Fit smoothly into square RGBA canvas with subtle 6% breathing margin
    canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
    inner = max(16, int(round(target_size * 0.88)))
    scale = min(inner / float(max(1, img.width)), inner / float(max(1, img.height)))
    nw = max(1, int(round(img.width * scale)))
    nh = max(1, int(round(img.height * scale)))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas.alpha_composite(resized, dest=((target_size - nw) // 2, (target_size - nh) // 2))
    return canvas


def _pil_to_qpixmap(pil_img: Image.Image) -> QPixmap:
    rgba = pil_img.convert("RGBA")
    raw = rgba.tobytes("raw", "RGBA")
    qimg = QImage(raw, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg)


def _sanitize_icon_filename(raw_name: str, icons_dir: Path) -> str:
    stem = Path((raw_name or "").strip()).stem
    stem = _SAFE_STEM_RE.sub("_", stem).strip(" _.")
    if not stem:
        stem = "custom_icon"
    if stem.lower().startswith("ui_"):
        stem = f"icon_{stem}"
    cand = f"{stem}.png"
    idx = 2
    while (icons_dir / cand).exists():
        cand = f"{stem}_{idx}.png"
        idx += 1
    return cand


class IconBgRemoverDialog(QDialog):
    """Hộp thoại tách nền Icon trực quan với xem trước thời gian thực trên nền đen video."""

    def __init__(self, src_path: Path, icons_dir: Path, parent=None):
        super().__init__(parent)
        self.src_path = src_path
        self.icons_dir = icons_dir
        self.saved_filename: Optional[str] = None
        self.apply_after_save: bool = False
        self._processed_img: Optional[Image.Image] = None

        self.setWindowTitle("Thêm Ảnh Icon & Tách Nền Tự Động")
        self.setWindowIcon(qta.icon("mdi6.auto-fix", color="#38BDF8"))
        self.resize(620, 480)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._backdrop = LiquidGlassBackdrop(self, glass_enabled=True, animate=True)
        outer.addWidget(self._backdrop)

        lay = QVBoxLayout(self._backdrop)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        hdr = QLabel("TÁCH NỀN ICON TỰ ĐỘNG — XEM TRƯỚC TRỰC TIẾP TRÊN NỀN ĐEN VIDEO")
        hdr.setObjectName("sectionKicker")
        lay.addWidget(hdr)

        # Side-by-side preview cards
        prev_row = QHBoxLayout()
        prev_row.setSpacing(14)

        orig_card = QFrame()
        orig_card.setObjectName("studioCard")
        orig_lay = QVBoxLayout(orig_card)
        orig_lay.setContentsMargins(10, 8, 10, 10)
        lbl_o = QLabel("Ảnh gốc")
        lbl_o.setObjectName("fieldLabel")
        lbl_o.setAlignment(Qt.AlignmentFlag.AlignCenter)
        orig_lay.addWidget(lbl_o)
        self.orig_preview = QLabel()
        self.orig_preview.setFixedSize(210, 210)
        self.orig_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.orig_preview.setStyleSheet("background-color: #1A2232; border: 1px solid #283650; border-radius: 8px;")
        orig_lay.addWidget(self.orig_preview, alignment=Qt.AlignmentFlag.AlignCenter)
        prev_row.addWidget(orig_card, stretch=1)

        res_card = QFrame()
        res_card.setObjectName("studioCard")
        res_lay = QVBoxLayout(res_card)
        res_lay.setContentsMargins(10, 8, 10, 10)
        lbl_r = QLabel("Sau tách nền (trên nền đen)")
        lbl_r.setObjectName("fieldLabel")
        lbl_r.setAlignment(Qt.AlignmentFlag.AlignCenter)
        res_lay.addWidget(lbl_r)
        self.result_preview = QLabel()
        self.result_preview.setFixedSize(210, 210)
        self.result_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.result_preview.setStyleSheet("background-color: #000000; border: 1px solid #38BDF8; border-radius: 8px;")
        res_lay.addWidget(self.result_preview, alignment=Qt.AlignmentFlag.AlignCenter)
        prev_row.addWidget(res_card, stretch=1)

        lay.addLayout(prev_row)

        # Controls
        ctrl_card = QFrame()
        ctrl_card.setObjectName("studioCard")
        ctrl_lay = QVBoxLayout(ctrl_card)
        ctrl_lay.setContentsMargins(12, 10, 12, 10)
        ctrl_lay.setSpacing(8)

        row_mode = QHBoxLayout()
        m_lbl = QLabel("Chế độ tách nền:")
        m_lbl.setObjectName("fieldLabel")
        m_lbl.setFixedWidth(110)
        row_mode.addWidget(m_lbl)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Tự động tách từ viền ảnh (Khuyên dùng)", "auto")
        self.mode_combo.addItem("Xóa nền trắng (gồm cả vùng trắng bên trong)", "white")
        self.mode_combo.addItem("Xóa nền đen", "black")
        self.mode_combo.addItem("Giữ nguyên (ảnh PNG đã tách nền sẵn)", "keep")
        self.mode_combo.currentIndexChanged.connect(self._recompute_preview)
        row_mode.addWidget(self.mode_combo, stretch=1)
        ctrl_lay.addLayout(row_mode)

        row_tol = QHBoxLayout()
        t_lbl = QLabel("Độ nhạy tách nền:")
        t_lbl.setObjectName("fieldLabel")
        t_lbl.setFixedWidth(110)
        row_tol.addWidget(t_lbl)

        self.tol_slider = QSlider(Qt.Orientation.Horizontal)
        self.tol_slider.setRange(5, 120)
        self.tol_slider.setValue(38)
        self.tol_slider.valueChanged.connect(self._recompute_preview)
        row_tol.addWidget(self.tol_slider, stretch=1)

        self.tol_val_lbl = QLabel("38")
        self.tol_val_lbl.setFixedWidth(30)
        row_tol.addWidget(self.tol_val_lbl)

        f_lbl = QLabel("Mượt viền:")
        f_lbl.setObjectName("fieldLabel")
        row_tol.addWidget(f_lbl)

        self.feather_slider = QSlider(Qt.Orientation.Horizontal)
        self.feather_slider.setRange(0, 4)
        self.feather_slider.setValue(1)
        self.feather_slider.setFixedWidth(85)
        self.feather_slider.valueChanged.connect(self._recompute_preview)
        row_tol.addWidget(self.feather_slider)
        ctrl_lay.addLayout(row_tol)

        row_name = QHBoxLayout()
        n_lbl = QLabel("Tên icon lưu kho:")
        n_lbl.setObjectName("fieldLabel")
        n_lbl.setFixedWidth(110)
        row_name.addWidget(n_lbl)

        self.name_edit = QLineEdit(src_path.stem)
        self.name_edit.setPlaceholderText("Nhập tên icon (tự động lưu .png)")
        row_name.addWidget(self.name_edit, stretch=1)
        ctrl_lay.addLayout(row_name)

        lay.addWidget(ctrl_card)

        # Bottom buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Hủy")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.save_only_btn = QPushButton(" Lưu vào Kho Icon")
        self.save_only_btn.setIcon(qta.icon("mdi6.content-save-outline", color="#38BDF8"))
        self.save_only_btn.clicked.connect(lambda: self._save_and_accept(apply_both=False))
        btn_row.addWidget(self.save_only_btn)

        self.save_apply_btn = QPushButton(" Lưu && Gán Cả 2 Bên")
        self.save_apply_btn.setObjectName("primaryBtn")
        self.save_apply_btn.setIcon(qta.icon("mdi6.check-all", color="#FFFFFF"))
        self.save_apply_btn.clicked.connect(lambda: self._save_and_accept(apply_both=True))
        btn_row.addWidget(self.save_apply_btn)
        lay.addLayout(btn_row)

        self._load_original()
        self._recompute_preview()

    def showEvent(self, event):
        super().showEvent(event)
        apply_windows_glass_frame(self, enable_backdrop=True)

    def _load_original(self):
        try:
            src_img = Image.open(self.src_path).convert("RGBA")
            pm = _pil_to_qpixmap(src_img).scaled(
                196, 196, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            self.orig_preview.setPixmap(pm)
        except Exception:
            self.orig_preview.setText("Không đọc được ảnh")

    def _recompute_preview(self):
        mode = self.mode_combo.currentData() or "auto"
        tol = int(self.tol_slider.value())
        feather = int(self.feather_slider.value())
        self.tol_val_lbl.setText(str(tol))
        self.tol_slider.setEnabled(mode != "keep")
        self.feather_slider.setEnabled(mode != "keep")
        try:
            self._processed_img = process_icon_image(
                self.src_path, mode=mode, tolerance=tol, feather=feather, target_size=256
            )
            pm = _pil_to_qpixmap(self._processed_img).scaled(
                196, 196, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            self.result_preview.setPixmap(pm)
        except Exception as e:
            self._processed_img = None
            self.result_preview.setText(f"Lỗi: {e}")

    def _save_and_accept(self, apply_both: bool = False):
        if self._processed_img is None:
            QMessageBox.warning(self, "Lỗi ảnh", "Không có ảnh hợp lệ để lưu vào Kho Icon.")
            return
        self.icons_dir.mkdir(parents=True, exist_ok=True)
        fname = _sanitize_icon_filename(self.name_edit.text() or self.src_path.stem, self.icons_dir)
        out_path = self.icons_dir / fname
        try:
            self._processed_img.save(out_path, format="PNG", optimize=True)
            self.saved_filename = fname
            self.apply_after_save = apply_both
            self.accept()
        except Exception as e:
            QMessageBox.warning(self, "Lỗi lưu file", f"Không thể lưu icon:\n{e}")


class IconLibraryWidget(QFrame):
    """Trình quản lý Kho Icon (Bộ Studio + Windows Fluent + Thêm ảnh icon / ảnh icon tách nền tự động)."""

    icons_changed = Signal()
    icon_applied = Signal(str, str)  # (side: "left"|"right"|"both", filename)

    def __init__(self, base_dir: Path, parent=None):
        super().__init__(parent)
        self.setObjectName("studioCard")
        self.base_dir = base_dir
        self.icons_dir = base_dir / "assets" / "icons"
        self.renderer = IntroRenderer(base_dir)
        pics = Path.home() / "Pictures"
        self._last_browse_dir = str(pics if pics.exists() else Path.home())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        # Hàng 1: Lọc nhóm & Tìm kiếm
        row1 = QHBoxLayout()
        row1.setSpacing(8)
        f_lbl = QLabel("Nhóm icon:")
        f_lbl.setObjectName("fieldLabel")
        row1.addWidget(f_lbl)

        self.group_filter = QComboBox()
        self.group_filter.setMinimumWidth(185)
        self.group_filter.addItem("Tất cả Icon trong kho", "all")
        self.group_filter.addItem("Bộ Studio (Mưa ASMR)", "studio")
        self.group_filter.addItem("Bộ Windows Fluent", "windows")
        self.group_filter.addItem("Icon tùy chỉnh (đã thêm)", "custom")
        self.group_filter.currentIndexChanged.connect(lambda _: self.refresh_grid())
        row1.addWidget(self.group_filter)

        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText("Tìm kiếm tên icon...")
        self.search_edit.textChanged.connect(lambda _: self.refresh_grid())
        row1.addWidget(self.search_edit, stretch=1)
        layout.addLayout(row1)

        # Hàng 2: Nạp Icon mới (Tách nền tự động & PNG sẵn)
        row2 = QHBoxLayout()
        row2.setSpacing(8)

        self.add_bg_remove_btn = QPushButton(" + Thêm Ảnh && Tách Nền Tự Động")
        self.add_bg_remove_btn.setObjectName("primaryBtn")
        self.add_bg_remove_btn.setAutoDefault(False)
        self.add_bg_remove_btn.setIcon(qta.icon("mdi6.auto-fix", color="#FFFFFF"))
        self.add_bg_remove_btn.setToolTip(
            "Chọn ảnh bất kỳ (.jpg, .png, .webp...) để tự động tách nền trong suốt và lưu vào Kho Icon"
        )
        self.add_bg_remove_btn.clicked.connect(self._on_add_with_bg_removal)
        row2.addWidget(self.add_bg_remove_btn)

        self.add_png_btn = QPushButton(" + Thêm Icon PNG / Bộ Icon")
        self.add_png_btn.setAutoDefault(False)
        self.add_png_btn.setIcon(qta.icon("mdi6.image-plus-outline", color="#38BDF8"))
        self.add_png_btn.setToolTip("Nhập nhanh 1 hoặc nhiều file icon PNG/WebP tách nền sẵn vào kho")
        self.add_png_btn.clicked.connect(self._on_add_ready_icons)
        row2.addWidget(self.add_png_btn)

        row2.addStretch()

        self.reload_btn = QPushButton(" Làm Mới")
        self.reload_btn.setAutoDefault(False)
        self.reload_btn.setIcon(qta.icon("mdi6.refresh", color="#94A3B8"))
        self.reload_btn.clicked.connect(self.refresh_grid)
        row2.addWidget(self.reload_btn)
        layout.addLayout(row2)

        # Lưới hiển thị trực quan bộ Icon
        self.icon_list = QListWidget()
        self.icon_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.icon_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.icon_list.setMovement(QListWidget.Movement.Static)
        self.icon_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.icon_list.setIconSize(QSize(56, 56))
        self.icon_list.setGridSize(QSize(116, 102))
        self.icon_list.setSpacing(6)
        self.icon_list.setWordWrap(True)
        self.icon_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.icon_list.customContextMenuRequested.connect(self._on_context_menu)
        self.icon_list.itemDoubleClicked.connect(lambda _: self._apply_selected("both"))
        self.icon_list.currentItemChanged.connect(lambda *_: self._update_action_buttons())
        self.icon_list.setStyleSheet(
            "QListWidget { background-color: #090D15; border: 1px solid #1E293B; border-radius: 10px; padding: 8px; outline: none; }"
            "QListWidget::item { background-color: #111827; border: 1px solid #1E293B; border-radius: 8px; padding: 6px 4px; color: #E2E8F0; font-size: 11px; }"
            "QListWidget::item:hover { background-color: #172338; border-color: #38BDF8; }"
            "QListWidget::item:selected { background-color: #1D3B72; border: 1px solid #38BDF8; color: #FFFFFF; font-weight: 700; }"
        )
        layout.addWidget(self.icon_list, stretch=1)

        self.status_lbl = QLabel(
            "Mẹo: Nhấn đúp icon để gán nhanh cả 2 bên • Click chuột phải để gán Trái/Phải, tách nền lại hoặc xóa icon tùy chỉnh."
        )
        self.status_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout.addWidget(self.status_lbl)

        # Thanh nút áp dụng nhanh ở đáy
        bot_bar = QHBoxLayout()
        bot_bar.setSpacing(8)

        self.apply_left_btn = QPushButton(" Gán Icon Trái")
        self.apply_left_btn.setAutoDefault(False)
        self.apply_left_btn.setIcon(qta.icon("mdi6.arrow-left-bold-box-outline", color="#38BDF8"))
        self.apply_left_btn.clicked.connect(lambda: self._apply_selected("left"))
        bot_bar.addWidget(self.apply_left_btn)

        self.apply_right_btn = QPushButton(" Gán Icon Phải")
        self.apply_right_btn.setAutoDefault(False)
        self.apply_right_btn.setIcon(qta.icon("mdi6.arrow-right-bold-box-outline", color="#38BDF8"))
        self.apply_right_btn.clicked.connect(lambda: self._apply_selected("right"))
        bot_bar.addWidget(self.apply_right_btn)

        self.apply_both_btn = QPushButton(" Gán Cả 2 Bên")
        self.apply_both_btn.setObjectName("successBtn")
        self.apply_both_btn.setAutoDefault(False)
        self.apply_both_btn.setIcon(qta.icon("mdi6.check-all", color="#FFFFFF"))
        self.apply_both_btn.clicked.connect(lambda: self._apply_selected("both"))
        bot_bar.addWidget(self.apply_both_btn)

        bot_bar.addStretch()

        self.delete_btn = QPushButton(" Xóa Icon Tùy Chỉnh")
        self.delete_btn.setAutoDefault(False)
        self.delete_btn.setIcon(qta.icon("mdi6.trash-can-outline", color="#F87171"))
        self.delete_btn.setToolTip("Xóa icon tùy chỉnh đã thêm (không ảnh hưởng bộ icon mặc định)")
        self.delete_btn.clicked.connect(self._on_delete_selected)
        bot_bar.addWidget(self.delete_btn)

        layout.addLayout(bot_bar)

        self.refresh_grid()

    def _set_status(self, text: str, highlight: bool = False):
        self.status_lbl.setText(text)
        if highlight:
            self.status_lbl.setStyleSheet("color: #34D399; font-size: 11px; font-weight: 600;")
        else:
            self.status_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")

    def _icon_group(self, fname: str) -> str:
        if fname in STUDIO_ICON_OPTIONS:
            return "studio"
        if fname in WINDOWS_ICON_OPTIONS:
            return "windows"
        return "custom"

    def refresh_grid(self, select_fname: Optional[str] = None):
        grp = self.group_filter.currentData() or "all"
        q = self.search_edit.text().strip().lower()
        self.icon_list.clear()

        select_item = None
        for label, fname in self.renderer.list_available_icons():
            ig = self._icon_group(fname)
            if grp != "all" and ig != grp:
                continue
            if q and (q not in label.lower() and q not in fname.lower()):
                continue

            short_lbl = label.split("•", 1)[-1].strip() if "•" in label else label
            short_lbl = short_lbl.replace("(Fluent)", "").strip()
            png_path = self.icons_dir / fname

            item = QListWidgetItem(short_lbl)
            item.setData(Qt.ItemDataRole.UserRole, fname)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
            tag_vn = "Tùy chỉnh" if ig == "custom" else ("Studio" if ig == "studio" else "Windows")
            item.setToolTip(f"{label}\nFile: {fname}\nNhóm: {tag_vn}\nNhấn đúp để gán cả 2 bên")
            if png_path.exists():
                item.setIcon(QIcon(str(png_path)))
            else:
                item.setIcon(qta.icon("mdi6.weather-rainy", color="#38BDF8"))
            self.icon_list.addItem(item)
            if select_fname and fname == select_fname:
                select_item = item

        if select_item is not None:
            self.icon_list.setCurrentItem(select_item)
            self.icon_list.scrollToItem(select_item)
        elif self.icon_list.count() > 0:
            self.icon_list.setCurrentRow(0)
        self._update_action_buttons()

    def _selected_filename(self) -> Optional[str]:
        it = self.icon_list.currentItem()
        if it is None:
            return None
        return it.data(Qt.ItemDataRole.UserRole)

    def _update_action_buttons(self):
        fname = self._selected_filename()
        has_sel = bool(fname)
        self.apply_left_btn.setEnabled(has_sel)
        self.apply_right_btn.setEnabled(has_sel)
        self.apply_both_btn.setEnabled(has_sel)
        self.delete_btn.setEnabled(bool(fname and fname not in _BUILTIN_ICONS))

    def _apply_selected(self, side: str):
        fname = self._selected_filename()
        if not fname:
            return
        self.icon_applied.emit(side, fname)
        side_vn = {"left": "Icon Trái", "right": "Icon Phải", "both": "cả 2 bên"}.get(side, side)
        self._set_status(f"Đã gán '{fname}' vào {side_vn} của video đang xem.", highlight=True)

    def _on_add_with_bg_removal(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn ảnh Icon cần tách nền tự động",
            self._last_browse_dir,
            "Ảnh Icon (*.png *.jpg *.jpeg *.webp *.bmp *.ico);;Tất cả file (*.*)",
        )
        if not files:
            return
        self._last_browse_dir = str(Path(files[0]).parent)

        if len(files) == 1:
            dlg = IconBgRemoverDialog(Path(files[0]), self.icons_dir, self)
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.saved_filename:
                self.refresh_grid(select_fname=dlg.saved_filename)
                self.icons_changed.emit()
                if dlg.apply_after_save:
                    self.icon_applied.emit("both", dlg.saved_filename)
                    self._set_status(
                        f"Đã tách nền, lưu '{dlg.saved_filename}' và gán cả 2 bên!",
                        highlight=True,
                    )
                else:
                    self._set_status(
                        f"Đã tách nền và thêm '{dlg.saved_filename}' vào Kho Icon.",
                        highlight=True,
                    )
        else:
            self.icons_dir.mkdir(parents=True, exist_ok=True)
            added_names = []
            for f in files:
                try:
                    p = Path(f)
                    processed = process_icon_image(p, mode="auto", tolerance=38, feather=1, target_size=256)
                    fname = _sanitize_icon_filename(p.stem, self.icons_dir)
                    processed.save(self.icons_dir / fname, format="PNG", optimize=True)
                    added_names.append(fname)
                except Exception:
                    pass
            if added_names:
                self.refresh_grid(select_fname=added_names[-1])
                self.icons_changed.emit()
                self._set_status(
                    f"Đã tự động tách nền và thêm {len(added_names)}/{len(files)} icon vào Kho Icon.",
                    highlight=True,
                )

    def _on_add_ready_icons(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn 1 hoặc nhiều file Icon PNG/WebP tách nền sẵn",
            self._last_browse_dir,
            "Icon PNG / WebP / ICO (*.png *.webp *.ico *.bmp *.jpg *.jpeg);;Tất cả file (*.*)",
        )
        if not files:
            return
        self._last_browse_dir = str(Path(files[0]).parent)
        self.icons_dir.mkdir(parents=True, exist_ok=True)
        added = []
        for f in files:
            try:
                p = Path(f)
                processed = process_icon_image(p, mode="keep", target_size=256)
                fname = _sanitize_icon_filename(p.stem, self.icons_dir)
                processed.save(self.icons_dir / fname, format="PNG", optimize=True)
                added.append(fname)
            except Exception:
                pass
        if added:
            self.refresh_grid(select_fname=added[-1])
            self.icons_changed.emit()
            self._set_status(f"Đã thêm {len(added)} icon vào Kho Icon.", highlight=True)

    def _on_context_menu(self, pos):
        it = self.icon_list.itemAt(pos)
        if it is None:
            return
        self.icon_list.setCurrentItem(it)
        fname = it.data(Qt.ItemDataRole.UserRole)
        is_custom = fname not in _BUILTIN_ICONS

        menu = QMenu(self)
        a_both = menu.addAction(qta.icon("mdi6.check-all", color="#34D399"), "Gán vào Cả 2 Bên")
        a_left = menu.addAction(qta.icon("mdi6.arrow-left-bold-box-outline", color="#38BDF8"), "Gán vào Icon Trái")
        a_right = menu.addAction(qta.icon("mdi6.arrow-right-bold-box-outline", color="#38BDF8"), "Gán vào Icon Phải")
        menu.addSeparator()
        a_rebg = menu.addAction(qta.icon("mdi6.auto-fix", color="#38BDF8"), "Tách nền / Chỉnh lại ảnh này...")
        a_ren = menu.addAction(qta.icon("mdi6.rename-box", color="#94A3B8"), "Đổi tên icon tùy chỉnh...")
        a_ren.setEnabled(is_custom)
        a_del = menu.addAction(qta.icon("mdi6.trash-can-outline", color="#F87171"), "Xóa icon tùy chỉnh")
        a_del.setEnabled(is_custom)

        chosen = menu.exec(self.icon_list.viewport().mapToGlobal(pos))
        if chosen == a_both:
            self._apply_selected("both")
        elif chosen == a_left:
            self._apply_selected("left")
        elif chosen == a_right:
            self._apply_selected("right")
        elif chosen == a_rebg:
            src = self.icons_dir / fname
            if src.exists():
                dlg = IconBgRemoverDialog(src, self.icons_dir, self)
                if dlg.exec() == QDialog.DialogCode.Accepted and dlg.saved_filename:
                    self.refresh_grid(select_fname=dlg.saved_filename)
                    self.icons_changed.emit()
                    if dlg.apply_after_save:
                        self.icon_applied.emit("both", dlg.saved_filename)
        elif chosen == a_ren and is_custom:
            self._on_rename_custom_icon(fname)
        elif chosen == a_del and is_custom:
            self._on_delete_selected()

    def _on_rename_custom_icon(self, fname: str):
        old_p = self.icons_dir / fname
        if not old_p.exists():
            return
        new_stem, ok = QInputDialog.getText(
            self, "Đổi tên Icon", "Nhập tên mới cho icon:", text=old_p.stem
        )
        if not ok or not new_stem.strip():
            return
        new_fname = _sanitize_icon_filename(new_stem.strip(), self.icons_dir)
        try:
            old_p.rename(self.icons_dir / new_fname)
            self.refresh_grid(select_fname=new_fname)
            self.icons_changed.emit()
            self._set_status(f"Đã đổi tên icon thành '{new_fname}'.", highlight=True)
        except Exception as e:
            QMessageBox.warning(self, "Lỗi đổi tên", str(e))

    def _on_delete_selected(self):
        fname = self._selected_filename()
        if not fname or fname in _BUILTIN_ICONS:
            return
        target = self.icons_dir / fname
        if target.exists():
            try:
                target.unlink()
                self.refresh_grid()
                self.icons_changed.emit()
                self._set_status(f"Đã xóa icon tùy chỉnh '{fname}'.")
            except Exception as e:
                QMessageBox.warning(self, "Không thể xóa icon", str(e))
