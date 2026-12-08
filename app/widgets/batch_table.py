"""Bảng & Danh sách thẻ quản lý Lô Video chuẩn Studio:
- Chọn tối ưu từng video theo STT (Checkbox căn giữa, Shift+Click theo dải, nhập nhanh STT 1-10, 1,3,5, Đảo chọn).
- Xóa tối ưu: đếm trực tiếp số dòng sẽ xóa, nút xóa nhanh từng dòng, xóa dòng chưa chọn, xác nhận an toàn & Hoàn tác (Undo / Ctrl+Z).
- Hai chế độ hiển thị: Bảng tối ưu cột (không tràn ngang) & Danh sách thẻ 2 dòng + Thanh tìm kiếm tức thì.
"""
import re
from pathlib import Path
from typing import List, Optional, Set
import qtawesome as qta
from PySide6.QtCore import Qt, QSize, QRectF, QTimer, Signal
from PySide6.QtGui import QColor, QBrush, QFont, QKeySequence, QPainter, QPen, QShortcut, QConicalGradient
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QFrame,
    QSizePolicy,
    QVBoxLayout,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QHeaderView,
    QPushButton,
    QCheckBox,
    QLineEdit,
    QAbstractItemView,
    QLabel,
    QMenu,
    QMessageBox,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from core.project_model import VideoRowConfig
from app.widgets.flow_layout import FlowLayout

STATUS_VN = {
    "Pending": "Chờ xuất",
    "Validating": "Đang kiểm tra",
    "Rendering Audio": "Nạp âm thanh",
    "Rendering Intro": "Tạo Intro",
    "Rendering Main": "Tạo cảnh chính",
    "Encoding": "Mã hóa H.265",
    "Verifying": "Hậu kiểm",
    "Completed": "Hoàn tất",
    "Failed": "Lỗi",
    "Cancelled": "Đã hủy",
}

PRESET_VN = {
    "Library Audio": "Kho (1 file)",
    "Library Mix": "Kho (Phối lớp)",
    "Direct Audio File": "Kho (1 file)",
}

ROLE_STATUS_RAW = int(Qt.ItemDataRole.UserRole) + 11
ROLE_PROGRESS_PCT = int(Qt.ItemDataRole.UserRole) + 12
ROLE_STAGE_VN = int(Qt.ItemDataRole.UserRole) + 13

ACTIVE_RENDER_STATUSES = {
    "Validating",
    "Rendering Audio",
    "Rendering Intro",
    "Rendering Main",
    "Encoding",
    "Verifying",
}


