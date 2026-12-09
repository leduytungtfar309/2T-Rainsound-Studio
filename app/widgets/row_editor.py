"""Bảng Thiết Lập Video Đang Chọn chuẩn Studio (Vector Icons, Bộ Icon Windows, Tùy chỉnh Icon Size, Kho Âm Thanh)."""
import re
import shutil
import winsound
from pathlib import Path
from typing import Dict, List
import qtawesome as qta
from PySide6.QtCore import QEasingCurve, Qt, QSize, QThread, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QIcon, QPixmap, QTransform
from PySide6.QtWidgets import (
    QFrame,
    QWidget,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QDoubleSpinBox,
    QComboBox,
    QCheckBox,
    QPushButton,
    QFileDialog,
    QSlider,
    QMenu,
    QMessageBox,
    QDialog,
    QWidgetAction,
)

from core.project_model import (
    VideoRowConfig,
    AUDIO_PRESET_NAMES,
    COUNTDOWN_STYLE_OPTIONS,
    COUNTDOWN_STYLE_LABELS_VN,
)
from engines.audio.audio_library import AudioLibraryManager, CATEGORIES
from engines.audio.audio_engine import AudioEngine
from engines.visual.intro_renderer import IntroRenderer
from engines.visual.motion_video_engine import (
    get_cached_motion_video_metadata,
    probe_motion_video_metadata,
)
from engines.visual.video_source import (
    get_cached_intro_video_metadata,
    probe_intro_video_metadata,
)
from app.widgets.audio_library import AudioLibraryWidget, CAT_VN
from app.widgets.audio_waveform import AudioWaveformBarWidget
from app.widgets.flow_layout import FlowLayout
from app.widgets.studio_ux import AsyncAudioPreviewPlayer
from app.widgets.liquid_glass import LiquidGlassBackdrop, apply_windows_glass_frame


PRESET_LABELS_VN = {
    "Library Audio": "1 file từ Kho Âm Thanh (Chỉ dùng kho nạp sẵn)",
    "Library Mix": "Phối nhiều lớp từ Kho Âm Thanh (Mưa + Gió/Sấm)",
}


def _natural_sort_key(path_str: str):
    parts = re.split(r"(\d+)", Path(path_str).name.lower())
    return [int(p) if p.isdigit() else p for p in parts]


class _MotionMetaProbeThread(QThread):
    """Đọc thông số video nguồn Motion bất đồng bộ để không bao giờ gây khựng UI khi đổi dòng hoặc dán đường dẫn."""

    meta_ready = Signal(str, dict)

    def __init__(self, video_path: str, parent=None):
        super().__init__(parent)
        self.video_path = video_path

    def run(self):
        meta = probe_motion_video_metadata(self.video_path)
        self.meta_ready.emit(self.video_path, meta)


class _IntroVideoMetaProbeThread(QThread):
    """Đọc thông số video mờ đáy Intro bất đồng bộ để không làm khựng UI."""

    meta_ready = Signal(str, dict)

    def __init__(self, video_path: str, parent=None):
        super().__init__(parent)
        self.video_path = video_path

    def run(self):
        meta = probe_intro_video_metadata(self.video_path)
        self.meta_ready.emit(self.video_path, meta)


