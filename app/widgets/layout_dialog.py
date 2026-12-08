"""Hộp thoại Tùy Chỉnh Kích Thước Từng Ô Cửa Sổ & Bố Cục Không Gian Làm Việc."""
from typing import Callable, Dict, Optional
import qtawesome as qta
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QSlider,
    QSpinBox,
    QCheckBox,
    QPushButton,
)
from app.widgets.flow_layout import FlowLayout
from app.widgets.glass_lens import LiquidGlassOpticalController
from app.widgets.graphics_profiles import (
    GRAPHICS_PROFILE_ORDER,
    GRAPHICS_PROFILES,
    normalize_graphics_profile,
)
from app.widgets.liquid_glass import LiquidGlassBackdrop, apply_windows_glass_frame


LAYOUT_PRESETS: Dict[str, dict] = {
    "balanced": {
        "label": "Cân bằng (Mặc định)",
        "desc": "Chia đều Danh sách Lô (46%) và Studio Xem trước + Cấu hình (54%)",
        "left_pct": 46,
        "preview_pct": 46,
        "log_height": 135,
        "show_batch": True,
        "show_preview": True,
        "show_editor": True,
    },
    "batch_focus": {
        "label": "Ưu tiên Danh sách Lô",
        "desc": "Mở rộng bảng 30 video (62%) để quản lý hàng loạt nhanh hơn",
        "left_pct": 62,
        "preview_pct": 44,
        "log_height": 135,
        "show_batch": True,
        "show_preview": True,
        "show_editor": True,
    },
    "monitor_focus": {
        "label": "Ưu tiên Màn hình Mô phỏng",
        "desc": "Phóng lớn Màn hình 16:9 Live Monitor để căn chỉnh chữ và màu sắc",
        "left_pct": 33,
        "preview_pct": 62,
        "log_height": 120,
        "show_batch": True,
        "show_preview": True,
        "show_editor": True,
    },
    "editor_focus": {
        "label": "Tập trung Cấu hình Chi tiết",
        "desc": "Mở rộng bảng Cấu hình chi tiết video (66% chiều cao cột phải)",
        "left_pct": 35,
        "preview_pct": 34,
        "log_height": 120,
        "show_batch": True,
        "show_preview": True,
        "show_editor": True,
    },
    "compact_laptop": {
        "label": "Màn hình nhỏ / Laptop",
        "desc": "Tối ưu cho độ phân giải 1280×720 – 1366×768 hoặc DPI 125%–150%",
        "left_pct": 40,
        "preview_pct": 42,
        "log_height": 110,
        "show_batch": True,
        "show_preview": True,
        "show_editor": True,
    },
}