class CircularStatusDelegate(QStyledItemDelegate):
    """Vẽ vòng tròn tiến độ % hoạt ảnh động (0% -> 100%) đồng bộ trực tiếp với tiến trình xuất."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._phase_deg: float = 0.0

    def advance_phase(self, step_deg: float = 12.0):
        self._phase_deg = (self._phase_deg + step_deg) % 360.0

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        opt.icon = opt.icon.__class__()
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(style.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        raw_status = str(index.data(ROLE_STATUS_RAW) or "Pending")
        pct = max(0.0, min(100.0, float(index.data(ROLE_PROGRESS_PCT) or 0.0)))
        stage_vn = str(index.data(ROLE_STAGE_VN) or STATUS_VN.get(raw_status, raw_status))

        rect = option.rect
        ring_d = min(26, max(20, rect.height() - 8))
        ring_x = rect.left() + 8
        ring_y = rect.top() + (rect.height() - ring_d) / 2.0
        ring_rect = QRectF(ring_x, ring_y, ring_d, ring_d)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Vòng nền tối chuẩn vòng tròn tiến độ
        track_pen = QPen(QColor("#243247"), 3.0)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.setBrush(QColor(8, 14, 28, 185))
        painter.drawEllipse(ring_rect)

        inner_txt = f"{int(round(pct))}%"
        label_color = QColor("#94A3B8")
        center_color = QColor("#CBD5E1")

        if raw_status == "Completed":
            arc_pen = QPen(QColor("#22C55E"), 3.1)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(ring_rect, 90 * 16, -360 * 16)
            inner_txt = "100"
            center_color = QColor("#34D399")
            label_color = QColor("#34D399")
        elif raw_status == "Failed":
            arc_pen = QPen(QColor("#EF4444"), 3.1)
            painter.setPen(arc_pen)
            painter.drawArc(ring_rect, 90 * 16, -360 * 16)
            inner_txt = "!"
            center_color = QColor("#F87171")
            label_color = QColor("#F87171")
        elif raw_status == "Cancelled":
            arc_pen = QPen(QColor("#F59E0B"), 2.8)
            painter.setPen(arc_pen)
            painter.drawArc(ring_rect, 90 * 16, -360 * 16)
            inner_txt = "–"
            center_color = QColor("#FBBF24")
            label_color = QColor("#FBBF24")
        elif raw_status in ACTIVE_RENDER_STATUSES:
            # Vòng cung phần trăm thực tế (từ 12h theo chiều kim đồng hồ)
            span_deg = max(8.0, (pct / 100.0) * 360.0)
            arc_pen = QPen(QColor("#38BDF8"), 3.2)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(ring_rect, 90 * 16, int(-span_deg * 16))

            # Vệt sáng quay động mượt báo hiệu đang xử lý trực tiếp
            glow_pen = QPen(QColor(224, 242, 254, 210), 2.4)
            glow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(glow_pen)
            painter.drawArc(ring_rect, int((90.0 - self._phase_deg) * 16), -42 * 16)

            inner_txt = f"{int(round(pct))}%"
            center_color = QColor("#F8FAFC")
            label_color = QColor("#7DD3FC")
        else:
            # Pending (Chờ xuất): vòng tròn 0% tĩnh gọn gàng
            inner_txt = "0%"
            center_color = QColor("#94A3B8")
            label_color = QColor("#94A3B8")

        # Số % ở tâm vòng tròn
        f_num = QFont(option.font)
        f_num.setBold(True)
        f_num.setPixelSize(8 if len(inner_txt) >= 3 else 9)
        painter.setFont(f_num)
        painter.setPen(center_color)
        painter.drawText(ring_rect, Qt.AlignmentFlag.AlignCenter, inner_txt)

        # Nhãn giai đoạn ngay bên phải vòng tròn
        txt_rect = QRectF(ring_x + ring_d + 7, rect.top(), max(10, rect.right() - (ring_x + ring_d + 10)), rect.height())
        f_lbl = QFont(option.font)
        f_lbl.setBold(raw_status in ACTIVE_RENDER_STATUSES or raw_status == "Completed")
        f_lbl.setPixelSize(11)
        painter.setFont(f_lbl)
        painter.setPen(label_color)
        elided = painter.fontMetrics().elidedText(stage_vn, Qt.TextElideMode.ElideRight, int(txt_rect.width()))
        painter.drawText(txt_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        painter.restore()


def parse_stt_expression(expr: str, max_stt: int) -> List[int]:
    """
    Parses Vietnamese/numeric STT selection expressions like '1-5, 8, 10-12' or '2 4 6'
    into sorted unique 0-based row indices within [0, max_stt - 1].
    """
    if not expr or max_stt <= 0:
        return []
    result: Set[int] = set()
    tokens = re.split(r"[,;\s]+", expr.strip())
    for tok in tokens:
        if not tok:
            continue
        m_range = re.match(r"^(\d+)\s*[-–~:]\s*(\d+)$", tok)
        if m_range:
            a, b = int(m_range.group(1)), int(m_range.group(2))
            lo, hi = min(a, b), max(a, b)
            for num in range(max(1, lo), min(max_stt, hi) + 1):
                result.add(num - 1)
        elif tok.isdigit():
            num = int(tok)
            if 1 <= num <= max_stt:
                result.add(num - 1)
    return sorted(result)


class BatchTableWidget(QFrame):
    row_selected = Signal(int)
    rows_modified = Signal()
    preview_row_audio_requested = Signal(int)
    stop_audio_preview_requested = Signal()
    batch_add_motion_videos_requested = Signal()

    COLUMNS = [
        "STT",
        "Chọn",
        "Tên File (.mp4)",
        "Thời Lượng",
        "Tiêu Đề Intro & Video Đáy",
        "Cảnh & Kho Âm",
        "Trạng Thái",
        "Xóa",
    ]
    MOTION_COLUMNS = [
        "STT",
        "Chọn",
        "Tên File (.mp4)",
        "Thời Lượng",
        "Video Nguồn Motion (~100MB)",
        "Loop & Kho Âm",
        "Trạng Thái",
        "Xóa",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("studioCard")
        self.rows: List[VideoRowConfig] = []
        self._updating = False
        self._studio_tab: str = "black_screen"  # "black_screen" or "motion"
        self._view_mode: str = "table"  # "table" or "list"
        self._active_index: int = -1
        self._last_toggled_idx: Optional[int] = None
        self._undo_stack: List[List[dict]] = []

        self.setMinimumSize(280, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        # === THANH CÔNG CỤ 1 (FlowLayout: tự xuống dòng gọn khi thu hẹp cột trái, không bị cắt chữ) ===
        top_wrap = QWidget()
        top_wrap.setStyleSheet("background: transparent;")
        top_bar = FlowLayout(top_wrap, margin=0, h_spacing=5, v_spacing=5)

        hdr_grp = QWidget()
        hdr_grp.setStyleSheet("background: transparent;")
        hdr_lay = QHBoxLayout(hdr_grp)
        hdr_lay.setContentsMargins(0, 0, 4, 0)
        hdr_lay.setSpacing(6)

        ic_lbl = QLabel()
        ic_lbl.setPixmap(qta.icon("mdi6.format-list-bulleted-square", color="#38BDF8").pixmap(18, 18))
        hdr_lay.addWidget(ic_lbl)

        self.title_lbl = QLabel("VIDEO (0)")
        self.title_lbl.setObjectName("cardHeaderTitle")
        hdr_lay.addWidget(self.title_lbl)

        self.sel_count_badge = QLabel("Chọn: 0/0")
        self.sel_count_badge.setObjectName("badgeGreen")
        hdr_lay.addWidget(self.sel_count_badge)
        top_bar.addWidget(hdr_grp)

        self.table_view_btn = QPushButton(" Bảng")
        self.table_view_btn.setObjectName("viewToggleBtn")
        self.table_view_btn.setCheckable(True)
        self.table_view_btn.setChecked(True)
        self.table_view_btn.setIcon(qta.icon("mdi6.table", color="#E2E8F0"))
        self.table_view_btn.setToolTip("Hiển thị dạng Bảng dữ liệu gọn gàng")
        self.table_view_btn.clicked.connect(lambda: self.set_view_mode("table"))

        self.list_view_btn = QPushButton(" Danh sách")
        self.list_view_btn.setObjectName("viewToggleBtn")
        self.list_view_btn.setCheckable(True)
        self.list_view_btn.setChecked(False)
        self.list_view_btn.setIcon(qta.icon("mdi6.view-agenda-outline", color="#E2E8F0"))
        self.list_view_btn.setToolTip("Hiển thị dạng Danh sách thẻ 2 dòng chi tiết, dễ đọc")
        self.list_view_btn.clicked.connect(lambda: self.set_view_mode("list"))

        top_bar.addWidget(self.table_view_btn)
        top_bar.addWidget(self.list_view_btn)

        self.add_btn = QPushButton(" Thêm")
        self.add_btn.setIcon(qta.icon("mdi6.plus", color="#E2E8F0"))
        self.add_btn.setToolTip("Thêm 1 video mới vào cuối danh sách")

        self.del_btn = QPushButton(" Xóa")
        self.del_btn.setIcon(qta.icon("mdi6.trash-can-outline", color="#F87171"))
        self.del_btn.setToolTip("Xóa các video đang tích chọn hoặc đang chọn theo STT (Nhấn Delete)")

        self.del_menu_btn = QPushButton()
        self.del_menu_btn.setFixedWidth(28)
        self.del_menu_btn.setIcon(qta.icon("mdi6.chevron-down", color="#F87171"))
        self.del_menu_btn.setToolTip("Tùy chọn xóa nâng cao (Xóa dòng đang xem / Xóa dòng chưa chọn / Xóa hết)")
        del_menu = QMenu(self)
        act_del_current = del_menu.addAction(qta.icon("mdi6.minus-circle-outline", color="#F87171"), "Xóa riêng dòng đang xem")
        act_del_checked = del_menu.addAction(qta.icon("mdi6.trash-can-outline", color="#F87171"), "Xóa các dòng đã tích chọn")
        act_del_unchecked = del_menu.addAction(qta.icon("mdi6.filter-remove-outline", color="#FBBF24"), "Xóa các dòng CHƯA chọn (giữ dòng đã chọn)")
        del_menu.addSeparator()
        act_del_all = del_menu.addAction(qta.icon("mdi6.delete-sweep-outline", color="#EF4444"), "Xóa toàn bộ danh sách")
        act_del_current.triggered.connect(lambda: self.delete_single_row(self.current_row_index()))
        act_del_checked.triggered.connect(lambda: self.delete_selected_row(confirm=True))
        act_del_unchecked.triggered.connect(lambda: self.delete_unchecked_rows(confirm=True))
        act_del_all.triggered.connect(lambda: self.delete_all_rows(confirm=True))
        self.del_menu_btn.setMenu(del_menu)

        self.undo_btn = QPushButton(" Hoàn tác")
        self.undo_btn.setObjectName("ghostBtn")
        self.undo_btn.setIcon(qta.icon("mdi6.undo-variant", color="#38BDF8"))
        self.undo_btn.setToolTip("Hoàn tác thao tác Xóa vừa thực hiện (Ctrl+Z)")
        self.undo_btn.setEnabled(False)

        self.batch_add_motion_vids_btn = QPushButton(" Nạp Video (Ổ cứng)")
        self.batch_add_motion_vids_btn.setObjectName("primaryBtn")
        self.batch_add_motion_vids_btn.setIcon(qta.icon("mdi6.movie-plus-outline", color="#FFFFFF"))
        self.batch_add_motion_vids_btn.setToolTip(
            "Chọn 1 hoặc nhiều video Motion (tới ~100MB+) từ ổ cứng để nạp nhanh hàng loạt theo STT"
        )
        self.batch_add_motion_vids_btn.clicked.connect(self.batch_add_motion_videos_requested.emit)
        self.batch_add_motion_vids_btn.setVisible(False)
        top_bar.addWidget(self.batch_add_motion_vids_btn)

        for b in [self.add_btn, self.del_btn, self.del_menu_btn]:
            top_bar.addWidget(b)
        layout.addWidget(top_wrap)

        # === THANH CÔNG CỤ 2 (FlowLayout: Chọn nhanh STT + Chọn hết/Bỏ chọn + Tìm kiếm + Đồng bộ + Hoàn tác) ===
        sub_wrap = QWidget()
        sub_wrap.setStyleSheet("background: transparent;")
        sub_bar = FlowLayout(sub_wrap, margin=0, h_spacing=5, v_spacing=5)

        self.enable_all_btn = QPushButton(" Chọn hết")
        self.enable_all_btn.setObjectName("ghostBtn")
        self.enable_all_btn.setIcon(qta.icon("mdi6.checkbox-multiple-marked-outline", color="#38BDF8"))

        self.disable_all_btn = QPushButton(" Bỏ chọn")
        self.disable_all_btn.setObjectName("ghostBtn")
        self.disable_all_btn.setIcon(qta.icon("mdi6.checkbox-multiple-blank-outline", color="#94A3B8"))

        sub_bar.addWidget(self.enable_all_btn)
        sub_bar.addWidget(self.disable_all_btn)

        stt_grp = QWidget()
        stt_grp.setStyleSheet("background: transparent;")
        stt_lay = QHBoxLayout(stt_grp)
        stt_lay.setContentsMargins(0, 0, 0, 0)
        stt_lay.setSpacing(5)

        stt_lbl = QLabel("STT:")
        stt_lbl.setObjectName("fieldLabel")
        stt_lay.addWidget(stt_lbl)

        self.stt_range_edit = QLineEdit()
        self.stt_range_edit.setFixedWidth(92)
        self.stt_range_edit.setMinimumHeight(28)
        self.stt_range_edit.setPlaceholderText("1-5, 8, 12")
        self.stt_range_edit.setToolTip("Nhập số thứ tự hoặc khoảng STT cần chọn (VD: 1-10 hoặc 1,3,5-8) rồi bấm Enter")
        self.stt_range_edit.returnPressed.connect(self._on_apply_stt_range)
        stt_lay.addWidget(self.stt_range_edit)

        self.apply_stt_btn = QPushButton("Chọn")
        self.apply_stt_btn.setObjectName("ghostBtn")
        self.apply_stt_btn.setToolTip("Áp dụng chọn các video theo danh sách STT đã nhập")
        self.apply_stt_btn.clicked.connect(self._on_apply_stt_range)
        stt_lay.addWidget(self.apply_stt_btn)
        sub_bar.addWidget(stt_grp)

        self.search_edit = QLineEdit()
        self.search_edit.setMinimumWidth(132)
        self.search_edit.setMinimumHeight(28)
        self.search_edit.setPlaceholderText("Lọc tên file / tiêu đề / STT...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_search_filter)
        sub_bar.addWidget(self.search_edit)

        self.copy_to_sel_btn = QPushButton(" Đồng bộ cả lô")
        self.copy_to_sel_btn.setObjectName("ghostBtn")
        self.copy_to_sel_btn.setIcon(qta.icon("mdi6.auto-fix", color="#38BDF8"))
        self.copy_to_sel_btn.setToolTip("Áp dụng cài đặt của video đang xem cho toàn bộ các video đang tích chọn")
        sub_bar.addWidget(self.copy_to_sel_btn)
        sub_bar.addWidget(self.undo_btn)

        layout.addWidget(sub_wrap)

        # === VÙNG HIỂN THỊ CHUYỂN ĐỔI GIỮA BẢNG (TABLE) VÀ DANH SÁCH THẺ (LIST) ===
        self.view_stack = QStackedWidget()

        # 1) Bảng dữ liệu tối ưu cột (không tràn ngang)
        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setShowGrid(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_table_context_menu)

        hdr = self.table.horizontalHeader()
        hdr.setMinimumSectionSize(36)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        hdr.setStretchLastSection(False)

        self.table.setColumnWidth(0, 44)
        self.table.setColumnWidth(1, 44)
        self.table.setColumnWidth(2, 146)
        self.table.setColumnWidth(3, 74)
        self.table.setColumnWidth(4, 200)
        self.table.setColumnWidth(5, 144)
        self.table.setColumnWidth(6, 126)
        self.table.setColumnWidth(7, 38)

        # Vẽ vòng tròn tiến độ % hoạt ảnh động cho cột Trạng Thái (cột 6)
        self._status_delegate = CircularStatusDelegate(self.table)
        self.table.setItemDelegateForColumn(6, self._status_delegate)
        self._status_anim_timer = QTimer(self)
        self._status_anim_timer.setInterval(42)  # ~24 FPS mượt mà, chỉ chạy khi có dòng đang xuất
        self._status_anim_timer.timeout.connect(self._on_status_anim_tick)

        self.view_stack.addWidget(self.table)

        # 2) Danh sách thẻ 2 dòng (Card List View)
        self.card_list = QListWidget()
        self.card_list.setObjectName("batchCardList")
        self.card_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.card_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.card_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.card_list.customContextMenuRequested.connect(self._on_list_context_menu)
        self.card_list.currentRowChanged.connect(self._on_card_list_row_changed)
        self.view_stack.addWidget(self.card_list)

        layout.addWidget(self.view_stack, stretch=1)

        # Kết nối tín hiệu
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.cellClicked.connect(self._on_table_cell_clicked)
        self.table.cellDoubleClicked.connect(self._on_table_cell_double_clicked)

        self.add_btn.clicked.connect(self.add_row)
        self.del_btn.clicked.connect(lambda: self.delete_selected_row(confirm=True))
        self.undo_btn.clicked.connect(self.undo_last_action)
        self.enable_all_btn.clicked.connect(lambda: self.set_all_enabled(True))
        self.disable_all_btn.clicked.connect(lambda: self.set_all_enabled(False))

        # Phím tắt Ctrl+Z (Hoàn tác) và Delete (Xóa)
        self._sc_undo = QShortcut(QKeySequence("Ctrl+Z"), self)
        self._sc_undo.activated.connect(self.undo_last_action)
        self._sc_del = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.table)
        self._sc_del.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._sc_del.activated.connect(lambda: self.delete_selected_row(confirm=True))

    # ------------------------------------------------------------------
    # Chuyển đổi chế độ hiển thị Bảng / Danh sách thẻ
    # ------------------------------------------------------------------
    def set_view_mode(self, mode: str):
        mode = "list" if mode == "list" else "table"
        self._view_mode = mode
        self.table_view_btn.setChecked(mode == "table")
        self.list_view_btn.setChecked(mode == "list")
        self.view_stack.setCurrentIndex(0 if mode == "table" else 1)
        if mode == "list":
            self._rebuild_card_list()
            if 0 <= self._active_index < len(self.rows):
                self.card_list.setCurrentRow(self._active_index)
        else:
            if 0 <= self._active_index < len(self.rows):
                self.table.setCurrentCell(self._active_index, 0)
        self._apply_search_filter()

    @property
    def view_mode(self) -> str:
        return self._view_mode

    # ------------------------------------------------------------------
    # Quản lý dữ liệu & Undo Snapshot
    # ------------------------------------------------------------------
    def _push_undo_snapshot(self):
        snap = [r.to_dict() for r in self.rows]
        self._undo_stack.append(snap)
        if len(self._undo_stack) > 20:
            self._undo_stack.pop(0)
        self.undo_btn.setEnabled(True)

    def undo_last_action(self) -> bool:
        if not self._undo_stack:
            return False
        snap = self._undo_stack.pop()
        self.rows[:] = [VideoRowConfig.from_dict(d) for d in snap]
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self.refresh_table()
        if self.rows:
            next_idx = min(max(0, self._active_index), len(self.rows) - 1)
            self._set_active_row(next_idx)
        else:
            self._active_index = -1
            self.row_selected.emit(-1)
        self.rows_modified.emit()
        return True

    def set_rows(self, rows: List[VideoRowConfig]):
        self.rows = rows
        self._undo_stack.clear()
        self.undo_btn.setEnabled(False)
        self._last_toggled_idx = None
        self.refresh_table()
        if self.rows:
            self._set_active_row(0)
        else:
            self._active_index = -1
            self.row_selected.emit(-1)

    def _set_active_row(self, idx: int):
        if not (0 <= idx < len(self.rows)):
            return
        self._active_index = idx
        self._updating = True
        self.table.clearSelection()
        self.table.setCurrentCell(idx, 0)
        self.table.selectRow(idx)
        if self.card_list.count() == len(self.rows):
            self.card_list.setCurrentRow(idx)
        self._updating = False
        self._update_card_active_styles()
        self._update_action_badges()
        self.row_selected.emit(idx)

    def current_row_index(self) -> int:
        if not self.rows:
            return -1
        if self._view_mode == "list":
            cr = self.card_list.currentRow()
            if 0 <= cr < len(self.rows):
                return cr
        curr = self.table.currentRow()
        if 0 <= curr < len(self.rows):
            return curr
        if 0 <= self._active_index < len(self.rows):
            return self._active_index
        sel = self.table.selectionModel().selectedRows()
        if sel:
            r = sel[0].row()
            if 0 <= r < len(self.rows):
                return r
        return 0

    def selected_row_indices(self) -> List[int]:
        """Returns sorted unique indices of highlighted rows in the table."""
        return sorted(
            {
                idx.row()
                for idx in self.table.selectionModel().selectedRows()
                if 0 <= idx.row() < len(self.rows)
            }
        )

    def checked_row_indices(self) -> List[int]:
        """Returns sorted indices of rows whose 'Chọn' checkbox is checked."""
        return [i for i, r in enumerate(self.rows) if r.enabled]

    def target_action_indices(self) -> List[int]:
        """
        Determines target row indices for bulk actions (Xóa / Nhân bản):
        1. If user highlighted 2+ rows (e.g. Ctrl/Shift click on STT, or Chọn hết), use those rows.
        2. Else if any rows are checked via 'Chọn' checkboxes, use all checked rows.
        3. Else fall back to the highlighted single row (or current row).
        """
        if not self.rows:
            return []
        selected = self.selected_row_indices()
        checked = self.checked_row_indices()
        if len(selected) > 1:
            return selected
        if checked:
            return checked
        if selected:
            return selected
        curr = self.current_row_index()
        return [curr] if 0 <= curr < len(self.rows) else []

    def set_studio_tab(self, mode: str):
        """Chuyển tiêu đề cột, nút nạp nhanh & hành vi thêm dòng theo tab đang mở (black_screen / motion)."""
        norm = "motion" if str(mode or "").strip().lower() == "motion" else "black_screen"
        self._studio_tab = norm
        is_motion = norm == "motion"
        self.table.setHorizontalHeaderLabels(self.MOTION_COLUMNS if is_motion else self.COLUMNS)
        self.batch_add_motion_vids_btn.setVisible(is_motion)
        self.search_edit.setPlaceholderText(
            "Lọc tên file / video Motion / STT..." if is_motion else "Lọc tên file / tiêu đề / STT..."
        )
        self._update_action_badges()

    def _update_action_badges(self):
        total = len(self.rows)
        checked_n = sum(1 for r in self.rows if r.enabled)
        targets = self.target_action_indices()
        t_n = len(targets)

        self.title_lbl.setText(f"VIDEO ({total})")
        self.sel_count_badge.setText(f"Chọn: {checked_n}/{total}")
        if checked_n > 0:
            self.sel_count_badge.setStyleSheet(
                "background-color: #064E3B; color: #34D399; border: 1px solid #047857; "
                "border-radius: 6px; padding: 3px 9px; font-size: 11px; font-weight: 700;"
            )
        else:
            self.sel_count_badge.setStyleSheet(
                "background-color: #1E293B; color: #94A3B8; border: 1px solid #334155; "
                "border-radius: 6px; padding: 3px 9px; font-size: 11px; font-weight: 700;"
            )

        self.del_btn.setText(f" Xóa ({t_n})" if t_n > 0 else " Xóa")
        self.del_btn.setEnabled(t_n > 0)
        self.del_menu_btn.setEnabled(total > 0)
        self.copy_to_sel_btn.setEnabled(total > 1 and checked_n > 0)

    def _sync_status_anim_timer(self):
        has_active = any(r.status in ACTIVE_RENDER_STATUSES for r in self.rows)
        if has_active:
            if not self._status_anim_timer.isActive():
                self._status_anim_timer.start()
        else:
            if self._status_anim_timer.isActive():
                self._status_anim_timer.stop()

    def _on_status_anim_tick(self):
        self._status_delegate.advance_phase(14.0)
        self.table.viewport().update()

    # ------------------------------------------------------------------
    # Dựng & cập nhật Bảng + Danh sách thẻ
    # ------------------------------------------------------------------
    def refresh_table(self):
        self._updating = True
        curr = self.current_row_index()
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.rows))
        for idx, r in enumerate(self.rows):
            r.row_id = idx + 1
            self._populate_row_cells(idx, r)
        if 0 <= curr < len(self.rows):
            self._active_index = curr
            self.table.setCurrentCell(curr, 0)
            self.table.selectRow(curr)
        else:
            self._active_index = -1
        if self._view_mode == "list":
            self._rebuild_card_list()
        self._apply_search_filter()
        self._updating = False
        self._update_action_badges()

    def refresh_single_row(self, idx: int):
        if 0 <= idx < len(self.rows):
            self._updating = True
            self._populate_row_cells(idx, self.rows[idx])
            if self._view_mode == "list" and idx < self.card_list.count():
                self._populate_card_item(idx, self.rows[idx])
            self._updating = False
            self._apply_search_filter()
            self._update_action_badges()

    def _format_duration_short(self, r: VideoRowConfig) -> str:
        if r.duration_hours > 0 and r.duration_minutes == 0 and r.duration_seconds == 0:
            return f"{r.duration_hours} giờ"
        if r.duration_hours == 0 and r.duration_minutes == 0:
            return f"{r.duration_seconds} giây"
        return f"{r.duration_hours:02d}g {r.duration_minutes:02d}p"

    def _populate_row_cells(self, idx: int, r: VideoRowConfig):
        fg_main = QBrush(QColor("#F1F5F9" if r.enabled else "#64748B"))
        fg_stt = QBrush(QColor("#38BDF8" if r.enabled else "#475569"))

        # 0: STT (in đậm, nổi bật màu xanh cyan khi đang chọn)
        stt_item = self._ro_item(f"{r.row_id:02d}", align_center=True)
        f_bold = QFont()
        f_bold.setBold(True)
        stt_item.setFont(f_bold)
        stt_item.setForeground(fg_stt)
        stt_item.setToolTip(f"Video STT #{r.row_id:02d} — Nháy đúp để bật/tắt chọn nhanh")
        self.table.setItem(idx, 0, stt_item)

        # 1: Chọn (chỉ dùng 1 QCheckBox căn giữa sắc nét, không vẽ trùng checkbox mặc định của QTableWidgetItem)
        chk_item = self._ro_item("")
        self.table.setItem(idx, 1, chk_item)

        chk_wrap = QWidget()
        chk_wrap.setStyleSheet("background: transparent;")
        chk_lay = QHBoxLayout(chk_wrap)
        chk_lay.setContentsMargins(0, 0, 0, 0)
        chk_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cb = QCheckBox()
        cb.setChecked(r.enabled)
        cb.setToolTip(f"Chọn / bỏ chọn STT #{r.row_id:02d} (Giữ Shift để chọn theo khoảng STT)")
        cb.clicked.connect(lambda checked, row_i=idx: self._on_row_checkbox_clicked(row_i, checked))
        chk_lay.addWidget(cb)
        self.table.setCellWidget(idx, 1, chk_wrap)

        # 2: Tên file
        fn_item = QTableWidgetItem(r.output_filename)
        fn_item.setForeground(fg_main)
        fn_item.setToolTip(r.output_filename)
        self.table.setItem(idx, 2, fn_item)

        # 3: Thời lượng
        dur_item = self._ro_item(self._format_duration_short(r), align_center=True)
        dur_item.setForeground(fg_main)
        self.table.setItem(idx, 3, dur_item)

        # 4: Tiêu đề & Phụ đề Intro (hoặc Video nguồn Motion 16:9 nếu ở chế độ Motion)
        if r.is_motion_mode:
            mv_path = (getattr(r, "motion_video_path", "") or "").strip()
            mv_name = Path(mv_path).name if mv_path else "Chưa chọn video nguồn"
            loop_v_tag = "Loop" if getattr(r, "motion_loop_video", True) else "1 lần"
            intro_summary = f"[MOTION] {mv_name}  ({loop_v_tag})"
            it_intro = self._ro_item(intro_summary)
            it_intro.setForeground(QBrush(QColor("#34D399" if (r.enabled and mv_path) else ("#FBBF24" if r.enabled else "#64748B"))))
            it_intro.setIcon(qta.icon("mdi6.movie-roll", color="#34D399" if mv_path else "#FBBF24"))
            it_intro.setToolTip(
                f"Chế độ: Motion 16:9 (Không Intro / Không chữ)\n"
                f"Video nguồn: {mv_path or '(Chưa chọn)'}\n"
                f"Khung: {getattr(r, 'motion_video_fit', 'cover')} • Lặp video: {loop_v_tag}"
            )
            self.table.setItem(idx, 4, it_intro)
        else:
            if r.intro_enabled:
                intro_summary = f"{r.intro_title}  •  {r.intro_subtitle}"
            else:
                intro_summary = "(Tắt màn hình Intro)"
            tip_lines = [
                f"Tiêu đề: {r.intro_title}",
                f"Phụ đề: {r.intro_subtitle}",
                f"Căn lề: {r.text_alignment} (lề {r.text_margin_x}px) • Màu: {r.text_color} • Cỡ icon: {r.icon_size}px",
            ]
            if r.intro_video_path:
                vid_name = Path(r.intro_video_path).name
                intro_summary = f"{intro_summary}  [{vid_name}]"
                tip_lines.append(f"Video mờ đáy: {r.intro_video_path}")
            it_intro = self._ro_item(intro_summary)
            it_intro.setForeground(fg_main)
            if r.intro_video_path:
                it_intro.setIcon(qta.icon("mdi6.movie-filter-outline", color="#38BDF8"))
            it_intro.setToolTip("\n".join(tip_lines))
            self.table.setItem(idx, 4, it_intro)

        # 5: Cảnh chính & Kho âm thanh
        if r.is_motion_mode:
            v_str = "Motion 16:9"
        else:
            v_str = "Màn đen" if r.visual_mode == "Pure Black Screen" else "Mưa rơi"
        p_short = PRESET_VN.get(r.audio_preset, "Kho âm (1 file)")
        locked_paths = [p for p in r.locked_assets.values() if p]
        if locked_paths:
            first_name = Path(locked_paths[0]).name
            extra = f" +{len(locked_paths) - 1}" if len(locked_paths) > 1 else ""
            p_short = f"{p_short} [{first_name}{extra}]"
        loop_on = bool(getattr(r, "loop_audio", True))
        loop_badge = "" if loop_on else " (1 lần)"
        it_mode = self._ro_item(f"{v_str} • {p_short}{loop_badge}")
        it_mode.setForeground(fg_main)
        if r.is_motion_mode:
            it_mode.setIcon(qta.icon("mdi6.movie-open-outline", color="#34D399"))
        elif r.visual_mode == "Pure Black Screen":
            it_mode.setIcon(qta.icon("mdi6.rectangle", color="#64748B"))
        else:
            it_mode.setIcon(qta.icon("mdi6.weather-pouring", color="#38BDF8"))
        loop_vn = "Bật (Lặp nếu ngắn hơn video)" if loop_on else "Tắt (Phát 1 lần)"
        it_mode.setToolTip(f"Cảnh chính: {v_str}\nÂm thanh: {p_short}\nLặp âm thanh: {loop_vn}")
        self.table.setItem(idx, 5, it_mode)

        # 6: Trạng thái (vẽ bằng CircularStatusDelegate: vòng tròn % hoạt ảnh động đồng bộ tiến trình xuất)
        st_vn = STATUS_VN.get(r.status, r.status)
        pct_val = 100.0 if r.status == "Completed" else (0.0 if r.status == "Pending" else max(0.0, min(100.0, float(r.progress))))
        display_txt = f"{st_vn} {pct_val:.0f}%" if r.status in ACTIVE_RENDER_STATUSES else st_vn
        st_item = self._ro_item(display_txt, align_center=True)
        st_item.setData(ROLE_STATUS_RAW, r.status)
        st_item.setData(ROLE_PROGRESS_PCT, pct_val)
        st_item.setData(ROLE_STAGE_VN, st_vn)
        if r.error_message:
            st_item.setToolTip(r.error_message)
        else:
            st_item.setToolTip(f"{st_vn} ({pct_val:.0f}%)")
        self.table.setItem(idx, 6, st_item)
        self._sync_status_anim_timer()

        # 7: Nút xóa nhanh riêng dòng này
        del_wrap = QWidget()
        del_wrap.setStyleSheet("background: transparent;")
        del_lay = QHBoxLayout(del_wrap)
        del_lay.setContentsMargins(0, 0, 0, 0)
        del_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row_del_btn = QPushButton()
        row_del_btn.setObjectName("rowDelIconBtn")
        row_del_btn.setFixedSize(26, 26)
        row_del_btn.setIcon(qta.icon("mdi6.close", color="#94A3B8"))
        row_del_btn.setToolTip(f"Xóa riêng Video STT #{r.row_id:02d}")
        row_del_btn.clicked.connect(lambda _, row_i=idx: self.delete_single_row(row_i))
        del_lay.addWidget(row_del_btn)
        self.table.setCellWidget(idx, 7, del_wrap)

    def _rebuild_card_list(self):
        self.card_list.blockSignals(True)
        self.card_list.clear()
        for idx, r in enumerate(self.rows):
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, 68))
            self.card_list.addItem(item)
            self._populate_card_item(idx, r)
        if 0 <= self._active_index < len(self.rows):
            self.card_list.setCurrentRow(self._active_index)
        self.card_list.blockSignals(False)

    def _populate_card_item(self, idx: int, r: VideoRowConfig):
        item = self.card_list.item(idx)
        if item is None:
            return
        card = QFrame()
        card.setObjectName("videoRowCard")
        card.setProperty("activeRow", idx == self._active_index)
        card.setProperty("checkedRow", bool(r.enabled))

        lay = QHBoxLayout(card)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(10)

        cb = QCheckBox()
        cb.setChecked(r.enabled)
        cb.setToolTip(f"Chọn STT #{r.row_id:02d} (Giữ Shift để chọn theo khoảng)")
        cb.clicked.connect(lambda checked, row_i=idx: self._on_row_checkbox_clicked(row_i, checked))
        lay.addWidget(cb)

        stt_badge = QLabel(f"#{r.row_id:02d}")
        stt_badge.setFixedWidth(36)
        stt_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stt_color = "#38BDF8" if r.enabled else "#64748B"
        stt_bg = "#0C2340" if r.enabled else "#141B29"
        stt_badge.setStyleSheet(
            f"background-color: {stt_bg}; color: {stt_color}; border: 1px solid #1E3A5F; "
            f"border-radius: 6px; padding: 4px 2px; font-weight: 700; font-size: 12px;"
        )
        lay.addWidget(stt_badge)

        info_col = QVBoxLayout()
        info_col.setContentsMargins(0, 0, 0, 0)
        info_col.setSpacing(3)

        title_color = "#F8FAFC" if r.enabled else "#64748B"
        p_short = PRESET_VN.get(r.audio_preset, "Kho âm (1 file)")
        loop_tag = "Loop" if getattr(r, "loop_audio", True) else "1 lần"
        if r.is_motion_mode:
            mv_path = (getattr(r, "motion_video_path", "") or "").strip()
            mv_name = Path(mv_path).name if mv_path else "Chưa chọn video"
            lv_tag = "Loop Video" if getattr(r, "motion_loop_video", True) else "Video 1 lần"
            line1 = QLabel(
                f"<b>{r.output_filename}</b>  •  {self._format_duration_short(r)}  •  "
                f"<span style='color:#34D399'>[MOTION 16:9]</span> {mv_name}"
            )
            line2 = QLabel(f"Motion 16:9 ({lv_tag})  •  {p_short} (Âm {loop_tag})  •  Khung: {getattr(r, 'motion_video_fit', 'cover')}")
        else:
            intro_txt = f"{r.intro_title} — {r.intro_subtitle}" if r.intro_enabled else "(Tắt Intro)"
            line1 = QLabel(f"<b>{r.output_filename}</b>  •  {self._format_duration_short(r)}  •  {intro_txt}")
            v_str = "Màn đen" if r.visual_mode == "Pure Black Screen" else "Mưa rơi"
            vid_tag = f"  •  Video đáy: {Path(r.intro_video_path).name}" if r.intro_video_path else ""
            line2 = QLabel(f"{v_str}  •  {p_short} ({loop_tag}){vid_tag}  •  Icon {r.icon_size}px  •  Lề: {r.text_alignment}")
        line1.setStyleSheet(f"color: {title_color}; font-size: 12px; background: transparent;")
        info_col.addWidget(line1)
        line2.setStyleSheet("color: #94A3B8; font-size: 11px; background: transparent;")
        info_col.addWidget(line2)
        lay.addLayout(info_col, stretch=1)

        st_vn = STATUS_VN.get(r.status, r.status)
        if r.status in ("Rendering Audio", "Rendering Intro", "Rendering Main", "Encoding", "Verifying"):
            st_vn = f"{st_vn} {r.progress:.0f}%"
        st_lbl = QLabel(st_vn)
        st_c = "#34D399" if r.status == "Completed" else ("#F87171" if r.status == "Failed" else "#94A3B8")
        st_lbl.setStyleSheet(f"color: {st_c}; font-size: 11px; font-weight: 700; background: transparent;")
        lay.addWidget(st_lbl)

        del_one_btn = QPushButton()
        del_one_btn.setObjectName("rowDelIconBtn")
        del_one_btn.setFixedSize(26, 26)
        del_one_btn.setIcon(qta.icon("mdi6.trash-can-outline", color="#F87171"))
        del_one_btn.setToolTip(f"Xóa riêng STT #{r.row_id:02d}")
        del_one_btn.clicked.connect(lambda _, row_i=idx: self.delete_single_row(row_i))
        lay.addWidget(del_one_btn)

        self.card_list.setItemWidget(item, card)

    def _update_card_active_styles(self):
        if self._view_mode != "list":
            return
        for idx in range(self.card_list.count()):
            w = self.card_list.itemWidget(self.card_list.item(idx))
            if w is not None:
                w.setProperty("activeRow", idx == self._active_index)
                w.style().unpolish(w)
                w.style().polish(w)

    @staticmethod
    def _ro_item(text: str, align_center: bool = False) -> QTableWidgetItem:
        it = QTableWidgetItem(text)
        it.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
        if align_center:
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        return it

    # ------------------------------------------------------------------
    # Chọn từng video theo STT (Checkbox, Shift+Click dải STT, nhập dải STT, Đảo chọn)
    # ------------------------------------------------------------------
    def set_row_checked(self, row_idx: int, checked: bool):
        """Programmatically sets checked state for a single row by index."""
        if not (0 <= row_idx < len(self.rows)):
            return
        self.rows[row_idx].enabled = bool(checked)
        self.refresh_single_row(row_idx)
        self._update_action_badges()
        self.rows_modified.emit()

    def _on_row_checkbox_clicked(self, row_idx: int, checked: bool):
        if not (0 <= row_idx < len(self.rows)):
            return
        mods = QApplication.keyboardModifiers()
        if (mods & Qt.KeyboardModifier.ShiftModifier) and self._last_toggled_idx is not None and (
            0 <= self._last_toggled_idx < len(self.rows)
        ):
            lo, hi = min(self._last_toggled_idx, row_idx), max(self._last_toggled_idx, row_idx)
            for i in range(lo, hi + 1):
                self.rows[i].enabled = checked
                self.refresh_single_row(i)
        else:
            self.rows[row_idx].enabled = checked
            self.refresh_single_row(row_idx)
        self._last_toggled_idx = row_idx
        self._active_index = row_idx
        self._update_action_badges()
        self.rows_modified.emit()
        self.row_selected.emit(row_idx)

    def _on_table_cell_clicked(self, row_idx: int, col_idx: int):
        if not (0 <= row_idx < len(self.rows)):
            return
        if col_idx == 1:
            self._on_row_checkbox_clicked(row_idx, not self.rows[row_idx].enabled)

    def _on_table_cell_double_clicked(self, row_idx: int, col_idx: int):
        if col_idx == 0 and 0 <= row_idx < len(self.rows):
            self._on_row_checkbox_clicked(row_idx, not self.rows[row_idx].enabled)

    def select_by_stt_expression(self, expr: str) -> List[int]:
        """Selects (checks) only the rows matching STT expression like '1-5, 8, 12'."""
        indices = parse_stt_expression(expr, len(self.rows))
        if not indices:
            return []
        idx_set = set(indices)
        for i, r in enumerate(self.rows):
            r.enabled = i in idx_set
        self.refresh_table()
        self._updating = True
        self.table.clearSelection()
        for i in indices:
            self.table.selectRow(i)
        self.table.setCurrentCell(indices[0], 0)
        self._active_index = indices[0]
        if self._view_mode == "list" and indices[0] < self.card_list.count():
            self.card_list.setCurrentRow(indices[0])
        self._updating = False
        self._update_card_active_styles()
        self._update_action_badges()
        self.rows_modified.emit()
        self.row_selected.emit(indices[0])
        return indices

    def _on_apply_stt_range(self):
        expr = self.stt_range_edit.text().strip()
        if not expr:
            return
        matched = self.select_by_stt_expression(expr)
        if not matched:
            QMessageBox.information(
                self,
                "Không tìm thấy STT hợp lệ",
                f"Không có video nào khớp với '{expr}'.\n"
                f"Hãy nhập số từ 1 đến {len(self.rows)} (VD: 1-5 hoặc 1,3,7-10).",
            )

    def invert_selection(self):
        if not self.rows:
            return
        for r in self.rows:
            r.enabled = not r.enabled
        self.refresh_table()
        self.table.clearSelection()
        self._update_action_badges()
        self.rows_modified.emit()

    def _apply_search_filter(self):
        q = self.search_edit.text().strip().lower()
        for idx, r in enumerate(self.rows):
            if not q:
                hidden = False
            else:
                haystack = (
                    f"{r.row_id} {r.row_id:02d} {r.output_filename} {r.studio_mode} "
                    f"{r.intro_title} {r.intro_subtitle} {r.intro_video_path} {getattr(r, 'motion_video_path', '')}"
                ).lower()
                hidden = q not in haystack
            if idx < self.table.rowCount():
                self.table.setRowHidden(idx, hidden)
            if idx < self.card_list.count():
                self.card_list.item(idx).setHidden(hidden)

    def _on_selection_changed(self):
        if self._updating:
            return
        idx = self.current_row_index()
        self._update_action_badges()
        if 0 <= idx < len(self.rows):
            self._active_index = idx
            self.row_selected.emit(idx)

    def _on_card_list_row_changed(self, row_idx: int):
        if self._updating or not (0 <= row_idx < len(self.rows)):
            return
        self._active_index = row_idx
        self._updating = True
        self.table.clearSelection()
        self.table.setCurrentCell(row_idx, 0)
        self.table.selectRow(row_idx)
        self._updating = False
        self._update_card_active_styles()
        self._update_action_badges()
        self.row_selected.emit(row_idx)

    def _on_item_changed(self, item: QTableWidgetItem):
        if self._updating:
            return
        row_idx = item.row()
        col_idx = item.column()
        if not (0 <= row_idx < len(self.rows)):
            return
        r = self.rows[row_idx]
        if col_idx == 1:
            new_state = item.checkState() == Qt.CheckState.Checked
            if r.enabled != new_state:
                r.enabled = new_state
                self.refresh_single_row(row_idx)
        elif col_idx == 2:
            r.output_filename = item.text().strip()
            if self._view_mode == "list":
                self._populate_card_item(row_idx, r)
        self._update_action_badges()
        self.rows_modified.emit()
        if row_idx == self.current_row_index():
            self.row_selected.emit(row_idx)

    # ------------------------------------------------------------------
    # Menu chuột phải trên từng dòng (Bảng & Danh sách thẻ)
    # ------------------------------------------------------------------
    def _on_table_context_menu(self, pos):
        idx = self.table.indexAt(pos).row()
        if 0 <= idx < len(self.rows):
            self._show_row_context_menu(idx, self.table.viewport().mapToGlobal(pos))

    def _on_list_context_menu(self, pos):
        it = self.card_list.itemAt(pos)
        if it is not None:
            idx = self.card_list.row(it)
            if 0 <= idx < len(self.rows):
                self._show_row_context_menu(idx, self.card_list.viewport().mapToGlobal(pos))

    def _show_row_context_menu(self, idx: int, global_pos):
        r = self.rows[idx]
        menu = QMenu(self)
        a_play = menu.addAction(
            qta.icon("mdi6.volume-high", color="#38BDF8"),
            f"Nghe thử âm thanh STT #{r.row_id:02d} (6s)",
        )
        a_stop = menu.addAction(
            qta.icon("mdi6.stop", color="#94A3B8"),
            "Dừng nghe thử",
        )
        menu.addSeparator()
        tog_txt = f"Bỏ chọn STT #{r.row_id:02d}" if r.enabled else f"Chọn STT #{r.row_id:02d}"
        a_tog = menu.addAction(qta.icon("mdi6.checkbox-marked-outline", color="#38BDF8"), tog_txt)
        a_up = menu.addAction(qta.icon("mdi6.arrow-up", color="#94A3B8"), "Di chuyển lên trên")
        a_dn = menu.addAction(qta.icon("mdi6.arrow-down", color="#94A3B8"), "Di chuyển xuống dưới")
        a_up.setEnabled(idx > 0)
        a_dn.setEnabled(idx < len(self.rows) - 1)
        menu.addSeparator()
        a_del_one = menu.addAction(qta.icon("mdi6.close-circle-outline", color="#F87171"), f"Xóa riêng STT #{r.row_id:02d}")
        targets = self.target_action_indices()
        a_del_sel = menu.addAction(qta.icon("mdi6.trash-can-outline", color="#EF4444"), f"Xóa các dòng đang chọn ({len(targets)})")
        a_del_unchk = menu.addAction(qta.icon("mdi6.filter-remove-outline", color="#FBBF24"), "Xóa các dòng CHƯA chọn")

        chosen = menu.exec(global_pos)
        if chosen == a_play:
            self.preview_row_audio_requested.emit(idx)
        elif chosen == a_stop:
            self.stop_audio_preview_requested.emit()
        elif chosen == a_tog:
            self._on_row_checkbox_clicked(idx, not r.enabled)
        elif chosen == a_up:
            self._set_active_row(idx)
            self.move_selected_row(-1)
        elif chosen == a_dn:
            self._set_active_row(idx)
            self.move_selected_row(1)
        elif chosen == a_del_one:
            self.delete_single_row(idx)
        elif chosen == a_del_sel:
            self.delete_selected_row(confirm=True)
        elif chosen == a_del_unchk:
            self.delete_unchecked_rows(confirm=True)

    # ------------------------------------------------------------------
    # Thêm / Nhân bản / Xóa (từng dòng, nhiều dòng, dòng chưa chọn, xóa hết)
    # ------------------------------------------------------------------
    def _make_unique_filename(self, base_name: str, existing_lower: set) -> str:
        stem = base_name[:-4] if base_name.lower().endswith(".mp4") else (base_name or "rain_asmr")
        n = 1
        while True:
            cand = f"{stem}_copy_{n:02d}.mp4"
            if cand.lower() not in existing_lower:
                existing_lower.add(cand.lower())
                return cand
            n += 1

    def add_row(self):
        self._push_undo_snapshot()
        existing_lower = {r.output_filename.lower() for r in self.rows}
        new_id = len(self.rows) + 1
        prefix = "motion_rain" if self._studio_tab == "motion" else "rain_asmr"
        fname = f"{prefix}_{new_id:02d}.mp4"
        idx_try = new_id
        while fname.lower() in existing_lower:
            idx_try += 1
            fname = f"{prefix}_{idx_try:02d}.mp4"
        if self._studio_tab == "motion":
            new_row = VideoRowConfig(
                row_id=new_id,
                output_filename=fname,
                duration_hours=8,
                studio_mode="motion",
                intro_enabled=False,
                motion_loop_video=True,
                motion_mute_source_audio=True,
                motion_video_fit="cover",
                video_codec="h265",
                rate_control="cbr",
                video_bitrate_kbps=3500,
                loop_audio=True,
                random_seed=2000 + new_id * 37,
            )
        else:
            new_row = VideoRowConfig(
                row_id=new_id,
                output_filename=fname,
                duration_hours=8,
                video_codec="h265",
                rate_control="cbr",
                video_bitrate_kbps=3500,
                intro_video_fit="crop",
                intro_video_blur=1.0,
                intro_video_opacity=1.0,
                random_seed=1000 + new_id * 37,
            )
        self.rows.append(new_row)
        self.refresh_table()
        self._set_active_row(len(self.rows) - 1)
        self.rows_modified.emit()

    def duplicate_single_row(self, idx: int):
        if not (0 <= idx < len(self.rows)):
            return
        self._push_undo_snapshot()
        existing_lower = {r.output_filename.lower() for r in self.rows}
        max_seed = max((r.random_seed for r in self.rows), default=1000)
        src = self.rows[idx]
        dup = VideoRowConfig.from_dict(src.to_dict())
        dup.output_filename = self._make_unique_filename(src.output_filename, existing_lower)
        dup.random_seed = max_seed + 13
        dup.status = "Pending"
        dup.progress = 0.0
        dup.error_message = ""
        dup.last_output_path = ""
        self.rows.insert(idx + 1, dup)
        self.refresh_table()
        self._set_active_row(idx + 1)
        self.rows_modified.emit()

    def duplicate_selected_row(self):
        targets = self.target_action_indices()
        if not targets:
            return
        self._push_undo_snapshot()
        existing_lower = {r.output_filename.lower() for r in self.rows}
        max_seed = max((r.random_seed for r in self.rows), default=1000)

        new_copies: List[VideoRowConfig] = []
        for offset, idx in enumerate(targets, start=1):
            src = self.rows[idx]
            dup = VideoRowConfig.from_dict(src.to_dict())
            dup.output_filename = self._make_unique_filename(src.output_filename, existing_lower)
            dup.random_seed = max_seed + offset * 13
            dup.status = "Pending"
            dup.progress = 0.0
            dup.error_message = ""
            dup.last_output_path = ""
            new_copies.append(dup)

        insert_pos = targets[-1] + 1
        for offset, dup in enumerate(new_copies):
            self.rows.insert(insert_pos + offset, dup)

        self.refresh_table()
        self._set_active_row(insert_pos)
        self.rows_modified.emit()

    def delete_single_row(self, idx: int):
        if not (0 <= idx < len(self.rows)):
            return
        self._push_undo_snapshot()
        self.rows.pop(idx)
        self.refresh_table()
        if self.rows:
            self._set_active_row(min(idx, len(self.rows) - 1))
        else:
            self._active_index = -1
            self.row_selected.emit(-1)
        self.rows_modified.emit()

    def delete_selected_row(self, confirm: bool = False):
        targets = self.target_action_indices()
        if not targets:
            return
        if confirm and len(targets) > 1:
            stt_preview = ", ".join(f"#{self.rows[i].row_id:02d}" for i in targets[:10])
            if len(targets) > 10:
                stt_preview += f", ... (+{len(targets) - 10})"
            reply = QMessageBox.question(
                self,
                "Xác nhận xóa nhiều video",
                f"Bạn có chắc muốn xóa {len(targets)} video đã chọn?\n\nSTT: {stt_preview}\n\n"
                "(Bạn vẫn có thể bấm 'Hoàn tác' hoặc Ctrl+Z để khôi phục lại.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self._push_undo_snapshot()
        first_removed = targets[0]
        for idx in reversed(targets):
            if 0 <= idx < len(self.rows):
                self.rows.pop(idx)

        self.refresh_table()
        if self.rows:
            self._set_active_row(min(first_removed, len(self.rows) - 1))
        else:
            self._active_index = -1
            self.row_selected.emit(-1)
        self.rows_modified.emit()

    def delete_unchecked_rows(self, confirm: bool = False):
        unchecked = [i for i, r in enumerate(self.rows) if not r.enabled]
        if not unchecked:
            return
        if confirm:
            reply = QMessageBox.question(
                self,
                "Xóa các dòng chưa chọn",
                f"Xóa {len(unchecked)} video CHƯA được tích chọn (chỉ giữ lại {len(self.rows) - len(unchecked)} video đã chọn)?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self._push_undo_snapshot()
        for idx in reversed(unchecked):
            self.rows.pop(idx)
        self.refresh_table()
        if self.rows:
            self._set_active_row(0)
        else:
            self._active_index = -1
            self.row_selected.emit(-1)
        self.rows_modified.emit()

    def delete_all_rows(self, confirm: bool = False):
        if not self.rows:
            return
        if confirm:
            reply = QMessageBox.question(
                self,
                "Xóa toàn bộ danh sách",
                f"Xóa toàn bộ {len(self.rows)} video trong danh sách hiện tại?\n(Có thể bấm Hoàn tác / Ctrl+Z để khôi phục.)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        self._push_undo_snapshot()
        self.rows.clear()
        self.refresh_table()
        self._active_index = -1
        self.row_selected.emit(-1)
        self.rows_modified.emit()

    def move_selected_row(self, delta: int):
        idx = self.current_row_index()
        target = idx + delta
        if 0 <= idx < len(self.rows) and 0 <= target < len(self.rows):
            self.rows[idx], self.rows[target] = self.rows[target], self.rows[idx]
            self.refresh_table()
            self._set_active_row(target)
            self.rows_modified.emit()

    def set_all_enabled(self, enabled: bool):
        for r in self.rows:
            r.enabled = enabled
        self._updating = True
        self.table.setRowCount(len(self.rows))
        for idx, r in enumerate(self.rows):
            r.row_id = idx + 1
            self._populate_row_cells(idx, r)
        if enabled and self.rows:
            self.table.selectAll()
        else:
            self.table.clearSelection()
        if self._view_mode == "list":
            self._rebuild_card_list()
        self._apply_search_filter()
        self._updating = False
        self._update_action_badges()
        self.rows_modified.emit()
        if self.rows:
            curr = self.current_row_index()
            if 0 <= curr < len(self.rows):
                self.row_selected.emit(curr)
