"""Hộp thoại Bảng Phím Tắt & Thao Tác Nhanh Kính Lỏng macOS Tahoe cho 2T Rainsound."""
import qtawesome as qta
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.widgets.glass_lens import LiquidGlassOpticalController
from app.widgets.liquid_glass import LiquidGlassBackdrop, apply_windows_glass_frame
from app.widgets.studio_ux import TahoeSmoothScroller


SHORTCUT_GROUPS = [
    (
        "ZOOM Ô CỬA SỔ & ĐA NHIỆM MACOS TAHOE",
        [
            ("Ctrl + Lăn chuột", "Zoom In / Zoom Out trực tiếp ô cửa sổ đang trỏ chuột (Lô / Mô phỏng / Cấu hình / Log)"),
            ("Ctrl + 0", "Đặt lại kích thước tất cả các ô về bố cục Cân bằng mặc định"),
            ("Ctrl + L", "Mở bảng Tùy chỉnh chi tiết tỷ lệ % từng ô cửa sổ"),
            ("Ctrl + 1", "Bật / Ẩn cửa sổ nổi Kính Lỏng: Quản lý Kho Âm Thanh"),
            ("Ctrl + 2", "Bật / Ẩn cửa sổ nổi Kính Lỏng: Kho Icon & Tách Nền Tự Động"),
            ("Alt + 1  /  Alt + 2", "Chuyển tức thì giữa Tab BLACK SCREEN (Có Intro) và Tab MOTION (Video 16:9 Loop)"),
            ("Ctrl + Tab", "Chuyển nhanh qua lại giữa 2 Tab BLACK SCREEN ↔ MOTION"),
            ("Ctrl + J", "Bật / Ẩn khung Nhật ký hệ thống & Tiến trình xuất (Log)"),
        ],
    ),
    (
        "QUY TRÌNH SẢN XUẤT & XUẤT VIDEO TỐC ĐỘ CAO",
        [
            ("Kéo thả File vào App", "Kéo thả nhiều Video (~100MB+) để gán tự động theo STT, hoặc kéo thả Âm thanh nạp ngay vào Kho"),
            ("Ctrl + M", "Mở nhanh hộp thoại nạp 1 hoặc nhiều Video Motion từ ổ cứng theo STT"),
            ("Ctrl + Enter  /  F9", "Bắt đầu Xuất Hàng Loạt toàn bộ video đang tích chọn"),
            ("Ctrl + Shift + T  /  F6", "Xuất thử nhanh 15 giây cảnh chính + Intro cho video đang chọn"),
            ("Ctrl + T", "Chụp ảnh Thumbnail độ phân giải gốc (1080p / 4K) cho video đang chọn"),
            ("Ctrl + Shift + D", "Đồng bộ cấu hình video đang chọn cho toàn bộ các video đang tích"),
            ("Ctrl + K", "Kiểm tra hợp lệ toàn bộ cấu hình lô trước khi xuất"),
            ("Ctrl + O", "Mở ngay thư mục chứa video xuất ra"),
            ("Ctrl + S", "Lưu nhanh toàn bộ danh sách 30 video & bố cục giao diện"),
            ("F5", "Làm mới hàng chờ, nạp lại Kho Âm Thanh & nhận diện lại GPU NVIDIA"),
        ],
    ),
    (
        "MÀN HÌNH MÔ PHỎNG 16:9 & ĐIỀU HƯỚNG NHANH",
        [
            ("Space", "Phát / Tạm dừng mô phỏng hình ảnh 16:9 & âm thanh mưa (khi không gõ chữ)"),
            ("Alt + ↑  /  Alt + ↓", "Chuyển nhanh sang video trước / sau trong Danh sách Lô"),
            ("Kéo thả trên 16:9", "Di chuyển trực tiếp vị trí X / Y của 4 dòng chữ, Số đếm ngược & 2 Icon"),
            ("Cuộn chuột trên 16:9", "Tăng / giảm trực tiếp cỡ chữ hoặc kích thước Icon (giữ Shift để chỉnh nhanh)"),
            ("Nháy đúp trên 16:9", "Đặt lại vị trí X / Y của đối tượng vừa nháy đúp về chính giữa"),
            ("Click thanh phát video", "Tua tức thì đến đúng giây Intro hoặc Cảnh Chính (rê chuột để xem timecode)"),
        ],
    ),
]


