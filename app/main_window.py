"""Cửa sổ chính Midnight Cinema Studio v2.5 (Vector Icons QtAwesome, Live 16:9 Simulator, 0 Emoji)."""
import os
import re
import subprocess
import winsound
from datetime import datetime
from pathlib import Path
from typing import List, Optional
import qtawesome as qta
from PySide6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, QSize, Qt, QThread, QTimer, QVariantAnimation, Signal, Slot
from PySide6.QtGui import QActionGroup, QDragEnterEvent, QDropEvent, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QMainWindow,
    QWidget,
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QSplitter,
    QLabel,
    QLineEdit,
    QComboBox,
    QCheckBox,
    QPushButton,
    QToolButton,
    QPlainTextEdit,
    QTextEdit,
    QMenu,
    QSizePolicy,
    QFileDialog,
    QMessageBox,
    QDialog,
)

from core.project_model import (
    GlobalSettings,
    VideoRowConfig,
    create_default_30_rows,
    create_default_motion_rows,
)
from core.version import APP_VERSION
from core.auto_updater import (
    UpdateCheckWorkerThread,
    UpdateReleaseInfo,
    consume_post_update_result,
    load_update_config,
)
from core.runtime_paths import get_machine_fingerprint
from core.settings_manager import SettingsManager
from core.logging_manager import LoggingManager
from core.validation import BatchValidator
from core.batch_manager import BatchRenderWorkerThread
from engines.audio.audio_library import AudioLibraryManager
from engines.audio.audio_engine import AudioEngine
from engines.render.encoder_detection import EncoderDetector
from engines.render.gpu_accelerator import (
    AsyncHardwareProbeThread,
    format_gpu_header_badge,
    load_cached_hardware_profile,
    resolve_multi_gpu_workers,
)
from engines.render.hardware_monitor import HardwareMonitorThread, HardwareTelemetrySnapshot, sample_hardware_telemetry_once
from engines.render.storage_accelerator import format_storage_tooltip, prune_stale_caches
from engines.visual.intro_renderer import IntroRenderer
from engines.visual.motion_video_engine import capture_motion_thumbnail

from app.theme import DARK_STYLESHEET, load_san_francisco_fonts
from app.widgets.batch_table import BatchTableWidget
from app.widgets.row_editor import RowEditorWidget
from app.widgets.intro_preview import IntroPreviewWidget
from app.widgets.audio_library import AudioLibraryWidget
from app.widgets.icon_library import IconLibraryWidget
from app.widgets.effects_hub import EffectsHubWidget
from app.widgets.hardware_telemetry import HardwareTelemetryStrip
from app.widgets.studio_ux import StudioToastOverlay, AsyncAudioPreviewPlayer, TahoeSmoothScroller
from app.widgets.liquid_glass import (
    LiquidGlassBackdrop,
    LiquidGlassToolWindow,
    apply_windows_glass_frame,
)
from app.widgets.glass_lens import LiquidGlassOpticalController
from app.widgets.display_sync import get_display_sync
from app.widgets.graphics_profiles import (
    GRAPHICS_PROFILE_ORDER,
    GRAPHICS_PROFILES,
    detect_recommended_graphics_profile,
    get_graphics_profile,
    normalize_graphics_profile,
)
from app.widgets.progress_panel import ProgressPanelWidget, format_duration_hms
from app.widgets.flow_layout import FlowLayout
from app.widgets.layout_dialog import LayoutCustomizerDialog, LAYOUT_PRESETS
from app.widgets.shortcuts_dialog import ShortcutsGuideDialog
from app.widgets.update_dialog import UpdateNotificationDialog, UpdateSettingsDialog


_VIDEO_DROP_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
_AUDIO_DROP_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}


class _BatchThumbnailWorkerThread(QThread):
    """Chụp Thumbnail hàng loạt trên luồng nền (không làm đơ giao diện khi chụp 10–30 ảnh 1080p/4K)."""

    progress_changed = Signal(int, int, str)  # (done_count, total_count, filename)
    finished_batch = Signal(str, int, str)  # (out_dir, saved_count, error_msg)

    def __init__(
        self,
        base_dir: Path,
        rows: List[VideoRowConfig],
        width: int,
        height: int,
        out_dir: Path,
        parent=None,
    ):
        super().__init__(parent)
        self.base_dir = base_dir
        self.rows = list(rows)
        self.width = int(width)
        self.height = int(height)
        self.out_dir = out_dir

    def run(self):
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            renderer = IntroRenderer(self.base_dir)
            total = len(self.rows)
            saved = 0
            for idx, row in enumerate(self.rows, start=1):
                stem = Path(row.output_filename or f"video_{row.row_id:02d}.mp4").stem
                out_path = self.out_dir / f"{stem}_thumbnail.png"
                if row.is_motion_mode:
                    capture_motion_thumbnail(
                        row=row,
                        width=self.width,
                        height=self.height,
                        output_path=out_path,
                    )
                else:
                    renderer.capture_first_frame_thumbnail(
                        row=row,
                        width=self.width,
                        height=self.height,
                        output_path=out_path,
                    )
                saved += 1
                self.progress_changed.emit(idx, total, out_path.name)
            self.finished_batch.emit(str(self.out_dir), saved, "")
        except Exception as e:
            self.finished_batch.emit(str(self.out_dir), 0, str(e))