class LayoutCustomizerDialog(QDialog):
    """Dialog cho phép tùy chỉnh trực tiếp kích thước (%) và ẩn/hiện từng ô cửa sổ."""

    layout_changed = Signal(dict)

    def __init__(
        self,
        current_state: dict,
        on_apply: Optional[Callable[[dict], None]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Tùy Chỉnh Kích Thước Từng Ô Cửa Sổ")
        self.setWindowIcon(qta.icon("mdi6.view-dashboard-edit-outline", color="#38BDF8"))
        self.setMinimumWidth(600)
        self._on_apply = on_apply
        self._syncing = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._backdrop = LiquidGlassBackdrop(self, glass_enabled=True, animate=True)
        outer.addWidget(self._backdrop)

        root = QVBoxLayout(self._backdrop)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(14)

        # Header intro
        hdr = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(qta.icon("mdi6.resize", color="#38BDF8").pixmap(20, 20))
        hdr.addWidget(ic)
        title = QLabel("TÙY CHỈNH KÍCH THƯỚC & BỐ CỤC CÁC Ô CỬA SỔ")
        title.setObjectName("cardHeaderTitle")
        hdr.addWidget(title)
        hdr.addStretch()
        root.addLayout(hdr)

        hint = QLabel(
            "Bạn có thể kéo trực tiếp thanh ngăn giữa các ô cửa sổ, hoặc điều chỉnh chính xác tỷ lệ từng ô bên dưới:"
        )
        hint.setWordWrap(True)
        hint.setObjectName("fieldLabel")
        root.addWidget(hint)

        # 1. Preset nhanh
        preset_card = QFrame()
        preset_card.setObjectName("studioCard")
        p_lay = QVBoxLayout(preset_card)
        p_lay.setContentsMargins(14, 12, 14, 12)
        p_lay.setSpacing(8)
        p_lbl = QLabel("BỐ CỤC MẪU NHANH (1 CHẠM)")
        p_lbl.setObjectName("cardHeaderTitle")
        p_lay.addWidget(p_lbl)

        p_grid = QGridLayout()
        p_grid.setSpacing(8)
        for idx, (key, cfg) in enumerate(LAYOUT_PRESETS.items()):
            btn = QPushButton(cfg["label"])
            btn.setObjectName("ghostBtn")
            btn.setToolTip(cfg["desc"])
            btn.clicked.connect(lambda _, k=key: self._apply_preset(k))
            p_grid.addWidget(btn, idx // 2, idx % 2)
        p_lay.addLayout(p_grid)
        root.addWidget(preset_card)

        # 2. Thanh trượt kích thước từng ô
        size_card = QFrame()
        size_card.setObjectName("studioCard")
        s_lay = QVBoxLayout(size_card)
        s_lay.setContentsMargins(14, 12, 14, 12)
        s_lay.setSpacing(12)
        s_lbl = QLabel("KÍCH THƯỚC CHI TIẾT TỪNG Ô CỬA SỔ")
        s_lbl.setObjectName("cardHeaderTitle")
        s_lay.addWidget(s_lbl)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)

        # Ô 1: Chiều rộng Trái (Danh sách Lô) vs Phải (Studio)
        l1 = QLabel("Ô Danh sách (Trái):")
        l1.setObjectName("fieldLabel")
        self.left_slider = QSlider(Qt.Orientation.Horizontal)
        self.left_slider.setRange(22, 75)
        self.left_slider.setMinimumWidth(160)
        self.left_spin = QSpinBox()
        self.left_spin.setRange(22, 75)
        self.left_spin.setSuffix(" %")
        self.left_spin.setFixedWidth(96)
        self.right_pct_lbl = QLabel("Phải: 54%")
        self.right_pct_lbl.setObjectName("fieldLabel")
        self.right_pct_lbl.setMinimumWidth(104)

        grid.addWidget(l1, 0, 0)
        grid.addWidget(self.left_slider, 0, 1)
        grid.addWidget(self.left_spin, 0, 2)
        grid.addWidget(self.right_pct_lbl, 0, 3)

        # Ô 2: Chiều cao Trên (Màn hình Mô phỏng 16:9) vs Dưới (Cấu hình chi tiết)
        l2 = QLabel("Ô Mô phỏng (Trên):")
        l2.setObjectName("fieldLabel")
        self.preview_slider = QSlider(Qt.Orientation.Horizontal)
        self.preview_slider.setRange(22, 75)
        self.preview_slider.setMinimumWidth(160)
        self.preview_spin = QSpinBox()
        self.preview_spin.setRange(22, 75)
        self.preview_spin.setSuffix(" %")
        self.preview_spin.setFixedWidth(96)
        self.editor_pct_lbl = QLabel("Cấu hình: 54%")
        self.editor_pct_lbl.setObjectName("fieldLabel")
        self.editor_pct_lbl.setMinimumWidth(104)

        grid.addWidget(l2, 1, 0)
        grid.addWidget(self.preview_slider, 1, 1)
        grid.addWidget(self.preview_spin, 1, 2)
        grid.addWidget(self.editor_pct_lbl, 1, 3)

        # Ô 3: Chiều cao Khung Nhật ký (Log)
        l3 = QLabel("Ô Nhật ký (Log):")
        l3.setObjectName("fieldLabel")
        self.log_slider = QSlider(Qt.Orientation.Horizontal)
        self.log_slider.setRange(80, 340)
        self.log_slider.setMinimumWidth(160)
        self.log_spin = QSpinBox()
        self.log_spin.setRange(80, 340)
        self.log_spin.setSuffix("px")
        self.log_spin.setFixedWidth(96)
        log_note = QLabel("(khi mở)")
        log_note.setObjectName("fieldLabel")

        grid.addWidget(l3, 2, 0)
        grid.addWidget(self.log_slider, 2, 1)
        grid.addWidget(self.log_spin, 2, 2)
        grid.addWidget(log_note, 2, 3)

        # Ô 4: Tỷ lệ tốc độ hoạt ảnh đóng/mở ô & cửa sổ (0.5x – 1.0x)
        l4 = QLabel("Hoạt ảnh đóng/mở:")
        l4.setObjectName("fieldLabel")
        self.anim_slider = QSlider(Qt.Orientation.Horizontal)
        self.anim_slider.setRange(50, 100)
        self.anim_slider.setSingleStep(5)
        self.anim_slider.setMinimumWidth(160)
        self.anim_slider.setToolTip("Điều chỉnh tỷ lệ hình động đóng/mở các ô & cửa sổ (0.5x siêu nhanh → 1.0x mượt đầy đủ)")
        self.anim_val_lbl = QLabel("0.75x")
        self.anim_val_lbl.setObjectName("timecodeLabel")
        self.anim_val_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.anim_val_lbl.setFixedWidth(96)
        anim_note = QLabel("(0.5x – 1.0x)")
        anim_note.setObjectName("fieldLabel")

        grid.addWidget(l4, 3, 0)
        grid.addWidget(self.anim_slider, 3, 1)
        grid.addWidget(self.anim_val_lbl, 3, 2)
        grid.addWidget(anim_note, 3, 3)

        s_lay.addLayout(grid)
        root.addWidget(size_card)

        # 3. Cấu hình Đồ họa Ứng dụng theo thiết bị (Cơ bản / Mượt / Turbo)
        gfx_card = QFrame()
        gfx_card.setObjectName("studioCard")
        g_lay = QVBoxLayout(gfx_card)
        g_lay.setContentsMargins(14, 10, 14, 10)
        g_lay.setSpacing(8)
        g_lbl = QLabel("CẤU HÌNH ĐỒ HỌA ỨNG DỤNG (PHÙ HỢP VỚI THIẾT BỊ)")
        g_lbl.setObjectName("cardHeaderTitle")
        g_lay.addWidget(g_lbl)

        g_btn_row = QHBoxLayout()
        g_btn_row.setSpacing(8)
        self._gfx_profile_key = "turbo"
        self.gfx_buttons: Dict[str, QPushButton] = {}
        for gkey in GRAPHICS_PROFILE_ORDER:
            gcfg = GRAPHICS_PROFILES[gkey]
            gbtn = QPushButton(f" {gcfg['label']}")
            gbtn.setObjectName("viewToggleBtn")
            gbtn.setCheckable(True)
            gbtn.setIcon(qta.icon(gcfg["icon"], color=gcfg["color"]))
            gbtn.setToolTip(gcfg["summary"])
            gbtn.clicked.connect(lambda _, k=gkey: self._on_gfx_profile_clicked(k))
            self.gfx_buttons[gkey] = gbtn
            g_btn_row.addWidget(gbtn, stretch=1)
        g_lay.addLayout(g_btn_row)

        self.gfx_desc_lbl = QLabel("")
        self.gfx_desc_lbl.setWordWrap(True)
        self.gfx_desc_lbl.setObjectName("fieldLabel")
        g_lay.addWidget(self.gfx_desc_lbl)
        root.addWidget(gfx_card)

        # 4. Ẩn / Hiện từng ô cửa sổ
        vis_card = QFrame()
        vis_card.setObjectName("studioCard")
        v_lay = QVBoxLayout(vis_card)
        v_lay.setContentsMargins(14, 12, 14, 12)
        v_lay.setSpacing(8)
        v_lbl = QLabel("HIỂN THỊ CÁC Ô CỬA SỔ")
        v_lbl.setObjectName("cardHeaderTitle")
        v_lay.addWidget(v_lbl)

        chk_wrap = QWidget()
        chk_wrap.setStyleSheet("background: transparent;")
        chk_row = FlowLayout(chk_wrap, margin=0, h_spacing=14, v_spacing=6)
        self.show_batch_chk = QCheckBox("Ô Danh sách Lô")
        self.show_preview_chk = QCheckBox("Ô Màn hình Mô phỏng")
        self.show_editor_chk = QCheckBox("Ô Cấu hình Chi tiết")
        chk_row.addWidget(self.show_batch_chk)
        chk_row.addWidget(self.show_preview_chk)
        chk_row.addWidget(self.show_editor_chk)
        v_lay.addWidget(chk_wrap)
        root.addWidget(vis_card)

        # 4. Nút cuối
        bot = QHBoxLayout()
        self.reset_btn = QPushButton(" Khôi phục mặc định")
        self.reset_btn.setObjectName("ghostBtn")
        self.reset_btn.setIcon(qta.icon("mdi6.restore", color="#94A3B8"))
        self.reset_btn.clicked.connect(lambda: self._apply_preset("balanced"))
        bot.addWidget(self.reset_btn)
        bot.addStretch()

        close_btn = QPushButton(" Hoàn tất")
        close_btn.setObjectName("primaryBtn")
        close_btn.setIcon(qta.icon("mdi6.check", color="#FFFFFF"))
        close_btn.clicked.connect(self.accept)
        bot.addWidget(close_btn)
        root.addLayout(bot)

        # Thấu kính quang học khúc xạ khi di chuột qua các thẻ trong hộp thoại
        self._glass_controller = LiquidGlassOpticalController(self, backdrop=self._backdrop, enabled=True)
        for card in (preset_card, size_card, gfx_card, vis_card):
            self._glass_controller.register_card(card, corner_radius=17.0)

        # Load initial values
        self.load_state(current_state)

        # Connect signals
        self.left_slider.valueChanged.connect(self._on_left_slider)
        self.left_spin.valueChanged.connect(self._on_left_spin)
        self.preview_slider.valueChanged.connect(self._on_preview_slider)
        self.preview_spin.valueChanged.connect(self._on_preview_spin)
        self.log_slider.valueChanged.connect(self._on_log_slider)
        self.log_spin.valueChanged.connect(self._on_log_spin)
        self.anim_slider.valueChanged.connect(self._on_anim_slider)
        self.show_batch_chk.toggled.connect(self._on_visibility_changed)
        self.show_preview_chk.toggled.connect(self._on_visibility_changed)
        self.show_editor_chk.toggled.connect(self._on_visibility_changed)

    def load_state(self, state: dict):
        self._syncing = True
        left_pct = max(22, min(75, int(state.get("left_pct", 46))))
        preview_pct = max(22, min(75, int(state.get("preview_pct", 46))))
        log_h = max(80, min(340, int(state.get("log_height", 135))))
        anim_scale = max(0.5, min(1.0, float(state.get("animation_scale", 0.75))))
        self.left_slider.setValue(left_pct)
        self.left_spin.setValue(left_pct)
        self.preview_slider.setValue(preview_pct)
        self.preview_spin.setValue(preview_pct)
        self.log_slider.setValue(log_h)
        self.log_spin.setValue(log_h)
        self.anim_slider.setValue(int(round(anim_scale * 100)))
        self.anim_val_lbl.setText(f"{anim_scale:.2f}x")
        if "graphics_profile" in state:
            self._gfx_profile_key = normalize_graphics_profile(state["graphics_profile"])
        self._sync_gfx_buttons_ui()
        self.show_batch_chk.setChecked(bool(state.get("show_batch", True)))
        self.show_preview_chk.setChecked(bool(state.get("show_preview", True)))
        self.show_editor_chk.setChecked(bool(state.get("show_editor", True)))
        self._update_companion_labels()
        self._syncing = False

    def current_state(self) -> dict:
        return {
            "left_pct": self.left_spin.value(),
            "preview_pct": self.preview_spin.value(),
            "log_height": self.log_spin.value(),
            "animation_scale": round(self.anim_slider.value() / 100.0, 2),
            "graphics_profile": self._gfx_profile_key,
            "show_batch": self.show_batch_chk.isChecked(),
            "show_preview": self.show_preview_chk.isChecked(),
            "show_editor": self.show_editor_chk.isChecked(),
        }

    def _sync_gfx_buttons_ui(self):
        for k, btn in self.gfx_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(k == self._gfx_profile_key)
            btn.blockSignals(False)
        cfg = GRAPHICS_PROFILES.get(self._gfx_profile_key, GRAPHICS_PROFILES["smooth"])
        self.gfx_desc_lbl.setText(f"• {cfg['label']}: {cfg['summary']}")

    def _on_gfx_profile_clicked(self, key: str):
        self._gfx_profile_key = normalize_graphics_profile(key)
        cfg = GRAPHICS_PROFILES[self._gfx_profile_key]
        self._syncing = True
        self.anim_slider.setValue(int(round(cfg["animation_scale"] * 100)))
        self.anim_val_lbl.setText(f"{cfg['animation_scale']:.2f}x")
        self._sync_gfx_buttons_ui()
        self._syncing = False
        self._emit_state()

    def _update_companion_labels(self):
        self.right_pct_lbl.setText(f"Phải: {100 - self.left_spin.value()}%")
        self.editor_pct_lbl.setText(f"Cấu hình: {100 - self.preview_spin.value()}%")

    def _emit_state(self):
        if self._syncing:
            return
        self._update_companion_labels()
        st = self.current_state()
        self.layout_changed.emit(st)
        if self._on_apply is not None:
            self._on_apply(st)

    def _on_left_slider(self, val: int):
        if self._syncing:
            return
        self._syncing = True
        self.left_spin.setValue(val)
        self._syncing = False
        self._emit_state()

    def _on_left_spin(self, val: int):
        if self._syncing:
            return
        self._syncing = True
        self.left_slider.setValue(val)
        self._syncing = False
        self._emit_state()

    def _on_preview_slider(self, val: int):
        if self._syncing:
            return
        self._syncing = True
        self.preview_spin.setValue(val)
        self._syncing = False
        self._emit_state()

    def _on_preview_spin(self, val: int):
        if self._syncing:
            return
        self._syncing = True
        self.preview_slider.setValue(val)
        self._syncing = False
        self._emit_state()

    def _on_log_slider(self, val: int):
        if self._syncing:
            return
        self._syncing = True
        self.log_spin.setValue(val)
        self._syncing = False
        self._emit_state()

    def _on_log_spin(self, val: int):
        if self._syncing:
            return
        self._syncing = True
        self.log_slider.setValue(val)
        self._syncing = False
        self._emit_state()

    def _on_anim_slider(self, val: int):
        scale = max(0.5, min(1.0, val / 100.0))
        self.anim_val_lbl.setText(f"{scale:.2f}x")
        if self._syncing:
            return
        self._emit_state()

    def _on_visibility_changed(self):
        if self._syncing:
            return
        # Đảm bảo luôn còn ít nhất 1 ô cửa sổ đang hiện
        if not (
            self.show_batch_chk.isChecked()
            or self.show_preview_chk.isChecked()
            or self.show_editor_chk.isChecked()
        ):
            self._syncing = True
            self.show_batch_chk.setChecked(True)
            self._syncing = False
        self._emit_state()

    def _apply_preset(self, key: str):
        preset = LAYOUT_PRESETS.get(key)
        if not preset:
            return
        self.load_state(preset)
        self._emit_state()

    def showEvent(self, event):
        super().showEvent(event)
        apply_windows_glass_frame(self, enable_backdrop=True)

    def closeEvent(self, event):
        if hasattr(self, "_glass_controller"):
            self._glass_controller.detach()
        super().closeEvent(event)

    def done(self, result):
        if hasattr(self, "_glass_controller"):
            self._glass_controller.detach()
        super().done(result)