class ShortcutsGuideDialog(QDialog):
    """Bảng tra cứu toàn bộ Phím tắt & Thao tác nhanh của 2T Rainsound với giao diện macOS Tahoe Liquid Glass."""

    def __init__(self, parent=None, glass_enabled: bool = True):
        super().__init__(parent)
        self.setWindowTitle("Bảng Phím Tắt & Thao Tác Nhanh — 2T Rainsound")
        self.setWindowIcon(qta.icon("mdi6.keyboard-outline", color="#38BDF8"))
        self.resize(740, 580)
        self._dwm_applied = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.backdrop = LiquidGlassBackdrop(self, glass_enabled=glass_enabled, animate=True)
        outer.addWidget(self.backdrop)

        root = QVBoxLayout(self.backdrop)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header Kính Lỏng
        hdr = QFrame()
        hdr.setObjectName("glassMultitaskBar")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(12, 8, 12, 8)
        hl.setSpacing(8)

        ic = QLabel()
        ic.setPixmap(qta.icon("mdi6.keyboard-variant", color="#38BDF8").pixmap(20, 20))
        hl.addWidget(ic)

        title = QLabel("PHÍM TẮT & THAO TÁC NHANH — 2T RAINSOUND")
        title.setObjectName("cardHeaderTitle")
        hl.addWidget(title)

        badge = QLabel("● WORKFLOW PRO")
        badge.setObjectName("glassPillBadge")
        hl.addWidget(badge)
        hl.addStretch()

        close_btn = QPushButton(" Đóng (Esc)")
        close_btn.setObjectName("ghostBtn")
        close_btn.clicked.connect(self.accept)
        hl.addWidget(close_btn)
        root.addWidget(hdr)

        # Scroll nội dung các nhóm phím tắt
        scroll = QScrollArea()
        scroll.setObjectName("editorScrollArea")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._smooth_scroller = TahoeSmoothScroller(scroll, enabled=True, parent=self)

        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(2, 2, 6, 4)
        cl.setSpacing(10)

        for group_title, items in SHORTCUT_GROUPS:
            card = QFrame()
            card.setObjectName("studioCard")
            card_lay = QVBoxLayout(card)
            card_lay.setContentsMargins(14, 10, 14, 12)
            card_lay.setSpacing(8)

            kicker = QLabel(group_title)
            kicker.setObjectName("sectionKicker")
            card_lay.addWidget(kicker)

            grid = QGridLayout()
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(6)
            grid.setColumnStretch(0, 0)
            grid.setColumnStretch(1, 1)

            for r_idx, (keys_txt, desc_txt) in enumerate(items):
                key_pill = QLabel(keys_txt)
                key_pill.setObjectName("timecodeLabel")
                key_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
                key_pill.setMinimumWidth(168)
                grid.addWidget(key_pill, r_idx, 0)

                desc_lbl = QLabel(desc_txt)
                desc_lbl.setWordWrap(True)
                desc_lbl.setStyleSheet("color: #E2E8F0; font-size: 12px;")
                grid.addWidget(desc_lbl, r_idx, 1)

            card_lay.addLayout(grid)
            cl.addWidget(card)

        cl.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, stretch=1)

        self._glass_controller = LiquidGlassOpticalController(self, backdrop=self.backdrop, enabled=glass_enabled)
        self._glass_controller.register_card(hdr, corner_radius=14.0)
        for card in content.findChildren(QFrame, "studioCard"):
            self._glass_controller.register_card(card, corner_radius=17.0)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._dwm_applied:
            self._dwm_applied = apply_windows_glass_frame(self, enable_backdrop=True)

    def closeEvent(self, event):
        if hasattr(self, "_glass_controller"):
            self._glass_controller.detach()
        super().closeEvent(event)

    def done(self, result):
        if hasattr(self, "_glass_controller"):
            self._glass_controller.detach()
        super().done(result)