class MainWindow(QMainWindow):
    APP_VERSION = APP_VERSION

    @staticmethod
    def _read_system_ram_text() -> str:
        """Đọc nhanh dung lượng RAM đang dùng / tổng RAM qua Win32 GlobalMemoryStatusEx (0.02ms, không spawn tiến trình)."""
        try:
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                tot_gb = stat.ullTotalPhys / (1024.0 ** 3)
                used_gb = (stat.ullTotalPhys - stat.ullAvailPhys) / (1024.0 ** 3)
                pct = int(stat.dwMemoryLoad)
                cores = os.cpu_count() or 4
                return f"RAM {used_gb:.1f}/{tot_gb:.0f}GB ({pct}%) • {cores}T"
        except Exception:
            pass
        return f"CPU {os.cpu_count() or 4} luồng"

    def __init__(self, base_dir: Path):
        super().__init__()
        self.base_dir = base_dir
        self._sf_font_family = load_san_francisco_fonts(base_dir)
        self.setWindowTitle(
            f"2T Rainsound Studio v{self.APP_VERSION} — Không Gian Sản Xuất Đa GPU & Đa Ổ Đĩa"
        )
        _ico_p = self.base_dir / "assets" / "icons" / "app_icon.ico"
        _png_p = self.base_dir / "assets" / "icons" / "app_logo.png"
        if _ico_p.is_file():
            self.setWindowIcon(QIcon(str(_ico_p)))
        elif _png_p.is_file():
            self.setWindowIcon(QIcon(str(_png_p)))
        else:
            self.setWindowIcon(qta.icon("mdi6.weather-pouring", color="#38BDF8"))
        self.setMinimumSize(920, 620)
        self.setAcceptDrops(True)
        self.setStyleSheet(DARK_STYLESHEET)

        self.logger = LoggingManager(base_dir)
        self.settings_mgr = SettingsManager(base_dir)
        self.settings: GlobalSettings = self.settings_mgr.load_global_settings()
        self.audio_presets = self.settings_mgr.load_audio_presets()
        self.library = AudioLibraryManager(base_dir)
        self._black_screen_rows: List[VideoRowConfig] = self.settings_mgr.load_last_batch()
        self._motion_rows: List[VideoRowConfig] = self.settings_mgr.load_last_motion_batch()
        self._active_workspace_tab: str = "black_screen"  # "black_screen" | "motion"
        self._tab_active_row_idx: dict = {"black_screen": 0, "motion": 0}
        self.rows: List[VideoRowConfig] = self._black_screen_rows
        self.validator = BatchValidator(base_dir)

        self.audio_lib_widget = AudioLibraryWidget(self.library)
        self._effects_lib_dialog: Optional[LiquidGlassToolWindow] = None
        self._effects_hub_widget: Optional[EffectsHubWidget] = None
        self._audio_lib_dialog: Optional[LiquidGlassToolWindow] = None
        self._icon_lib_dialog: Optional[LiquidGlassToolWindow] = None
        self._icon_lib_widget: Optional[IconLibraryWidget] = None
        self._liquid_glass_enabled: bool = True
        self._graphics_profile: str = "turbo"  # "basic" | "smooth" | "turbo"
        self._has_saved_graphics_profile: bool = False
        self._animation_scale: float = 0.75  # Tỷ lệ hoạt ảnh đóng/mở ô & cửa sổ (0.5x .. 1.0x)
        self._display_sync = get_display_sync()
        self._splitter_anims: dict = {}
        self._main_fade_anim: Optional[QPropertyAnimation] = None
        self._dwm_applied: bool = False

        self.audio_player = AsyncAudioPreviewPlayer(base_dir, self.library, self)
        self.audio_player.playback_started.connect(self._on_async_audio_started)
        self.audio_player.playback_stopped.connect(self._on_async_audio_stopped)
        self.audio_player.playback_error.connect(self._on_async_audio_error)

        self.active_worker: Optional[BatchRenderWorkerThread] = None
        self._thumb_worker: Optional[_BatchThumbnailWorkerThread] = None
        self._hw_probe_thread: Optional[AsyncHardwareProbeThread] = None
        self._hw_monitor_thread: Optional[HardwareMonitorThread] = None
        self.gpu_profile: dict = {}
        self.last_batch_output_dir: Optional[Path] = None

        self._saved_log_height: int = 135
        self._pending_layout_state: Optional[dict] = None
        self._first_show_done: bool = False
        self._screen_change_connected: bool = False
        self._layout_save_timer = QTimer(self)
        self._layout_save_timer.setSingleShot(True)
        self._layout_save_timer.setInterval(350)
        self._layout_save_timer.timeout.connect(self._save_ui_layout)

        # Debounced auto-save cho danh sách lô (220ms) -> gõ chữ & kéo thả trên 16:9 mượt 0ms disk stall
        self._batch_save_dirty: bool = False
        self._batch_save_timer = QTimer(self)
        self._batch_save_timer.setSingleShot(True)
        self._batch_save_timer.setInterval(220)
        self._batch_save_timer.timeout.connect(self._flush_pending_batch_save)

        self._smooth_scrollers: List[TahoeSmoothScroller] = []
        self._build_ui()
        self._install_smooth_scrollers()

        # Đồng bộ hoạt ảnh sóng nhạc khi nghe thử từ màn hình mô phỏng 16:9
        self.intro_preview._audio_player.playback_started.connect(
            lambda _lbl: self.row_editor.set_audio_preview_playing(True)
        )
        self.intro_preview._audio_player.playback_stopped.connect(
            lambda: self.row_editor.set_audio_preview_playing(False)
        )

        # Bộ đo nhiệt độ GPU (NVML/Task Manager) & RAM thời gian thực trên luồng nền (khởi chạy trễ 200ms để không cản tốc độ mở app)
        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(3000)
        self._telemetry_timer.timeout.connect(self._refresh_system_telemetry)
        self._refresh_system_telemetry()
        self._hw_monitor_thread = HardwareMonitorThread(interval_sec=2.0, parent=self)
        self._hw_monitor_thread.telemetry_updated.connect(self._on_hardware_telemetry_updated)
        if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
            QTimer.singleShot(250, self._start_hardware_monitor)
        self._telemetry_timer.start()
        self.toast = StudioToastOverlay(self)
        self.toast.set_animation_scale(self._animation_scale)
        self._shortcuts = []
        self._setup_shortcuts()
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.installEventFilter(self)

        self._restore_ui_layout_or_fit_screen()
        self.logger.add_ui_callback(self._on_log_message)
        self._detect_encoders_and_sync_ui(async_probe=True)

        # Bộ gom chuyển dòng nhanh (30ms) giúp lướt danh sách 30 video bằng phím mũi tên/chuột siêu mượt không khựng preview
        self._pending_preview_row: Optional[VideoRowConfig] = None
        self._preview_switch_timer = QTimer(self)
        self._preview_switch_timer.setSingleShot(True)
        self._preview_switch_timer.setInterval(30)
        self._preview_switch_timer.timeout.connect(self._apply_pending_preview_row)

        self.batch_table.set_rows(self.rows)
        if self.rows:
            self.row_editor.load_row(self.rows[0])
            self.intro_preview.set_row(self.rows[0])

        # Hệ thống tự kiểm tra cập nhật từ GitHub Releases (chạy ngầm lúc mở app + định kỳ mỗi 30 phút)
        self._update_check_worker: Optional[UpdateCheckWorkerThread] = None
        self._pending_update_release: Optional[UpdateReleaseInfo] = None
        self._notified_update_ver: str = ""
        self._update_timer = QTimer(self)
        self._update_timer.timeout.connect(lambda: self._check_for_updates(manual=False))
        self._init_auto_updater()

    def _build_ui(self):
        self.glass_backdrop = LiquidGlassBackdrop(self, glass_enabled=self._liquid_glass_enabled, animate=True)
        self.setCentralWidget(self.glass_backdrop)
        main_layout = QVBoxLayout(self.glass_backdrop)
        main_layout.setContentsMargins(9, 7, 9, 7)
        main_layout.setSpacing(6)

        # 1. THANH ĐIỀU HƯỚNG STUDIO TRÊN CÙNG (Brand + Tab Đa Nhiệm + Chỉ số GPU/RAM trực tiếp)
        main_layout.addWidget(self._build_top_nav_bar())

        # 2. THÂN STUDIO: THANH ICON ĐIỀU HƯỚNG BÊN TRÁI (SIDE RAIL) + VÙNG LÀM VIỆC CHÍNH
        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(7)

        body_row.addWidget(self._build_left_side_rail())

        workspace_col = QVBoxLayout()
        workspace_col.setContentsMargins(0, 0, 0, 0)
        workspace_col.setSpacing(6)

        # 2a. THANH CẤU HÌNH DỰ ÁN & BỘ MÃ HÓA / Ổ ĐĨA I/O (1 hàng gọn gàng)
        workspace_col.addWidget(self._build_project_sub_bar())

        # 2b. KHÔNG GIAN LÀM VIỆC ĐA Ô TÙY CHỈNH KÍCH THƯỚC (3 Splitter: Trái-Phải, Monitor-Cấu hình, Nhật ký)
        self.main_v_split = QSplitter(Qt.Orientation.Vertical)
        self.main_v_split.setHandleWidth(6)
        self.main_v_split.setOpaqueResize(True)
        self.main_v_split.setChildrenCollapsible(False)

        self.h_split = QSplitter(Qt.Orientation.Horizontal)
        self.h_split.setHandleWidth(6)
        self.h_split.setOpaqueResize(True)
        self.h_split.setChildrenCollapsible(False)

        # Ô 1 (TRÁI): Danh sách Lô Video
        self.batch_table = BatchTableWidget()
        self.batch_table.row_selected.connect(self._on_row_selected)
        self.batch_table.rows_modified.connect(self._on_rows_modified)
        self.batch_table.preview_row_audio_requested.connect(self._on_preview_batch_row_audio)
        self.batch_table.stop_audio_preview_requested.connect(self._on_stop_audio_preview)
        self.batch_table.copy_to_sel_btn.clicked.connect(self._copy_active_row_to_checked_rows)
        self.batch_table.batch_add_motion_videos_requested.connect(self._browse_batch_motion_videos)
        self.h_split.addWidget(self.batch_table)

        # CỘT PHẢI: Splitter dọc cho phép kéo tự do giữa Màn hình Mô phỏng 16:9 (Ô 2) và Bảng Cấu Hình (Ô 3)
        self.right_v_split = QSplitter(Qt.Orientation.Vertical)
        self.right_v_split.setHandleWidth(6)
        self.right_v_split.setOpaqueResize(True)
        self.right_v_split.setChildrenCollapsible(False)

        # Ô 2 (TRÊN-PHẢI): Màn hình Mô Phỏng 16:9 Live Monitor
        self.intro_preview = IntroPreviewWidget(self.base_dir, library=self.library)
        self.intro_preview.capture_thumbnail_requested.connect(self._on_capture_single_thumbnail)
        self.intro_preview.row_style_changed.connect(self._on_preview_style_changed)
        self.right_v_split.addWidget(self.intro_preview)

        # Ô 3 (DƯỚI-PHẢI): Bảng Cấu Hình Chi Tiết (phân khối rõ ràng, cuộn mượt)
        self.row_editor = RowEditorWidget(self.base_dir, self.library, self.audio_presets)
        self.row_editor.row_updated.connect(self._on_active_row_edited)
        self.row_editor.test_render_requested.connect(self._on_test_render_selected_row)
        self.row_editor.intro_videos_multi_selected.connect(self._on_multi_intro_videos_selected)
        self.row_editor.motion_videos_multi_selected.connect(self._on_multi_motion_videos_selected)
        self.row_editor.studio_mode_changed.connect(self._on_studio_mode_changed)
        self.row_editor.audio_asset_renamed.connect(self._on_library_asset_renamed)
        self.row_editor.row_reset_completed.connect(self._on_row_detail_reset_completed)
        self.right_v_split.addWidget(self.row_editor)

        self.right_v_split.setStretchFactor(0, 46)
        self.right_v_split.setStretchFactor(1, 54)
        self.right_v_split.setSizes([340, 390])

        self.h_split.addWidget(self.right_v_split)
        self.h_split.setStretchFactor(0, 46)
        self.h_split.setStretchFactor(1, 54)
        self.h_split.setSizes([620, 720])

        self.main_v_split.addWidget(self.h_split)

        # Ô 4 (ĐÁY - TÙY CHỌN): Cửa sổ Nhật ký (Log) có thể kéo thay đổi chiều cao
        self.log_dock_card = QFrame()
        self.log_dock_card.setObjectName("studioCard")
        self.log_dock_card.setMinimumHeight(80)
        log_lay = QVBoxLayout(self.log_dock_card)
        log_lay.setContentsMargins(12, 8, 12, 8)
        log_lay.setSpacing(6)

        log_hdr = QHBoxLayout()
        log_ic = QLabel()
        log_ic.setPixmap(qta.icon("mdi6.console", color="#38BDF8").pixmap(16, 16))
        log_hdr.addWidget(log_ic)
        log_title = QLabel("NHẬT KÝ HỆ THỐNG & TIẾN TRÌNH XUẤT (KÉO VIỀN TRÊN ĐỂ THAY ĐỔI CHIỀU CAO)")
        log_title.setObjectName("cardHeaderTitle")
        log_hdr.addWidget(log_title)
        log_hdr.addStretch()

        clear_log_btn = QPushButton(" Xóa nhật ký")
        clear_log_btn.setObjectName("ghostBtn")
        clear_log_btn.setIcon(qta.icon("mdi6.broom", color="#94A3B8"))
        clear_log_btn.clicked.connect(lambda: self.log_text_view.clear())
        log_hdr.addWidget(clear_log_btn)

        hide_log_btn = QPushButton()
        hide_log_btn.setObjectName("ghostBtn")
        hide_log_btn.setFixedSize(26, 26)
        hide_log_btn.setIcon(qta.icon("mdi6.close", color="#94A3B8"))
        hide_log_btn.setToolTip("Ẩn khung Nhật ký")
        hide_log_btn.clicked.connect(lambda: self.progress_panel.toggle_log_btn.setChecked(False))
        log_hdr.addWidget(hide_log_btn)
        log_lay.addLayout(log_hdr)

        self.log_text_view = QPlainTextEdit()
        self.log_text_view.setReadOnly(True)
        self.log_text_view.setMaximumBlockCount(1500)
        log_lay.addWidget(self.log_text_view, stretch=1)

        self.log_dock_card.setVisible(False)
        self.main_v_split.addWidget(self.log_dock_card)
        self.main_v_split.setStretchFactor(0, 1)
        self.main_v_split.setStretchFactor(1, 0)

        # Lưu tự động mỗi khi người dùng kéo thanh chia kích thước ô
        self.h_split.splitterMoved.connect(self._on_splitter_moved)
        self.right_v_split.splitterMoved.connect(self._on_splitter_moved)
        self.main_v_split.splitterMoved.connect(self._on_splitter_moved)

        workspace_col.addWidget(self.main_v_split, stretch=1)

        # 3. THANH ĐÁY (Điều khiển Xuất Hàng Loạt + Tiến độ)
        workspace_col.addWidget(self._build_bottom_dock())

        body_row.addLayout(workspace_col, stretch=1)
        main_layout.addLayout(body_row, stretch=1)

        # 4. ĐỘNG CƠ KÍNH LỎNG QUANG HỌC KHÔNG GIAN (Khúc xạ & Tán sắc theo con trỏ chuột trên từng ô)
        self.glass_controller = LiquidGlassOpticalController(
            self, backdrop=self.glass_backdrop, enabled=self._liquid_glass_enabled
        )
        self.glass_controller.register_card(self.header_bar, corner_radius=13.0)
        self.glass_controller.register_card(self.project_sub_bar, corner_radius=12.0)
        self.glass_controller.register_card(self.side_rail, corner_radius=14.0)
        self.glass_controller.register_card(self.batch_table, corner_radius=14.0)
        self.glass_controller.register_card(
            self.intro_preview, corner_radius=14.0, exclude_widget=self.intro_preview.canvas_label
        )
        self.glass_controller.register_card(self.row_editor, corner_radius=14.0)
        self.glass_controller.register_card(self.log_dock_card, corner_radius=14.0)
        self.glass_controller.register_card(self.export_confirm_bar, corner_radius=12.0)
        self.glass_controller.register_card(self.bottom_ctrl_frame, corner_radius=14.0)
        self.glass_controller.register_card(self.progress_panel, corner_radius=14.0)

        self._style_workspace_tab_buttons()
        self._sync_multitask_buttons()

    def _install_smooth_scrollers(self):
        """Cài bộ cuộn quán tính mượt chuẩn macOS Tahoe (30–120Hz) lên toàn bộ các vùng cuộn chính."""
        targets = [
            getattr(self.row_editor, "scroll_area", None),
            getattr(self.batch_table, "table", None),
            getattr(self.batch_table, "card_list", None),
        ]
        smooth_on = self._graphics_profile != "basic"
        for area in targets:
            if area is not None:
                self._smooth_scrollers.append(TahoeSmoothScroller(area, enabled=smooth_on, parent=self))

    def _build_top_nav_bar(self) -> QFrame:
        """Thanh điều hướng trên cùng chuẩn Studio: Thương hiệu • Tab Đa Nhiệm gọn (Kho Hiệu Ứng) • Khối GPU/RAM góc phải."""
        bar = QFrame()
        bar.setObjectName("studioTopNavBar")
        self.header_bar = bar
        self.workspace_tab_bar = bar
        outer_lay = QHBoxLayout(bar)
        outer_lay.setContentsMargins(8, 5, 8, 5)
        outer_lay.setSpacing(8)

        # Vùng bên trái dùng FlowLayout (tự co gọn trên màn hình nhỏ mà vẫn giữ GPU/RAM cố định góc phải!)
        left_wrap = QWidget()
        left_wrap.setStyleSheet("background: transparent;")
        left_wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay = FlowLayout(left_wrap, margin=0, h_spacing=6, v_spacing=4)

        # 1. Thương hiệu 2T RAINSOUND Studio
        brand_grp = QWidget()
        brand_grp.setStyleSheet("background: transparent;")
        brand_lay = QHBoxLayout(brand_grp)
        brand_lay.setContentsMargins(2, 0, 6, 0)
        brand_lay.setSpacing(7)

        logo_ic = QLabel()
        logo_ic.setObjectName("brandLogoBadge")
        logo_ic.setFixedSize(30, 30)
        _logo_png = self.base_dir / "assets" / "icons" / "app_logo.png"
        if _logo_png.is_file():
            _pm = QPixmap(str(_logo_png))
            if not _pm.isNull():
                _scaled = _pm.scaled(
                    60, 60,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                _scaled.setDevicePixelRatio(2.0)
                logo_ic.setPixmap(_scaled)
            else:
                logo_ic.setPixmap(qta.icon("mdi6.weather-pouring", color="#FFFFFF").pixmap(22, 22))
        else:
            logo_ic.setPixmap(qta.icon("mdi6.weather-pouring", color="#FFFFFF").pixmap(22, 22))
        brand_lay.addWidget(logo_ic)

        title_lbl = QLabel("2T RAINSOUND Studio")
        title_lbl.setObjectName("brandTitle")
        brand_lay.addWidget(title_lbl)

        ver_pill = QLabel(f"v{self.APP_VERSION}")
        ver_pill.setObjectName("brandVersionPill")
        brand_lay.addWidget(ver_pill)
        lay.addWidget(brand_grp)

        # 2. Nhóm Tab chức năng & Đa nhiệm gọn gàng: Black Screen | Motion 16:9 | Kho Hiệu Ứng | Cài đặt & Bố cục
        self.header_mode_black_btn = QPushButton(" Black Screen")
        self.header_mode_black_btn.setObjectName("topNavPillBtn")
        self.header_mode_black_btn.setCheckable(True)
        self.header_mode_black_btn.setChecked(True)
        self.header_mode_black_btn.setMinimumHeight(30)
        self.header_mode_black_btn.setIcon(qta.icon("mdi6.weather-night", color="#38BDF8"))
        self.header_mode_black_btn.setToolTip(
            "Không gian BLACK SCREEN (Alt+1): Màn hình đen / Mưa rơi có Intro đếm ngược, tiêu đề, 2 icon & video mờ đáy"
        )
        self.header_mode_black_btn.clicked.connect(lambda: self.switch_workspace_tab("black_screen"))
        lay.addWidget(self.header_mode_black_btn)

        self.header_mode_motion_btn = QPushButton(" Motion 16:9")
        self.header_mode_motion_btn.setObjectName("topNavPillBtn")
        self.header_mode_motion_btn.setCheckable(True)
        self.header_mode_motion_btn.setChecked(False)
        self.header_mode_motion_btn.setMinimumHeight(30)
        self.header_mode_motion_btn.setIcon(qta.icon("mdi6.movie-roll", color="#34D399"))
        self.header_mode_motion_btn.setToolTip(
            "Không gian MOTION 16:9 (Alt+2): Nạp video (~30s, 50–100MB+) từ ổ cứng, ghép lặp 1–10 giờ siêu tốc & Sound Effect"
        )
        self.header_mode_motion_btn.clicked.connect(lambda: self.switch_workspace_tab("motion"))
        lay.addWidget(self.header_mode_motion_btn)

        self.effects_lib_btn = QPushButton(" Kho Hiệu Ứng")
        self.effects_lib_btn.setObjectName("topNavPillBtn")
        self.effects_lib_btn.setCheckable(True)
        self.effects_lib_btn.setChecked(False)
        self.effects_lib_btn.setMinimumHeight(30)
        self.effects_lib_btn.setIcon(qta.icon("mdi6.auto-fix", color="#A855F7"))
        self.effects_lib_btn.setToolTip(
            "Mở trung tâm Kho Hiệu Ứng đa nhiệm Liquid Glass (gộp Kho Âm Thanh & Kho Icon • Ctrl+1 / Ctrl+2)"
        )
        self.effects_lib_btn.clicked.connect(self._toggle_effects_library_multitask)
        lay.addWidget(self.effects_lib_btn)

        # Nút ẩn giữ tương thích hoàn toàn với các kịch bản & phím tắt gọi trực tiếp Kho Âm / Kho Icon
        self.audio_lib_btn = QPushButton(" Kho Âm thanh", bar)
        self.audio_lib_btn.setCheckable(True)
        self.audio_lib_btn.setVisible(False)
        self.audio_lib_btn.clicked.connect(self._open_audio_library_dialog)

        self.icon_lib_btn = QPushButton(" Kho Icon", bar)
        self.icon_lib_btn.setCheckable(True)
        self.icon_lib_btn.setVisible(False)
        self.icon_lib_btn.clicked.connect(self._open_icon_library_dialog)

        self.layout_btn = QPushButton(" Cài đặt && Bố cục  ")
        self.layout_btn.setObjectName("layoutBtn")
        self.layout_btn.setMinimumHeight(30)
        self.layout_btn.setMinimumWidth(130)
        self.layout_btn.setIcon(qta.icon("mdi6.cog-outline", color="#38BDF8"))
        self.layout_btn.setToolTip("Tùy chỉnh bố cục ô, cấu hình đồ họa (Cơ bản/Mượt/Turbo), tần số 30–120Hz & Phím tắt")
        self.layout_menu = QMenu(self)
        self._build_layout_menu()
        self.layout_btn.setMenu(self.layout_menu)
        lay.addWidget(self.layout_btn)

        # Nút thông báo cập nhật nổi bật (chỉ hiện tự động khi phát hiện phiên bản mới trên GitHub)
        self.update_notify_btn = QPushButton(" Cập nhật mới")
        self.update_notify_btn.setObjectName("updateNotifyBtn")
        self.update_notify_btn.setMinimumHeight(30)
        self.update_notify_btn.setIcon(qta.icon("mdi6.rocket-launch-outline", color="#FFFFFF"))
        self.update_notify_btn.setToolTip("Có phiên bản mới trên GitHub • Nhấn để xem thay đổi & cập nhật 1-Click")
        self.update_notify_btn.clicked.connect(self._open_pending_update_dialog)
        self.update_notify_btn.setVisible(False)
        lay.addWidget(self.update_notify_btn)

        outer_lay.addWidget(left_wrap, stretch=1)

        # 3. Khối đo phần cứng trực quan góc phải trên cùng (Task Manager: Logo NVIDIA/GPU + % + °C & RAM)
        self.hw_telemetry_strip = HardwareTelemetryStrip(self.base_dir, parent=bar)
        outer_lay.addWidget(self.hw_telemetry_strip, alignment=Qt.AlignmentFlag.AlignVCenter)

        # Nhãn tương thích ẩn (giữ nguyên thuộc tính cho các module/test tham chiếu trực tiếp)
        self.workspace_status_pill = QLabel("● BLACK SCREEN (30 video)", bar)
        self.workspace_status_pill.setVisible(False)
        self.enc_status_lbl = QLabel("NVENC H.265", bar)
        self.enc_status_lbl.setVisible(False)
        self.sys_telemetry_lbl = QLabel("RAM --", bar)
        self.sys_telemetry_lbl.setVisible(False)

        return bar

    def _build_project_sub_bar(self) -> QFrame:
        """Thanh công cụ Dự án & Thông số Xuất (Trái: Thư mục/CSV/Mẫu/1080p/FPS • Góc phải: Đa GPU & Tăng tốc Ổ đĩa)."""
        bar = QFrame()
        bar.setObjectName("projectSubBar")
        self.project_sub_bar = bar
        outer_lay = QHBoxLayout(bar)
        outer_lay.setContentsMargins(8, 5, 8, 5)
        outer_lay.setSpacing(8)

        left_wrap = QWidget()
        left_wrap.setStyleSheet("background: transparent;")
        left_wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay = FlowLayout(left_wrap, margin=0, h_spacing=6, v_spacing=4)

        # Khối 1: Thư mục lưu & Thao tác lô CSV / Mẫu
        out_grp = QWidget()
        out_grp.setStyleSheet("background: transparent;")
        out_lay = QHBoxLayout(out_grp)
        out_lay.setContentsMargins(0, 0, 0, 0)
        out_lay.setSpacing(5)

        out_lbl = QLabel("Thư mục lưu:")
        out_lbl.setObjectName("fieldLabel")
        out_lay.addWidget(out_lbl)

        self.out_folder_edit = QLineEdit(self.settings.output_folder)
        self.out_folder_edit.setFixedWidth(148)
        self.out_folder_edit.setMinimumHeight(30)
        self.out_folder_edit.setToolTip(f"Thư mục lưu video xuất ra: {self.settings.output_folder}")
        self.out_folder_edit.textChanged.connect(self._sync_global_settings_from_ui)
        out_lay.addWidget(self.out_folder_edit)

        browse_out_btn = QPushButton(" Chọn")
        browse_out_btn.setMinimumHeight(30)
        browse_out_btn.setIcon(qta.icon("mdi6.folder-outline", color="#38BDF8"))
        browse_out_btn.clicked.connect(self._browse_output_folder)
        out_lay.addWidget(browse_out_btn)
        lay.addWidget(out_grp)

        self.import_csv_btn = QPushButton(" Nhập CSV")
        self.import_csv_btn.setMinimumHeight(30)
        self.import_csv_btn.setIcon(qta.icon("mdi6.file-import-outline", color="#94A3B8"))
        self.import_csv_btn.clicked.connect(self._on_import_csv)
        lay.addWidget(self.import_csv_btn)

        self.export_csv_btn = QPushButton(" Xuất CSV")
        self.export_csv_btn.setMinimumHeight(30)
        self.export_csv_btn.setIcon(qta.icon("mdi6.file-export-outline", color="#94A3B8"))
        self.export_csv_btn.clicked.connect(self._on_export_csv)
        lay.addWidget(self.export_csv_btn)

        self.reset_30_btn = QPushButton(" 30 Mẫu")
        self.reset_30_btn.setMinimumHeight(30)
        self.reset_30_btn.setIcon(qta.icon("mdi6.refresh", color="#94A3B8"))
        self.reset_30_btn.setToolTip("Khôi phục danh sách cấu hình mẫu mặc định cho tab đang mở")
        self.reset_30_btn.clicked.connect(self._on_reset_30_rows)
        lay.addWidget(self.reset_30_btn)

        # Khối 2: Độ phân giải (1080p / 2K QHD Sắc nét / 4K UHD) & FPS
        self.res_combo = QComboBox()
        self.res_combo.setMinimumHeight(30)
        self.res_combo.setMinimumWidth(134)
        self.res_combo.addItem(qta.icon("mdi6.monitor", color="#38BDF8"), "1080p Full HD", "1920x1080")
        self.res_combo.addItem(qta.icon("mdi6.high-definition-box", color="#34D399"), "2K QHD (Sắc nét)", "2560x1440")
        self.res_combo.addItem(qta.icon("mdi6.video-4k-box", color="#FBBF24"), "4K UHD", "3840x2160")
        self.res_combo.setToolTip(
            "Độ phân giải xuất video (tối ưu tăng tốc phần cứng GPU Zero-Copy cho Motion 16:9):\n"
            "• 1080p Full HD (1920×1080): Nhanh nhất (~470 FPS NVENC), dung lượng gọn nhẹ.\n"
            "• 2K QHD (2560×1440): Khuyên dùng cho Motion sắc nét — mở khóa bitrate cao 1440p YouTube, nhanh gấp ~2.1× và nhẹ hơn ~35% so với 4K!\n"
            "• 4K UHD (3840×2160): Tăng tốc GPU scale_cuda / vpp_qsv (~146 FPS NVENC), tự cân bằng luồng an toàn VRAM."
        )
        idx_res = self.res_combo.findData(self.settings.resolution)
        if idx_res >= 0:
            self.res_combo.setCurrentIndex(idx_res)
        self.res_combo.currentIndexChanged.connect(self._sync_global_settings_from_ui)
        lay.addWidget(self.res_combo)

        self.fps_combo = QComboBox()
        self.fps_combo.setMinimumHeight(30)
        self.fps_combo.addItem("24 FPS", 24)
        self.fps_combo.addItem("30 FPS", 30)
        idx_fps = self.fps_combo.findData(self.settings.fps)
        if idx_fps >= 0:
            self.fps_combo.setCurrentIndex(idx_fps)
        self.fps_combo.currentIndexChanged.connect(self._sync_global_settings_from_ui)
        lay.addWidget(self.fps_combo)

        outer_lay.addWidget(left_wrap, stretch=1)

        # Khối 3 (Góc bên phải): Bộ tăng tốc Đa GPU & Ổ đĩa I/O căn thẳng dưới thẻ GPU/RAM trên cùng
        right_hw_grp = QWidget()
        right_hw_grp.setStyleSheet("background: transparent;")
        right_hw_lay = QHBoxLayout(right_hw_grp)
        right_hw_lay.setContentsMargins(0, 0, 0, 0)
        right_hw_lay.setSpacing(6)

        self.enc_combo = QComboBox()
        self.enc_combo.setMinimumHeight(30)
        self.enc_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.enc_combo.setMinimumContentsLength(13)
        self.enc_combo.setToolTip(
            "Chọn bộ mã hóa H.265:\n"
            "• Đa GPU (Tối đa): tự động khai thác ĐỒNG THỜI toàn bộ GPU của máy (NVIDIA / AMD / Intel) đạt tốc độ xuất tối đa\n"
            "• NVIDIA NVENC / AMD AMF / Intel QuickSync / CPU libx265"
        )
        self.enc_combo.addItem(qta.icon("mdi6.lightning-bolt", color="#38BDF8"), "Đa GPU (Tối đa)", "multi_gpu")
        self.enc_combo.addItem(qta.icon("mdi6.expansion-card", color="#34D399"), "NVIDIA NVENC", "hevc_nvenc")
        self.enc_combo.addItem(qta.icon("mdi6.expansion-card-variant", color="#FB7185"), "AMD AMF", "hevc_amf")
        self.enc_combo.addItem(qta.icon("mdi6.chip", color="#60A5FA"), "Intel QuickSync", "hevc_qsv")
        self.enc_combo.addItem(qta.icon("mdi6.cpu-64-bit", color="#94A3B8"), "CPU libx265", "libx265")
        idx_enc = self.enc_combo.findData(self.settings.encoder)
        if idx_enc >= 0:
            self.enc_combo.setCurrentIndex(idx_enc)
        self.enc_combo.currentIndexChanged.connect(self._sync_global_settings_from_ui)
        right_hw_lay.addWidget(self.enc_combo)

        self.storage_mode_combo = QComboBox()
        self.storage_mode_combo.setMinimumHeight(30)
        self.storage_mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.storage_mode_combo.setMinimumContentsLength(14)
        self.storage_mode_combo.addItem(qta.icon("mdi6.harddisk-plus", color="#34D399"), "Ổ đĩa: SSD Cache", "auto_boost")
        self.storage_mode_combo.addItem(qta.icon("mdi6.flash", color="#38BDF8"), "Ổ đĩa: Thẳng SSD", "ssd_direct")
        self.storage_mode_combo.addItem(qta.icon("mdi6.server-network", color="#FBBF24"), "Ổ đĩa: Đa Ổ Song Song", "multi_disk_stripe")
        self.storage_mode_combo.addItem(qta.icon("mdi6.harddisk", color="#94A3B8"), "Ổ đĩa: 1 Thư Mục", "standard")
        cur_st_mode = str(getattr(self.settings, "storage_mode", "auto_boost") or "auto_boost")
        idx_st = self.storage_mode_combo.findData(cur_st_mode)
        if idx_st >= 0:
            self.storage_mode_combo.setCurrentIndex(idx_st)
        self.storage_mode_combo.setToolTip(
            "Phương thức tăng tốc Ổ đĩa I/O khi xuất video 1h–10h:\n"
            "• SSD Cache (Tự động): Đọc/tạo tile trên SSD nhanh nhất, ghi tuần tự ra thư mục lưu + 1-Pass Faststart.\n"
            "• Thẳng SSD: Lưu trực tiếp video xuất lên ổ SSD nhanh nhất để đạt tốc độ xuất đơn tối đa.\n"
            "• Đa Ổ Song Song: Chia đều các luồng Đa GPU ghi ĐỒNG THỜI lên nhiều ổ đĩa vật lý (SSD + HDD)!\n"
            "• 1 Thư Mục: Chỉ dùng đúng thư mục lưu & tạm đã cấu hình."
        )
        self.storage_mode_combo.currentIndexChanged.connect(self._sync_global_settings_from_ui)
        right_hw_lay.addWidget(self.storage_mode_combo)

        outer_lay.addWidget(right_hw_grp, alignment=Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _build_left_side_rail(self) -> QFrame:
        """Thanh điều hướng dọc bên trái (Side Rail) tối ưu đa nhiệm 1 chạm giữa các khu vực chức năng."""
        rail = QFrame()
        rail.setObjectName("studioSideRail")
        rail.setFixedWidth(64)
        self.side_rail = rail

        vlay = QVBoxLayout(rail)
        vlay.setContentsMargins(5, 8, 5, 8)
        vlay.setSpacing(6)

        def _make_rail_btn(icon_name: str, label: str, tip: str, checkable: bool = False, color: str = "#93C5FD") -> QToolButton:
            btn = QToolButton()
            btn.setText(label)
            btn.setObjectName("sideRailBtn")
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setCheckable(checkable)
            btn.setIcon(qta.icon(icon_name, color=color))
            btn.setIconSize(QSize(20, 20))
            btn.setFixedWidth(54)
            btn.setMinimumHeight(48)
            btn.setToolTip(tip)
            return btn

        self.rail_black_btn = _make_rail_btn(
            "mdi6.weather-night",
            "Black",
            "Không gian Black Screen (Intro, Đếm ngược, Video mờ đáy • Alt+1)",
            checkable=True,
            color="#38BDF8",
        )
        self.rail_black_btn.setChecked(True)
        self.rail_black_btn.clicked.connect(lambda: self.switch_workspace_tab("black_screen"))
        vlay.addWidget(self.rail_black_btn)

        self.rail_motion_btn = _make_rail_btn(
            "mdi6.movie-roll",
            "Motion",
            "Không gian Motion 16:9 (Ghép lặp video 1h–10h + Sound Effect • Alt+2)",
            checkable=True,
            color="#34D399",
        )
        self.rail_motion_btn.clicked.connect(lambda: self.switch_workspace_tab("motion"))
        vlay.addWidget(self.rail_motion_btn)

        sep1 = QFrame()
        sep1.setObjectName("dividerLine")
        vlay.addWidget(sep1)

        self.rail_media_btn = _make_rail_btn(
            "mdi6.folder-multiple-image",
            "Nạp Vid",
            "Nạp nhanh hàng loạt Video theo STT (Motion ở tab Motion / Video mờ đáy ở tab Black Screen)",
            checkable=False,
            color="#60A5FA",
        )
        self.rail_media_btn.clicked.connect(self._on_rail_media_clicked)
        vlay.addWidget(self.rail_media_btn)

        self.rail_effects_btn = _make_rail_btn(
            "mdi6.auto-fix",
            "Hiệu ứng",
            "Mở / Ẩn Kho Hiệu Ứng hợp nhất (Kho Âm Thanh + Kho Icon • Đa nhiệm Kính Lỏng)",
            checkable=True,
            color="#A855F7",
        )
        self.rail_effects_btn.clicked.connect(self._toggle_effects_library_multitask)
        vlay.addWidget(self.rail_effects_btn)

        sep2 = QFrame()
        sep2.setObjectName("dividerLine")
        vlay.addWidget(sep2)

        self.rail_export_btn = _make_rail_btn(
            "mdi6.rocket-launch-outline",
            "Xuất",
            "Mở thanh xác nhận xuất các video đã chọn (Ctrl+Enter / F9)",
            checkable=False,
            color="#34D399",
        )
        self.rail_export_btn.clicked.connect(self._on_start_batch)
        vlay.addWidget(self.rail_export_btn)

        self.rail_log_btn = _make_rail_btn(
            "mdi6.console",
            "Nhật ký",
            "Bật / Tắt khung Nhật ký hệ thống & Tiến trình xuất",
            checkable=True,
            color="#94A3B8",
        )
        self.rail_log_btn.clicked.connect(self._on_rail_log_toggled)
        vlay.addWidget(self.rail_log_btn)

        vlay.addStretch(1)

        ver_foot = QLabel(f"v{self.APP_VERSION}")
        ver_foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ver_foot.setStyleSheet("color: rgba(148, 163, 184, 155); font-size: 10px; font-weight: 700;")
        vlay.addWidget(ver_foot)

        return rail

    def _on_rail_media_clicked(self):
        if self._active_workspace_tab == "motion":
            self._browse_batch_motion_videos()
        else:
            self.row_editor._browse_intro_videos()

    def _toggle_effects_library_multitask(self):
        if self._effects_lib_dialog is not None and self._effects_lib_dialog.isVisible():
            self._effects_lib_dialog.close_animated()
            self._sync_multitask_buttons()
        else:
            self._open_effects_library_dialog("audio")

    def _toggle_audio_library_multitask(self):
        if self._audio_lib_dialog is not None and self._audio_lib_dialog.isVisible():
            self._audio_lib_dialog.hide()
            self._sync_multitask_buttons()
        else:
            self._open_audio_library_dialog()

    def _toggle_icon_library_multitask(self):
        if self._icon_lib_dialog is not None and self._icon_lib_dialog.isVisible():
            self._icon_lib_dialog.hide()
            self._sync_multitask_buttons()
        else:
            self._open_icon_library_dialog()

    def _on_rail_log_toggled(self, checked: bool):
        if hasattr(self, "progress_panel") and self.progress_panel.toggle_log_btn.isChecked() != checked:
            self.progress_panel.toggle_log_btn.setChecked(checked)

    def _refresh_system_telemetry(self):
        if hasattr(self, "sys_telemetry_lbl") and (not self.isMinimized()):
            self.sys_telemetry_lbl.setText(self._read_system_ram_text())

    def _start_hardware_monitor(self):
        if self._hw_monitor_thread is not None and not self._hw_monitor_thread.isRunning():
            self._hw_monitor_thread.start()

    @Slot(object)
    def _on_hardware_telemetry_updated(self, snap: HardwareTelemetrySnapshot):
        if hasattr(self, "hw_telemetry_strip"):
            self.hw_telemetry_strip.update_snapshot(snap)
        if hasattr(self, "sys_telemetry_lbl") and snap.ram_total_gb > 0:
            self.sys_telemetry_lbl.setText(
                f"RAM {snap.ram_used_gb:.1f}/{snap.ram_total_gb:.0f}GB ({snap.ram_percent}%) • {snap.cpu_threads}T"
            )

    def _style_workspace_tab_buttons(self):
        is_motion = self._active_workspace_tab == "motion"
        self.header_mode_black_btn.blockSignals(True)
        self.header_mode_motion_btn.blockSignals(True)
        self.header_mode_black_btn.setChecked(not is_motion)
        self.header_mode_motion_btn.setChecked(is_motion)
        self.header_mode_black_btn.blockSignals(False)
        self.header_mode_motion_btn.blockSignals(False)

        if hasattr(self, "rail_black_btn") and hasattr(self, "rail_motion_btn"):
            self.rail_black_btn.blockSignals(True)
            self.rail_motion_btn.blockSignals(True)
            self.rail_black_btn.setChecked(not is_motion)
            self.rail_motion_btn.setChecked(is_motion)
            self.rail_black_btn.blockSignals(False)
            self.rail_motion_btn.blockSignals(False)

        if hasattr(self, "workspace_status_pill"):
            if is_motion:
                self.workspace_status_pill.setText(
                    f"● MOTION ({len(self._motion_rows)} video • Loop 1g–10g)"
                )
            else:
                self.workspace_status_pill.setText(
                    f"● BLACK SCREEN ({len(self._black_screen_rows)} video • Intro)"
                )

    def _build_layout_menu(self):
        self.layout_menu.clear()
        act_custom = self.layout_menu.addAction(
            qta.icon("mdi6.resize", color="#38BDF8"),
            "Tùy chỉnh kích thước từng ô cửa sổ...",
        )
        act_custom.triggered.connect(self.open_layout_customizer)
        self.layout_menu.addSeparator()

        for key, cfg in LAYOUT_PRESETS.items():
            act = self.layout_menu.addAction(
                qta.icon("mdi6.view-grid-outline", color="#94A3B8"),
                cfg["label"],
            )
            act.triggered.connect(lambda _, k=key: self.apply_layout_preset(k))

        self.layout_menu.addSeparator()
        self.act_show_batch = self.layout_menu.addAction("Hiện Ô Danh sách Lô")
        self.act_show_batch.setCheckable(True)
        self.act_show_batch.setChecked(True)
        self.act_show_batch.toggled.connect(lambda chk: self._toggle_pane_visibility("batch", chk))

        self.act_show_preview = self.layout_menu.addAction("Hiện Ô Màn hình Mô phỏng 16:9")
        self.act_show_preview.setCheckable(True)
        self.act_show_preview.setChecked(True)
        self.act_show_preview.toggled.connect(lambda chk: self._toggle_pane_visibility("preview", chk))

        self.act_show_editor = self.layout_menu.addAction("Hiện Ô Cấu hình Chi tiết")
        self.act_show_editor.setCheckable(True)
        self.act_show_editor.setChecked(True)
        self.act_show_editor.toggled.connect(lambda chk: self._toggle_pane_visibility("editor", chk))

        self.layout_menu.addSeparator()
        # Submenu chọn Cấu hình Đồ họa theo thiết bị (Cơ bản / Mượt / Turbo)
        gfx_menu = self.layout_menu.addMenu(
            qta.icon("mdi6.tune-variant", color="#34D399"),
            "Cấu hình Đồ họa (Cơ bản • Mượt • Turbo)",
        )
        self._gfx_profile_group = QActionGroup(self)
        self._gfx_profile_group.setExclusive(True)
        self._gfx_profile_actions = {}
        for gkey in GRAPHICS_PROFILE_ORDER:
            gcfg = GRAPHICS_PROFILES[gkey]
            act_g = gfx_menu.addAction(
                qta.icon(gcfg["icon"], color=gcfg["color"]),
                gcfg["menu_label"],
            )
            act_g.setCheckable(True)
            act_g.setChecked(self._graphics_profile == gkey)
            act_g.triggered.connect(lambda _, k=gkey: self.set_graphics_profile(k, save=True, notify=True))
            self._gfx_profile_group.addAction(act_g)
            self._gfx_profile_actions[gkey] = act_g

        self.act_liquid_glass = self.layout_menu.addAction(
            qta.icon("mdi6.blur", color="#38BDF8"),
            "Hiệu ứng Kính Lỏng macOS Tahoe (Liquid Glass)",
        )
        self.act_liquid_glass.setCheckable(True)
        self.act_liquid_glass.setChecked(self._liquid_glass_enabled)
        self.act_liquid_glass.toggled.connect(self.set_liquid_glass_enabled)

        # Submenu chỉnh tỷ lệ hoạt ảnh đóng/mở các ô & cửa sổ (0.5x – 1.0x)
        anim_menu = self.layout_menu.addMenu(
            qta.icon("mdi6.animation-play-outline", color="#38BDF8"),
            "Hoạt ảnh đóng/mở ô (0.5x – 1.0x)",
        )
        self._anim_scale_group = QActionGroup(self)
        self._anim_scale_group.setExclusive(True)
        self._anim_scale_actions = {}
        for sc_val, sc_lbl in (
            (0.50, "0.5x • Siêu nhanh (120ms)"),
            (0.65, "0.65x • Nhanh (156ms)"),
            (0.75, "0.75x • Cân bằng Tahoe (180ms)"),
            (0.85, "0.85x • Mượt mà (204ms)"),
            (1.00, "1.0x • Đầy đủ (240ms)"),
        ):
            act_sc = anim_menu.addAction(sc_lbl)
            act_sc.setCheckable(True)
            act_sc.setChecked(abs(self._animation_scale - sc_val) < 0.03)
            act_sc.triggered.connect(lambda _, v=sc_val: self.set_animation_scale(v, save=True))
            self._anim_scale_group.addAction(act_sc)
            self._anim_scale_actions[sc_val] = act_sc

        # Submenu tùy chọn tần số quét UI mượt 30–120 Hz/FPS theo màn hình
        hz_menu = self.layout_menu.addMenu(
            qta.icon("mdi6.speedometer", color="#38BDF8"),
            "Tần số quét mượt UI (30–120Hz)",
        )
        self._refresh_mode_group = QActionGroup(self)
        self._refresh_mode_group.setExclusive(True)
        self._refresh_mode_actions = {}
        det_hz = self._display_sync.detected_screen_hz()
        for r_mode, r_lbl in (
            ("auto", f"Tự động theo màn hình ({det_hz} Hz)"),
            (30, "30 Hz / FPS • Tiết kiệm pin"),
            (60, "60 Hz / FPS • Chuẩn mượt"),
            (90, "90 Hz / FPS • Siêu mượt"),
            (120, "120 Hz / FPS • Tối đa (ProMotion)"),
        ):
            act_hz = hz_menu.addAction(r_lbl)
            act_hz.setCheckable(True)
            act_hz.setChecked(self._display_sync.mode() == r_mode)
            act_hz.triggered.connect(lambda _, m=r_mode: self.set_ui_refresh_mode(m, save=True))
            self._refresh_mode_group.addAction(act_hz)
            self._refresh_mode_actions[r_mode] = act_hz

        self.layout_menu.addSeparator()
        act_check_update = self.layout_menu.addAction(
            qta.icon("mdi6.cloud-download-outline", color="#34D399"),
            f"Kiểm tra cập nhật từ GitHub (v{self.APP_VERSION})...",
        )
        act_check_update.triggered.connect(lambda: self._check_for_updates(manual=True))

        act_update_cfg = self.layout_menu.addAction(
            qta.icon("mdi6.github", color="#38BDF8"),
            "Cấu hình nguồn cập nhật GitHub...",
        )
        act_update_cfg.triggered.connect(self._open_update_settings_dialog)

        self.layout_menu.addSeparator()
        act_shortcuts = self.layout_menu.addAction(
            qta.icon("mdi6.keyboard-outline", color="#38BDF8"),
            "Bảng phím tắt & Zoom ô nhanh (F1)...",
        )
        act_shortcuts.triggered.connect(self.open_shortcuts_guide)

        act_reset = self.layout_menu.addAction(
            qta.icon("mdi6.restore", color="#FBBF24"),
            "Khôi phục bố cục mặc định (Ctrl+0)",
        )
        act_reset.triggered.connect(self.reset_pane_zoom)

    def _build_bottom_dock(self) -> QWidget:
        container = QWidget()
        vlay = QVBoxLayout(container)
        vlay.setContentsMargins(0, 0, 0, 0)
        vlay.setSpacing(6)

        # Thanh trạng thái xác nhận xuất trực quan (trượt mở mượt mà khi bấm XUẤT, không khóa thao tác đa nhiệm)
        self.export_confirm_bar = QFrame()
        self.export_confirm_bar.setObjectName("exportConfirmBar")
        self.export_confirm_bar.setVisible(False)
        self._export_confirm_anim: Optional[QVariantAnimation] = None
        ec_lay = QHBoxLayout(self.export_confirm_bar)
        ec_lay.setContentsMargins(14, 7, 12, 7)
        ec_lay.setSpacing(10)

        ec_ic = QLabel()
        ec_ic.setStyleSheet("background: transparent;")
        ec_ic.setPixmap(qta.icon("mdi6.rocket-launch-outline", color="#38BDF8").pixmap(18, 18))
        ec_lay.addWidget(ec_ic)

        self.export_confirm_lbl = QLabel("Xác nhận xuất video?")
        self.export_confirm_lbl.setStyleSheet("background: transparent; color: #F1F5F9; font-weight: 700; font-size: 12.5px;")
        ec_lay.addWidget(self.export_confirm_lbl)

        self.export_confirm_meta_lbl = QLabel("")
        self.export_confirm_meta_lbl.setStyleSheet("background: transparent; color: #93C5FD; font-size: 11.5px; font-weight: 600;")
        ec_lay.addWidget(self.export_confirm_meta_lbl, stretch=1)

        self.confirm_export_yes_btn = QPushButton(" Xác nhận Xuất (Enter)")
        self.confirm_export_yes_btn.setObjectName("successBtn")
        self.confirm_export_yes_btn.setMinimumHeight(30)
        self.confirm_export_yes_btn.setDefault(True)
        self.confirm_export_yes_btn.setAutoDefault(True)
        self.confirm_export_yes_btn.setIcon(qta.icon("mdi6.check-bold", color="#FFFFFF"))
        self.confirm_export_yes_btn.setToolTip("Bấm nút này hoặc nhấn phím Enter để bắt đầu xuất ngay • Nhấn Esc để hủy")
        self.confirm_export_yes_btn.clicked.connect(self._confirm_and_launch_batch)
        ec_lay.addWidget(self.confirm_export_yes_btn)

        self.confirm_export_cancel_btn = QPushButton(" Hủy")
        self.confirm_export_cancel_btn.setObjectName("ghostBtn")
        self.confirm_export_cancel_btn.setMinimumHeight(30)
        self.confirm_export_cancel_btn.setIcon(qta.icon("mdi6.close", color="#94A3B8"))
        self.confirm_export_cancel_btn.clicked.connect(self._hide_export_confirm_bar)
        ec_lay.addWidget(self.confirm_export_cancel_btn)

        vlay.addWidget(self.export_confirm_bar)

        ctrl_frame = QFrame()
        ctrl_frame.setObjectName("bottomBar")
        self.bottom_ctrl_frame = ctrl_frame
        hlay = FlowLayout(ctrl_frame, margin=10, h_spacing=8, v_spacing=6)

        self.start_batch_btn = QPushButton(" XUẤT")
        self.start_batch_btn.setObjectName("primaryBtn")
        self.start_batch_btn.setIcon(qta.icon("mdi6.rocket-launch", color="#FFFFFF"))
        self.start_batch_btn.setToolTip("Mở thanh xác nhận số lượng video sẽ xuất và khởi chạy xuất (Ctrl+Enter / F9)")
        self.start_batch_btn.clicked.connect(self._on_start_batch)
        hlay.addWidget(self.start_batch_btn)

        self.validate_btn = QPushButton(" Kiểm Tra")
        self.validate_btn.setIcon(qta.icon("mdi6.shield-check-outline", color="#38BDF8"))
        self.validate_btn.setToolTip("Kiểm tra hợp lệ toàn bộ cấu hình lô trước khi xuất (Ctrl+K)")
        self.validate_btn.clicked.connect(self._on_validate_batch_clicked)
        hlay.addWidget(self.validate_btn)

        self.batch_thumb_btn = QPushButton(" Chụp Thumb Lô")
        self.batch_thumb_btn.setIcon(qta.icon("mdi6.camera-burst", color="#38BDF8"))
        self.batch_thumb_btn.setToolTip("Capture khung hình đầu làm ảnh Thumbnail (PNG) cho toàn bộ các video đã chọn")
        self.batch_thumb_btn.clicked.connect(self._on_capture_batch_thumbnails)
        hlay.addWidget(self.batch_thumb_btn)

        self.auto_thumb_chk = QCheckBox("Tự lưu Thumb")
        self.auto_thumb_chk.setChecked(bool(getattr(self.settings, "auto_capture_thumbnail", True)))
        self.auto_thumb_chk.setToolTip("Tự động capture khung hình đầu thành file _thumbnail.png khi xuất từng video")
        self.auto_thumb_chk.toggled.connect(self._sync_global_settings_from_ui)
        hlay.addWidget(self.auto_thumb_chk)

        self.open_out_btn = QPushButton(" Mở Thư Mục")
        self.open_out_btn.setObjectName("successBtn")
        self.open_out_btn.setIcon(qta.icon("mdi6.folder-play-outline", color="#FFFFFF"))
        self.open_out_btn.setToolTip("Mở thư mục chứa video đã xuất ra (Ctrl+O)")
        self.open_out_btn.clicked.connect(self._on_open_output_folder)
        hlay.addWidget(self.open_out_btn)

        self.retry_failed_btn = QPushButton(" Chạy Lại Lỗi")
        self.retry_failed_btn.setIcon(qta.icon("mdi6.replay", color="#FBBF24"))
        self.retry_failed_btn.clicked.connect(self._on_retry_failed)
        hlay.addWidget(self.retry_failed_btn)

        self.refresh_queue_btn = QPushButton(" Làm Mới")
        self.refresh_queue_btn.setIcon(qta.icon("mdi6.autorenew", color="#38BDF8"))
        self.refresh_queue_btn.setToolTip("Đặt lại trạng thái Chờ xuất, nạp lại kho âm thanh và làm mới GPU (F5)")
        self.refresh_queue_btn.clicked.connect(self._on_refresh_queue)
        hlay.addWidget(self.refresh_queue_btn)

        self.stop_after_btn = QPushButton(" Dừng Sau Video")
        self.stop_after_btn.setIcon(qta.icon("mdi6.pause-octagon-outline", color="#94A3B8"))
        self.stop_after_btn.setEnabled(False)
        self.stop_after_btn.clicked.connect(self._on_stop_after_current)
        hlay.addWidget(self.stop_after_btn)

        self.cancel_btn = QPushButton(" Hủy Ngay")
        self.cancel_btn.setObjectName("dangerBtn")
        self.cancel_btn.setIcon(qta.icon("mdi6.close-octagon", color="#FFFFFF"))
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._on_cancel_current)
        hlay.addWidget(self.cancel_btn)

        self.est_size_lbl = QLabel("Đã chọn: 30 video")
        self.est_size_lbl.setObjectName("badgeAmber")
        hlay.addWidget(self.est_size_lbl)

        vlay.addWidget(ctrl_frame)

        self.progress_panel = ProgressPanelWidget(external_log_view=self.log_text_view)
        self.progress_panel.log_toggled.connect(self._on_log_panel_toggled)
        vlay.addWidget(self.progress_panel)
        return container

    # ------------------------------------------------------------------
    # Quản lý Bố Cục, Hoạt Ảnh Đóng/Mở Ô (0.5x – 1.0x) & Tùy Chỉnh Kích Thước
    # ------------------------------------------------------------------
    def _should_animate_ui(self) -> bool:
        return (
            self.isVisible()
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        )

    def _animate_splitter_sizes(
        self,
        splitter: QSplitter,
        target_sizes: List[int],
        base_ms: int = 240,
        on_finished=None,
    ):
        """Chuyển động mượt kích thước các ô QSplitter theo tỷ lệ hoạt ảnh 0.5x–1.0x."""
        key = id(splitter)
        prev_anim = self._splitter_anims.get(key)
        if prev_anim is not None:
            prev_anim.stop()

        start_sizes = list(splitter.sizes())
        if (
            not self._should_animate_ui()
            or len(start_sizes) != len(target_sizes)
            or sum(start_sizes) <= 0
            or start_sizes == target_sizes
        ):
            splitter.setSizes(target_sizes)
            if on_finished is not None:
                on_finished()
            return

        dur = max(90, int(round(base_ms * self._animation_scale)))
        anim = QVariantAnimation(self)
        anim.setDuration(dur)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _on_val(t):
            tf = float(t)
            cur = [int(round(s + (e - s) * tf)) for s, e in zip(start_sizes, target_sizes)]
            splitter.setSizes(cur)

        anim.valueChanged.connect(_on_val)

        def _done():
            splitter.setSizes(target_sizes)
            if on_finished is not None:
                on_finished()

        anim.finished.connect(_done)
        self._splitter_anims[key] = anim
        anim.start()

    def set_animation_scale(self, scale: float, save: bool = True):
        """Chỉnh tỷ lệ hoạt ảnh đóng/mở ô & cửa sổ trong khoảng 0.5x – 1.0x."""
        self._animation_scale = round(max(0.5, min(1.0, float(scale))), 2)
        if hasattr(self, "toast") and self.toast is not None:
            self.toast.set_animation_scale(self._animation_scale)
        for dlg in (self._effects_lib_dialog, self._audio_lib_dialog, self._icon_lib_dialog):
            if dlg is not None:
                dlg.set_animation_scale(self._animation_scale)
        if hasattr(self, "_anim_scale_actions"):
            best_k = min(self._anim_scale_actions.keys(), key=lambda k: abs(k - self._animation_scale))
            for k, act in self._anim_scale_actions.items():
                act.blockSignals(True)
                act.setChecked(k == best_k)
                act.blockSignals(False)
        if save:
            self._save_ui_layout()
            if hasattr(self, "toast"):
                self.toast.show_message(
                    f"Tỷ lệ hoạt ảnh đóng/mở ô & cửa sổ: {self._animation_scale:.2f}x",
                    kind="info",
                    duration_ms=1600,
                )

    def set_graphics_profile(self, profile_key: str, save: bool = True, notify: bool = True):
        """Áp dụng tức thì cấu hình đồ họa theo thiết bị: Cơ bản (basic) • Mượt (smooth) • Turbo (turbo)."""
        key = normalize_graphics_profile(profile_key)
        prof = get_graphics_profile(key)
        self._graphics_profile = key
        self._liquid_glass_enabled = bool(prof["liquid_glass_enabled"])

        bw, bh = prof["backdrop_resolution"]
        intensity = float(prof["backdrop_intensity"])
        refr_on = bool(prof["refraction_enabled"])

        if hasattr(self, "glass_backdrop"):
            self.glass_backdrop.set_buffer_resolution(bw, bh)
            self.glass_backdrop.set_glass_enabled(self._liquid_glass_enabled, intensity=intensity)
        if hasattr(self, "glass_controller"):
            self.glass_controller.set_enabled(refr_on)

        self.set_ui_refresh_mode(prof["ui_refresh_mode"], save=False)
        self.set_animation_scale(prof["animation_scale"], save=False)
        for sc in getattr(self, "_smooth_scrollers", []):
            sc.set_enabled(key != "basic")

        for dlg in (self._effects_lib_dialog, self._audio_lib_dialog, self._icon_lib_dialog):
            if dlg is not None:
                dlg.set_glass_mode(
                    self._liquid_glass_enabled,
                    intensity=intensity,
                    refraction_enabled=refr_on,
                    buffer_resolution=(bw, bh),
                )
                dlg.set_animation_scale(self._animation_scale)

        if prof.get("prefer_multi_gpu"):
            enc_info = (self.gpu_profile or {}).get("encoder_info") or {}
            if enc_info.get("multi_gpu_available"):
                idx_m = self.enc_combo.findData("multi_gpu")
                if idx_m >= 0:
                    self.enc_combo.blockSignals(True)
                    self.enc_combo.setCurrentIndex(idx_m)
                    self.enc_combo.blockSignals(False)
                    self.settings.encoder = "multi_gpu"

        if hasattr(self, "act_liquid_glass"):
            self.act_liquid_glass.blockSignals(True)
            self.act_liquid_glass.setChecked(self._liquid_glass_enabled)
            self.act_liquid_glass.blockSignals(False)
        if hasattr(self, "_gfx_profile_actions"):
            for k, act in self._gfx_profile_actions.items():
                act.blockSignals(True)
                act.setChecked(k == key)
                act.blockSignals(False)

        if save:
            self._save_ui_layout()
        if notify and hasattr(self, "toast"):
            hz_now = self._display_sync.target_fps()
            self.toast.show_message(
                f"Đồ họa: {prof['label']} • {hz_now} Hz/FPS • Hoạt ảnh {self._animation_scale:.2f}x",
                kind="success" if key == "turbo" else "info",
                duration_ms=2100,
            )

    def set_ui_refresh_mode(self, mode, save: bool = True):
        """Thiết lập tần số quét mượt của toàn bộ hoạt ảnh UI (30–120 Hz/FPS hoặc Tự động theo màn hình)."""
        target_fps = self._display_sync.set_mode(mode)
        cur_mode = self._display_sync.mode()
        if hasattr(self, "_refresh_mode_actions"):
            for k, act in self._refresh_mode_actions.items():
                act.blockSignals(True)
                act.setChecked(k == cur_mode)
                act.blockSignals(False)
        if save:
            self._save_ui_layout()
            if hasattr(self, "toast"):
                mode_lbl = f"Tự động ({target_fps} Hz)" if cur_mode == "auto" else f"{target_fps} Hz / FPS"
                self.toast.show_message(
                    f"Độ mượt giao diện UI: {mode_lbl} (PreciseTimer {self._display_sync.frame_interval_ms()}ms)",
                    kind="info",
                    duration_ms=1800,
                )

    def _on_log_panel_toggled(self, visible: bool):
        if hasattr(self, "rail_log_btn"):
            self.rail_log_btn.blockSignals(True)
            self.rail_log_btn.setChecked(bool(visible))
            self.rail_log_btn.blockSignals(False)
        total_h = max(300, self.main_v_split.height() or 600)
        if visible:
            lh = max(80, min(int(total_h * 0.45), self._saved_log_height))
            self.log_dock_card.setVisible(True)
            if self._should_animate_ui():
                self.main_v_split.setSizes([max(220, total_h - 12), 12])
                self._animate_splitter_sizes(self.main_v_split, [max(220, total_h - lh), lh], base_ms=230)
            else:
                self.main_v_split.setSizes([max(220, total_h - lh), lh])
        else:
            if self._should_animate_ui() and self.log_dock_card.isVisible():
                self._animate_splitter_sizes(
                    self.main_v_split,
                    [total_h, 0],
                    base_ms=190,
                    on_finished=lambda: self.log_dock_card.setVisible(False),
                )
            else:
                self.log_dock_card.setVisible(False)
        self._layout_save_timer.start()

    def _on_splitter_moved(self, *_args):
        if self.log_dock_card.isVisible():
            mv = self.main_v_split.sizes()
            if len(mv) == 2 and mv[1] >= 80:
                self._saved_log_height = mv[1]
        self._layout_save_timer.start()

    def _toggle_pane_visibility(self, pane: str, visible: bool):
        # Đảm bảo không tắt hết cả 3 ô cùng lúc
        b_vis = visible if pane == "batch" else self.batch_table.isVisible()
        p_vis = visible if pane == "preview" else self.intro_preview.isVisible()
        e_vis = visible if pane == "editor" else self.row_editor.isVisible()
        if not (b_vis or p_vis or e_vis):
            self._sync_layout_menu_checks()
            return

        animate = self._should_animate_ui()
        if pane == "batch":
            total_w = max(600, self.h_split.width() or self.width())
            if visible:
                self.batch_table.setVisible(True)
                if animate and self.right_v_split.isVisible():
                    self.h_split.setSizes([24, max(200, total_w - 24)])
                    target_l = int(round(total_w * 0.46))
                    self._animate_splitter_sizes(self.h_split, [target_l, max(200, total_w - target_l)], base_ms=240)
            else:
                if animate and self.right_v_split.isVisible():
                    self._animate_splitter_sizes(
                        self.h_split,
                        [0, total_w],
                        base_ms=200,
                        on_finished=lambda: (self.batch_table.setVisible(False), self._sync_layout_menu_checks()),
                    )
                else:
                    self.batch_table.setVisible(False)
        elif pane == "preview":
            total_h = max(360, self.right_v_split.height() or (self.height() - 180))
            if visible:
                self.right_v_split.setVisible(True)
                self.intro_preview.setVisible(True)
                if animate and self.row_editor.isVisible():
                    self.right_v_split.setSizes([24, max(160, total_h - 24)])
                    target_p = int(round(total_h * 0.46))
                    self._animate_splitter_sizes(self.right_v_split, [target_p, max(160, total_h - target_p)], base_ms=240)
            else:
                if animate and self.row_editor.isVisible():
                    self._animate_splitter_sizes(
                        self.right_v_split,
                        [0, total_h],
                        base_ms=200,
                        on_finished=lambda: (
                            self.intro_preview.setVisible(False),
                            self.right_v_split.setVisible(self.row_editor.isVisible()),
                            self._sync_layout_menu_checks(),
                        ),
                    )
                else:
                    self.intro_preview.setVisible(False)
                    self.right_v_split.setVisible(self.row_editor.isVisible())
        elif pane == "editor":
            total_h = max(360, self.right_v_split.height() or (self.height() - 180))
            if visible:
                self.right_v_split.setVisible(True)
                self.row_editor.setVisible(True)
                if animate and self.intro_preview.isVisible():
                    self.right_v_split.setSizes([max(160, total_h - 24), 24])
                    target_p = int(round(total_h * 0.46))
                    self._animate_splitter_sizes(self.right_v_split, [target_p, max(160, total_h - target_p)], base_ms=240)
            else:
                if animate and self.intro_preview.isVisible():
                    self._animate_splitter_sizes(
                        self.right_v_split,
                        [total_h, 0],
                        base_ms=200,
                        on_finished=lambda: (
                            self.row_editor.setVisible(False),
                            self.right_v_split.setVisible(self.intro_preview.isVisible()),
                            self._sync_layout_menu_checks(),
                        ),
                    )
                else:
                    self.row_editor.setVisible(False)
                    self.right_v_split.setVisible(self.intro_preview.isVisible())

        self._sync_layout_menu_checks()
        self._layout_save_timer.start()

    def _sync_layout_menu_checks(self):
        for act, wid in (
            (self.act_show_batch, self.batch_table),
            (self.act_show_preview, self.intro_preview),
            (self.act_show_editor, self.row_editor),
        ):
            act.blockSignals(True)
            act.setChecked(wid.isVisible())
            act.blockSignals(False)

    def get_layout_state(self) -> dict:
        h_sizes = self.h_split.sizes()
        h_sum = sum(h_sizes)
        left_pct = int(round((h_sizes[0] / h_sum) * 100)) if h_sum > 0 and len(h_sizes) == 2 else 46

        v_sizes = self.right_v_split.sizes()
        v_sum = sum(v_sizes)
        preview_pct = int(round((v_sizes[0] / v_sum) * 100)) if v_sum > 0 and len(v_sizes) == 2 else 46

        if self.log_dock_card.isVisible():
            mv = self.main_v_split.sizes()
            if len(mv) == 2 and mv[1] >= 80:
                self._saved_log_height = mv[1]

        return {
            "machine_fingerprint": get_machine_fingerprint(),
            "left_pct": max(22, min(75, left_pct)),
            "preview_pct": max(22, min(75, preview_pct)),
            "log_height": max(80, min(340, int(self._saved_log_height))),
            "show_batch": self.batch_table.isVisible(),
            "show_preview": self.intro_preview.isVisible(),
            "show_editor": self.row_editor.isVisible(),
            "show_log": self.log_dock_card.isVisible(),
            "graphics_profile": self._graphics_profile,
            "liquid_glass": bool(self._liquid_glass_enabled),
            "animation_scale": round(float(self._animation_scale), 2),
            "ui_refresh_mode": self._display_sync.mode(),
            "window_width": self.width(),
            "window_height": self.height(),
            "maximized": self.isMaximized(),
        }

    def apply_layout_state(self, state: dict, save: bool = True):
        show_batch = bool(state.get("show_batch", True))
        show_preview = bool(state.get("show_preview", True))
        show_editor = bool(state.get("show_editor", True))
        if not (show_batch or show_preview or show_editor):
            show_batch = True

        self.batch_table.setVisible(show_batch)
        self.intro_preview.setVisible(show_preview)
        self.row_editor.setVisible(show_editor)
        self.right_v_split.setVisible(show_preview or show_editor)

        left_pct = max(22, min(75, int(state.get("left_pct", 46))))
        preview_pct = max(22, min(75, int(state.get("preview_pct", 46))))
        self._saved_log_height = max(80, min(340, int(state.get("log_height", 135))))

        self.h_split.setStretchFactor(0, left_pct)
        self.h_split.setStretchFactor(1, 100 - left_pct)
        h_total = self.h_split.width() if (self.isVisible() and self.h_split.width() > 100) else max(600, self.width() - 24)
        left_px = int(round(h_total * left_pct / 100.0))
        self.h_split.setSizes([left_px, max(200, h_total - left_px)])

        self.right_v_split.setStretchFactor(0, preview_pct)
        self.right_v_split.setStretchFactor(1, 100 - preview_pct)
        v_total = self.right_v_split.height() if (self.isVisible() and self.right_v_split.height() > 100) else max(400, self.height() - 180)
        prev_px = int(round(v_total * preview_pct / 100.0))
        self.right_v_split.setSizes([prev_px, max(180, v_total - prev_px)])

        if "show_log" in state:
            self.progress_panel.toggle_log_btn.setChecked(bool(state["show_log"]))
        if "graphics_profile" in state:
            self._has_saved_graphics_profile = True
            if normalize_graphics_profile(state["graphics_profile"]) != self._graphics_profile:
                self.set_graphics_profile(state["graphics_profile"], save=False, notify=False)
        if "liquid_glass" in state:
            self.set_liquid_glass_enabled(bool(state["liquid_glass"]), save=False)
        if "animation_scale" in state:
            self.set_animation_scale(float(state["animation_scale"]), save=False)
        if "ui_refresh_mode" in state:
            self.set_ui_refresh_mode(state["ui_refresh_mode"], save=False)
        if self.log_dock_card.isVisible():
            mv_total = self.main_v_split.height() if (self.isVisible() and self.main_v_split.height() > 100) else max(300, self.height() - 180)
            lh = max(80, min(int(mv_total * 0.45), self._saved_log_height))
            self.main_v_split.setSizes([max(220, mv_total - lh), lh])

        self._sync_layout_menu_checks()
        if save:
            self._save_ui_layout()

    def _on_window_screen_changed(self, _screen=None):
        """Tự động cập nhật tần số quét UI (30–120Hz) ngay khi kéo ứng dụng sang màn hình khác (vd: 60Hz <-> 120/144Hz)."""
        det_hz = self._display_sync.refresh_detected_screen_hz(self)
        if hasattr(self, "_refresh_mode_actions") and "auto" in self._refresh_mode_actions:
            self._refresh_mode_actions["auto"].setText(f"Tự động theo màn hình ({det_hz} Hz)")

    def showEvent(self, event):
        super().showEvent(event)
        self._on_window_screen_changed()
        if not self._screen_change_connected and self.windowHandle() is not None:
            try:
                self.windowHandle().screenChanged.connect(self._on_window_screen_changed)
                self._screen_change_connected = True
            except Exception:
                pass
        if not self._dwm_applied:
            self._dwm_applied = apply_windows_glass_frame(self, enable_backdrop=self._liquid_glass_enabled)
        if not self._first_show_done:
            self._first_show_done = True
            if self._pending_layout_state:
                st = dict(self._pending_layout_state)
                self._pending_layout_state = None
                self.apply_layout_state(st, save=False)
            if os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen":
                self.setWindowOpacity(0.0)
                self._main_fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
                self._main_fade_anim.setDuration(max(100, int(round(220 * self._animation_scale))))
                self._main_fade_anim.setStartValue(0.0)
                self._main_fade_anim.setEndValue(1.0)
                self._main_fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
                self._main_fade_anim.start()

    def set_liquid_glass_enabled(self, enabled: bool, save: bool = True):
        self._liquid_glass_enabled = bool(enabled)
        if hasattr(self, "glass_backdrop"):
            self.glass_backdrop.set_glass_enabled(self._liquid_glass_enabled)
        if hasattr(self, "glass_controller"):
            self.glass_controller.set_enabled(self._liquid_glass_enabled)
        for dlg in (self._effects_lib_dialog, self._audio_lib_dialog, self._icon_lib_dialog):
            if dlg is not None:
                dlg.set_glass_mode(self._liquid_glass_enabled)
        if hasattr(self, "act_liquid_glass"):
            self.act_liquid_glass.blockSignals(True)
            self.act_liquid_glass.setChecked(self._liquid_glass_enabled)
            self.act_liquid_glass.blockSignals(False)
        if save:
            self._save_ui_layout()
            if hasattr(self, "toast"):
                self.toast.show_message(
                    "Đã bật hiệu ứng Kính Lỏng macOS Tahoe (Liquid Glass)"
                    if self._liquid_glass_enabled
                    else "Đã chuyển sang chế độ tối giản (Hiệu năng cao)",
                    kind="info",
                    duration_ms=1800,
                )

    def apply_layout_preset(self, preset_key: str):
        preset = LAYOUT_PRESETS.get(preset_key)
        if not preset:
            return
        self.apply_layout_state(preset, save=True)
        self.logger.log(f"Đã áp dụng bố cục cửa sổ: {preset['label']}")

    def open_layout_customizer(self):
        dlg = LayoutCustomizerDialog(
            current_state=self.get_layout_state(),
            on_apply=lambda st: self.apply_layout_state(st, save=True),
            parent=self,
        )
        dlg.exec()

    def _restore_ui_layout_or_fit_screen(self):
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        # Nếu chạy offscreen (màn hình ảo nhỏ hơn 1000px), không ép cắt dưới mức hợp lý
        max_w = (avail.width() - 24) if (avail is not None and avail.width() >= 1024) else 1480
        max_h = (avail.height() - 40) if (avail is not None and avail.height() >= 700) else 880

        saved = self.settings_mgr.load_ui_layout()
        cur_fp = get_machine_fingerprint()
        saved_fp = str((saved or {}).get("machine_fingerprint", "") or "")
        same_machine = bool(saved and (not saved_fp or saved_fp == cur_fp))

        if saved and same_machine:
            w = max(960, min(max_w, int(saved.get("window_width", min(1460, max_w)))))
            h = max(640, min(max_h, int(saved.get("window_height", min(880, max_h)))))
            self.resize(w, h)
            if avail is not None and avail.width() >= 1024:
                self.move(
                    avail.x() + max(0, (avail.width() - w) // 2),
                    avail.y() + max(0, (avail.height() - h) // 2),
                )
            self._pending_layout_state = dict(saved)
            self.apply_layout_state(saved, save=False)
        elif saved:
            # Ứng dụng vừa được chuyển sang thiết bị Desktop khác: giữ tỷ lệ chia ô,
            # nhưng TỰ ĐỘNG căn lại kích thước màn hình + tự dò lại Cấu hình Đồ họa & Hz tối ưu cho máy mới!
            w = max(960, min(1480, max_w))
            h = max(640, min(880, max_h))
            self.resize(w, h)
            if avail is not None and avail.width() >= 1024:
                self.move(
                    avail.x() + max(0, (avail.width() - w) // 2),
                    avail.y() + max(0, (avail.height() - h) // 2),
                )
            migrated = {
                k: saved[k]
                for k in ("left_pct", "preview_pct", "log_height", "show_batch", "show_preview", "show_editor", "show_log")
                if k in saved
            }
            self._has_saved_graphics_profile = False
            self._pending_layout_state = dict(migrated)
            self.apply_layout_state(migrated, save=False)
        else:
            w = max(960, min(1480, max_w))
            h = max(640, min(880, max_h))
            self.resize(w, h)
            if avail is not None and avail.width() >= 1024:
                self.move(
                    avail.x() + max(0, (avail.width() - w) // 2),
                    avail.y() + max(0, (avail.height() - h) // 2),
                )
            preset_key = "compact_laptop" if w < 1340 else "balanced"
            self._pending_layout_state = dict(LAYOUT_PRESETS[preset_key])
            self.apply_layout_state(LAYOUT_PRESETS[preset_key], save=False)

    def _save_ui_layout(self):
        self.settings_mgr.save_ui_layout(self.get_layout_state())

    def changeEvent(self, event):
        """Tự động tạm dừng hoạt ảnh nền khi cửa sổ bị thu nhỏ (0% CPU/GPU lúc thu nhỏ)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "glass_backdrop"):
            if self.isMinimized():
                self.glass_backdrop.pause_animation()
            elif self._liquid_glass_enabled:
                self.glass_backdrop.resume_animation()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "toast") and self.toast is not None:
            self.toast.reposition()

    def dragEnterEvent(self, event: QDragEnterEvent):
        """Hỗ trợ kéo thả trực tiếp file Video Motion/Intro hoặc Âm thanh từ Windows Explorer vào ứng dụng."""
        md = event.mimeData()
        if md is not None and md.hasUrls():
            for url in md.urls():
                if url.isLocalFile():
                    ext = Path(url.toLocalFile()).suffix.lower()
                    if ext in _VIDEO_DROP_EXTS or ext in _AUDIO_DROP_EXTS:
                        event.acceptProposedAction()
                        return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent):
        md = event.mimeData()
        if md is None or not md.hasUrls():
            return super().dropEvent(event)
        video_files: List[str] = []
        audio_files: List[str] = []
        for url in md.urls():
            if not url.isLocalFile():
                continue
            p = Path(url.toLocalFile())
            if not p.is_file():
                continue
            ext = p.suffix.lower()
            if ext in _VIDEO_DROP_EXTS:
                video_files.append(str(p))
            elif ext in _AUDIO_DROP_EXTS:
                audio_files.append(str(p))

        handled = False
        if video_files:
            if self._active_workspace_tab == "motion":
                self.assign_motion_videos_by_stt(video_files, silent=True)
                self.toast.show_message(
                    f"Đã kéo thả & gán {len(video_files)} video Motion theo STT!",
                    kind="success",
                    duration_ms=2600,
                )
            else:
                self.assign_intro_videos_by_stt(video_files, silent=True)
                self.toast.show_message(
                    f"Đã kéo thả & gán {len(video_files)} video mờ đáy Intro theo STT!",
                    kind="success",
                    duration_ms=2600,
                )
            handled = True

        if audio_files:
            added = 0
            for af in audio_files:
                try:
                    self.library.add_file(Path(af), "rain")
                    added += 1
                except Exception:
                    pass
            if added > 0:
                self.row_editor.refresh_library_choices()
                if self._audio_lib_dialog is not None and hasattr(self, "_audio_lib_dialog_widget"):
                    self._audio_lib_dialog_widget.refresh_table()
                self.logger.log(f"Đã kéo thả nạp {added} file âm thanh vào Kho Âm Thanh (Mưa).")
                self.toast.show_message(
                    f"Đã kéo thả nạp {added} file âm thanh vào Kho Âm Thanh!",
                    kind="success",
                    duration_ms=2600,
                )
                handled = True

        if handled:
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def _toggle_workspace_tab(self):
        nxt = "black_screen" if self._active_workspace_tab == "motion" else "motion"
        self.switch_workspace_tab(nxt, notify=True)

    def _quick_add_motion_videos_shortcut(self):
        if self._active_workspace_tab != "motion":
            self.switch_workspace_tab("motion", notify=False)
        self._browse_batch_motion_videos()

    def _setup_shortcuts(self):
        """Đăng ký bộ phím tắt sản xuất video tốc độ cao & điều khiển đa nhiệm cho 2T Rainsound."""
        bindings = [
            ("Ctrl+S", self._on_quick_save_shortcut),
            ("Ctrl+1", self._toggle_audio_library_dialog),
            ("Ctrl+2", self._toggle_icon_library_dialog),
            ("Alt+1", lambda: self.switch_workspace_tab("black_screen", notify=True)),
            ("Alt+2", lambda: self.switch_workspace_tab("motion", notify=True)),
            ("Ctrl+Tab", self._toggle_workspace_tab),
            ("Ctrl+M", self._quick_add_motion_videos_shortcut),
            ("Ctrl+L", self.open_layout_customizer),
            ("Ctrl+0", self.reset_pane_zoom),
            ("Ctrl+Return", self._on_start_batch),
            ("Ctrl+Enter", self._on_start_batch),
            ("F9", self._on_start_batch),
            ("Ctrl+Shift+T", lambda: self._on_test_render_selected_row(15.0)),
            ("F6", lambda: self._on_test_render_selected_row(15.0)),
            ("Ctrl+T", self._on_capture_single_thumbnail),
            ("Ctrl+Shift+D", self._copy_active_row_to_checked_rows),
            ("Ctrl+K", self._on_validate_batch_clicked),
            ("Ctrl+O", self._on_open_output_folder),
            ("Ctrl+J", lambda: self.progress_panel.toggle_log_btn.toggle()),
            ("F5", self._on_refresh_queue),
            ("Alt+Up", lambda: self._navigate_batch_row(-1)),
            ("Alt+Down", lambda: self._navigate_batch_row(1)),
            ("F1", self.open_shortcuts_guide),
        ]
        for seq, handler in bindings:
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(handler)
            self._shortcuts.append(sc)

    def _resolve_pane_for_widget(self, obj) -> Optional[str]:
        """Xác định widget đang được trỏ chuột thuộc ô bố cục nào trong 4 ô chính."""
        w = obj if isinstance(obj, QWidget) else None
        while w is not None:
            if w is self.batch_table:
                return "batch"
            if w is self.intro_preview:
                return "preview"
            if w is self.row_editor:
                return "editor"
            if w is self.log_dock_card:
                return "log"
            if w is self:
                return None
            w = w.parentWidget()
        return None

    def eventFilter(self, obj, event):
        etype = event.type()
        # 1. Ctrl + Lăn chuột trên bất kỳ ô cửa sổ nào -> Zoom In / Zoom Out ô đó ngay lập tức
        if etype == QEvent.Type.Wheel and (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            pane = self._resolve_pane_for_widget(obj)
            if pane is not None:
                dy = event.angleDelta().y()
                if dy != 0:
                    step = 1 if dy > 0 else -1
                    self.zoom_pane(pane, step)
                    event.accept()
                    return True

        # 2. Phím Esc / Enter khi thanh xác nhận xuất đang mở -> Enter xác nhận xuất luôn, Esc hủy nhanh!
        if etype == QEvent.Type.KeyPress and hasattr(self, "export_confirm_bar") and self.export_confirm_bar.isVisible():
            if event.key() == Qt.Key.Key_Escape:
                self._hide_export_confirm_bar()
                event.accept()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
                if isinstance(obj, QWidget) and obj.window() is self and self.confirm_export_yes_btn.isEnabled():
                    self._confirm_and_launch_batch()
                    event.accept()
                    return True

        # 3. Phím Space (khi không đang gõ trong ô nhập chữ/số) -> Phát / Dừng mô phỏng 16:9
        if etype == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space and not event.modifiers():
            if isinstance(obj, QWidget) and obj.window() is self:
                if not isinstance(obj, (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox, QComboBox, QPushButton, QCheckBox)):
                    self.intro_preview.toggle_playback()
                    event.accept()
                    return True

        return super().eventFilter(obj, event)

    def zoom_pane(self, pane: str, direction: int = 1):
        """Zoom In (direction > 0) hoặc Zoom Out (direction < 0) trực tiếp từng bố cục ô cửa sổ bằng Ctrl + Lăn chuột."""
        state = self.get_layout_state()
        step_dir = 1 if direction > 0 else -1
        action_vn = "Phóng to" if step_dir > 0 else "Thu nhỏ"

        if pane == "batch":
            new_left = max(22, min(75, int(state["left_pct"]) + step_dir * 5))
            state["left_pct"] = new_left
            self.apply_layout_state(state, save=False)
            self._layout_save_timer.start()
            self.toast.show_message(
                f"{action_vn} Ô Danh sách Lô: {new_left}%  •  Ctrl+0 đặt lại",
                kind="info",
                duration_ms=1400,
            )
        elif pane == "preview":
            new_left = max(22, min(75, int(state["left_pct"]) - step_dir * 4))
            new_prev = max(22, min(75, int(state["preview_pct"]) + step_dir * 5))
            state["left_pct"] = new_left
            state["preview_pct"] = new_prev
            self.apply_layout_state(state, save=False)
            self._layout_save_timer.start()
            self.toast.show_message(
                f"{action_vn} Ô Màn hình 16:9: Rộng {100 - new_left}% • Cao {new_prev}%  •  Ctrl+0 đặt lại",
                kind="info",
                duration_ms=1400,
            )
        elif pane == "editor":
            new_left = max(22, min(75, int(state["left_pct"]) - step_dir * 4))
            new_prev = max(22, min(75, int(state["preview_pct"]) - step_dir * 5))
            state["left_pct"] = new_left
            state["preview_pct"] = new_prev
            self.apply_layout_state(state, save=False)
            self._layout_save_timer.start()
            self.toast.show_message(
                f"{action_vn} Ô Cấu hình Chi tiết: Rộng {100 - new_left}% • Cao {100 - new_prev}%  •  Ctrl+0 đặt lại",
                kind="info",
                duration_ms=1400,
            )
        elif pane == "log" and self.log_dock_card.isVisible():
            new_lh = max(80, min(340, int(state["log_height"]) + step_dir * 32))
            state["log_height"] = new_lh
            self.apply_layout_state(state, save=False)
            self._layout_save_timer.start()
            self.toast.show_message(
                f"{action_vn} Ô Nhật ký hệ thống: {new_lh}px  •  Ctrl+0 đặt lại",
                kind="info",
                duration_ms=1400,
            )

    def reset_pane_zoom(self):
        self.apply_layout_preset("balanced")
        self.toast.show_message("Đã đặt lại tỷ lệ các ô về bố cục Cân bằng (Ctrl+0)", kind="success", duration_ms=1700)

    def open_shortcuts_guide(self):
        dlg = ShortcutsGuideDialog(parent=self, glass_enabled=self._liquid_glass_enabled)
        dlg.exec()

    def _navigate_batch_row(self, delta: int):
        if not self.rows:
            return
        cur = self.batch_table.current_row_index()
        if cur < 0:
            cur = 0
        nxt = max(0, min(len(self.rows) - 1, cur + delta))
        if nxt != cur:
            self.batch_table._set_active_row(nxt)

    def _toggle_audio_library_dialog(self):
        if self._audio_lib_dialog is not None and self._audio_lib_dialog.isVisible():
            self._audio_lib_dialog.close_animated()
            self._sync_multitask_buttons()
        else:
            self._open_audio_library_dialog()

    def _toggle_icon_library_dialog(self):
        if self._icon_lib_dialog is not None and self._icon_lib_dialog.isVisible():
            self._icon_lib_dialog.close_animated()
            self._sync_multitask_buttons()
        else:
            self._open_icon_library_dialog()

    def _on_quick_save_shortcut(self):
        self._save_active_batch()
        self.settings_mgr.save_global_settings(self.settings)
        self._save_ui_layout()
        tab_lbl = "MOTION" if self._active_workspace_tab == "motion" else "BLACK SCREEN"
        self.toast.show_message(f"Đã lưu toàn bộ cấu hình lô {tab_lbl} (Ctrl+S)", kind="success")

    def _open_effects_library_dialog(self, initial_tab: str = "audio"):
        """Mở cửa sổ Kho Hiệu Ứng hợp nhất (gộp Kho Âm Thanh & Kho Icon trong 1 trung tâm đa nhiệm Kính Lỏng)."""
        if self._effects_lib_dialog is None:
            hub = EffectsHubWidget(self.base_dir, self.library)
            hub.audio_widget.library_changed.connect(self.row_editor.refresh_library_choices)
            hub.audio_widget.asset_renamed.connect(self._on_library_asset_renamed)
            hub.icon_widget.icons_changed.connect(self._on_icon_library_changed)
            hub.icon_widget.icon_applied.connect(self._on_icon_applied_from_library)
            dlg = LiquidGlassToolWindow(
                title="Kho Hiệu Ứng — Kho Âm Thanh & Kho Icon Đa Nhiệm",
                icon_name="mdi6.auto-fix",
                content_widget=hub,
                parent=self,
                default_opacity=0.96,
                glass_enabled=self._liquid_glass_enabled,
            )
            dlg.resize(1020, 620)
            dlg.move(self.x() + 56, self.y() + 64)
            dlg.visibility_changed.connect(self._sync_multitask_buttons)
            self._effects_lib_dialog = dlg
            self._effects_hub_widget = hub
        else:
            if self._effects_hub_widget is not None:
                self._effects_hub_widget.audio_widget.refresh_table()
                self._effects_hub_widget.icon_widget.refresh_grid()
        if self._effects_hub_widget is not None:
            self._effects_hub_widget.switch_tab(initial_tab)
        self._effects_lib_dialog.set_glass_mode(
            self._liquid_glass_enabled,
            intensity=self.glass_backdrop._intensity,
            refraction_enabled=self.glass_controller._enabled,
            buffer_resolution=(self.glass_backdrop._buf_w, self.glass_backdrop._buf_h),
        )
        self._effects_lib_dialog.set_animation_scale(self._animation_scale)
        self._effects_lib_dialog.show_animated()
        self._sync_multitask_buttons()

    def _open_audio_library_dialog(self):
        """Mở cửa sổ Kho Âm Thanh Kính Lỏng đa nhiệm (hỗ trợ Ghim nổi, chỉnh độ trong kính & đồng bộ trực tiếp)."""
        if self._audio_lib_dialog is None:
            w = AudioLibraryWidget(self.library)
            w.library_changed.connect(self.row_editor.refresh_library_choices)
            w.asset_renamed.connect(self._on_library_asset_renamed)
            dlg = LiquidGlassToolWindow(
                title="Quản Lý Kho File Âm Thanh Mưa / Sấm Của Bạn",
                icon_name="mdi6.music-box-multiple-outline",
                content_widget=w,
                parent=self,
                default_opacity=0.96,
                glass_enabled=self._liquid_glass_enabled,
            )
            dlg.resize(1000, 600)
            dlg.move(self.x() + 48, self.y() + 68)
            dlg.visibility_changed.connect(self._sync_multitask_buttons)
            self._audio_lib_dialog = dlg
            self._audio_lib_dialog_widget = w
        else:
            self._audio_lib_dialog_widget.refresh_table()
        self._audio_lib_dialog.set_glass_mode(
            self._liquid_glass_enabled,
            intensity=self.glass_backdrop._intensity,
            refraction_enabled=self.glass_controller._enabled,
            buffer_resolution=(self.glass_backdrop._buf_w, self.glass_backdrop._buf_h),
        )
        self._audio_lib_dialog.set_animation_scale(self._animation_scale)
        self._audio_lib_dialog.show_animated()
        self._sync_multitask_buttons()

    def _open_icon_library_dialog(self):
        """Mở cửa sổ Kho Icon Kính Lỏng đa nhiệm (Bộ Icon + Tách nền tự động, Ghim nổi & đồng bộ trực tiếp)."""
        if self._icon_lib_dialog is None:
            w = IconLibraryWidget(self.base_dir)
            w.icons_changed.connect(self._on_icon_library_changed)
            w.icon_applied.connect(self._on_icon_applied_from_library)
            dlg = LiquidGlassToolWindow(
                title="Kho Icon & Trình Tách Nền Tự Động",
                icon_name="mdi6.weather-partly-rainy",
                content_widget=w,
                parent=self,
                default_opacity=0.96,
                glass_enabled=self._liquid_glass_enabled,
            )
            dlg.resize(880, 600)
            dlg.move(self.x() + 92, self.y() + 92)
            dlg.visibility_changed.connect(self._sync_multitask_buttons)
            self._icon_lib_dialog = dlg
            self._icon_lib_widget = w
        else:
            self._icon_lib_widget.refresh_grid()
        self._icon_lib_dialog.set_glass_mode(
            self._liquid_glass_enabled,
            intensity=self.glass_backdrop._intensity,
            refraction_enabled=self.glass_controller._enabled,
            buffer_resolution=(self.glass_backdrop._buf_w, self.glass_backdrop._buf_h),
        )
        self._icon_lib_dialog.set_animation_scale(self._animation_scale)
        self._icon_lib_dialog.show_animated()
        self._sync_multitask_buttons()

    def _sync_multitask_buttons(self, *_args):
        effects_open = bool(self._effects_lib_dialog is not None and self._effects_lib_dialog.isVisible())
        audio_open = bool(self._audio_lib_dialog is not None and self._audio_lib_dialog.isVisible())
        icon_open = bool(self._icon_lib_dialog is not None and self._icon_lib_dialog.isVisible())
        any_effects = effects_open or audio_open or icon_open
        log_open = bool(hasattr(self, "log_dock_card") and self.log_dock_card.isVisible())
        if hasattr(self, "effects_lib_btn"):
            self.effects_lib_btn.blockSignals(True)
            self.effects_lib_btn.setChecked(any_effects)
            self.effects_lib_btn.blockSignals(False)
        if hasattr(self, "rail_effects_btn"):
            self.rail_effects_btn.blockSignals(True)
            self.rail_effects_btn.setChecked(any_effects)
            self.rail_effects_btn.blockSignals(False)
        self.audio_lib_btn.blockSignals(True)
        self.audio_lib_btn.setChecked(audio_open)
        self.audio_lib_btn.blockSignals(False)
        self.icon_lib_btn.blockSignals(True)
        self.icon_lib_btn.setChecked(icon_open)
        self.icon_lib_btn.blockSignals(False)
        if hasattr(self, "rail_log_btn"):
            self.rail_log_btn.blockSignals(True)
            self.rail_log_btn.setChecked(log_open)
            self.rail_log_btn.blockSignals(False)

    @Slot()
    def _on_icon_library_changed(self):
        self.row_editor.refresh_icon_choices()
        self.intro_preview.refresh_preview()

    @Slot(str, str)
    def _on_icon_applied_from_library(self, side: str, filename: str):
        idx = self.batch_table.current_row_index()
        if not (0 <= idx < len(self.rows)):
            return
        row = self.rows[idx]
        if side in ("left", "both"):
            row.left_rain_icon = filename
        if side in ("right", "both"):
            row.right_rain_icon = filename
        self.row_editor.refresh_icon_choices()
        self.intro_preview.sync_from_row_and_refresh()
        self.batch_table.refresh_single_row(idx)
        self.settings_mgr.save_last_batch(self.rows)
        side_vn = {"left": "Icon Trái", "right": "Icon Phải", "both": "cả 2 bên"}.get(side, side)
        self.toast.show_message(
            f"Đã gán '{filename}' vào {side_vn} của Video #{row.row_id:02d}",
            kind="success",
        )

    @Slot(str, str)
    def _on_library_asset_renamed(self, old_path: str, new_path: str):
        try:
            old_norm = os.path.normcase(str(Path(old_path).resolve()))
        except Exception:
            old_norm = os.path.normcase(str(old_path))

        changed_indices = []
        for idx, row in enumerate(self.rows):
            row_changed = False
            for cat, apath in list(row.locked_assets.items()):
                if not apath:
                    continue
                try:
                    cur_norm = os.path.normcase(str(Path(apath).resolve()))
                except Exception:
                    cur_norm = os.path.normcase(str(apath))
                if cur_norm == old_norm:
                    row.locked_assets[cat] = new_path
                    row_changed = True
            if row_changed:
                changed_indices.append(idx)

        for idx in changed_indices:
            self.batch_table.refresh_single_row(idx)

        if changed_indices:
            self.settings_mgr.save_last_batch(self.rows)

        self.row_editor.refresh_library_choices()
        self.logger.log(
            f"Đã đổi tên file âm thanh: '{Path(old_path).name}' -> '{Path(new_path).name}'"
            + (f" (cập nhật {len(changed_indices)} dòng trong lô)." if changed_indices else ".")
        )

    def _apply_hardware_profile_to_ui(self, profile: dict):
        self.gpu_profile = profile or {}
        info = self.gpu_profile.get("encoder_info") or {}
        gpu_info = self.gpu_profile.get("gpu_info") or {}
        badge_text, tip_text = format_gpu_header_badge(self.gpu_profile)
        self.enc_status_lbl.setText(badge_text)
        self.enc_status_lbl.setToolTip(tip_text)
        if self._hw_monitor_thread is not None:
            all_gpus = gpu_info.get("all_gpus") or []
            extra_names = [g.get("short_name", "") for g in all_gpus if g.get("short_name")]
            self._hw_monitor_thread.set_extra_gpu_names(extra_names)

        # Cập nhật nhãn động của mục 'Đa GPU (Tối đa)' theo đúng số luồng GPU thực tế trên máy này
        workers = resolve_multi_gpu_workers(info, gpu_info, max_throughput=True)
        idx_multi = self.enc_combo.findData("multi_gpu")
        if idx_multi >= 0:
            if len(workers) >= 2 and (info.get("hardware_encoders") or info.get("hevc_nvenc_available")):
                self.enc_combo.setItemText(idx_multi, f"Đa GPU ({len(workers)} luồng)")
            else:
                self.enc_combo.setItemText(idx_multi, "Đa GPU (Tối đa)")
        if hasattr(self, "storage_mode_combo"):
            try:
                st_mode = self.storage_mode_combo.currentData() or getattr(self.settings, "storage_mode", "auto_boost")
                self.storage_mode_combo.setToolTip(format_storage_tooltip(self.base_dir, st_mode))
            except Exception:
                pass

        preferred = info.get("recommended_encoder") or (
            "multi_gpu"
            if (info.get("hardware_encoders") or info.get("hevc_nvenc_available") or info.get("hevc_amf_available") or info.get("hevc_qsv_available"))
            else "libx265"
        )
        if info.get("hardware_encoders") or info.get("hevc_nvenc_available") or info.get("hevc_amf_available") or info.get("hevc_qsv_available") or info.get("libx265_available"):
            self.enc_status_lbl.setStyleSheet("")
            self.settings.encoder = preferred
            idx_e = self.enc_combo.findData(preferred)
            if idx_e >= 0:
                self.enc_combo.blockSignals(True)
                self.enc_combo.setCurrentIndex(idx_e)
                self.enc_combo.blockSignals(False)
        else:
            self.enc_status_lbl.setStyleSheet("color: #F87171; font-weight: bold;")
        if not self._has_saved_graphics_profile and os.environ.get("2T_SAFE_MODE") != "1":
            rec_gfx = detect_recommended_graphics_profile(
                self.gpu_profile, self._display_sync.detected_screen_hz()
            )
            self.set_graphics_profile(rec_gfx, save=False, notify=False)
        self._update_estimated_batch_size()

    def _detect_encoders_and_sync_ui(self, async_probe: bool = False, force_refresh: bool = False):
        # 1. Nạp tức thì từ cache GPU/NVENC (0ms) giúp khởi chạy cực nhanh không đứng giao diện
        cached = None if force_refresh else load_cached_hardware_profile(self.base_dir)
        if cached is not None:
            self._apply_hardware_profile_to_ui(cached)
            if not async_probe:
                return

        if async_probe:
            if cached is None:
                self.enc_status_lbl.setText("Đang nhận GPU...")
            if self._hw_probe_thread is not None and self._hw_probe_thread.isRunning():
                return
            self._hw_probe_thread = AsyncHardwareProbeThread(
                self.base_dir, force_refresh=force_refresh, parent=self
            )
            self._hw_probe_thread.probe_ready.connect(self._apply_hardware_profile_to_ui)
            self._hw_probe_thread.start()
            return

        info = EncoderDetector.detect(force_refresh=force_refresh)
        self._apply_hardware_profile_to_ui({"gpu_info": self.gpu_profile.get("gpu_info", {}), "encoder_info": info})

    def _sync_global_settings_from_ui(self):
        self.settings.output_folder = self.out_folder_edit.text().strip() or "output"
        self.settings.resolution = self.res_combo.currentData() or "1920x1080"
        self.settings.fps = int(self.fps_combo.currentData() or 24)
        self.settings.encoder = self.enc_combo.currentData() or "libx265"
        if hasattr(self, "storage_mode_combo"):
            self.settings.storage_mode = self.storage_mode_combo.currentData() or "auto_boost"
            try:
                self.storage_mode_combo.setToolTip(format_storage_tooltip(self.base_dir, self.settings.storage_mode))
            except Exception:
                pass
        if hasattr(self, "auto_thumb_chk"):
            self.settings.auto_capture_thumbnail = self.auto_thumb_chk.isChecked()
        self.settings_mgr.save_global_settings(self.settings)
        self._update_estimated_batch_size()

    def _update_estimated_batch_size(self):
        enabled = [r for r in self.rows if r.enabled]
        tot_hours = sum(r.total_duration_seconds / 3600.0 for r in enabled)
        base_mb_per_hr = 520.0 if self.settings.resolution == "3840x2160" else (340.0 if self.settings.resolution == "2560x1440" else 190.0)
        tot_mb = 0.0
        for r in enabled:
            dur_s = float(r.total_duration_seconds)
            if str(getattr(r, "rate_control", "vbr")).lower() == "cbr":
                br_k = max(300, int(getattr(r, "video_bitrate_kbps", 3500) or 3500))
                tot_mb += ((br_k + 320.0) * dur_s) / 8192.0
            else:
                mult = 1.35 if str(getattr(r, "video_codec", "h265")).lower() == "h264" else 1.0
                tot_mb += (dur_s / 3600.0) * base_mb_per_hr * mult
        est_gb = tot_mb / 1024.0
        self.est_size_lbl.setText(
            f"Đã chọn: {len(enabled)}/{len(self.rows)} video   •   Tổng: {tot_hours:.1f} giờ   •   Dung lượng: ~{est_gb:.1f} GB"
        )
        if hasattr(self, "export_confirm_bar") and self.export_confirm_bar.isVisible():
            self._refresh_export_confirm_bar_text()

    def _browse_output_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Chọn Thư Mục Lưu Video Xuất Ra", str(self.base_dir / self.settings.output_folder)
        )
        if folder:
            self.out_folder_edit.setText(folder)

    def _save_active_batch(self):
        self._batch_save_dirty = False
        if self._batch_save_timer.isActive():
            self._batch_save_timer.stop()
        if self._active_workspace_tab == "motion":
            self._motion_rows = self.rows
            self.settings_mgr.save_last_motion_batch(self.rows)
        else:
            self._black_screen_rows = self.rows
            self.settings_mgr.save_last_batch(self.rows)

    def _schedule_save_active_batch(self):
        """Gom nhóm ghi JSON sau 220ms để gõ chữ/kéo thả không gây khựng ổ cứng trên luồng UI."""
        self._batch_save_dirty = True
        self._batch_save_timer.start()

    def _flush_pending_batch_save(self):
        if self._batch_save_dirty:
            self._save_active_batch()

    def _sync_header_mode_buttons(self, mode: str):
        is_motion = str(mode or "black_screen").strip().lower() == "motion"
        if hasattr(self, "header_mode_black_btn"):
            self.header_mode_black_btn.blockSignals(True)
            self.header_mode_black_btn.setChecked(not is_motion)
            self.header_mode_black_btn.blockSignals(False)
        if hasattr(self, "header_mode_motion_btn"):
            self.header_mode_motion_btn.blockSignals(True)
            self.header_mode_motion_btn.setChecked(is_motion)
            self.header_mode_motion_btn.blockSignals(False)
        if hasattr(self, "header_mode_black_btn") and hasattr(self, "header_mode_motion_btn"):
            self._style_workspace_tab_buttons()

    def switch_workspace_tab(self, mode: str, notify: bool = True):
        """Tách biệt hoàn toàn 2 không gian làm việc: BLACK SCREEN (last_batch.json) vs MOTION (last_motion_batch.json)."""
        norm = "motion" if str(mode or "").strip().lower() == "motion" else "black_screen"
        if self.active_worker and self.active_worker.isRunning():
            self._sync_header_mode_buttons(self._active_workspace_tab)
            self.toast.show_message("Đang xuất video — vui lòng chờ hoàn tất trước khi đổi tab!", kind="info", duration_ms=2000)
            return

        prev_tab = self._active_workspace_tab
        self._flush_pending_batch_save()
        self._tab_active_row_idx[prev_tab] = max(0, self.batch_table.current_row_index())
        if prev_tab == "motion":
            self._motion_rows = self.rows
        else:
            self._black_screen_rows = self.rows

        self.intro_preview.stop_playback()
        self.audio_player.stop()

        self._active_workspace_tab = norm
        if norm == "motion":
            if not self._motion_rows:
                self._motion_rows = create_default_motion_rows(10)
            for r in self._motion_rows:
                r.studio_mode = "motion"
                r.intro_enabled = False
            self.rows = self._motion_rows
        else:
            if not self._black_screen_rows:
                self._black_screen_rows = create_default_30_rows()
            for r in self._black_screen_rows:
                r.studio_mode = "black_screen"
            self.rows = self._black_screen_rows

        self._sync_header_mode_buttons(norm)
        self.batch_table.set_studio_tab(norm)
        self.batch_table.set_rows(self.rows)
        if hasattr(self, "reset_30_btn"):
            self.reset_30_btn.setText(" 10 Mẫu Motion" if norm == "motion" else " 30 Mẫu")

        if self.rows:
            target_idx = max(0, min(len(self.rows) - 1, int(self._tab_active_row_idx.get(norm, 0))))
            self.batch_table._set_active_row(target_idx)
        else:
            self.row_editor.set_empty_state(True)

        self._update_estimated_batch_size()
        if notify and hasattr(self, "toast"):
            if norm == "motion":
                self.toast.show_message(
                    "Đã mở tab MOTION — Nạp video (tới ~100MB+) từ ổ cứng, ghép lặp 1g–15g & Sound Effect",
                    kind="success",
                    duration_ms=2200,
                )
            else:
                self.toast.show_message(
                    "Đã mở tab BLACK SCREEN — Giữ nguyên đầy đủ Intro, Đếm ngược, Tiêu đề & Icon",
                    kind="info",
                    duration_ms=1800,
                )

    def _switch_studio_mode_from_header(self, mode: str):
        self.switch_workspace_tab(mode, notify=True)

    @Slot(str)
    def _on_studio_mode_changed(self, mode: str):
        if mode != self._active_workspace_tab:
            self.switch_workspace_tab(mode, notify=True)
        else:
            self._sync_header_mode_buttons(mode)

    def _apply_pending_preview_row(self):
        row = self._pending_preview_row
        self._pending_preview_row = None
        if row is not None:
            self.intro_preview.set_row(row)

    @Slot(int)
    def _on_row_selected(self, idx: int):
        if 0 <= idx < len(self.rows):
            r = self.rows[idx]
            self.row_editor.load_row(r)
            self._pending_preview_row = r
            self._preview_switch_timer.start()
            self._sync_header_mode_buttons(self._active_workspace_tab)
        else:
            self._preview_switch_timer.stop()
            self._pending_preview_row = None
            self.intro_preview.stop_playback()
            self.row_editor.set_empty_state(True)

    @Slot()
    def _on_active_row_edited(self):
        idx = self.batch_table.current_row_index()
        if 0 <= idx < len(self.rows):
            self.batch_table.refresh_single_row(idx)
            self.intro_preview.sync_from_row_and_refresh()
            self._schedule_save_active_batch()
            self._update_estimated_batch_size()

    @Slot()
    def _on_preview_style_changed(self):
        idx = self.batch_table.current_row_index()
        if 0 <= idx < len(self.rows):
            self.row_editor.sync_style_fields_from_row()
            self.batch_table.refresh_single_row(idx)
            self._schedule_save_active_batch()
            self._update_estimated_batch_size()

    @Slot()
    def _on_rows_modified(self):
        self._schedule_save_active_batch()
        self._style_workspace_tab_buttons()
        self._update_estimated_batch_size()

    @Slot(int)
    def _on_preview_batch_row_audio(self, idx: int):
        if not (0 <= idx < len(self.rows)):
            return
        row = self.rows[idx]
        self.intro_preview.stop_playback()
        label = f"STT #{row.row_id:02d} ({row.output_filename})"
        self.toast.show_message(f"Đang nạp âm thanh nghe thử {label}...", kind="info", duration_ms=1600)
        self.audio_player.play_row(row, duration_sec=6.0, loop=False, label=label)

    @Slot(str)
    def _on_row_detail_reset_completed(self, msg: str):
        self.intro_preview.sync_from_row_and_refresh()
        self._flush_pending_batch_save()
        self.logger.log(msg)
        if hasattr(self, "toast"):
            self.toast.show_message(msg, kind="success", duration_ms=2200)

    @Slot(str)
    def _on_async_audio_started(self, label: str):
        self.row_editor.set_audio_preview_playing(True)
        self.logger.log(f"Đang nghe thử âm thanh {label}.")
        self.toast.show_message(f"Đang nghe thử: {label} (Click phải → Dừng nghe)", kind="info", duration_ms=2600)

    @Slot()
    def _on_async_audio_stopped(self):
        self.row_editor.set_audio_preview_playing(False)

    @Slot(str)
    def _on_async_audio_error(self, err: str):
        self.row_editor.set_audio_preview_playing(False)
        QMessageBox.warning(self, "Không thể nghe thử âm thanh", err)

    @Slot()
    def _on_stop_audio_preview(self):
        self.intro_preview.stop_playback()
        self.audio_player.stop()
        self.row_editor.set_audio_preview_playing(False)
        self.toast.show_message("Đã dừng nghe thử âm thanh", kind="info", duration_ms=1200)

    def _copy_active_row_to_checked_rows(self):
        idx = self.batch_table.current_row_index()
        if not (0 <= idx < len(self.rows)):
            return
        src = self.rows[idx]
        count = 0
        for i, target in enumerate(self.rows):
            if i != idx and target.enabled:
                target.studio_mode = src.studio_mode
                target.motion_video_path = src.motion_video_path
                target.motion_video_fit = src.motion_video_fit
                target.motion_loop_video = src.motion_loop_video
                target.motion_mute_source_audio = src.motion_mute_source_audio
                target.video_codec = src.video_codec
                target.rate_control = src.rate_control
                target.video_bitrate_kbps = src.video_bitrate_kbps
                target.visual_mode = src.visual_mode
                target.intro_enabled = src.intro_enabled
                target.intro_video_path = src.intro_video_path
                target.intro_video_fit = src.intro_video_fit
                target.intro_video_blur = src.intro_video_blur
                target.intro_video_opacity = src.intro_video_opacity
                target.audio_preset = src.audio_preset
                target.rain_base_gain = src.rain_base_gain
                target.droplet_gain = src.droplet_gain
                target.wind_gain = src.wind_gain
                target.thunder_gain = src.thunder_gain
                target.master_gain = src.master_gain
                target.thunder_enabled = src.thunder_enabled
                target.loop_audio = src.loop_audio
                target.countdown_start = src.countdown_start
                target.seconds_per_number = src.seconds_per_number
                target.countdown_style = src.countdown_style
                target.countdown_offset_x = src.countdown_offset_x
                target.countdown_offset_y = src.countdown_offset_y
                target.left_rain_icon = src.left_rain_icon
                target.right_rain_icon = src.right_rain_icon
                target.icon_size = src.icon_size
                target.left_icon_offset_x = src.left_icon_offset_x
                target.left_icon_offset_y = src.left_icon_offset_y
                target.right_icon_offset_x = src.right_icon_offset_x
                target.right_icon_offset_y = src.right_icon_offset_y
                target.font_name = src.font_name
                target.title_font_size = src.title_font_size
                target.subtitle_font_size = src.subtitle_font_size
                target.countdown_font_size = src.countdown_font_size
                target.lower1_font_size = src.lower1_font_size
                target.lower2_font_size = src.lower2_font_size
                target.text_alignment = src.text_alignment
                target.text_margin_x = src.text_margin_x
                target.title_offset_x = src.title_offset_x
                target.title_offset_y = src.title_offset_y
                target.subtitle_offset_x = src.subtitle_offset_x
                target.subtitle_offset_y = src.subtitle_offset_y
                target.lower1_offset_x = src.lower1_offset_x
                target.lower1_offset_y = src.lower1_offset_y
                target.lower2_offset_x = src.lower2_offset_x
                target.lower2_offset_y = src.lower2_offset_y
                target.text_color = src.text_color
                target.title_color = src.title_color
                target.subtitle_color = src.subtitle_color
                target.countdown_color = src.countdown_color
                target.lower1_color = src.lower1_color
                target.lower2_color = src.lower2_color
                target.locked_assets = dict(src.locked_assets)
                count += 1
        self.batch_table.refresh_table()
        self._save_active_batch()
        if src.is_motion_mode:
            mv_lbl = Path(src.motion_video_path).name if src.motion_video_path else "(chưa chọn video)"
            sync_msg = (
                f"Đã đồng bộ Motion 16:9 ('{mv_lbl}', Loop & Âm thanh) "
                f"từ Video #{src.row_id:02d} cho {count} dòng!"
            )
        else:
            sync_msg = (
                f"Đã đồng bộ cấu hình, bộ đếm ngược, icon ({src.icon_size}px) & âm thanh "
                f"từ Video #{src.row_id:02d} cho {count} dòng!"
            )
        self.logger.log(sync_msg)
        if hasattr(self, "toast"):
            self.toast.show_message(sync_msg, kind="success", duration_ms=2800)

    def assign_intro_videos_by_stt(self, video_paths: List[str], silent: bool = False) -> int:
        """
        Gán danh sách nhiều video mờ đáy lần lượt theo thứ tự STT.
        - Nếu có các dòng đang tích chọn ('Chọn'), ưu tiên gán cho các dòng đó theo STT.
        - Nếu không có dòng nào được tích chọn, gán cho toàn bộ danh sách theo STT.
        - Nếu số lượng video < số dòng mục tiêu, lặp vòng đều theo STT để không bỏ trống.
        """
        if not video_paths or not self.rows:
            return 0
        sorted_paths = sorted(
            video_paths,
            key=lambda p: [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", Path(p).name.lower())],
        )
        checked = [r for r in self.rows if r.enabled]
        target_rows = checked if checked else list(self.rows)
        for i, row in enumerate(target_rows):
            row.intro_video_path = sorted_paths[i % len(sorted_paths)]

        self.batch_table.refresh_table()
        curr = self.batch_table.current_row_index()
        if 0 <= curr < len(self.rows):
            self.row_editor.load_row(self.rows[curr])
            self.intro_preview.set_row(self.rows[curr])
        self.settings_mgr.save_last_batch(self.rows)
        self.logger.log(
            f"Đã gán {len(sorted_paths)} video mờ đáy theo thứ tự STT cho {len(target_rows)} dòng."
        )
        if not silent:
            QMessageBox.information(
                self,
                "Đã gán Video mờ đáy theo STT",
                f"Đã gán {len(sorted_paths)} video mờ đáy lần lượt theo thứ tự STT cho {len(target_rows)} dòng.\n"
                f"• Video đầu tiên (STT #{target_rows[0].row_id:02d}): {Path(sorted_paths[0]).name}\n"
                f"• Video cuối (STT #{target_rows[-1].row_id:02d}): {Path(target_rows[-1].intro_video_path).name}",
            )
        return len(target_rows)

    @Slot(list)
    def _on_multi_intro_videos_selected(self, video_paths: List[str]):
        self.assign_intro_videos_by_stt(video_paths, silent=False)

    def _browse_batch_motion_videos(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn 1 hoặc nhiều Video Motion (tới ~100MB+) từ ổ cứng để nạp hàng loạt theo STT",
            self.row_editor._last_video_dir,
            "File Video (*.mp4 *.mov *.mkv *.avi *.webm)",
        )
        if not paths:
            return
        self.row_editor._last_video_dir = str(Path(paths[0]).parent)
        self.assign_motion_videos_by_stt(paths, silent=False)

    def assign_motion_videos_by_stt(self, video_paths: List[str], silent: bool = False) -> int:
        """Gán nhiều video Motion 16:9 (tới ~100MB+) từ ổ cứng lần lượt theo STT (tự thêm dòng nếu chọn nhiều video hơn số dòng hiện tại)."""
        if not video_paths:
            return 0
        sorted_paths = sorted(
            video_paths,
            key=lambda p: [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", Path(p).name.lower())],
        )
        if not self.rows:
            self.rows = create_default_motion_rows(len(sorted_paths))
            if self._active_workspace_tab == "motion":
                self._motion_rows = self.rows
        checked = [r for r in self.rows if r.enabled]
        target_rows = checked if checked else list(self.rows)
        while len(target_rows) < len(sorted_paths):
            nid = len(self.rows) + 1
            extra = VideoRowConfig(
                row_id=nid,
                enabled=True,
                output_filename=f"motion_rain_{nid:02d}.mp4",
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
                random_seed=2000 + nid * 37,
            )
            self.rows.append(extra)
            target_rows.append(extra)

        for i, row in enumerate(target_rows):
            row.studio_mode = "motion"
            row.intro_enabled = False
            row.motion_video_path = sorted_paths[i % len(sorted_paths)]

        self.batch_table.refresh_table()
        curr = self.batch_table.current_row_index()
        if 0 <= curr < len(self.rows):
            self.row_editor.load_row(self.rows[curr])
            self.intro_preview.set_row(self.rows[curr])
            self._sync_header_mode_buttons(self._active_workspace_tab)
        self._save_active_batch()
        self._style_workspace_tab_buttons()
        self.logger.log(
            f"Đã gán {len(sorted_paths)} video Motion 16:9 theo thứ tự STT cho {len(target_rows)} dòng."
        )
        if not silent and hasattr(self, "toast"):
            self.toast.show_message(
                f"Đã nạp {len(sorted_paths)} video Motion theo STT cho {len(target_rows)} dòng "
                f"(#{target_rows[0].row_id:02d} → #{target_rows[-1].row_id:02d})",
                kind="success",
                duration_ms=2800,
            )
        return len(target_rows)

    @Slot(list)
    def _on_multi_motion_videos_selected(self, video_paths: List[str]):
        self.assign_motion_videos_by_stt(video_paths, silent=False)

    def capture_thumbnail_for_row(self, row: VideoRowConfig, output_path: Path) -> Path:
        """Captures the first frame of `row` at current global resolution as a PNG/JPG thumbnail (Black Screen hoặc Motion 16:9)."""
        if row.is_motion_mode:
            return capture_motion_thumbnail(
                row=row,
                width=self.settings.width,
                height=self.settings.height,
                output_path=output_path,
            )
        renderer = IntroRenderer(self.base_dir)
        return renderer.capture_first_frame_thumbnail(
            row=row,
            width=self.settings.width,
            height=self.settings.height,
            output_path=output_path,
        )

    def capture_batch_thumbnails(
        self, target_rows: List[VideoRowConfig], out_dir: Path
    ) -> List[Path]:
        """Captures first-frame thumbnails for every row in `target_rows` into `out_dir`."""
        out_dir.mkdir(parents=True, exist_ok=True)
        renderer = IntroRenderer(self.base_dir)
        saved: List[Path] = []
        for row in target_rows:
            stem = Path(row.output_filename or f"video_{row.row_id:02d}.mp4").stem
            out_path = out_dir / f"{stem}_thumbnail.png"
            if row.is_motion_mode:
                capture_motion_thumbnail(
                    row=row,
                    width=self.settings.width,
                    height=self.settings.height,
                    output_path=out_path,
                )
            else:
                renderer.capture_first_frame_thumbnail(
                    row=row,
                    width=self.settings.width,
                    height=self.settings.height,
                    output_path=out_path,
                )
            saved.append(out_path)
        return saved

    @Slot()
    def _on_capture_single_thumbnail(self):
        idx = self.batch_table.current_row_index()
        if not (0 <= idx < len(self.rows)):
            return
        row = self.rows[idx]
        out_root = Path(self.settings.output_folder)
        if not out_root.is_absolute():
            out_root = self.base_dir / out_root
        thumb_dir = out_root / "thumbnails"
        thumb_dir.mkdir(parents=True, exist_ok=True)
        stem = Path(row.output_filename or f"video_{row.row_id:02d}.mp4").stem
        default_path = thumb_dir / f"{stem}_thumbnail.png"
        save_path, _ = QFileDialog.getSaveFileName(
            self,
            "Lưu ảnh Thumbnail (Khung hình đầu)",
            str(default_path),
            "Ảnh PNG (*.png);;Ảnh JPEG (*.jpg *.jpeg)",
        )
        if not save_path:
            return
        try:
            saved = self.capture_thumbnail_for_row(row, Path(save_path))
            self.logger.log(f"Đã chụp Thumbnail khung hình đầu cho Video #{row.row_id:02d} -> {saved}")
            QMessageBox.information(
                self,
                "Đã chụp Thumbnail thành công",
                f"Đã lưu ảnh Thumbnail ({self.settings.resolution}) tại:\n{saved}",
            )
        except Exception as e:
            QMessageBox.critical(self, "Lỗi chụp Thumbnail", str(e))

    def _on_capture_batch_thumbnails(self):
        if self._thumb_worker is not None and self._thumb_worker.isRunning():
            self.toast.show_message("Đang chụp Thumbnail hàng loạt ở nền...", kind="info", duration_ms=1600)
            return
        targets = [r for r in self.rows if r.enabled]
        if not targets:
            self.toast.show_message(
                "Vui lòng tích chọn ít nhất 1 video để chụp Thumbnail hàng loạt.",
                kind="warning",
                duration_ms=2200,
            )
            return
        out_root = Path(self.settings.output_folder)
        if not out_root.is_absolute():
            out_root = self.base_dir / out_root
        ts_dir = out_root / datetime.now().strftime("thumbnails_%Y%m%d_%H%M%S")
        self.batch_thumb_btn.setEnabled(False)
        self.toast.show_message(
            f"Đang chụp nền {len(targets)} ảnh Thumbnail ({self.settings.resolution}) — UI vẫn thao tác bình thường...",
            kind="info",
            duration_ms=2400,
        )
        worker = _BatchThumbnailWorkerThread(
            base_dir=self.base_dir,
            rows=targets,
            width=self.settings.width,
            height=self.settings.height,
            out_dir=ts_dir,
            parent=self,
        )
        worker.progress_changed.connect(
            lambda done, tot, fn: self.progress_panel.set_video_progress(
                f"Chụp Thumb {done}/{tot}: {fn}", (done / max(1, tot)) * 100.0
            )
        )
        worker.finished_batch.connect(self._on_batch_thumbnails_finished)
        self._thumb_worker = worker
        worker.start()

    @Slot(str, int, str)
    def _on_batch_thumbnails_finished(self, out_dir_str: str, saved_count: int, err_msg: str):
        self.batch_thumb_btn.setEnabled(True)
        if err_msg:
            self.logger.log(f"Lỗi chụp Thumbnail hàng loạt: {err_msg}", level="ERROR")
            QMessageBox.critical(self, "Lỗi chụp Thumbnail hàng loạt", err_msg)
            return
        self.last_batch_output_dir = Path(out_dir_str)
        self.logger.log(f"Đã chụp {saved_count} ảnh Thumbnail hàng loạt vào: {out_dir_str}")
        self.toast.show_message(
            f"Đã chụp xong {saved_count} ảnh Thumbnail ({self.settings.resolution})! Bấm Ctrl+O để mở thư mục.",
            kind="success",
            duration_ms=3400,
        )

    def _on_import_csv(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Nhập danh sách từ file CSV", str(self.base_dir), "File CSV (*.csv)"
        )
        if path:
            try:
                imported = self.settings_mgr.import_rows_csv(Path(path))
                if imported:
                    if self._active_workspace_tab == "motion":
                        for r in imported:
                            r.studio_mode = "motion"
                            r.intro_enabled = False
                        self._motion_rows = imported
                    else:
                        self._black_screen_rows = imported
                    self.rows = imported
                    self.batch_table.set_rows(self.rows)
                    self._save_active_batch()
                    self._style_workspace_tab_buttons()
                    self._update_estimated_batch_size()
            except Exception as e:
                QMessageBox.critical(self, "Lỗi nhập CSV", str(e))

    def _on_export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Xuất danh sách ra file CSV", str(self.base_dir / "danh_sach_30_video.csv"), "File CSV (*.csv)"
        )
        if path:
            try:
                self.settings_mgr.export_rows_csv(Path(path), self.rows)
                QMessageBox.information(self, "Xuất CSV thành công", f"Đã lưu danh sách {len(self.rows)} dòng ra:\n{path}")
            except Exception as e:
                QMessageBox.critical(self, "Lỗi xuất CSV", str(e))

    def _on_reset_30_rows(self):
        if self._active_workspace_tab == "motion":
            reply = QMessageBox.question(
                self,
                "Khôi phục 10 dòng Motion mặc định",
                "Đặt lại danh sách tab MOTION về 10 dòng mẫu ban đầu (1g–10g)?\n(Không ảnh hưởng đến danh sách 30 video ở tab BLACK SCREEN)",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._motion_rows = create_default_motion_rows(10)
                self.rows = self._motion_rows
                self.batch_table.set_rows(self.rows)
                self._save_active_batch()
                self._style_workspace_tab_buttons()
                self._update_estimated_batch_size()
            return

        reply = QMessageBox.question(
            self,
            "Khôi phục 30 dòng mặc định",
            "Đặt lại danh sách tab BLACK SCREEN về 30 dòng cấu hình mẫu ban đầu?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._black_screen_rows = create_default_30_rows()
            self.rows = self._black_screen_rows
            self.batch_table.set_rows(self.rows)
            self._save_active_batch()
            self._style_workspace_tab_buttons()
            self._update_estimated_batch_size()

    def _on_validate_batch_clicked(self) -> bool:
        self.row_editor.flush_pending_edits()
        ok, errors, warnings = self.validator.validate_batch(self.rows, self.settings, library=self.library)
        for w in warnings:
            self.logger.log(w, level="WARNING")
        for err in errors:
            self.logger.log(err, level="ERROR")

        if not ok:
            msg = "Phát hiện lỗi cấu hình cần sửa trước khi xuất:\n\n• " + "\n• ".join(errors[:12])
            QMessageBox.warning(self, "Kiểm tra chưa đạt", msg)
            return False

        msg = f"Toàn bộ {sum(1 for r in self.rows if r.enabled)} video đã chọn đều hợp lệ và sẵn sàng xuất!"
        if warnings:
            msg += "\n\nLưu ý:\n• " + "\n• ".join(warnings[:8])
        QMessageBox.information(self, "Kiểm tra hợp lệ", msg)
        return True

    def _refresh_export_confirm_bar_text(self):
        enabled = [r for r in self.rows if r.enabled]
        n_sel = len(enabled)
        tot_hours = sum(r.total_duration_seconds / 3600.0 for r in enabled)
        base_mb_per_hr = 520.0 if self.settings.resolution == "3840x2160" else (340.0 if self.settings.resolution == "2560x1440" else 190.0)
        tot_mb = 0.0
        for r in enabled:
            dur_s = float(r.total_duration_seconds)
            if str(getattr(r, "rate_control", "vbr")).lower() == "cbr":
                br_k = max(300, int(getattr(r, "video_bitrate_kbps", 3500) or 3500))
                tot_mb += ((br_k + 320.0) * dur_s) / 8192.0
            else:
                mult = 1.35 if str(getattr(r, "video_codec", "h265")).lower() == "h264" else 1.0
                tot_mb += (dur_s / 3600.0) * base_mb_per_hr * mult
        est_gb = tot_mb / 1024.0
        enc_lbl = self.enc_combo.currentText() if hasattr(self, "enc_combo") else self.settings.encoder
        disk_lbl = self.storage_mode_combo.currentText() if hasattr(self, "storage_mode_combo") else ""
        self.export_confirm_lbl.setText(f"Xác nhận xuất {n_sel} video?")
        self.export_confirm_meta_lbl.setText(
            f"Tổng {tot_hours:.1f} giờ  •  ~{est_gb:.1f} GB  •  {enc_lbl}  •  {disk_lbl}"
        )
        self.confirm_export_yes_btn.setText(f" Xác nhận Xuất ({n_sel})  [Enter]")
        self.confirm_export_yes_btn.setEnabled(n_sel > 0)

    def _show_export_confirm_bar(self):
        self.row_editor.flush_pending_edits()
        self._refresh_export_confirm_bar_text()
        if self._export_confirm_anim is not None:
            self._export_confirm_anim.stop()
        if not self._should_animate_ui():
            self.export_confirm_bar.setMaximumHeight(16777215)
            self.export_confirm_bar.setVisible(True)
            self.confirm_export_yes_btn.setFocus()
            return
        self.export_confirm_bar.setMaximumHeight(0)
        self.export_confirm_bar.setVisible(True)
        self.confirm_export_yes_btn.setFocus()
        anim = QVariantAnimation(self)
        anim.setDuration(max(100, int(round(200 * self._animation_scale))))
        anim.setStartValue(0)
        anim.setEndValue(46)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda h: self.export_confirm_bar.setMaximumHeight(int(h)))
        anim.finished.connect(lambda: self.export_confirm_bar.setMaximumHeight(16777215))
        self._export_confirm_anim = anim
        anim.start()

    def _hide_export_confirm_bar(self):
        if not self.export_confirm_bar.isVisible():
            return
        if self._export_confirm_anim is not None:
            self._export_confirm_anim.stop()
        if not self._should_animate_ui():
            self.export_confirm_bar.setVisible(False)
            self.export_confirm_bar.setMaximumHeight(16777215)
            return
        cur_h = max(1, self.export_confirm_bar.height())
        anim = QVariantAnimation(self)
        anim.setDuration(max(85, int(round(160 * self._animation_scale))))
        anim.setStartValue(cur_h)
        anim.setEndValue(0)
        anim.setEasingCurve(QEasingCurve.Type.InCubic)
        anim.valueChanged.connect(lambda h: self.export_confirm_bar.setMaximumHeight(int(h)))

        def _done():
            self.export_confirm_bar.setVisible(False)
            self.export_confirm_bar.setMaximumHeight(16777215)

        anim.finished.connect(_done)
        self._export_confirm_anim = anim
        anim.start()

    def _on_start_batch(self, skip_confirm: bool = False):
        if self.active_worker and self.active_worker.isRunning():
            return
        self.intro_preview.stop_playback()
        target_indices = [i for i, r in enumerate(self.rows) if r.enabled]
        if not target_indices:
            self._hide_export_confirm_bar()
            if hasattr(self, "toast"):
                self.toast.show_message("Chưa tích chọn video nào để xuất!", kind="info", duration_ms=2200)
            return
        if not skip_confirm:
            self._show_export_confirm_bar()
            return
        self._confirm_and_launch_batch()

    def _confirm_and_launch_batch(self):
        self._hide_export_confirm_bar()
        if self.active_worker and self.active_worker.isRunning():
            return
        ok, errors, warnings = self.validator.validate_batch(self.rows, self.settings, library=self.library)
        if not ok:
            QMessageBox.warning(
                self,
                "Chưa thể bắt đầu — Có lỗi cấu hình",
                "Vui lòng kiểm tra các mục sau:\n\n• " + "\n• ".join(errors[:12]),
            )
            return

        target_indices = [i for i, r in enumerate(self.rows) if r.enabled]
        if not target_indices:
            return
        self._launch_worker(target_indices, test_render_max_main_sec=None)

    def _on_refresh_queue(self):
        if self.active_worker and self.active_worker.isRunning():
            return
        for r in self.rows:
            r.status = "Pending"
            r.progress = 0.0
            r.error_message = ""
        self.last_batch_output_dir = None
        self.progress_panel.reset_queue()
        cache_stat = prune_stale_caches(self.base_dir, max_cache_age_hours=12.0, max_total_cache_mb=256.0, clear_previews=True)
        self.library.reload()
        self._detect_encoders_and_sync_ui(async_probe=True, force_refresh=True)
        self.batch_table.refresh_table()
        idx = self.batch_table.current_row_index()
        if 0 <= idx < len(self.rows):
            self.row_editor.load_row(self.rows[idx])
            self.intro_preview.set_row(self.rows[idx])
        self._save_active_batch()
        self._update_estimated_batch_size()
        freed_note = f" • Đã giải phóng {cache_stat['freed_mb']:.1f} MB bộ nhớ đệm" if cache_stat.get("freed_mb", 0) > 0 else ""
        self.logger.log(f"Đã làm mới hàng chờ: đặt lại trạng thái Chờ xuất, nạp lại kho âm thanh và bộ mã hóa{freed_note}.")

    def _on_retry_failed(self):
        if self.active_worker and self.active_worker.isRunning():
            return
        failed_indices = [i for i, r in enumerate(self.rows) if r.status in ("Failed", "Cancelled")]
        if not failed_indices:
            QMessageBox.information(self, "Chạy lại dòng lỗi", "Hiện không có dòng nào bị Lỗi hoặc Đã hủy.")
            return
        self._launch_worker(
            failed_indices,
            test_render_max_main_sec=None,
            existing_batch_dir=self.last_batch_output_dir,
        )

    @Slot(float)
    def _on_test_render_selected_row(self, main_sec: float):
        if self.active_worker and self.active_worker.isRunning():
            return
        self.intro_preview.stop_playback()
        idx = self.batch_table.current_row_index()
        if not (0 <= idx < len(self.rows)):
            return
        self.logger.log(f"Đang xuất thử nhanh ({main_sec:.0f} giây cảnh chính + Intro) cho Video #{idx + 1}...")
        self._launch_worker([idx], test_render_max_main_sec=main_sec)

    def _launch_worker(
        self,
        target_indices: List[int],
        test_render_max_main_sec: Optional[float] = None,
        existing_batch_dir: Optional[Path] = None,
    ):
        self._flush_pending_batch_save()
        self.start_batch_btn.setEnabled(False)
        self.retry_failed_btn.setEnabled(False)
        self.refresh_queue_btn.setEnabled(False)
        self.row_editor.test_render_btn.setEnabled(False)
        self.stop_after_btn.setEnabled(True)
        self.cancel_btn.setEnabled(True)

        self.active_worker = BatchRenderWorkerThread(
            base_dir=self.base_dir,
            rows=self.rows,
            target_indices=target_indices,
            settings=self.settings,
            settings_manager=self.settings_mgr,
            library=self.library,
            logger=self.logger,
            test_render_max_main_sec=test_render_max_main_sec,
            existing_batch_dir=existing_batch_dir,
        )
        self.active_worker.row_status_changed.connect(self._on_worker_row_status)
        self.active_worker.batch_progress_changed.connect(self.progress_panel.set_batch_progress)
        self.active_worker.batch_finished.connect(self._on_worker_batch_finished)
        self.progress_panel.start_export_timer(total_videos=len(target_indices))
        if hasattr(self, "glass_backdrop"):
            self.glass_backdrop.pause_animation()
        self.active_worker.start()

    @Slot(int, str, float)
    def _on_worker_row_status(self, row_idx: int, status: str, pct: float):
        self.batch_table.refresh_single_row(row_idx)
        self.progress_panel.set_video_progress(status, pct)

    @Slot(str, int, int)
    def _on_worker_batch_finished(self, batch_dir_str: str, succeeded: int, failed: int):
        elapsed_s = self.progress_panel.finish_export_timer(succeeded=succeeded, failed=failed)
        elapsed_fmt = format_duration_hms(elapsed_s)
        if hasattr(self, "glass_backdrop"):
            self.glass_backdrop.resume_animation()
        self.last_batch_output_dir = Path(batch_dir_str)
        self.start_batch_btn.setEnabled(True)
        self.retry_failed_btn.setEnabled(True)
        self.refresh_queue_btn.setEnabled(True)
        self.row_editor.test_render_btn.setEnabled(True)
        self.stop_after_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.batch_table.refresh_table()
        self.logger.log(
            f"Tổng thời gian hoàn thành xuất lô: {elapsed_fmt} ({elapsed_s:.1f}s • Thành công: {succeeded}, Lỗi/Hủy: {failed})."
        )
        if succeeded > 0 and failed == 0:
            QMessageBox.information(
                self,
                "Hoàn tất xuất video!",
                f"Đã xuất thành công {succeeded} video!\n"
                f"Tổng thời gian hoàn thành: {elapsed_fmt}\n\n"
                f"Thư mục lưu:\n{batch_dir_str}",
            )

    def _on_stop_after_current(self):
        if self.active_worker and self.active_worker.isRunning():
            self.active_worker.request_stop_after_current()
            self.logger.log("Đã nhận lệnh: Dừng hàng đợi sau khi video hiện tại xuất xong.")

    def _on_cancel_current(self):
        if self.active_worker and self.active_worker.isRunning():
            self.active_worker.request_cancel_current()
            self.logger.log("Đã nhận lệnh: Hủy ngay video đang xuất.", level="WARNING")

    def _on_open_output_folder(self):
        target = self.last_batch_output_dir
        if target is None or not target.exists():
            target = Path(self.settings.output_folder)
            if not target.is_absolute():
                target = self.base_dir / target
        target.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(target))
        else:
            subprocess.Popen(["explorer", str(target)])

    @Slot(str)
    def _on_log_message(self, formatted_msg: str):
        self.progress_panel.append_log(formatted_msg)

    def _init_auto_updater(self):
        """Khởi tạo bộ tự động kiểm tra cập nhật GitHub (sau khởi động 2.5s + định kỳ theo cấu hình)."""
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        # Thông báo nếu app vừa hoàn tất tự cập nhật lên phiên bản mới
        post_res = consume_post_update_result(self.base_dir)
        if post_res:
            if post_res.get("ok"):
                to_v = post_res.get("updated_to") or self.APP_VERSION
                QTimer.singleShot(
                    900,
                    lambda v=to_v: self.toast.show_message(
                        f"Đã cập nhật thành công lên 2T Rainsound Studio v{v}!",
                        kind="success",
                        duration_ms=4200,
                    ),
                )
            elif post_res.get("error"):
                err_txt = str(post_res.get("error"))
                QTimer.singleShot(
                    900,
                    lambda e=err_txt: self.toast.show_message(
                        f"Cập nhật trước đó chưa hoàn tất: {e}",
                        kind="warning",
                        duration_ms=5000,
                    ),
                )

        cfg = load_update_config(self.base_dir)
        self._reschedule_update_timer(cfg)
        if cfg.enabled and cfg.is_configured and cfg.check_on_startup:
            QTimer.singleShot(2500, lambda: self._check_for_updates(manual=False))

    def _reschedule_update_timer(self, cfg=None):
        cfg = cfg or load_update_config(self.base_dir)
        self._update_timer.stop()
        if cfg.enabled and cfg.is_configured:
            interval_ms = max(5, int(cfg.check_interval_minutes or 30)) * 60 * 1000
            self._update_timer.start(interval_ms)

    def _check_for_updates(self, manual: bool = False):
        if self._update_check_worker is not None and self._update_check_worker.isRunning():
            if manual:
                self.toast.show_message("Đang kiểm tra bản cập nhật trên GitHub...", kind="info")
            return
        cfg = load_update_config(self.base_dir)
        if manual and not cfg.is_configured:
            self._open_update_settings_dialog()
            return
        if manual:
            self.toast.show_message("Đang kiểm tra phiên bản mới từ GitHub...", kind="info", duration_ms=2200)
        self._update_check_worker = UpdateCheckWorkerThread(
            base_dir=self.base_dir,
            manual=manual,
            current_version=self.APP_VERSION,
            parent=self,
        )
        self._update_check_worker.check_completed.connect(self._on_update_check_completed)
        self._update_check_worker.start()

    @Slot(object, bool, str, bool)
    def _on_update_check_completed(self, release_obj, has_update: bool, msg: str, is_manual: bool):
        if has_update and isinstance(release_obj, UpdateReleaseInfo):
            self._pending_update_release = release_obj
            if release_obj.sync_kind == "git_branch":
                btn_lbl = f" Cập nhật mới ({len(release_obj.changed_files)} tệp)"
                toast_msg = (
                    f"Có cập nhật mới từ GitHub ({len(release_obj.changed_files)} tệp • {release_obj.size_human}) "
                    "• Nhấn nút Cập nhật trên thanh tiêu đề để áp dụng ngay!"
                )
            else:
                btn_lbl = f" Cập nhật v{release_obj.version}"
                toast_msg = (
                    f"Có bản cập nhật mới v{release_obj.version} "
                    f"• Nhấn nút 'Cập nhật v{release_obj.version}' trên thanh tiêu đề để nâng cấp!"
                )
            self.update_notify_btn.setText(btn_lbl)
            self.update_notify_btn.setVisible(True)
            self.logger.log(f"[Update] Phát hiện cập nhật mới trên GitHub ({release_obj.asset_name} • {release_obj.size_human}).")
            if is_manual:
                self._open_pending_update_dialog()
            elif self._notified_update_ver != release_obj.update_identity:
                self._notified_update_ver = release_obj.update_identity
                self.toast.show_message(toast_msg, kind="success", duration_ms=6500)
        else:
            if is_manual:
                if release_obj is not None:
                    QMessageBox.information(self, "Đã là phiên bản mới nhất", msg)
                else:
                    QMessageBox.warning(self, "Kiểm tra cập nhật GitHub", msg)

    def _open_pending_update_dialog(self):
        if self._pending_update_release is None:
            self._check_for_updates(manual=True)
            return
        dlg = UpdateNotificationDialog(
            base_dir=self.base_dir,
            release=self._pending_update_release,
            current_version=self.APP_VERSION,
            is_export_busy_cb=lambda: bool(self.active_worker and self.active_worker.isRunning()),
            parent=self,
        )
        dlg.version_skipped.connect(lambda _v: self.update_notify_btn.setVisible(False))
        dlg.install_ready_to_restart.connect(lambda _ps: QTimer.singleShot(120, self.close))
        dlg.exec()

    def _open_update_settings_dialog(self):
        dlg = UpdateSettingsDialog(self.base_dir, parent=self)
        dlg.config_saved.connect(self._on_update_config_saved)
        dlg.exec()

    @Slot(object)
    def _on_update_config_saved(self, cfg):
        self._reschedule_update_timer(cfg)
        self.toast.show_message("Đã lưu cấu hình nguồn cập nhật GitHub.", kind="success")
        if cfg.enabled and cfg.is_configured:
            QTimer.singleShot(400, lambda: self._check_for_updates(manual=False))

    def closeEvent(self, event):
        try:
            if hasattr(self, "_update_timer"):
                self._update_timer.stop()
            if self._update_check_worker is not None and self._update_check_worker.isRunning():
                self._update_check_worker.wait(1500)
            if hasattr(self, "_telemetry_timer"):
                self._telemetry_timer.stop()
            if self._hw_monitor_thread is not None and self._hw_monitor_thread.isRunning():
                self._hw_monitor_thread.stop_monitoring()
                self._hw_monitor_thread.wait(1500)
            if hasattr(self, "glass_controller"):
                self.glass_controller.detach()
            app_inst = QApplication.instance()
            if app_inst is not None:
                app_inst.removeEventFilter(self)
        except Exception:
            pass
        try:
            self.row_editor.flush_pending_edits()
            self._flush_pending_batch_save()
            self._save_ui_layout()
        except Exception:
            pass
        try:
            self.intro_preview.stop_playback()
            self.intro_preview.wait_background_loaders(2500)
            self.row_editor.wait_background_probes(2000)
            if self._thumb_worker is not None and self._thumb_worker.isRunning():
                self._thumb_worker.wait(3000)
            self.intro_preview._audio_player.shutdown()
            self.row_editor._audio_player.shutdown()
            self.audio_player.shutdown()
            if self._effects_lib_dialog is not None:
                self._effects_lib_dialog.close()
            if self._audio_lib_dialog is not None:
                self._audio_lib_dialog.close()
            if self._icon_lib_dialog is not None:
                self._icon_lib_dialog.close()
            winsound.PlaySound(None, winsound.SND_PURGE)
            prune_stale_caches(self.base_dir, max_cache_age_hours=24.0, max_total_cache_mb=256.0, clear_previews=True)
        except Exception:
            pass
        if self._hw_probe_thread is not None and self._hw_probe_thread.isRunning():
            self._hw_probe_thread.wait(6000)
        if self.active_worker and self.active_worker.isRunning():
            self.active_worker.request_cancel_current()
            self.active_worker.wait(3000)
        event.accept()