class RowEditorWidget(QFrame):
    row_updated = Signal()
    test_render_requested = Signal(float)
    intro_videos_multi_selected = Signal(list)
    motion_videos_multi_selected = Signal(list)
    studio_mode_changed = Signal(str)  # "black_screen" | "motion"
    audio_asset_renamed = Signal(str, str)  # (old_path, new_path)
    row_reset_completed = Signal(str)  # message for toast feedback

    def __init__(
        self,
        base_dir: Path,
        library: AudioLibraryManager,
        audio_presets: Dict[str, dict],
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("studioCard")
        self.base_dir = base_dir
        self.library = library
        self.audio_presets = audio_presets
        self.intro_renderer = IntroRenderer(base_dir)
        self.current_row = VideoRowConfig()
        self._loading = False
        music_dir = Path.home() / "Music"
        self._last_audio_dir = str(music_dir if music_dir.exists() else self.base_dir)
        self._last_video_dir = str(self.base_dir)
        self._last_font_dir = "C:/Windows/Fonts"
        self._audio_player = AsyncAudioPreviewPlayer(base_dir, library, self)
        self._audio_player.playback_error.connect(
            lambda err: QMessageBox.warning(self, "Không thể nghe thử âm thanh", err)
        )
        self._meta_probe_thread: _MotionMetaProbeThread | None = None
        self._pending_meta_path: str = ""
        self._intro_vid_probe_thread: _IntroVideoMetaProbeThread | None = None
        self._pending_intro_vid_path: str = ""
        # Bộ gom sự kiện chỉnh sửa nhanh (55ms) giúp gõ chữ / kéo slider mượt 120Hz không giật preview & bảng
        self._pending_emit = False
        self._emit_debounce_timer = QTimer(self)
        self._emit_debounce_timer.setSingleShot(True)
        self._emit_debounce_timer.setInterval(55)
        self._emit_debounce_timer.timeout.connect(self._flush_debounced_emit)

        self.setMinimumSize(360, 145)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        outer_lay = QVBoxLayout(self)
        outer_lay.setContentsMargins(12, 10, 12, 10)
        outer_lay.setSpacing(6)

        # 1. Header (Cố định ở trên): Tiêu đề + Checkbox Xuất + Tên file MP4 + Nút Reset 1 chạm (đã loại bỏ thanh Chế độ trùng lặp)
        header_row = QHBoxLayout()
        header_row.setSpacing(7)

        ic_hdr = QLabel()
        ic_hdr.setPixmap(qta.icon("mdi6.tune-variant", color="#38BDF8").pixmap(17, 17))
        header_row.addWidget(ic_hdr)

        self.section_title = QLabel("CẤU HÌNH CHI TIẾT VIDEO #01")
        self.section_title.setObjectName("cardHeaderTitle")
        header_row.addWidget(self.section_title)
        header_row.addSpacing(4)

        self.enabled_chk = QCheckBox("Đưa vào lô xuất")
        self.enabled_chk.toggled.connect(self._on_field_edited)
        header_row.addWidget(self.enabled_chk)
        header_row.addStretch()

        fn_lbl = QLabel("Tên file:")
        fn_lbl.setObjectName("fieldLabel")
        header_row.addWidget(fn_lbl)

        self.filename_edit = QLineEdit()
        self.filename_edit.setMinimumWidth(124)
        self.filename_edit.setMaximumWidth(205)
        self.filename_edit.setMinimumHeight(30)
        self.filename_edit.textChanged.connect(self._on_field_edited)
        header_row.addWidget(self.filename_edit)

        # Nút Reset cấu hình chi tiết về mặc định gốc cho chế độ hiện tại (Black Screen hoặc Motion 16:9)
        self._reset_icon_pm = self._load_reset_icon_pixmap()
        self.reset_detail_btn = QPushButton(" Reset")
        self.reset_detail_btn.setObjectName("resetDetailBtn")
        self.reset_detail_btn.setMinimumHeight(30)
        self.reset_detail_btn.setIcon(QIcon(self._reset_icon_pm))
        self.reset_detail_btn.setIconSize(QSize(15, 15))
        self.reset_detail_btn.setToolTip(
            "Đặt lại toàn bộ cấu hình chi tiết của video đang chọn về mặc định gốc\n"
            "(Áp dụng riêng theo chế độ Black Screen hoặc Motion 16:9, giữ nguyên tên file & STT)"
        )
        self.reset_detail_btn.clicked.connect(self.reset_current_row_defaults)
        self._reset_spin_anim: QVariantAnimation | None = None
        header_row.addWidget(self.reset_detail_btn)
        outer_lay.addLayout(header_row)

        # Giữ các nút trạng thái chế độ ẩn để bảo toàn tương thích 100% với MainWindow / phím tắt chuyển chế độ
        self.mode_black_btn = QPushButton(" Black Screen (Intro)", self)
        self.mode_black_btn.setCheckable(True)
        self.mode_black_btn.setChecked(True)
        self.mode_black_btn.setVisible(False)
        self.mode_black_btn.clicked.connect(lambda: self.set_studio_mode("black_screen", emit_update=True))

        self.mode_motion_btn = QPushButton(" Motion (Video 16:9)", self)
        self.mode_motion_btn.setCheckable(True)
        self.mode_motion_btn.setChecked(False)
        self.mode_motion_btn.setVisible(False)
        self.mode_motion_btn.clicked.connect(lambda: self.set_studio_mode("motion", emit_update=True))

        self.mode_hint_badge = QLabel("Black Screen • Intro", self)
        self.mode_hint_badge.setVisible(False)

        div1 = QFrame()
        div1.setObjectName("dividerLine")
        outer_lay.addWidget(div1)

        # Vùng cuộn mượt cho toàn bộ trường cấu hình (đảm bảo KHÔNG BAO GIỜ bị đè / ép dẹp ô nhập)
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("editorScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        scroll_content = QWidget()
        scroll_content.setStyleSheet("background: transparent;")
        main_lay = QVBoxLayout(scroll_content)
        main_lay.setContentsMargins(2, 2, 8, 4)
        main_lay.setSpacing(7)

        def _prep_combo(cb: QComboBox, min_chars: int = 8):
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(min_chars)
            cb.setMinimumHeight(32)
            cb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        # 2. KHỐI 1: THỜI LƯỢNG XUẤT (đóng khung section card rõ ràng)
        dur_card = QFrame()
        dur_card.setObjectName("editorSectionBox")
        dur_card_lay = QVBoxLayout(dur_card)
        dur_card_lay.setContentsMargins(10, 6, 10, 6)
        dur_card_lay.setSpacing(5)

        sec1_hdr = QHBoxLayout()
        sec1_hdr.setContentsMargins(0, 0, 0, 0)
        sec1_hdr.setSpacing(8)
        self.sec1_lbl = QLabel("THỜI LƯỢNG & MỞ ĐẦU (INTRO)")
        self.sec1_lbl.setObjectName("sectionKicker")
        sec1_hdr.addWidget(self.sec1_lbl)
        sec1_hdr.addStretch()
        self.codec_summary_badge = QLabel("H.265 • VBR")
        self.codec_summary_badge.setObjectName("glassPillBadge")
        sec1_hdr.addWidget(self.codec_summary_badge)
        dur_card_lay.addLayout(sec1_hdr)

        dur_wrap = QWidget()
        dur_wrap.setStyleSheet("background: transparent;")
        dur_row = FlowLayout(dur_wrap, margin=0, h_spacing=5, v_spacing=6)

        dur_lbl = QLabel("Thời lượng:")
        dur_lbl.setObjectName("fieldLabel")
        dur_lbl.setFixedWidth(74)
        dur_row.addWidget(dur_lbl)

        # Ô chọn nhanh mốc thời lượng 1h–15h (click chuột trái vào mũi tên để mở danh sách gọn như Kiểu đồng hồ)
        self.duration_preset_combo = QComboBox()
        self.duration_preset_combo.setMinimumHeight(30)
        self.duration_preset_combo.setMinimumWidth(164)
        self.duration_preset_combo.setMaxVisibleItems(16)
        self.duration_preset_combo.setToolTip(
            "Click chuột trái vào mũi tên để chọn nhanh mốc thời lượng từ 1 giờ đến 15 giờ\n"
            "(Hoặc tùy chỉnh lẻ phút/giây trực tiếp ở các ô bên cạnh)"
        )
        for h_opt in range(1, 16):
            suffix_txt = " • Tối đa" if h_opt == 15 else ""
            self.duration_preset_combo.addItem(
                qta.icon("mdi6.clock-outline", color="#38BDF8" if h_opt < 15 else "#34D399"),
                f"{h_opt} giờ ({h_opt:02d}:00:00){suffix_txt}",
                h_opt,
            )
        self.duration_preset_combo.addItem(
            qta.icon("mdi6.tune-variant", color="#FBBF24"),
            "Tùy chỉnh (giờ/phút/giây)",
            0,
        )
        self.duration_preset_combo.currentIndexChanged.connect(self._on_duration_preset_selected)
        dur_row.addWidget(self.duration_preset_combo)

        self.hours_spin = QSpinBox()
        self.hours_spin.setRange(0, 15)
        self.hours_spin.setSuffix(" giờ")
        self.hours_spin.setMinimumWidth(72)
        self.hours_spin.setMinimumHeight(30)
        self.hours_spin.setToolTip("Chỉnh tay số giờ (tối đa 15 tiếng)")
        self.hours_spin.valueChanged.connect(self._on_duration_spin_changed)
        dur_row.addWidget(self.hours_spin)

        self.mins_spin = QSpinBox()
        self.mins_spin.setRange(0, 59)
        self.mins_spin.setSuffix(" phút")
        self.mins_spin.setMinimumWidth(74)
        self.mins_spin.setMinimumHeight(30)
        self.mins_spin.valueChanged.connect(self._on_duration_spin_changed)
        dur_row.addWidget(self.mins_spin)

        self.secs_spin = QSpinBox()
        self.secs_spin.setRange(0, 59)
        self.secs_spin.setSuffix(" giây")
        self.secs_spin.setMinimumWidth(74)
        self.secs_spin.setMinimumHeight(30)
        self.secs_spin.valueChanged.connect(self._on_duration_spin_changed)
        dur_row.addWidget(self.secs_spin)

        # Giữ dict rỗng bảo toàn tương thích ngược nếu script cũ tham chiếu
        self._quick_hour_btns = {}

        dur_card_lay.addWidget(dur_wrap)

        # 2b. Tùy chọn Mã hóa Video theo từng dòng: H.265 (HEVC) / H.264 (AVC) & VBR / CBR (Bitrate cố định)
        enc_wrap = QWidget()
        enc_wrap.setStyleSheet("background: transparent;")
        enc_row = FlowLayout(enc_wrap, margin=0, h_spacing=6, v_spacing=5)

        vc_lbl = QLabel("Mã hóa:")
        vc_lbl.setObjectName("fieldLabel")
        vc_lbl.setFixedWidth(74)
        enc_row.addWidget(vc_lbl)

        self.video_codec_combo = QComboBox()
        self.video_codec_combo.setMinimumHeight(30)
        self.video_codec_combo.setMinimumWidth(156)
        self.video_codec_combo.addItem(
            qta.icon("mdi6.video-high-definition", color="#38BDF8"),
            "H.265 (HEVC)",
            "h265",
        )
        self.video_codec_combo.addItem(
            qta.icon("mdi6.video-outline", color="#FBBF24"),
            "H.264 (AVC)",
            "h264",
        )
        self.video_codec_combo.setToolTip(
            "Chuẩn nén Video xuất cho dòng này:\n"
            "• H.265 (HEVC): Tối ưu dung lượng nhẹ hơn ~40%, sắc nét chuẩn 1080p/4K (Khuyên dùng).\n"
            "• H.264 (AVC): Tương thích rộng trên mọi đầu phát & thiết bị cũ."
        )
        self.video_codec_combo.currentIndexChanged.connect(self._on_codec_or_rc_changed)
        enc_row.addWidget(self.video_codec_combo)

        rc_lbl = QLabel("Bitrate:")
        rc_lbl.setObjectName("fieldLabel")
        enc_row.addWidget(rc_lbl)

        self.rate_control_combo = QComboBox()
        self.rate_control_combo.setMinimumHeight(30)
        self.rate_control_combo.setMinimumWidth(152)
        self.rate_control_combo.addItem(
            qta.icon("mdi6.tune", color="#34D399"),
            "VBR / CQ (Tự động)",
            "vbr",
        )
        self.rate_control_combo.addItem(
            qta.icon("mdi6.speedometer", color="#38BDF8"),
            "CBR (Cố định)",
            "cbr",
        )
        self.rate_control_combo.setToolTip(
            "Chế độ kiểm soát tốc độ bit (Rate Control):\n"
            "• VBR / CQ (Tự động): Tự điều chỉnh bitrate theo cảnh giúp file siêu gọn & sắc nét.\n"
            "• CBR (Constant Bitrate): Khóa cứng bitrate cố định (kbps) ổn định chuẩn phát sóng / YouTube."
        )
        self.rate_control_combo.currentIndexChanged.connect(self._on_codec_or_rc_changed)
        enc_row.addWidget(self.rate_control_combo)

        self.video_bitrate_spin = QSpinBox()
        self.video_bitrate_spin.setRange(300, 50000)
        self.video_bitrate_spin.setSingleStep(500)
        self.video_bitrate_spin.setValue(3500)
        self.video_bitrate_spin.setSuffix(" kbps")
        self.video_bitrate_spin.setMinimumWidth(104)
        self.video_bitrate_spin.setMinimumHeight(30)
        self.video_bitrate_spin.setToolTip("Mức Bitrate cố định mục tiêu khi bật chế độ CBR (300 – 50.000 kbps)")
        self.video_bitrate_spin.valueChanged.connect(self._on_codec_or_rc_changed)
        enc_row.addWidget(self.video_bitrate_spin)

        self._cbr_preset_btns = {}
        for br_lbl, br_val in [("4M", 4000), ("8M (2K)", 8000), ("12M (4K)", 12000)]:
            b_br = QPushButton(br_lbl)
            b_br.setObjectName("ghostBtn")
            b_br.setStyleSheet("padding: 2px 7px; min-height: 22px;")
            b_br.setMinimumHeight(30)
            b_br.setToolTip(f"Đặt nhanh CBR {br_val} kbps ({br_val / 1000:.0f} Mbps)")
            b_br.clicked.connect(lambda _, v=br_val: self.video_bitrate_spin.setValue(v))
            enc_row.addWidget(b_br)
            self._cbr_preset_btns[br_val] = b_br

        dur_card_lay.addWidget(enc_wrap)
        main_lay.addWidget(dur_card)

        # === KHỐI 2A: CHỈ DÀNH CHO CHẾ ĐỘ MOTION (Video 16:9 ~30s từ ổ cứng + Loop Video) ===
        self.motion_only_box = QFrame()
        self.motion_only_box.setObjectName("editorSectionBox")
        motion_lay = QVBoxLayout(self.motion_only_box)
        motion_lay.setContentsMargins(10, 6, 10, 6)
        motion_lay.setSpacing(6)

        motion_kicker = QLabel("VIDEO NỀN CHÍNH MOTION 16:9 (~30s LOOP • KHÔNG INTRO • KHÔNG CHỮ/ICON)")
        motion_kicker.setObjectName("sectionKicker")
        motion_lay.addWidget(motion_kicker)

        m_vid_row = QHBoxLayout()
        m_vid_row.setSpacing(6)
        mv_lbl = QLabel("Video Motion:")
        mv_lbl.setObjectName("fieldLabel")
        mv_lbl.setFixedWidth(84)
        m_vid_row.addWidget(mv_lbl)

        self.motion_video_edit = QLineEdit()
        self.motion_video_edit.setMinimumHeight(32)
        self.motion_video_edit.setPlaceholderText("Thêm 1 video (~30s, tới ~100MB+) hoặc chọn nhiều video gán tự động theo STT...")
        self.motion_video_edit.textChanged.connect(self._on_motion_video_text_changed)
        m_vid_row.addWidget(self.motion_video_edit, stretch=1)

        self.browse_motion_vid_btn = QPushButton(" Chọn Video (Ổ cứng)")
        self.browse_motion_vid_btn.setObjectName("primaryBtn")
        self.browse_motion_vid_btn.setMinimumHeight(32)
        self.browse_motion_vid_btn.setIcon(qta.icon("mdi6.movie-plus-outline", color="#FFFFFF"))
        self.browse_motion_vid_btn.setToolTip(
            "Chọn 1 video từ ổ cứng cho dòng hiện tại, hoặc chọn nhiều video (Ctrl/Shift) để gán lần lượt theo STT"
        )
        self.browse_motion_vid_btn.clicked.connect(self._browse_motion_videos)
        m_vid_row.addWidget(self.browse_motion_vid_btn)

        self.clear_motion_vid_btn = QPushButton()
        self.clear_motion_vid_btn.setIcon(qta.icon("mdi6.close", color="#94A3B8"))
        self.clear_motion_vid_btn.setFixedSize(32, 32)
        self.clear_motion_vid_btn.setToolTip("Xóa video Motion của dòng đang chọn")
        self.clear_motion_vid_btn.clicked.connect(lambda: self.motion_video_edit.setText(""))
        m_vid_row.addWidget(self.clear_motion_vid_btn)
        motion_lay.addLayout(m_vid_row)

        self.motion_meta_lbl = QLabel("Chưa chọn video nguồn — Bấm 'Chọn Video (Ổ cứng)' để đưa video lên màn hình mô phỏng 16:9")
        self.motion_meta_lbl.setObjectName("fieldLabel")
        self.motion_meta_lbl.setWordWrap(True)
        motion_lay.addWidget(self.motion_meta_lbl)

        m_opts_wrap = QWidget()
        m_opts_wrap.setStyleSheet("background: transparent;")
        m_opts_flow = FlowLayout(m_opts_wrap, margin=0, h_spacing=12, v_spacing=6)

        self.motion_loop_video_chk = QCheckBox("Lặp video liên tục (Loop Video)")
        self.motion_loop_video_chk.setChecked(True)
        self.motion_loop_video_chk.setMinimumHeight(30)
        self.motion_loop_video_chk.setToolTip(
            "Bật: Ghép lặp video ngắn (~30s) không mã hóa lại (-c:v copy) xuyên suốt 4h–10h siêu tốc.\n"
            "Tắt: Phát 1 lần rồi giữ khung hình cuối đến hết thời lượng."
        )
        self.motion_loop_video_chk.toggled.connect(self._on_field_edited)
        m_opts_flow.addWidget(self.motion_loop_video_chk)

        self.motion_mute_src_chk = QCheckBox("Tắt âm gốc video (chỉ dùng Sound Effect)")
        self.motion_mute_src_chk.setChecked(True)
        self.motion_mute_src_chk.setMinimumHeight(30)
        self.motion_mute_src_chk.setToolTip("Loại bỏ âm thanh gốc trong file video Motion để ưu tiên hoàn toàn lớp Sound Effect")
        self.motion_mute_src_chk.toggled.connect(self._on_field_edited)
        m_opts_flow.addWidget(self.motion_mute_src_chk)

        mf_lbl = QLabel("Khung 16:9:")
        mf_lbl.setObjectName("fieldLabel")
        m_opts_flow.addWidget(mf_lbl)

        self.motion_fit_combo = QComboBox()
        self.motion_fit_combo.setMinimumHeight(30)
        self.motion_fit_combo.setMinimumWidth(165)
        self.motion_fit_combo.addItem("Phủ kín 16:9 (Cover)", "cover")
        self.motion_fit_combo.addItem("Giữ nguyên tỷ lệ (Contain)", "contain")
        self.motion_fit_combo.currentIndexChanged.connect(self._on_field_edited)
        m_opts_flow.addWidget(self.motion_fit_combo)

        motion_lay.addWidget(m_opts_wrap)
        self.motion_only_box.setVisible(False)
        main_lay.addWidget(self.motion_only_box)

        # === KHỐI 2B: CHỈ DÀNH CHO CHẾ ĐỘ BLACK SCREEN (Intro, Đếm ngược, 4 dòng chữ, Font, Icon, Video đáy) ===
        self.black_screen_only_box = QFrame()
        self.black_screen_only_box.setObjectName("editorSectionBox")
        bs_lay = QVBoxLayout(self.black_screen_only_box)
        bs_lay.setContentsMargins(10, 8, 10, 8)
        bs_lay.setSpacing(8)

        # 3. Khối Intro & Đếm ngược (tự xuống dòng gọn nếu ô cửa sổ thu hẹp)
        intro_wrap = QWidget()
        intro_wrap.setStyleSheet("background: transparent;")
        intro_hdr = FlowLayout(intro_wrap, margin=0, h_spacing=8, v_spacing=6)

        self.intro_enabled_chk = QCheckBox("Mở đầu (Intro) && Đếm ngược")
        self.intro_enabled_chk.setMinimumHeight(30)
        self.intro_enabled_chk.toggled.connect(self._on_field_edited)
        intro_hdr.addWidget(self.intro_enabled_chk)

        cd_lbl = QLabel("Đếm:")
        cd_lbl.setObjectName("fieldLabel")
        intro_hdr.addWidget(cd_lbl)

        self.cd_start_spin = QSpinBox()
        self.cd_start_spin.setRange(1, 10)
        self.cd_start_spin.setPrefix("Từ ")
        self.cd_start_spin.setSuffix("→0")
        self.cd_start_spin.setMinimumWidth(88)
        self.cd_start_spin.setMinimumHeight(32)
        self.cd_start_spin.setToolTip("Số bắt đầu đếm ngược Intro (tối đa 10 giây)")
        self.cd_start_spin.valueChanged.connect(self._on_field_edited)
        intro_hdr.addWidget(self.cd_start_spin)

        self.sec_per_num_spin = QDoubleSpinBox()
        self.sec_per_num_spin.setRange(0.2, 2.0)
        self.sec_per_num_spin.setSingleStep(0.1)
        self.sec_per_num_spin.setSuffix(" s/số")
        self.sec_per_num_spin.setMinimumWidth(92)
        self.sec_per_num_spin.setMinimumHeight(32)
        self.sec_per_num_spin.valueChanged.connect(self._on_field_edited)
        intro_hdr.addWidget(self.sec_per_num_spin)

        cds_lbl = QLabel("Kiểu đồng hồ:")
        cds_lbl.setObjectName("fieldLabel")
        intro_hdr.addWidget(cds_lbl)

        self.cd_style_combo = QComboBox()
        self.cd_style_combo.setMinimumWidth(195)
        self.cd_style_combo.setMinimumHeight(32)
        self.cd_style_combo.setToolTip(
            "Chọn biến thể đồng hồ đếm ngược Intro (Số thuần, LED Cyan 7-đoạn, Radar quét ánh sáng, Thước phim cổ điển, Vòng Kính Lỏng Tahoe)"
        )
        for st_key in COUNTDOWN_STYLE_OPTIONS:
            self.cd_style_combo.addItem(COUNTDOWN_STYLE_LABELS_VN.get(st_key, st_key), st_key)
        self.cd_style_combo.currentIndexChanged.connect(self._on_field_edited)
        intro_hdr.addWidget(self.cd_style_combo)
        bs_lay.addWidget(intro_wrap)

        # Lưới 2x2 cho 4 dòng chữ Intro (cố định chiều cao tối thiểu 32px để tuyệt đối không đè lên nhau)
        sec2_lbl = QLabel("VĂN BẢN, FONT CHỮ & ICON  •  (CHỈNH CỠ CẢ 4 DÒNG & KÉO ICON TRỰC TIẾP TRÊN MÀN HÌNH MÔ PHỎNG)")
        sec2_lbl.setObjectName("sectionKicker")
        bs_lay.addWidget(sec2_lbl)

        text_grid = QGridLayout()
        text_grid.setContentsMargins(0, 2, 0, 2)
        text_grid.setHorizontalSpacing(10)
        text_grid.setVerticalSpacing(8)
        text_grid.setColumnStretch(1, 1)
        text_grid.setColumnStretch(3, 1)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Tiêu đề lớn trên cùng (VD: BLACK SCREEN)")
        self.subtitle_edit = QLineEdit()
        self.subtitle_edit.setPlaceholderText("Phụ đề ngay dưới (VD: 10 HOURS ASMR RAIN)")
        self.lower1_edit = QLineEdit()
        self.lower1_edit.setPlaceholderText("Chữ lớn dưới số đếm (VD: SLEEP AFTER ONE MINUTES)")
        self.lower2_edit = QLineEdit()
        self.lower2_edit.setPlaceholderText("Chữ nhỏ dưới cùng (VD: NO STROM THUNDERS)")

        for ed in (self.title_edit, self.subtitle_edit, self.lower1_edit, self.lower2_edit):
            ed.setMinimumHeight(32)
            ed.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            ed.textChanged.connect(self._on_field_edited)

        l_t1 = QLabel("Tiêu đề trên:")
        l_t1.setObjectName("fieldLabel")
        l_t1.setFixedWidth(84)
        l_t2 = QLabel("Phụ đề trên:")
        l_t2.setObjectName("fieldLabel")
        l_t2.setFixedWidth(78)
        l_t3 = QLabel("Chữ dưới 1:")
        l_t3.setObjectName("fieldLabel")
        l_t3.setFixedWidth(84)
        l_t4 = QLabel("Chữ dưới 2:")
        l_t4.setObjectName("fieldLabel")
        l_t4.setFixedWidth(78)

        text_grid.addWidget(l_t1, 0, 0)
        text_grid.addWidget(self.title_edit, 0, 1)
        text_grid.addWidget(l_t2, 0, 2)
        text_grid.addWidget(self.subtitle_edit, 0, 3)

        text_grid.addWidget(l_t3, 1, 0)
        text_grid.addWidget(self.lower1_edit, 1, 1)
        text_grid.addWidget(l_t4, 1, 2)
        text_grid.addWidget(self.lower2_edit, 1, 3)
        bs_lay.addLayout(text_grid)

        # 3b. Bộ Font chữ cho tiêu đề & Cỡ chữ tiêu đề + Thêm font .ttf/.otf
        font_row = QHBoxLayout()
        font_row.setSpacing(8)
        f_lbl = QLabel("Font tiêu đề:")
        f_lbl.setObjectName("fieldLabel")
        f_lbl.setFixedWidth(84)
        font_row.addWidget(f_lbl)

        self.font_combo = QComboBox()
        _prep_combo(self.font_combo, 10)
        self._populate_font_combo()
        self.font_combo.currentIndexChanged.connect(self._on_field_edited)
        font_row.addWidget(self.font_combo, stretch=1)

        fs_lbl = QLabel("Cỡ tiêu đề:")
        fs_lbl.setObjectName("fieldLabel")
        font_row.addWidget(fs_lbl)

        self.title_size_spin = QSpinBox()
        self.title_size_spin.setRange(18, 220)
        self.title_size_spin.setSingleStep(2)
        self.title_size_spin.setSuffix(" px")
        self.title_size_spin.setValue(84)
        self.title_size_spin.setMinimumWidth(84)
        self.title_size_spin.setMinimumHeight(32)
        self.title_size_spin.setToolTip(
            "Cỡ chữ Tiêu đề trên (px ở 1080p). Có thể chỉnh trực tiếp cỡ cả 4 dòng chữ ngay trên Màn hình Mô phỏng 16:9."
        )
        self.title_size_spin.valueChanged.connect(self._on_field_edited)
        font_row.addWidget(self.title_size_spin)

        self.add_font_btn = QPushButton(" + Font")
        self.add_font_btn.setMinimumHeight(32)
        self.add_font_btn.setIcon(qta.icon("mdi6.format-font", color="#38BDF8"))
        self.add_font_btn.setToolTip("Thêm file font chữ (.ttf / .otf) từ ổ cứng vào bộ font")
        self.add_font_btn.clicked.connect(self._on_add_custom_font)
        font_row.addWidget(self.add_font_btn)
        bs_lay.addLayout(font_row)

        # 4a. Hai Icon kẹp số (Studio + Bộ Icon Microsoft Windows) + Tùy chỉnh Icon Size
        icon_row = QHBoxLayout()
        icon_row.setSpacing(8)
        ic_field_lbl = QLabel("Icon kẹp số:")
        ic_field_lbl.setObjectName("fieldLabel")
        ic_field_lbl.setFixedWidth(84)
        icon_row.addWidget(ic_field_lbl)

        self.left_icon_combo = QComboBox()
        self.right_icon_combo = QComboBox()
        self.left_icon_combo.setIconSize(QSize(18, 18))
        self.right_icon_combo.setIconSize(QSize(18, 18))
        _prep_combo(self.left_icon_combo, 8)
        _prep_combo(self.right_icon_combo, 8)
        self._populate_icon_combos()
        self.left_icon_combo.currentIndexChanged.connect(self._on_field_edited)
        self.right_icon_combo.currentIndexChanged.connect(self._on_field_edited)
        icon_row.addWidget(self.left_icon_combo, stretch=1)
        icon_row.addWidget(self.right_icon_combo, stretch=1)

        ics_lbl = QLabel("Cỡ icon:")
        ics_lbl.setObjectName("fieldLabel")
        icon_row.addWidget(ics_lbl)

        self.icon_size_spin = QSpinBox()
        self.icon_size_spin.setRange(40, 600)
        self.icon_size_spin.setSingleStep(10)
        self.icon_size_spin.setSuffix(" px")
        self.icon_size_spin.setValue(130)
        self.icon_size_spin.setMinimumWidth(92)
        self.icon_size_spin.setMinimumHeight(32)
        self.icon_size_spin.setToolTip("Tùy chỉnh kích thước 2 icon kẹp số đếm ngược (40 – 600 px ở 1080p)")
        self.icon_size_spin.valueChanged.connect(self._on_field_edited)
        icon_row.addWidget(self.icon_size_spin)
        bs_lay.addLayout(icon_row)

        # 4b. Video mờ đáy Intro — hỗ trợ chọn 1 hoặc NHIỀU video tự động gán theo STT
        vid_row = QHBoxLayout()
        vid_row.setSpacing(8)
        v_lbl = QLabel("Video mờ đáy:")
        v_lbl.setObjectName("fieldLabel")
        v_lbl.setFixedWidth(84)
        vid_row.addWidget(v_lbl)

        self.intro_video_edit = QLineEdit()
        self.intro_video_edit.setMinimumHeight(32)
        self.intro_video_edit.setPlaceholderText("Chọn 1 video hoặc chọn nhiều video để gán tự động theo STT...")
        self.intro_video_edit.textChanged.connect(self._on_intro_video_text_changed)
        vid_row.addWidget(self.intro_video_edit, stretch=1)

        self.browse_vid_btn = QPushButton(" Chọn Vid (STT)")
        self.browse_vid_btn.setMinimumHeight(32)
        self.browse_vid_btn.setIcon(qta.icon("mdi6.video-plus-outline", color="#38BDF8"))
        self.browse_vid_btn.setToolTip(
            "Chọn 1 video cho dòng hiện tại, hoặc chọn nhiều video (Ctrl/Shift) để tự động gán lần lượt theo thứ tự STT"
        )
        self.browse_vid_btn.clicked.connect(self._browse_intro_videos)
        vid_row.addWidget(self.browse_vid_btn)

        clear_vid_btn = QPushButton()
        clear_vid_btn.setIcon(qta.icon("mdi6.close", color="#94A3B8"))
        clear_vid_btn.setFixedSize(32, 32)
        clear_vid_btn.setToolTip("Xóa video đáy Intro của dòng đang chọn")
        clear_vid_btn.clicked.connect(lambda: self.intro_video_edit.setText(""))
        vid_row.addWidget(clear_vid_btn)
        bs_lay.addLayout(vid_row)

        # 4c. Tùy chỉnh đồng bộ Video mờ đáy (Khung hình, Độ mờ, Độ sáng & Thông số file) — tự hiện khi có video
        self.intro_video_opts_box = QWidget()
        self.intro_video_opts_box.setStyleSheet("background: transparent;")
        iv_box_lay = QVBoxLayout(self.intro_video_opts_box)
        iv_box_lay.setContentsMargins(92, 0, 0, 0)
        iv_box_lay.setSpacing(4)

        iv_ctrl_wrap = QWidget()
        iv_ctrl_wrap.setStyleSheet("background: transparent;")
        iv_ctrl_flow = FlowLayout(iv_ctrl_wrap, margin=0, h_spacing=8, v_spacing=4)

        fit_grp = QWidget()
        fit_grp.setStyleSheet("background: transparent;")
        fit_lay = QHBoxLayout(fit_grp)
        fit_lay.setContentsMargins(0, 0, 0, 0)
        fit_lay.setSpacing(5)
        fit_lbl = QLabel("Khung:")
        fit_lbl.setObjectName("fieldLabel")
        fit_lay.addWidget(fit_lbl)
        self.intro_video_fit_combo = QComboBox()
        _prep_combo(self.intro_video_fit_combo, 10)
        self.intro_video_fit_combo.setMinimumWidth(136)
        self.intro_video_fit_combo.setMinimumHeight(28)
        self.intro_video_fit_combo.addItem("Căn giữa (Phủ kín)", "crop")
        self.intro_video_fit_combo.addItem("Phủ kín (Phần đáy)", "crop_bottom")
        self.intro_video_fit_combo.addItem("Giữ trọn khung", "contain")
        self.intro_video_fit_combo.setToolTip(
            "Cách hiển thị video mờ đáy (đồng bộ 100% giữa Mô phỏng & Video xuất):\n"
            "• Căn giữa (Phủ kín): Phóng đầy chiều ngang, lấy dải giữa video (Mặc định).\n"
            "• Phủ kín (Phần đáy): Phóng đầy chiều ngang, ưu tiên lấy mép dưới video.\n"
            "• Giữ trọn khung: Hiển thị toàn bộ khung video, không cắt mất trên/dưới."
        )
        self.intro_video_fit_combo.currentIndexChanged.connect(self._on_field_edited)
        fit_lay.addWidget(self.intro_video_fit_combo)
        iv_ctrl_flow.addWidget(fit_grp)

        blur_grp = QWidget()
        blur_grp.setStyleSheet("background: transparent;")
        blur_lay = QHBoxLayout(blur_grp)
        blur_lay.setContentsMargins(0, 0, 0, 0)
        blur_lay.setSpacing(5)
        blur_lbl = QLabel("Độ mờ:")
        blur_lbl.setObjectName("fieldLabel")
        blur_lay.addWidget(blur_lbl)
        self.intro_video_blur_spin = QSpinBox()
        self.intro_video_blur_spin.setRange(0, 60)
        self.intro_video_blur_spin.setSingleStep(1)
        self.intro_video_blur_spin.setSuffix(" px")
        self.intro_video_blur_spin.setValue(1)
        self.intro_video_blur_spin.setMinimumWidth(82)
        self.intro_video_blur_spin.setMinimumHeight(28)
        self.intro_video_blur_spin.setToolTip("Mức làm mờ Gaussian của video đáy Intro (0 = sắc nét, 1 px = mặc định, tự quy đổi theo độ phân giải 540p/1080p/4K)")
        self.intro_video_blur_spin.valueChanged.connect(self._on_field_edited)
        blur_lay.addWidget(self.intro_video_blur_spin)
        iv_ctrl_flow.addWidget(blur_grp)

        op_grp = QWidget()
        op_grp.setStyleSheet("background: transparent;")
        op_lay = QHBoxLayout(op_grp)
        op_lay.setContentsMargins(0, 0, 0, 0)
        op_lay.setSpacing(5)
        op_lbl = QLabel("Độ sáng:")
        op_lbl.setObjectName("fieldLabel")
        op_lay.addWidget(op_lbl)
        self.intro_video_opacity_spin = QSpinBox()
        self.intro_video_opacity_spin.setRange(5, 100)
        self.intro_video_opacity_spin.setSingleStep(5)
        self.intro_video_opacity_spin.setSuffix("%")
        self.intro_video_opacity_spin.setValue(100)
        self.intro_video_opacity_spin.setMinimumWidth(80)
        self.intro_video_opacity_spin.setMinimumHeight(28)
        self.intro_video_opacity_spin.setToolTip("Độ sáng hiển thị của video mờ đáy (5% – 100%, mặc định 100%, khớp 1:1 với video xuất)")
        self.intro_video_opacity_spin.valueChanged.connect(self._on_field_edited)
        op_lay.addWidget(self.intro_video_opacity_spin)
        iv_ctrl_flow.addWidget(op_grp)

        iv_box_lay.addWidget(iv_ctrl_wrap)

        self.intro_video_meta_lbl = QLabel("")
        self.intro_video_meta_lbl.setObjectName("fieldLabel")
        self.intro_video_meta_lbl.setWordWrap(True)
        iv_box_lay.addWidget(self.intro_video_meta_lbl)

        self.intro_video_opts_box.setVisible(False)
        bs_lay.addWidget(self.intro_video_opts_box)
        main_lay.addWidget(self.black_screen_only_box)

        # === KHỐI 3: CẢNH CHÍNH & KHO ÂM THANH (đóng khung section card rõ ràng) ===
        audio_card = QFrame()
        audio_card.setObjectName("editorSectionBox")
        audio_card_lay = QVBoxLayout(audio_card)
        audio_card_lay.setContentsMargins(10, 6, 10, 6)
        audio_card_lay.setSpacing(6)

        self.sec3_lbl = QLabel("CẢNH CHÍNH & KHO ÂM THANH  •  (CLICK CHUỘT PHẢI ĐỂ NGHE THỬ / DỪNG ÂM THANH)")
        self.sec3_lbl.setObjectName("sectionKicker")
        audio_card_lay.addWidget(self.sec3_lbl)

        # 5a. Cảnh chính (chỉ dùng cho Black Screen; ở Motion ẩn đi vì dùng Video Motion 16:9)
        self.bs_visual_row_widget = QWidget()
        self.bs_visual_row_widget.setStyleSheet("background: transparent;")
        av_row1 = QHBoxLayout(self.bs_visual_row_widget)
        av_row1.setContentsMargins(0, 0, 0, 0)
        av_row1.setSpacing(8)
        vm_lbl = QLabel("Cảnh chính:")
        vm_lbl.setObjectName("fieldLabel")
        vm_lbl.setFixedWidth(84)
        av_row1.addWidget(vm_lbl)

        self.visual_mode_combo = QComboBox()
        _prep_combo(self.visual_mode_combo, 12)
        self.visual_mode_combo.addItem(
            qta.icon("mdi6.rectangle", color="#64748B"),
            "Màn hình Đen tuyệt đối (Pure Black)",
            "Pure Black Screen",
        )
        self.visual_mode_combo.addItem(
            qta.icon("mdi6.weather-pouring", color="#38BDF8"),
            "Mưa rơi nhẹ trên nền đen (Rain on Black)",
            "Rain on Black",
        )
        self.visual_mode_combo.currentIndexChanged.connect(self._on_field_edited)
        av_row1.addWidget(self.visual_mode_combo, stretch=1)
        audio_card_lay.addWidget(self.bs_visual_row_widget)

        # 5b. Nguồn âm & Tùy chọn Lặp âm thanh (Loop) + Phối sấm từ kho
        av_row2 = QHBoxLayout()
        av_row2.setSpacing(8)
        au_lbl = QLabel("Nguồn âm:")
        au_lbl.setObjectName("fieldLabel")
        au_lbl.setFixedWidth(84)
        av_row2.addWidget(au_lbl)

        self.preset_combo = QComboBox()
        _prep_combo(self.preset_combo, 12)
        for p_name in AUDIO_PRESET_NAMES:
            self.preset_combo.addItem(
                qta.icon("mdi6.music-box-multiple-outline", color="#38BDF8"),
                PRESET_LABELS_VN.get(p_name, p_name),
                p_name,
            )
        self.preset_combo.currentIndexChanged.connect(self._on_preset_selected)
        av_row2.addWidget(self.preset_combo, stretch=1)
        audio_card_lay.addLayout(av_row2)

        # 5b2. Tùy chọn nguồn âm (FlowLayout tự xuống dòng khi hẹp, không bao giờ tràn/đè)
        audio_opts_row = QHBoxLayout()
        audio_opts_row.setSpacing(8)
        opt_spacer = QLabel("")
        opt_spacer.setFixedWidth(84)
        audio_opts_row.addWidget(opt_spacer)

        audio_opts_wrap = QWidget()
        audio_opts_wrap.setStyleSheet("background: transparent;")
        audio_opts_flow = FlowLayout(audio_opts_wrap, margin=0, h_spacing=14, v_spacing=4)

        self.loop_audio_chk = QCheckBox("Lặp âm thanh nếu ngắn hơn video (Loop)")
        self.loop_audio_chk.setChecked(True)
        self.loop_audio_chk.setMinimumHeight(28)
        self.loop_audio_chk.setToolTip(
            "Bật: Tự động lặp lại tệp âm thanh liên tục cho đến hết thời lượng video.\n"
            "Tắt: Chỉ phát âm thanh 1 lần duy nhất; nếu tệp ngắn hơn video, phần còn lại sẽ im lặng."
        )
        self.loop_audio_chk.toggled.connect(self._on_field_edited)
        audio_opts_flow.addWidget(self.loop_audio_chk)

        self.thunder_chk = QCheckBox("Phối sấm từ kho")
        self.thunder_chk.setMinimumHeight(28)
        self.thunder_chk.toggled.connect(self._on_field_edited)
        audio_opts_flow.addWidget(self.thunder_chk)

        audio_opts_row.addWidget(audio_opts_wrap, stretch=1)
        audio_card_lay.addLayout(audio_opts_row)

        # 5c. Chọn âm thanh theo Mục, từ Kho âm thanh, hoặc từ Ổ cứng
        audio_file_row = QHBoxLayout()
        audio_file_row.setSpacing(6)
        af_lbl = QLabel("Mục & Kho âm:")
        af_lbl.setObjectName("fieldLabel")
        af_lbl.setFixedWidth(84)
        audio_file_row.addWidget(af_lbl)

        self.audio_cat_combo = QComboBox()
        _prep_combo(self.audio_cat_combo, 8)
        self.audio_cat_combo.setMinimumWidth(115)
        self.audio_cat_combo.setMaximumWidth(165)
        for cat in CATEGORIES:
            self.audio_cat_combo.addItem(CAT_VN.get(cat, cat), cat)
        self.audio_cat_combo.currentIndexChanged.connect(self._on_audio_category_changed)
        audio_file_row.addWidget(self.audio_cat_combo)

        self.library_audio_combo = QComboBox()
        _prep_combo(self.library_audio_combo, 8)
        self.library_audio_combo.currentIndexChanged.connect(self._on_library_audio_selected)
        audio_file_row.addWidget(self.library_audio_combo, stretch=1)

        self.pick_from_lib_btn = QPushButton(" Kho")
        self.pick_from_lib_btn.setMinimumHeight(32)
        self.pick_from_lib_btn.setIcon(qta.icon("mdi6.music-box-multiple-outline", color="#38BDF8"))
        self.pick_from_lib_btn.setToolTip("Mở Kho Âm Thanh để tìm kiếm, nghe thử và chọn file cho mục này")
        self.pick_from_lib_btn.clicked.connect(self._open_library_picker)
        audio_file_row.addWidget(self.pick_from_lib_btn)

        self.browse_audio_btn = QPushButton(" Ổ cứng")
        self.browse_audio_btn.setMinimumHeight(32)
        self.browse_audio_btn.setIcon(qta.icon("mdi6.file-music-outline", color="#38BDF8"))
        self.browse_audio_btn.setToolTip("Thêm và chọn trực tiếp file âm thanh từ ổ cứng vào mục này")
        self.browse_audio_btn.clicked.connect(self._browse_custom_audio)
        audio_file_row.addWidget(self.browse_audio_btn)

        self.clear_audio_btn = QPushButton()
        self.clear_audio_btn.setIcon(qta.icon("mdi6.close", color="#94A3B8"))
        self.clear_audio_btn.setFixedSize(32, 32)
        self.clear_audio_btn.setToolTip("Đặt lại mục đang chọn về Tự động lấy từ Kho")
        self.clear_audio_btn.clicked.connect(self._clear_category_audio)
        audio_file_row.addWidget(self.clear_audio_btn)
        audio_card_lay.addLayout(audio_file_row)
        main_lay.addWidget(audio_card)

        main_lay.addStretch(1)
        self.scroll_area.setWidget(scroll_content)
        outer_lay.addWidget(self.scroll_area, stretch=1)

        div3 = QFrame()
        div3.setObjectName("dividerLine")
        outer_lay.addWidget(div3)

        # 6. Hàng cuối gọn gàng: Nghe thử nhanh + Hoạt ảnh Sóng nhạc "Âm thanh" (chuột phải chỉnh âm lượng gốc) + Xuất thử 15s
        act_wrap = QWidget()
        act_wrap.setStyleSheet("background: transparent;")
        act_row = QHBoxLayout(act_wrap)
        act_row.setContentsMargins(0, 0, 0, 0)
        act_row.setSpacing(6)

        self.quick_audio_play_btn = QPushButton()
        self.quick_audio_play_btn.setObjectName("playTransportBtn")
        self.quick_audio_play_btn.setFixedSize(30, 30)
        self.quick_audio_play_btn.setIcon(qta.icon("mdi6.play", color="#FFFFFF"))
        self.quick_audio_play_btn.setToolTip("Nghe thử nhanh 6 giây âm thanh của dòng đang chọn")
        self.quick_audio_play_btn.clicked.connect(self._play_audio_preview)
        act_row.addWidget(self.quick_audio_play_btn)

        self.quick_audio_stop_btn = QPushButton()
        self.quick_audio_stop_btn.setObjectName("ghostBtn")
        self.quick_audio_stop_btn.setFixedSize(30, 30)
        self.quick_audio_stop_btn.setIcon(qta.icon("mdi6.stop", color="#94A3B8"))
        self.quick_audio_stop_btn.setToolTip("Dừng nghe thử âm thanh")
        self.quick_audio_stop_btn.clicked.connect(self._stop_audio_preview)
        act_row.addWidget(self.quick_audio_stop_btn)

        self.audio_label = QLabel("Âm thanh:")
        self.audio_label.setObjectName("fieldLabel")
        self.audio_label.setToolTip("Click chuột phải vào sóng nhạc để tăng/giảm âm lượng gốc cho video xuất")
        act_row.addWidget(self.audio_label)

        # Thanh trượt nội bộ (ẩn) giữ tương thích 100% với các tín hiệu/kiểm thử cũ
        self.rain_vol_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.rain_vol_slider.setRange(10, 150)
        self.rain_vol_slider.setValue(100)
        self.rain_vol_slider.setVisible(False)
        self.rain_vol_slider.valueChanged.connect(self._on_rain_vol_slider_changed)

        # Hoạt ảnh sóng nhạc phát sáng (thay thế thanh kéo ngang) + nhấp chuột phải chỉnh âm lượng gốc video xuất
        self.audio_waveform_bar = AudioWaveformBarWidget(self)
        self.audio_waveform_bar.set_volume_pct(100)
        self.audio_waveform_bar.volume_changed.connect(self._on_waveform_volume_changed)
        self.audio_waveform_bar.toggle_play_requested.connect(self._toggle_audio_preview)
        self.audio_waveform_bar.context_menu_requested.connect(self._show_audio_context_menu)
        act_row.addWidget(self.audio_waveform_bar, stretch=1)

        self.vol_pct_lbl = QLabel("100%")
        self.vol_pct_lbl.setObjectName("fieldLabel")
        self.vol_pct_lbl.setFixedWidth(38)
        self.vol_pct_lbl.setToolTip("Mức âm lượng gốc cho video xuất (Click chuột phải vào sóng nhạc để tùy chỉnh)")
        act_row.addWidget(self.vol_pct_lbl)

        self.test_render_btn = QPushButton(" Xuất Thử Nhanh (15s)")
        self.test_render_btn.setObjectName("accentToolBtn")
        self.test_render_btn.setMinimumHeight(30)
        self.test_render_btn.setIcon(qta.icon("mdi6.lightning-bolt", color="#38BDF8"))
        self.test_render_btn.setToolTip("Xuất thử nhanh 15 giây cảnh chính kèm Intro cho video đang chọn")
        self.test_render_btn.clicked.connect(lambda: self.test_render_requested.emit(15.0))
        act_row.addWidget(self.test_render_btn)

        outer_lay.addWidget(act_wrap)

        # Đồng bộ trạng thái đang phát của sóng nhạc với bộ phát nghe thử bất đồng bộ
        self._audio_player.playback_started.connect(lambda _lbl: self.set_audio_preview_playing(True))
        self._audio_player.playback_stopped.connect(lambda: self.set_audio_preview_playing(False))

        # Gắn menu chuột phải Nghe thử / Chỉnh âm lượng gốc video xuất cho khu vực âm thanh & bảng cấu hình
        self._bind_audio_context_menu(self)
        for audio_w in (
            self.preset_combo,
            self.audio_cat_combo,
            self.library_audio_combo,
            self.audio_label,
            self.vol_pct_lbl,
        ):
            self._bind_audio_context_menu(audio_w)

        self.refresh_library_choices()
        self._update_rate_control_ui()

    def set_audio_preview_playing(self, playing: bool):
        if hasattr(self, "audio_waveform_bar"):
            self.audio_waveform_bar.set_playing(bool(playing))

    def _toggle_audio_preview(self):
        if self.audio_waveform_bar.is_playing():
            self._stop_audio_preview()
        else:
            self._play_audio_preview()

    def _on_rain_vol_slider_changed(self, val: int):
        if hasattr(self, "audio_waveform_bar"):
            self.audio_waveform_bar.set_volume_pct(val, emit_signal=False)
        if hasattr(self, "vol_pct_lbl"):
            self.vol_pct_lbl.setText(f"{val}%")
        self._on_field_edited()

    def _on_waveform_volume_changed(self, val: int):
        if self.rain_vol_slider.value() != val:
            self.rain_vol_slider.setValue(val)
        else:
            self.vol_pct_lbl.setText(f"{val}%")
            self._on_field_edited()

    def set_export_volume_pct(self, pct: int):
        """Đặt mức âm lượng gốc cho video xuất (10% - 150%) và cập nhật đồng bộ sóng nhạc + model."""
        clamped = max(10, min(150, int(pct)))
        self.rain_vol_slider.setValue(clamped)
        self.audio_waveform_bar.set_volume_pct(clamped, emit_signal=False)
        self.vol_pct_lbl.setText(f"{clamped}%")

    def _bind_audio_context_menu(self, widget: QWidget):
        widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        widget.customContextMenuRequested.connect(
            lambda pos, w=widget: self._show_audio_context_menu(w.mapToGlobal(pos))
        )

    def _show_audio_context_menu(self, global_pos):
        menu = QMenu(self)

        # 1. Khối tăng / giảm âm lượng gốc cho video xuất (Slider kéo trực tiếp + nút -10% / +10%)
        vol_box = QWidget(menu)
        vol_box.setStyleSheet("background: transparent;")
        v_lay = QVBoxLayout(vol_box)
        v_lay.setContentsMargins(12, 8, 12, 8)
        v_lay.setSpacing(6)

        cur_pct = self.rain_vol_slider.value()
        hdr_row = QHBoxLayout()
        hdr_row.setContentsMargins(0, 0, 0, 0)
        hdr_lbl = QLabel("Âm lượng gốc video xuất:")
        hdr_lbl.setStyleSheet("color: #E2E8F0; font-weight: 700; font-size: 11.5px; background: transparent;")
        val_lbl = QLabel(f"{cur_pct}%")
        val_lbl.setStyleSheet("color: #38BDF8; font-weight: 700; font-size: 12px; background: transparent;")
        hdr_row.addWidget(hdr_lbl)
        hdr_row.addStretch()
        hdr_row.addWidget(val_lbl)
        v_lay.addLayout(hdr_row)

        ctrl_row = QHBoxLayout()
        ctrl_row.setContentsMargins(0, 0, 0, 0)
        ctrl_row.setSpacing(6)

        btn_minus = QPushButton("-10%")
        btn_minus.setObjectName("ghostBtn")
        btn_minus.setFixedSize(42, 24)
        btn_plus = QPushButton("+10%")
        btn_plus.setObjectName("ghostBtn")
        btn_plus.setFixedSize(42, 24)

        popup_slider = QSlider(Qt.Orientation.Horizontal, vol_box)
        popup_slider.setRange(10, 150)
        popup_slider.setValue(cur_pct)
        popup_slider.setMinimumWidth(145)

        def _apply_popup_vol(v: int):
            v_clamped = max(10, min(150, int(v)))
            val_lbl.setText(f"{v_clamped}%")
            if popup_slider.value() != v_clamped:
                popup_slider.blockSignals(True)
                popup_slider.setValue(v_clamped)
                popup_slider.blockSignals(False)
            self.set_export_volume_pct(v_clamped)

        popup_slider.valueChanged.connect(_apply_popup_vol)
        btn_minus.clicked.connect(lambda: _apply_popup_vol(popup_slider.value() - 10))
        btn_plus.clicked.connect(lambda: _apply_popup_vol(popup_slider.value() + 10))

        ctrl_row.addWidget(btn_minus)
        ctrl_row.addWidget(popup_slider, stretch=1)
        ctrl_row.addWidget(btn_plus)
        v_lay.addLayout(ctrl_row)

        wa_vol = QWidgetAction(menu)
        wa_vol.setDefaultWidget(vol_box)
        menu.addAction(wa_vol)

        # Mức nhanh cho âm lượng gốc video xuất
        preset_menu = menu.addMenu(qta.icon("mdi6.tune-vertical", color="#A855F7"), "Đặt nhanh mức âm lượng gốc")
        for lbl_p, pct_p in [
            ("Nhỏ dịu (40%)", 40),
            ("Nhẹ nhàng (70%)", 70),
            ("Chuẩn mặc định (100%)", 100),
            ("Tăng cường (125%)", 125),
            ("Tối đa (150%)", 150),
        ]:
            act_p = preset_menu.addAction(lbl_p)
            act_p.setCheckable(True)
            act_p.setChecked(cur_pct == pct_p)
            act_p.triggered.connect(lambda _, pv=pct_p: self.set_export_volume_pct(pv))

        menu.addSeparator()

        act_play = menu.addAction(
            qta.icon("mdi6.volume-high", color="#38BDF8"),
            "Nghe thử âm thanh đang chọn (6s)",
        )
        act_play.triggered.connect(self._play_audio_preview)

        act_stop = menu.addAction(
            qta.icon("mdi6.stop", color="#94A3B8"),
            "Dừng nghe thử",
        )
        act_stop.triggered.connect(self._stop_audio_preview)

        menu.addSeparator()

        act_lib = menu.addAction(
            qta.icon("mdi6.auto-fix", color="#38BDF8"),
            "Mở Kho Hiệu Ứng (Kho Âm Thanh)...",
        )
        act_lib.triggered.connect(self._open_library_picker)

        menu.exec(global_pos)

    def _populate_icon_combos(self):
        icons_dir = self.base_dir / "assets" / "icons"
        self.left_icon_combo.blockSignals(True)
        self.right_icon_combo.blockSignals(True)
        self.left_icon_combo.clear()
        self.right_icon_combo.clear()
        for label, fname in self.intro_renderer.list_available_icons():
            png_p = icons_dir / fname
            qic = QIcon(str(png_p)) if png_p.exists() else qta.icon("mdi6.weather-rainy", color="#38BDF8")
            self.left_icon_combo.addItem(qic, label, fname)
            self.right_icon_combo.addItem(qic, label, fname)
        self.left_icon_combo.blockSignals(False)
        self.right_icon_combo.blockSignals(False)

    def refresh_icon_choices(self):
        """Reloads icon combos from assets/icons while preserving current selections."""
        prev_l = self.current_row.left_rain_icon if self.current_row else self.left_icon_combo.currentData()
        prev_r = self.current_row.right_rain_icon if self.current_row else self.right_icon_combo.currentData()
        self._populate_icon_combos()
        self.left_icon_combo.blockSignals(True)
        self.right_icon_combo.blockSignals(True)
        if prev_l:
            il = self.left_icon_combo.findData(prev_l)
            if il >= 0:
                self.left_icon_combo.setCurrentIndex(il)
        if prev_r:
            ir = self.right_icon_combo.findData(prev_r)
            if ir >= 0:
                self.right_icon_combo.setCurrentIndex(ir)
        self.left_icon_combo.blockSignals(False)
        self.right_icon_combo.blockSignals(False)

    def set_empty_state(self, is_empty: bool):
        self.setEnabled(not is_empty)
        if is_empty:
            self.section_title.setText("DANH SÁCH TRỐNG — HÃY BẤM 'THÊM' HOẶC '30 MẪU GỐC'")

    def load_row(self, row: VideoRowConfig):
        self.flush_pending_edits()
        self.set_empty_state(False)
        self._loading = True
        self.current_row = row
        self.section_title.setText(f"CẤU HÌNH CHI TIẾT VIDEO #{row.row_id:02d}")

        self.enabled_chk.setChecked(row.enabled)
        self.filename_edit.setText(row.output_filename)
        clamped_h = max(0, min(15, int(row.duration_hours)))
        self.hours_spin.setValue(clamped_h)
        self.mins_spin.setValue(0 if clamped_h >= 15 else max(0, min(59, int(row.duration_minutes))))
        self.secs_spin.setValue(0 if clamped_h >= 15 else max(0, min(59, int(row.duration_seconds))))
        self.mins_spin.setEnabled(clamped_h < 15)
        self.secs_spin.setEnabled(clamped_h < 15)
        self._sync_quick_hour_highlights()

        v_codec = str(getattr(row, "video_codec", "h265") or "h265").strip().lower().replace(".", "")
        idx_vc = self.video_codec_combo.findData("h264" if v_codec in ("h264", "avc", "avc1", "x264") else "h265")
        if idx_vc >= 0:
            self.video_codec_combo.setCurrentIndex(idx_vc)
        rc_val = "cbr" if str(getattr(row, "rate_control", "vbr") or "vbr").strip().lower() == "cbr" else "vbr"
        idx_rc = self.rate_control_combo.findData(rc_val)
        if idx_rc >= 0:
            self.rate_control_combo.setCurrentIndex(idx_rc)
        self.video_bitrate_spin.setValue(max(300, min(50000, int(getattr(row, "video_bitrate_kbps", 3500) or 3500))))
        self._update_rate_control_ui()

        self.intro_enabled_chk.setChecked(row.intro_enabled)
        self.cd_start_spin.setValue(max(1, min(10, int(row.countdown_start))))
        self.sec_per_num_spin.setValue(row.seconds_per_number)
        idx_cds = self.cd_style_combo.findData(getattr(row, "countdown_style", "classic"))
        if idx_cds >= 0:
            self.cd_style_combo.setCurrentIndex(idx_cds)

        self.title_edit.setText(row.intro_title)
        self.subtitle_edit.setText(row.intro_subtitle)
        self.lower1_edit.setText(row.intro_lower_text_1)
        self.lower2_edit.setText(row.intro_lower_text_2)

        font_val = row.font_name or "Arial-Bold.ttf"
        idx_f = self.font_combo.findData(font_val)
        if idx_f < 0:
            self.font_combo.addItem(Path(font_val).stem, font_val)
            idx_f = self.font_combo.findData(font_val)
        if idx_f >= 0:
            self.font_combo.setCurrentIndex(idx_f)
        self.title_size_spin.setValue(int(row.title_font_size))

        idx_l = self.left_icon_combo.findData(row.left_rain_icon)
        if idx_l >= 0:
            self.left_icon_combo.setCurrentIndex(idx_l)
        idx_r = self.right_icon_combo.findData(row.right_rain_icon)
        if idx_r >= 0:
            self.right_icon_combo.setCurrentIndex(idx_r)
        self.icon_size_spin.setValue(max(40, min(600, int(row.icon_size))))
        self.intro_video_edit.setText(row.intro_video_path)
        idx_ivf = self.intro_video_fit_combo.findData(getattr(row, "intro_video_fit", "crop") or "crop")
        if idx_ivf >= 0:
            self.intro_video_fit_combo.setCurrentIndex(idx_ivf)
        self.intro_video_blur_spin.setValue(max(0, min(60, int(round(float(getattr(row, "intro_video_blur", 1.0)))))))
        self.intro_video_opacity_spin.setValue(
            max(5, min(100, int(round(float(getattr(row, "intro_video_opacity", 1.0)) * 100.0))))
        )
        self._refresh_intro_video_meta_label()

        # Motion mode fields
        self.motion_video_edit.setText(getattr(row, "motion_video_path", "") or "")
        self.motion_loop_video_chk.setChecked(bool(getattr(row, "motion_loop_video", True)))
        self.motion_mute_src_chk.setChecked(bool(getattr(row, "motion_mute_source_audio", True)))
        idx_mf = self.motion_fit_combo.findData(getattr(row, "motion_video_fit", "cover") or "cover")
        if idx_mf >= 0:
            self.motion_fit_combo.setCurrentIndex(idx_mf)
        self._apply_studio_mode_ui("motion" if row.is_motion_mode else "black_screen")
        self._refresh_motion_meta_label()

        idx_vm = self.visual_mode_combo.findData(row.visual_mode)
        if idx_vm >= 0:
            self.visual_mode_combo.setCurrentIndex(idx_vm)

        preset_val = row.audio_preset if row.audio_preset in AUDIO_PRESET_NAMES else "Library Audio"
        idx_p = self.preset_combo.findData(preset_val)
        if idx_p >= 0:
            self.preset_combo.setCurrentIndex(idx_p)
        self.thunder_chk.setChecked(row.thunder_enabled)
        self.thunder_chk.setEnabled(preset_val == "Library Mix")
        self.loop_audio_chk.setChecked(bool(getattr(row, "loop_audio", True)))
        vol_val = max(10, min(150, int(round(row.rain_base_gain * 100))))
        self.rain_vol_slider.setValue(vol_val)
        self.audio_waveform_bar.set_volume_pct(vol_val, emit_signal=False)
        self.vol_pct_lbl.setText(f"{vol_val}%")
        self.refresh_library_choices()
        self._update_rate_control_ui()

        self._loading = False

    def sync_style_fields_from_row(self):
        """Syncs font size controls from current_row when edited directly on the 16:9 simulator."""
        if self.current_row is None:
            return
        prev = self._loading
        self._loading = True
        try:
            self.title_size_spin.setValue(max(18, min(220, int(self.current_row.title_font_size))))
            self.icon_size_spin.setValue(max(40, min(600, int(self.current_row.icon_size))))
        finally:
            self._loading = prev

    def _load_reset_icon_pixmap(self) -> QPixmap:
        icon_p = self.base_dir / "assets" / "icons" / "ui_reset_arrows.png"
        if icon_p.is_file():
            pm = QPixmap(str(icon_p))
            if not pm.isNull():
                return pm.scaled(32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return qta.icon("mdi6.autorenew", color="#38BDF8").pixmap(32, 32)

    def _animate_reset_icon_spin(self):
        """Hiệu ứng xoay mượt 360° biểu tượng Reset khi người dùng đặt lại cấu hình chi tiết."""
        import os as _os
        if _os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen" or self._reset_icon_pm.isNull():
            return
        if self._reset_spin_anim is not None:
            self._reset_spin_anim.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(360)
        anim.setStartValue(0.0)
        anim.setEndValue(360.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        base_pm = self._reset_icon_pm

        def _on_angle(val):
            tr = QTransform().rotate(float(val))
            rot = base_pm.transformed(tr, Qt.TransformationMode.SmoothTransformation)
            # Cắt trung tâm về đúng kích thước gốc tránh rung giật icon
            cx = max(0, (rot.width() - base_pm.width()) // 2)
            cy = max(0, (rot.height() - base_pm.height()) // 2)
            cropped = rot.copy(cx, cy, min(base_pm.width(), rot.width()), min(base_pm.height(), rot.height()))
            self.reset_detail_btn.setIcon(QIcon(cropped))

        anim.valueChanged.connect(_on_angle)
        anim.finished.connect(lambda: self.reset_detail_btn.setIcon(QIcon(base_pm)))
        self._reset_spin_anim = anim
        anim.start()

    def reset_current_row_defaults(self):
        """Đặt lại toàn bộ thông số cấu hình chi tiết về mặc định gốc của chế độ hiện tại (Black Screen hoặc Motion 16:9)."""
        if self.current_row is None:
            return
        r = self.current_row
        keep_id = r.row_id
        keep_enabled = r.enabled
        keep_filename = r.output_filename
        keep_seed = r.random_seed
        is_motion = r.is_motion_mode

        if is_motion:
            fresh = VideoRowConfig(
                row_id=keep_id,
                enabled=keep_enabled,
                output_filename=keep_filename,
                duration_hours=8,
                duration_minutes=0,
                duration_seconds=0,
                studio_mode="motion",
                intro_enabled=False,
                motion_video_path="",
                motion_video_fit="cover",
                motion_loop_video=True,
                motion_mute_source_audio=True,
                video_codec="h265",
                rate_control="cbr",
                video_bitrate_kbps=3500,
                audio_preset="Library Audio",
                rain_base_gain=1.0,
                loop_audio=True,
                random_seed=keep_seed,
            )
            mode_vn = "Motion 16:9"
        else:
            fresh = VideoRowConfig(
                row_id=keep_id,
                enabled=keep_enabled,
                output_filename=keep_filename,
                duration_hours=8,
                duration_minutes=0,
                duration_seconds=0,
                studio_mode="black_screen",
                video_codec="h265",
                rate_control="cbr",
                video_bitrate_kbps=3500,
                intro_video_fit="crop",
                intro_video_blur=1.0,
                intro_video_opacity=1.0,
                random_seed=keep_seed,
            )
            mode_vn = "Black Screen"

        # Chép toàn bộ trường cấu hình mặc định vào đối tượng dòng hiện tại (giữ nguyên tham chiếu trong self.rows)
        for f_name in VideoRowConfig.__dataclass_fields__:
            if f_name in ("status", "progress", "error_message", "last_output_path"):
                continue
            val = getattr(fresh, f_name)
            setattr(r, f_name, dict(val) if isinstance(val, dict) else val)

        self._animate_reset_icon_spin()
        self.load_row(r)
        self.row_updated.emit()
        self.row_reset_completed.emit(
            f"Đã đặt lại cấu hình chi tiết gốc ({mode_vn}) cho Video #{r.row_id:02d}"
        )

    def _sync_quick_hour_highlights(self):
        cur_h = self.hours_spin.value()
        cur_m = self.mins_spin.value()
        cur_s = self.secs_spin.value()
        exact_hour = (cur_m == 0 and cur_s == 0 and 1 <= cur_h <= 15)
        self.duration_preset_combo.blockSignals(True)
        if exact_hour:
            idx = self.duration_preset_combo.findData(cur_h)
            if idx >= 0:
                self.duration_preset_combo.setCurrentIndex(idx)
        else:
            custom_idx = self.duration_preset_combo.findData(0)
            if custom_idx >= 0:
                self.duration_preset_combo.setItemText(
                    custom_idx,
                    f"Tùy chỉnh ({cur_h:02d}:{cur_m:02d}:{cur_s:02d})",
                )
                self.duration_preset_combo.setCurrentIndex(custom_idx)
        self.duration_preset_combo.blockSignals(False)

    def _on_duration_preset_selected(self):
        if self._loading:
            return
        val = self.duration_preset_combo.currentData()
        if isinstance(val, int) and 1 <= val <= 15:
            self._set_quick_hours(val)

    def _on_duration_spin_changed(self):
        # Đảm bảo thời lượng tối đa đúng 15 giờ 0 phút 0 giây
        at_max = self.hours_spin.value() >= 15
        if at_max:
            self.mins_spin.blockSignals(True)
            self.secs_spin.blockSignals(True)
            self.mins_spin.setValue(0)
            self.secs_spin.setValue(0)
            self.mins_spin.blockSignals(False)
            self.secs_spin.blockSignals(False)
        self.mins_spin.setEnabled(not at_max)
        self.secs_spin.setEnabled(not at_max)
        self._sync_quick_hour_highlights()
        self._on_field_edited()

    def _set_quick_hours(self, hrs: int):
        h = max(1, min(15, int(hrs)))
        self.hours_spin.blockSignals(True)
        self.mins_spin.blockSignals(True)
        self.secs_spin.blockSignals(True)
        self.hours_spin.setValue(h)
        self.mins_spin.setValue(0)
        self.secs_spin.setValue(0)
        self.hours_spin.blockSignals(False)
        self.mins_spin.blockSignals(False)
        self.secs_spin.blockSignals(False)
        self._on_duration_spin_changed()
        self.flush_pending_edits()

    def _flush_debounced_emit(self):
        if self._pending_emit:
            self._pending_emit = False
            self.row_updated.emit()

    def flush_pending_edits(self):
        """Phát ngay các thay đổi đang gom để không mất dữ liệu khi chuyển dòng hoặc bắt đầu xuất."""
        if self._emit_debounce_timer.isActive():
            self._emit_debounce_timer.stop()
        if self._pending_emit:
            self._pending_emit = False
            self.row_updated.emit()

    def _update_rate_control_ui(self):
        is_cbr = (self.rate_control_combo.currentData() or "vbr") == "cbr"
        codec_lbl = "H.264" if (self.video_codec_combo.currentData() or "h265") == "h264" else "H.265"
        self.video_bitrate_spin.setEnabled(is_cbr)
        for btn in self._cbr_preset_btns.values():
            btn.setVisible(is_cbr)
        if is_cbr:
            br_k = int(self.video_bitrate_spin.value())
            br_txt = f"{br_k / 1000.0:.1f}M" if br_k >= 1000 else f"{br_k}k"
            self.codec_summary_badge.setText(f"{codec_lbl} • CBR {br_txt}")
        else:
            self.codec_summary_badge.setText(f"{codec_lbl} • VBR")

    def _on_codec_or_rc_changed(self):
        self._update_rate_control_ui()
        self._on_field_edited()

    def _on_preset_selected(self):
        if self._loading:
            return
        preset_name = self.preset_combo.currentData() or "Library Audio"
        self.current_row.audio_preset = preset_name
        self.current_row.procedural_gain = 0.0
        if preset_name == "Library Audio":
            self._loading = True
            self.current_row.rain_base_gain = 1.0
            self.current_row.thunder_enabled = False
            self.thunder_chk.setChecked(False)
            self.thunder_chk.setEnabled(False)
            self.rain_vol_slider.setValue(100)
            self._loading = False
        else:
            self.thunder_chk.setEnabled(True)
            if preset_name in self.audio_presets:
                p = self.audio_presets[preset_name]
                self._loading = True
                self.current_row.rain_base_gain = float(p.get("rain_base_gain", 0.85))
                self.current_row.droplet_gain = float(p.get("droplet_gain", 0.25))
                self.current_row.wind_gain = float(p.get("wind_gain", 0.20))
                self.current_row.thunder_gain = float(p.get("thunder_gain", 0.0))
                self.current_row.master_gain = float(p.get("master_gain", 0.90))
                self.thunder_chk.setChecked(bool(p.get("thunder_enabled", False)))
                self.rain_vol_slider.setValue(int(round(self.current_row.rain_base_gain * 100)))
                self._loading = False
        self._on_field_edited()

    def _on_field_edited(self):
        if self._loading:
            return
        r = self.current_row
        r.enabled = self.enabled_chk.isChecked()
        r.output_filename = self.filename_edit.text().strip()
        r.duration_hours = self.hours_spin.value()
        r.duration_minutes = self.mins_spin.value()
        r.duration_seconds = self.secs_spin.value()
        r.video_codec = self.video_codec_combo.currentData() or "h265"
        r.rate_control = self.rate_control_combo.currentData() or "vbr"
        r.video_bitrate_kbps = int(self.video_bitrate_spin.value())

        r.intro_enabled = self.intro_enabled_chk.isChecked()
        r.countdown_start = self.cd_start_spin.value()
        r.seconds_per_number = self.sec_per_num_spin.value()
        r.countdown_style = self.cd_style_combo.currentData() or "classic"

        r.intro_title = self.title_edit.text()
        r.intro_subtitle = self.subtitle_edit.text()
        r.intro_lower_text_1 = self.lower1_edit.text()
        r.intro_lower_text_2 = self.lower2_edit.text()
        r.font_name = self.font_combo.currentData() or "Arial-Bold.ttf"
        r.title_font_size = int(self.title_size_spin.value())

        r.left_rain_icon = self.left_icon_combo.currentData() or "rain_cloud.png"
        r.right_rain_icon = self.right_icon_combo.currentData() or "rain_cloud.png"
        r.icon_size = int(self.icon_size_spin.value())
        r.intro_video_path = self.intro_video_edit.text().strip()
        r.intro_video_fit = self.intro_video_fit_combo.currentData() or "crop"
        r.intro_video_blur = float(self.intro_video_blur_spin.value())
        r.intro_video_opacity = round(self.intro_video_opacity_spin.value() / 100.0, 3)
        r.studio_mode = "motion" if self.mode_motion_btn.isChecked() else "black_screen"
        r.motion_video_path = self.motion_video_edit.text().strip()
        r.motion_loop_video = self.motion_loop_video_chk.isChecked()
        r.motion_mute_source_audio = self.motion_mute_src_chk.isChecked()
        r.motion_video_fit = self.motion_fit_combo.currentData() or "cover"

        r.visual_mode = self.visual_mode_combo.currentData() or "Pure Black Screen"
        r.audio_preset = self.preset_combo.currentData() or "Library Audio"
        r.procedural_gain = 0.0
        r.loop_audio = self.loop_audio_chk.isChecked()
        r.thunder_enabled = self.thunder_chk.isChecked() if r.audio_preset == "Library Mix" else False
        if r.thunder_enabled and r.thunder_gain < 0.1:
            r.thunder_gain = 0.55
        r.rain_base_gain = round(self.rain_vol_slider.value() / 100.0, 2)
        self.vol_pct_lbl.setText(f"{self.rain_vol_slider.value()}%")
        if r.is_motion_mode:
            self._refresh_motion_meta_label()
        elif r.intro_video_path:
            self._refresh_intro_video_meta_label()

        # Gom mượt các lần gõ chữ / kéo slider liên tiếp (55ms) để thao tác đa nhiệm đạt 120Hz không giật
        sender = self.sender()
        is_rapid_input = isinstance(sender, (QLineEdit, QSpinBox, QDoubleSpinBox, QSlider))
        if is_rapid_input:
            self._pending_emit = True
            self._emit_debounce_timer.start()
        else:
            if self._emit_debounce_timer.isActive():
                self._emit_debounce_timer.stop()
            self._pending_emit = False
            self.row_updated.emit()

    def _populate_font_combo(self):
        current = self.font_combo.currentData() if self.font_combo.count() else None
        self.font_combo.blockSignals(True)
        self.font_combo.clear()
        for label, fname in self.intro_renderer.list_available_fonts():
            self.font_combo.addItem(label, fname)
        if current:
            idx = self.font_combo.findData(current)
            if idx >= 0:
                self.font_combo.setCurrentIndex(idx)
        self.font_combo.blockSignals(False)

    def _on_add_custom_font(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn file font chữ (.ttf / .otf) cho tiêu đề",
            self._last_font_dir,
            "Font Chữ (*.ttf *.otf)",
        )
        if not path:
            return
        src = Path(path)
        self._last_font_dir = str(src.parent)
        fonts_dir = self.base_dir / "assets" / "fonts"
        fonts_dir.mkdir(parents=True, exist_ok=True)
        dst = fonts_dir / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        self._populate_font_combo()
        idx = self.font_combo.findData(dst.name)
        if idx >= 0:
            self.font_combo.setCurrentIndex(idx)
        self._on_field_edited()

    def refresh_library_choices(self):
        cat = self.audio_cat_combo.currentData() or "rain"
        locked_path = self.current_row.locked_assets.get(cat, "")
        self.library_audio_combo.blockSignals(True)
        self.library_audio_combo.clear()
        self.library_audio_combo.addItem("Tự động (lấy từ kho nạp sẵn theo STT)", "")
        assets = self.library.get_by_category(cat)
        for a in assets:
            self.library_audio_combo.addItem(f"{a.name} ({a.duration_sec:.1f}s)", a.path)
        if locked_path:
            idx = self.library_audio_combo.findData(locked_path)
            if idx < 0:
                self.library_audio_combo.addItem(f"{Path(locked_path).name} (tệp riêng)", locked_path)
                idx = self.library_audio_combo.findData(locked_path)
            if idx >= 0:
                self.library_audio_combo.setCurrentIndex(idx)
            self.library_audio_combo.setToolTip(locked_path)
        else:
            self.library_audio_combo.setCurrentIndex(0)
            self.library_audio_combo.setToolTip("Tự động lấy file có sẵn trong Kho Âm Thanh theo STT")
        self.library_audio_combo.blockSignals(False)

    def _on_audio_category_changed(self):
        self.refresh_library_choices()
        self._update_rate_control_ui()

    def _on_library_audio_selected(self):
        if self._loading:
            return
        cat = self.audio_cat_combo.currentData() or "rain"
        chosen = self.library_audio_combo.currentData() or ""
        self.set_locked_audio(cat, chosen)

    def set_locked_audio(self, category: str, file_path: str):
        if category not in CATEGORIES:
            category = "rain"
        idx_cat = self.audio_cat_combo.findData(category)
        if idx_cat >= 0 and self.audio_cat_combo.currentIndex() != idx_cat:
            self.audio_cat_combo.blockSignals(True)
            self.audio_cat_combo.setCurrentIndex(idx_cat)
            self.audio_cat_combo.blockSignals(False)
        if file_path:
            self.current_row.locked_assets[category] = file_path
        else:
            self.current_row.locked_assets.pop(category, None)
        self.refresh_library_choices()
        self._update_rate_control_ui()
        self.row_updated.emit()

    def _open_library_picker(self):
        cat = self.audio_cat_combo.currentData() or "rain"
        dlg = QDialog(self)
        dlg.setWindowTitle("Chọn Âm Thanh từ Kho Âm Thanh")
        dlg.setWindowIcon(qta.icon("mdi6.music-box-multiple-outline", color="#38BDF8"))
        dlg.resize(960, 560)
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(0, 0, 0, 0)
        backdrop = LiquidGlassBackdrop(dlg, glass_enabled=True, animate=True)
        outer.addWidget(backdrop)
        lay = QVBoxLayout(backdrop)
        lay.setContentsMargins(12, 12, 12, 12)
        picker = AudioLibraryWidget(
            self.library, backdrop, initial_category=cat, selection_mode=True
        )
        chosen_holder: Dict[str, str] = {}

        def on_chosen(path: str, chosen_cat: str):
            chosen_holder["path"] = path
            chosen_holder["cat"] = chosen_cat
            dlg.accept()

        picker.asset_chosen.connect(on_chosen)
        picker.asset_renamed.connect(self.audio_asset_renamed.emit)
        picker.library_changed.connect(self.refresh_library_choices)
        lay.addWidget(picker)
        apply_windows_glass_frame(dlg, enable_backdrop=True)
        if dlg.exec() == QDialog.DialogCode.Accepted and chosen_holder.get("path"):
            self.set_locked_audio(chosen_holder["cat"], chosen_holder["path"])
        else:
            self.refresh_library_choices()
        self._update_rate_control_ui()

    def _clear_category_audio(self):
        cat = self.audio_cat_combo.currentData() or "rain"
        self.set_locked_audio(cat, "")

    def _browse_custom_audio(self):
        cat = self.audio_cat_combo.currentData() or "rain"
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Chọn file âm thanh từ ổ cứng vào mục '{CAT_VN.get(cat, cat)}'",
            self._last_audio_dir,
            "File Âm Thanh (*.wav *.flac *.mp3 *.ogg *.m4a);;Tất cả file (*.*)",
        )
        if path:
            p = Path(path)
            self._last_audio_dir = str(p.parent)
            info = self.library.add_file(p, cat)
            if info is None:
                QMessageBox.warning(
                    self,
                    "File âm thanh không hợp lệ",
                    f"Không thể đọc file âm thanh đã chọn:\n{path}",
                )
                return
            self.set_locked_audio(cat, info.path)

    def _apply_studio_mode_ui(self, mode: str):
        is_motion = str(mode or "black_screen").strip().lower() == "motion"
        self.mode_black_btn.blockSignals(True)
        self.mode_motion_btn.blockSignals(True)
        self.mode_black_btn.setChecked(not is_motion)
        self.mode_motion_btn.setChecked(is_motion)
        self.mode_black_btn.blockSignals(False)
        self.mode_motion_btn.blockSignals(False)

        self.black_screen_only_box.setVisible(not is_motion)
        self.bs_visual_row_widget.setVisible(not is_motion)
        self.motion_only_box.setVisible(is_motion)

        if is_motion:
            self.sec1_lbl.setText("THỜI LƯỢNG XUẤT MOTION (TÙY CHỈNH 1H – 15H • NHÂN LẶP TỰ ĐỘNG)")
            self.sec3_lbl.setText("ÂM THANH SOUND EFFECT (KHO ÂM THANH & LOOP  •  CLICK PHẢI NGHE THỬ)")
            self.mode_hint_badge.setText("Motion • Loop 1g–15g")
            self.test_render_btn.setToolTip("Xuất thử nhanh 15 giây video Motion 16:9 kèm lớp âm thanh Sound Effect")
        else:
            self.sec1_lbl.setText("THỜI LƯỢNG & MÃ HÓA VIDEO (TỐI ĐA 15 GIỜ)")
            self.sec3_lbl.setText("CẢNH CHÍNH & KHO ÂM THANH  •  (CLICK CHUỘT PHẢI ĐỂ NGHE THỬ / DỪNG ÂM THANH)")
            self.mode_hint_badge.setText("Black Screen • Intro")
            self.test_render_btn.setToolTip("Xuất thử nhanh 15 giây cảnh chính kèm Intro cho video đang chọn")

    def set_studio_mode(self, mode: str, emit_update: bool = True):
        norm = "motion" if str(mode or "").strip().lower() == "motion" else "black_screen"
        self._apply_studio_mode_ui(norm)
        if self.current_row is not None:
            self.current_row.studio_mode = norm
        self._refresh_motion_meta_label()
        if emit_update and not self._loading:
            self.studio_mode_changed.emit(norm)
            self.row_updated.emit()

    def _on_motion_video_text_changed(self):
        self._refresh_motion_meta_label()
        self._on_field_edited()

    def _refresh_motion_meta_label(self):
        mpath = self.motion_video_edit.text().strip()
        if not mpath:
            self.motion_meta_lbl.setStyleSheet("")
            self.motion_meta_lbl.setText(
                "Chưa chọn video nguồn — Bấm 'Chọn Video (Ổ cứng)' để đưa video (~30s, tới ~100MB+) lên màn hình mô phỏng 16:9"
            )
            return
        cached = get_cached_motion_video_metadata(mpath)
        if cached is not None:
            self._apply_motion_meta_to_label(mpath, cached)
            return
        if not Path(mpath).is_file():
            self.motion_meta_lbl.setStyleSheet("color: #F87171; font-weight: 600;")
            self.motion_meta_lbl.setText(f"⚠ Không tìm thấy file: {Path(mpath).name}")
            return
        # Chạy ffprobe ở luồng nền để không làm khựng thao tác trên UI
        self.motion_meta_lbl.setStyleSheet("color: #38BDF8; font-weight: 600;")
        self.motion_meta_lbl.setText(f"⏳ Đang đọc thông số video: {Path(mpath).name}...")
        self._start_async_meta_probe(mpath)

    def _start_async_meta_probe(self, mpath: str):
        if self._meta_probe_thread is not None and self._meta_probe_thread.isRunning():
            self._pending_meta_path = mpath
            return
        self._pending_meta_path = ""
        th = _MotionMetaProbeThread(mpath, parent=self)
        th.meta_ready.connect(self._on_async_meta_ready)
        th.finished.connect(self._on_async_meta_finished)
        self._meta_probe_thread = th
        th.start()

    def _on_async_meta_ready(self, probed_path: str, meta: dict):
        if self.motion_video_edit.text().strip() == probed_path:
            self._apply_motion_meta_to_label(probed_path, meta)

    def _on_async_meta_finished(self):
        if self._pending_meta_path:
            nxt = self._pending_meta_path
            self._pending_meta_path = ""
            if self.motion_video_edit.text().strip() == nxt:
                cached = get_cached_motion_video_metadata(nxt)
                if cached is not None:
                    self._apply_motion_meta_to_label(nxt, cached)
                else:
                    self._start_async_meta_probe(nxt)

    def wait_background_probes(self, timeout_ms: int = 2000):
        if self._meta_probe_thread is not None and self._meta_probe_thread.isRunning():
            self._meta_probe_thread.wait(timeout_ms)
        if self._intro_vid_probe_thread is not None and self._intro_vid_probe_thread.isRunning():
            self._intro_vid_probe_thread.wait(timeout_ms)

    def _on_intro_video_text_changed(self):
        self._refresh_intro_video_meta_label()
        self._on_field_edited()

    def _refresh_intro_video_meta_label(self):
        vpath = self.intro_video_edit.text().strip()
        has_path = bool(vpath)
        self.intro_video_opts_box.setVisible(has_path)
        if not has_path:
            self.intro_video_meta_lbl.setText("")
            return
        cached = get_cached_intro_video_metadata(vpath)
        if cached is not None:
            self._apply_intro_video_meta_to_label(vpath, cached)
            return
        if not Path(vpath).is_file():
            self.intro_video_meta_lbl.setStyleSheet("color: #F87171; font-weight: 600;")
            self.intro_video_meta_lbl.setText(f"⚠ Không tìm thấy video mờ đáy: {Path(vpath).name}")
            return
        self.intro_video_meta_lbl.setStyleSheet("color: #38BDF8; font-weight: 600;")
        self.intro_video_meta_lbl.setText(f"⏳ Đang kiểm tra video mờ đáy: {Path(vpath).name}...")
        self._start_async_intro_vid_probe(vpath)

    def _start_async_intro_vid_probe(self, vpath: str):
        if self._intro_vid_probe_thread is not None and self._intro_vid_probe_thread.isRunning():
            self._pending_intro_vid_path = vpath
            return
        self._pending_intro_vid_path = ""
        th = _IntroVideoMetaProbeThread(vpath, parent=self)
        th.meta_ready.connect(self._on_async_intro_vid_meta_ready)
        th.finished.connect(self._on_async_intro_vid_meta_finished)
        self._intro_vid_probe_thread = th
        th.start()

    def _on_async_intro_vid_meta_ready(self, probed_path: str, meta: dict):
        if self.intro_video_edit.text().strip() == probed_path:
            self._apply_intro_video_meta_to_label(probed_path, meta)

    def _on_async_intro_vid_meta_finished(self):
        if self._pending_intro_vid_path:
            nxt = self._pending_intro_vid_path
            self._pending_intro_vid_path = ""
            if self.intro_video_edit.text().strip() == nxt:
                cached = get_cached_intro_video_metadata(nxt)
                if cached is not None:
                    self._apply_intro_video_meta_to_label(nxt, cached)
                else:
                    self._start_async_intro_vid_probe(nxt)

    def _apply_intro_video_meta_to_label(self, vpath: str, meta: dict):
        if meta.get("valid"):
            dur = max(0.1, float(meta.get("duration_sec") or 0.0))
            intro_dur = (
                float(self.current_row.intro_duration_seconds)
                if (self.current_row is not None and self.current_row.effective_intro_enabled)
                else 11.0
            )
            sync_note = (
                f"Tự lặp đồng bộ Intro {intro_dur:.1f}s"
                if dur < intro_dur - 0.1
                else f"Phát đồng bộ Intro {intro_dur:.1f}s"
            )
            self.intro_video_meta_lbl.setStyleSheet("color: #34D399; font-weight: 600;")
            self.intro_video_meta_lbl.setText(
                f"✓ {Path(vpath).name}  •  {meta['width']}×{meta['height']}  •  "
                f"{dur:.1f}s  •  {meta['fps']:.0f} FPS  •  {sync_note}"
            )
        else:
            self.intro_video_meta_lbl.setStyleSheet("color: #F87171; font-weight: 600;")
            self.intro_video_meta_lbl.setText(f"⚠ {meta.get('error', 'Không đọc được file video')}")

    def _apply_motion_meta_to_label(self, mpath: str, meta: dict):
        if meta.get("valid"):
            clip_dur = max(0.5, float(meta["duration_sec"]))
            target_sec = (
                self.hours_spin.value() * 3600
                + self.mins_spin.value() * 60
                + self.secs_spin.value()
            )
            if self.motion_loop_video_chk.isChecked() and target_sec > 0:
                import math as _math

                reps = max(1, int(_math.ceil(target_sec / clip_dur)))
                loop_info = f"  →  Nhân lặp {reps}× (Zero-Reencode)"
            else:
                loop_info = "  →  Phát 1 lần"
            self.motion_meta_lbl.setStyleSheet("color: #34D399; font-weight: 600;")
            self.motion_meta_lbl.setText(
                f"✓ {Path(mpath).name}  •  {meta['width']}×{meta['height']}  •  "
                f"{clip_dur:.1f}s  •  {meta['fps']:.0f} FPS  •  "
                f"{meta['size_mb']:.1f} MB  •  {meta['codec_name'].upper()}{loop_info}"
            )
        else:
            self.motion_meta_lbl.setStyleSheet("color: #F87171; font-weight: 600;")
            self.motion_meta_lbl.setText(f"⚠ {meta.get('error', 'Không đọc được file video')}")

    def _browse_motion_videos(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn 1 hoặc nhiều Video Motion 16:9 từ ổ cứng (tự động gán theo STT)",
            self._last_video_dir,
            "File Video (*.mp4 *.mov *.mkv *.avi *.webm)",
        )
        if not paths:
            return
        self._last_video_dir = str(Path(paths[0]).parent)
        if len(paths) == 1:
            self.motion_video_edit.setText(paths[0])
        else:
            sorted_paths: List[str] = sorted(paths, key=_natural_sort_key)
            self.motion_videos_multi_selected.emit(sorted_paths)

    def _browse_intro_videos(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn 1 hoặc nhiều Video làm mờ ở đáy Intro (tự động gán theo STT)",
            self._last_video_dir,
            "File Video (*.mp4 *.mov *.mkv *.avi *.webm)",
        )
        if not paths:
            return
        self._last_video_dir = str(Path(paths[0]).parent)
        if len(paths) == 1:
            self.intro_video_edit.setText(paths[0])
        else:
            sorted_paths: List[str] = sorted(paths, key=_natural_sort_key)
            self.intro_videos_multi_selected.emit(sorted_paths)

    def _play_audio_preview(self):
        self._audio_player.play_row(
            self.current_row,
            duration_sec=6.0,
            loop=False,
            label=self.current_row.output_filename,
        )

    def _stop_audio_preview(self):
        self._audio_player.stop()
