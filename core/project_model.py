"""Core data models for Auto Rain ASMR Generator."""
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional
import random


VISUAL_MODES = ["Pure Black Screen", "Rain on Black"]
STUDIO_MODES = ["black_screen", "motion"]
VIDEO_CODEC_OPTIONS = ["h265", "h264"]
RATE_CONTROL_OPTIONS = ["vbr", "cbr"]

AUDIO_PRESET_NAMES = [
    "Library Audio",
    "Library Mix",
]

COUNTDOWN_STYLE_OPTIONS = [
    "classic",
    "stopwatch_arc",
    "neon_hourglass",
    "cinema_white_disc",
    "cyber_ring",
    "radar_sweep",
    "vintage_film",
    "tahoe_glass",
    "tick_dial_sec",
    "stopwatch",
    "flip_clock",
    "glow_ticks",
]

COUNTDOWN_STYLE_LABELS_VN = {
    "classic": "Mặc định • Số thuần sắc nét",
    "stopwatch_arc": "Mới • Bấm giờ Vòng Quét (Trắng tối giản)",
    "neon_hourglass": "Mới • Vòng Neon Gradient + Đồng hồ cát (00:10)",
    "cinema_white_disc": "Mới • Vòng Đôi Điện Ảnh Trắng Đen (Số Đen Đậm)",
    "cyber_ring": "Đồng hồ LED Cyan 7-đoạn (Vòng chia 10)",
    "radar_sweep": "Đồng hồ Quét Ánh Sáng (Radar Ấm)",
    "vintage_film": "Thước Phim Cổ Điển (Vintage Cinema)",
    "tahoe_glass": "Vòng Kính Lỏng Tahoe (Tối giản)",
    "tick_dial_sec": "Đồng hồ 60 Vạch + Chữ SEC (Kỹ thuật số)",
    "stopwatch": "Đồng hồ Bấm Giờ Kim Quét (Stopwatch)",
    "flip_clock": "Đồng hồ Lật Thẻ Cơ Học (Flip Clock)",
    "glow_ticks": "Vòng 72 Vạch Phát Sáng (Neon Glow 00)",
}

LEGACY_AUDIO_PRESET_MAP = {
    "Direct Audio File": "Library Audio",
    "Gentle Rain": "Library Audio",
    "Heavy Rain": "Library Audio",
    "Rain on Window": "Library Audio",
    "Rain on Roof": "Library Audio",
    "Night Rain": "Library Audio",
    "Forest Rain": "Library Mix",
    "Thunderstorm": "Library Mix",
    "Custom": "Library Mix",
}

STUDIO_ICON_OPTIONS = [
    "rain_cloud.png",
    "heavy_rain_cloud.png",
    "umbrella_rain.png",
    "raindrops.png",
    "storm_cloud.png",
    "night_rain.png",
]

WINDOWS_ICON_OPTIONS = [
    "win_cloud_rain.png",
    "win_cloud_lightning_rain.png",
    "win_cloud_lightning.png",
    "win_sun_behind_rain.png",
    "win_umbrella_rain.png",
    "win_umbrella.png",
    "win_droplet.png",
    "win_droplets.png",
    "win_cloud.png",
    "win_fog.png",
    "win_wind.png",
    "win_crescent_moon.png",
    "win_night_stars.png",
    "win_milky_way.png",
    "win_snowflake.png",
    "win_water_wave.png",
    "win_evergreen_tree.png",
    "win_fire.png",
    "win_zzz.png",
    "win_headphones.png",
    "win_muted_speaker.png",
    "win_sparkles.png",
]

ICON_OPTIONS = STUDIO_ICON_OPTIONS + WINDOWS_ICON_OPTIONS

ICON_LABELS_VN = {
    "rain_cloud.png": "Studio • Đám mây mưa nhẹ",
    "heavy_rain_cloud.png": "Studio • Đám mây mưa rào",
    "umbrella_rain.png": "Studio • Chiếc ô dưới mưa",
    "raindrops.png": "Studio • Giọt nước mưa",
    "storm_cloud.png": "Studio • Mây giông sấm chớp",
    "night_rain.png": "Studio • Mưa đêm trăng khuyết",
    "win_cloud_rain.png": "Windows • Mây mưa (Fluent)",
    "win_cloud_lightning_rain.png": "Windows • Mây giông mưa (Fluent)",
    "win_cloud_lightning.png": "Windows • Mây sấm sét (Fluent)",
    "win_sun_behind_rain.png": "Windows • Nắng sau mưa (Fluent)",
    "win_umbrella_rain.png": "Windows • Ô dưới mưa (Fluent)",
    "win_umbrella.png": "Windows • Chiếc ô (Fluent)",
    "win_droplet.png": "Windows • Giọt nước (Fluent)",
    "win_droplets.png": "Windows • Tia nước mưa (Fluent)",
    "win_cloud.png": "Windows • Đám mây (Fluent)",
    "win_fog.png": "Windows • Sương mù (Fluent)",
    "win_wind.png": "Windows • Gió thổi (Fluent)",
    "win_crescent_moon.png": "Windows • Trăng khuyết (Fluent)",
    "win_night_stars.png": "Windows • Đêm đầy sao (Fluent)",
    "win_milky_way.png": "Windows • Dải ngân hà (Fluent)",
    "win_snowflake.png": "Windows • Bông tuyết (Fluent)",
    "win_water_wave.png": "Windows • Sóng nước (Fluent)",
    "win_evergreen_tree.png": "Windows • Rừng thông (Fluent)",
    "win_fire.png": "Windows • Lửa trại ấm (Fluent)",
    "win_zzz.png": "Windows • Ngủ ngon Zzz (Fluent)",
    "win_headphones.png": "Windows • Tai nghe ASMR (Fluent)",
    "win_muted_speaker.png": "Windows • Im lặng (Fluent)",
    "win_sparkles.png": "Windows • Lấp lánh đêm (Fluent)",
}


@dataclass
class GlobalSettings:
    output_folder: str = "output"
    temp_folder: str = "temp"
    keep_temp_files: bool = False
    resolution: str = "1920x1080"  # "1920x1080" (1080p), "2560x1440" (2K QHD), or "3840x2160" (4K UHD)
    fps: int = 24  # 24 or 30
    video_codec: str = "H.265"
    encoder: str = "multi_gpu"  # "multi_gpu", "hevc_nvenc", "hevc_qsv", "hevc_amf", or "libx265"
    crf: int = 24  # CRF for libx265 or CQ for hevc_nvenc
    encoder_preset: str = "medium"  # ultrafast, fast, medium, slow / p4
    gpu_device_index: int = -1  # -1 = auto; >= 0 selects specific CUDA/NVENC GPU on multi-NVIDIA PCs
    audio_codec: str = "aac"
    audio_bitrate: str = "320k"
    audio_sample_rate: int = 48000
    default_intro_enabled: bool = True
    default_countdown_start: int = 10
    default_seconds_per_number: float = 1.0
    default_batch_size: int = 30
    simultaneous_jobs: int = 1
    rain_loop_duration: float = 10.0
    auto_capture_thumbnail: bool = True
    storage_mode: str = "auto_boost"  # "auto_boost" | "ssd_direct" | "multi_disk_stripe" | "standard"
    extra_output_drives: List[str] = field(default_factory=list)

    @property
    def width(self) -> int:
        try:
            return int(self.resolution.lower().split("x")[0])
        except Exception:
            return 1920

    @property
    def height(self) -> int:
        try:
            return int(self.resolution.lower().split("x")[1])
        except Exception:
            return 1080

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "GlobalSettings":
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        if "storage_mode" in valid:
            st_m = str(valid["storage_mode"] or "auto_boost").strip().lower()
            valid["storage_mode"] = st_m if st_m in ("auto_boost", "ssd_direct", "multi_disk_stripe", "standard") else "auto_boost"
        if "extra_output_drives" in valid:
            raw_d = valid["extra_output_drives"]
            valid["extra_output_drives"] = [str(x).strip() for x in raw_d if str(x).strip()] if isinstance(raw_d, list) else []
        if "studio_mode" in valid:
            sm = str(valid["studio_mode"] or "black_screen").strip().lower()
            valid["studio_mode"] = sm if sm in STUDIO_MODES else "black_screen"
        if "motion_video_fit" in valid:
            mf = str(valid["motion_video_fit"] or "cover").strip().lower()
            valid["motion_video_fit"] = mf if mf in ("cover", "contain") else "cover"
        if "intro_video_fit" in valid:
            ivf = str(valid["intro_video_fit"] or "crop").strip().lower()
            valid["intro_video_fit"] = ivf if ivf in ("crop", "crop_bottom", "contain") else "crop"
        if "intro_video_blur" in valid:
            try:
                valid["intro_video_blur"] = round(max(0.0, min(60.0, float(valid["intro_video_blur"]))), 2)
            except Exception:
                valid["intro_video_blur"] = 1.0
        if "intro_video_opacity" in valid:
            try:
                valid["intro_video_opacity"] = round(max(0.05, min(1.0, float(valid["intro_video_opacity"]))), 3)
            except Exception:
                valid["intro_video_opacity"] = 1.0
        return cls(**valid)


@dataclass
class VideoRowConfig:
    row_id: int = 1
    enabled: bool = True
    output_filename: str = "video_01.mp4"

    # Duration (Main scene duration; total = intro_duration + main_duration)
    duration_hours: int = 8
    duration_minutes: int = 0
    duration_seconds: int = 0

    # Visual mode & Rain on Black settings
    visual_mode: str = "Pure Black Screen"  # "Pure Black Screen" or "Rain on Black"
    rain_density: float = 0.5  # 0.1 to 1.0
    rain_speed: float = 0.55  # 0.1 to 1.0
    rain_drop_size: float = 0.45  # 0.1 to 1.0
    rain_opacity: float = 0.28  # 0.05 to 0.80 (subtle relaxing rain)
    rain_particle_count: int = 140
    rain_loop_seconds: float = 10.0

    # Intro settings
    intro_enabled: bool = True
    intro_title: str = "BLACK SCREEN"
    intro_subtitle: str = "10 HOURS ASMR RAIN"
    intro_lower_text_1: str = "SLEEP AFTER ONE MINUTES"
    intro_lower_text_2: str = "NO STROM THUNDERS"
    font_name: str = "Arial-Bold.ttf"
    title_font_size: int = 84
    subtitle_font_size: int = 58
    countdown_font_size: int = 110
    lower1_font_size: int = 64
    lower2_font_size: int = 48
    text_alignment: str = "center"
    text_margin_x: int = 110
    title_offset_x: int = 0
    title_offset_y: int = 0
    subtitle_offset_x: int = 0
    subtitle_offset_y: int = 0
    lower1_offset_x: int = 0
    lower1_offset_y: int = 0
    lower2_offset_x: int = 0
    lower2_offset_y: int = 0
    text_color: str = "#FFFFFF"
    title_color: str = ""
    subtitle_color: str = ""
    countdown_color: str = ""
    lower1_color: str = ""
    lower2_color: str = ""
    intro_fade_in: float = 0.5
    intro_fade_out: float = 0.8

    # Countdown & Icons
    countdown_start: int = 10
    seconds_per_number: float = 1.0
    countdown_style: str = "classic"  # "classic", "cyber_ring", "radar_sweep", "vintage_film", "tahoe_glass"
    countdown_offset_x: int = 0
    countdown_offset_y: int = 0
    left_rain_icon: str = "rain_cloud.png"
    right_rain_icon: str = "rain_cloud.png"
    icon_size: int = 130
    left_icon_offset_x: int = 0
    left_icon_offset_y: int = 0
    right_icon_offset_x: int = 0
    right_icon_offset_y: int = 0
    random_icons: bool = False

    # Optional blurred intro video strip (mặc định: Căn giữa, độ mờ 1px, độ sáng 100%)
    intro_video_path: str = ""
    intro_video_fit: str = "crop"  # "crop" (Căn giữa), "crop_bottom", or "contain"
    intro_video_blur: float = 1.0
    intro_video_opacity: float = 1.0

    # Motion mode (16:9 looping short ~30s source video + Sound Effect audio, no intro/text/icons)
    studio_mode: str = "black_screen"  # "black_screen" or "motion"
    motion_video_path: str = ""
    motion_video_fit: str = "cover"  # "cover" (fill 16:9) or "contain" (letterbox 16:9)
    motion_loop_video: bool = True
    motion_mute_source_audio: bool = True

    # Per-video codec & rate-control options (mặc định: H.265 + CBR)
    video_codec: str = "h265"  # "h265" (HEVC) or "h264" (AVC)
    rate_control: str = "cbr"  # "cbr" (CBR bitrate cố định) or "vbr" (VBR/CQ tự động)
    video_bitrate_kbps: int = 3500  # Bitrate mục tiêu khi bật CBR (300 - 50000 kbps)

    # Audio Library Mix settings (100% pre-loaded library, no procedural DSP)
    audio_preset: str = "Library Audio"
    random_seed: int = 1001
    rain_base_gain: float = 1.00
    droplet_gain: float = 0.00
    wind_gain: float = 0.00
    thunder_gain: float = 0.00
    procedural_gain: float = 0.00
    library_gain: float = 1.00
    stereo_width: float = 1.0
    master_gain: float = 0.90
    normalize_loudness: bool = True
    highpass_hz: float = 55.0
    lowpass_hz: float = 8500.0
    audio_fade_in_sec: float = 3.0
    thunder_enabled: bool = False
    loop_audio: bool = True
    locked_assets: Dict[str, str] = field(default_factory=dict)

    # Runtime status
    status: str = "Pending"
    progress: float = 0.0
    error_message: str = ""
    last_output_path: str = ""

    @property
    def is_motion_mode(self) -> bool:
        return (self.studio_mode or "black_screen").strip().lower() == "motion"

    @property
    def effective_intro_enabled(self) -> bool:
        return (not self.is_motion_mode) and bool(self.intro_enabled)

    @property
    def intro_duration_seconds(self) -> float:
        if not self.effective_intro_enabled:
            return 0.0
        # 10 down to 0 inclusive = (countdown_start + 1) numbers displayed
        count_nums = max(1, int(self.countdown_start) + 1)
        return float(count_nums) * max(0.1, float(self.seconds_per_number))

    @property
    def main_duration_seconds(self) -> float:
        total = (
            int(self.duration_hours) * 3600
            + int(self.duration_minutes) * 60
            + int(self.duration_seconds)
        )
        return float(max(1, total))

    @property
    def total_duration_seconds(self) -> float:
        return self.intro_duration_seconds + self.main_duration_seconds

    def resolve_text_color_hex(self, role: str = "all") -> str:
        """Returns normalized #RRGGBB hex color for a text element ('all', 'title', 'subtitle', 'countdown', 'lower1', 'lower2')."""
        role_map = {
            "title": self.title_color,
            "subtitle": self.subtitle_color,
            "countdown": self.countdown_color,
            "lower1": self.lower1_color,
            "lower2": self.lower2_color,
        }
        cand = (role_map.get(role) or "").strip() if role != "all" else ""
        if not cand:
            cand = (self.text_color or "#FFFFFF").strip()
        if len(cand) == 7 and cand.startswith("#"):
            try:
                int(cand[1:], 16)
                return cand.upper()
            except ValueError:
                pass
        return "#FFFFFF"

    def resolve_text_color_rgba(self, role: str = "all") -> tuple:
        """Returns (R, G, B, 255) tuple for PIL rendering."""
        hx = self.resolve_text_color_hex(role)
        return (int(hx[1:3], 16), int(hx[3:5], 16), int(hx[5:7], 16), 255)

    def get_font_size(self, role: str = "title") -> int:
        """Returns font size (px at 1080p) for 'title', 'subtitle', 'countdown', 'lower1', 'lower2'."""
        attr_map = {
            "title": "title_font_size",
            "subtitle": "subtitle_font_size",
            "countdown": "countdown_font_size",
            "lower1": "lower1_font_size",
            "lower2": "lower2_font_size",
        }
        attr = attr_map.get(role, "title_font_size")
        return max(18, min(220, int(getattr(self, attr, 84))))

    def set_font_size(self, role: str, size: int):
        """Sets clamped font size (px at 1080p) for a text role (or shifts all 4 text lines if role == 'all')."""
        val = max(18, min(220, int(size)))
        attr_map = {
            "title": "title_font_size",
            "subtitle": "subtitle_font_size",
            "countdown": "countdown_font_size",
            "lower1": "lower1_font_size",
            "lower2": "lower2_font_size",
        }
        if role == "all":
            delta = val - int(self.title_font_size)
            for attr in ("title_font_size", "subtitle_font_size", "lower1_font_size", "lower2_font_size"):
                cur = int(getattr(self, attr, 64))
                setattr(self, attr, max(18, min(220, cur + delta)))
        elif role in attr_map:
            setattr(self, attr_map[role], val)

    def reset_icon_positions(self):
        """Resets both left and right icon offsets back to default centered symmetry."""
        self.left_icon_offset_x = 0
        self.left_icon_offset_y = 0
        self.right_icon_offset_x = 0
        self.right_icon_offset_y = 0

    def get_text_offset(self, role: str) -> tuple:
        """Returns (offset_x, offset_y) in 1080p pixels for 'title', 'subtitle', 'countdown', 'lower1', 'lower2'."""
        pair_map = {
            "title": ("title_offset_x", "title_offset_y"),
            "subtitle": ("subtitle_offset_x", "subtitle_offset_y"),
            "countdown": ("countdown_offset_x", "countdown_offset_y"),
            "lower1": ("lower1_offset_x", "lower1_offset_y"),
            "lower2": ("lower2_offset_x", "lower2_offset_y"),
        }
        if role not in pair_map:
            return (0, 0)
        ax, ay = pair_map[role]
        return (int(getattr(self, ax, 0)), int(getattr(self, ay, 0)))

    def set_text_offset(self, role: str, offset_x: int, offset_y: int):
        """Sets clamped (offset_x, offset_y) in 1080p pixels for text or countdown role."""
        pair_map = {
            "title": ("title_offset_x", "title_offset_y"),
            "subtitle": ("subtitle_offset_x", "subtitle_offset_y"),
            "countdown": ("countdown_offset_x", "countdown_offset_y"),
            "lower1": ("lower1_offset_x", "lower1_offset_y"),
            "lower2": ("lower2_offset_x", "lower2_offset_y"),
        }
        if role not in pair_map:
            return
        ax, ay = pair_map[role]
        setattr(self, ax, max(-900, min(900, int(offset_x))))
        setattr(self, ay, max(-500, min(500, int(offset_y))))

    def reset_text_positions(self, role: Optional[str] = None):
        """Resets (offset_x, offset_y) for one role or all 4 text lines + countdown."""
        all_roles = ("title", "subtitle", "countdown", "lower1", "lower2")
        roles = [role] if role in all_roles else list(all_roles)
        for r in roles:
            self.set_text_offset(r, 0, 0)

    def reset_all_positions(self):
        """Resets all 4 text offsets, countdown offset, and both icon offsets to (0, 0)."""
        self.reset_text_positions()
        self.reset_icon_positions()

    def has_custom_positions(self) -> bool:
        """Returns True if any text, countdown, or icon has a non-zero custom X/Y offset."""
        return any(
            int(getattr(self, attr, 0)) != 0
            for attr in (
                "title_offset_x",
                "title_offset_y",
                "subtitle_offset_x",
                "subtitle_offset_y",
                "countdown_offset_x",
                "countdown_offset_y",
                "lower1_offset_x",
                "lower1_offset_y",
                "lower2_offset_x",
                "lower2_offset_y",
                "left_icon_offset_x",
                "left_icon_offset_y",
                "right_icon_offset_x",
                "right_icon_offset_y",
            )
        )

    def resolve_direct_audio_path(self) -> str:
        """Returns the primary user-selected audio file path for direct file mode."""
        rain_p = (self.locked_assets.get("rain") or "").strip()
        if rain_p:
            return rain_p
        for val in self.locked_assets.values():
            if val and val.strip():
                return val.strip()
        return ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "VideoRowConfig":
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        if "studio_mode" in valid:
            sm = str(valid["studio_mode"] or "black_screen").strip().lower()
            valid["studio_mode"] = sm if sm in STUDIO_MODES else "black_screen"
        if "motion_video_fit" in valid:
            mf = str(valid["motion_video_fit"] or "cover").strip().lower()
            valid["motion_video_fit"] = mf if mf in ("cover", "contain") else "cover"
        if "intro_video_fit" in valid:
            ivf = str(valid["intro_video_fit"] or "crop").strip().lower()
            valid["intro_video_fit"] = ivf if ivf in ("crop", "crop_bottom", "contain") else "crop"
        if "intro_video_blur" in valid:
            try:
                valid["intro_video_blur"] = round(max(0.0, min(60.0, float(valid["intro_video_blur"]))), 2)
            except Exception:
                valid["intro_video_blur"] = 1.0
        if "intro_video_opacity" in valid:
            try:
                valid["intro_video_opacity"] = round(max(0.05, min(1.0, float(valid["intro_video_opacity"]))), 3)
            except Exception:
                valid["intro_video_opacity"] = 1.0
        if "audio_preset" in valid:
            ap = valid["audio_preset"]
            if ap in LEGACY_AUDIO_PRESET_MAP:
                valid["audio_preset"] = LEGACY_AUDIO_PRESET_MAP[ap]
            elif ap not in AUDIO_PRESET_NAMES:
                valid["audio_preset"] = "Library Audio"
        valid["procedural_gain"] = 0.0
        if "icon_size" in valid:
            try:
                valid["icon_size"] = max(40, min(600, int(valid["icon_size"])))
            except Exception:
                valid["icon_size"] = 130
        for fs_key, fs_def in (
            ("title_font_size", 84),
            ("subtitle_font_size", 58),
            ("countdown_font_size", 110),
            ("lower1_font_size", 64),
            ("lower2_font_size", 48),
        ):
            if fs_key in valid:
                try:
                    valid[fs_key] = max(18, min(220, int(valid[fs_key])))
                except Exception:
                    valid[fs_key] = fs_def
        for ox_key in (
            "left_icon_offset_x",
            "right_icon_offset_x",
            "countdown_offset_x",
            "title_offset_x",
            "subtitle_offset_x",
            "lower1_offset_x",
            "lower2_offset_x",
        ):
            if ox_key in valid:
                try:
                    valid[ox_key] = max(-900, min(900, int(valid[ox_key])))
                except Exception:
                    valid[ox_key] = 0
        for oy_key in (
            "left_icon_offset_y",
            "right_icon_offset_y",
            "countdown_offset_y",
            "title_offset_y",
            "subtitle_offset_y",
            "lower1_offset_y",
            "lower2_offset_y",
        ):
            if oy_key in valid:
                try:
                    valid[oy_key] = max(-500, min(500, int(valid[oy_key])))
                except Exception:
                    valid[oy_key] = 0
        if "text_alignment" in valid and valid["text_alignment"] not in ("left", "center", "right"):
            valid["text_alignment"] = "center"
        if "duration_hours" in valid:
            try:
                valid["duration_hours"] = max(0, min(15, int(valid["duration_hours"])))
            except Exception:
                valid["duration_hours"] = 1
        if "duration_minutes" in valid:
            try:
                valid["duration_minutes"] = max(0, min(59, int(valid["duration_minutes"])))
            except Exception:
                valid["duration_minutes"] = 0
        if "duration_seconds" in valid:
            try:
                valid["duration_seconds"] = max(0, min(59, int(valid["duration_seconds"])))
            except Exception:
                valid["duration_seconds"] = 0
        if valid.get("duration_hours", 0) >= 15:
            valid["duration_hours"] = 15
            valid["duration_minutes"] = 0
            valid["duration_seconds"] = 0
        if "countdown_style" in valid and valid["countdown_style"] not in COUNTDOWN_STYLE_OPTIONS:
            valid["countdown_style"] = "classic"
        if "countdown_start" in valid:
            try:
                valid["countdown_start"] = max(1, min(10, int(valid["countdown_start"])))
            except Exception:
                valid["countdown_start"] = 10
        if "text_margin_x" in valid:
            try:
                valid["text_margin_x"] = max(20, min(420, int(valid["text_margin_x"])))
            except Exception:
                valid["text_margin_x"] = 110
        if "locked_assets" in valid and isinstance(valid["locked_assets"], dict):
            valid["locked_assets"] = dict(valid["locked_assets"])
        if "loop_audio" in valid:
            valid["loop_audio"] = bool(valid["loop_audio"])
        if "video_codec" in valid:
            vc = str(valid["video_codec"] or "h265").strip().lower().replace(".", "")
            valid["video_codec"] = "h264" if vc in ("h264", "avc", "avc1", "x264") else "h265"
        if "rate_control" in valid:
            rc = str(valid["rate_control"] or "cbr").strip().lower()
            valid["rate_control"] = "vbr" if rc == "vbr" else "cbr"
        if "video_bitrate_kbps" in valid:
            try:
                valid["video_bitrate_kbps"] = max(300, min(50000, int(float(valid["video_bitrate_kbps"]))))
            except Exception:
                valid["video_bitrate_kbps"] = 3500
        return cls(**valid)


def create_default_30_rows() -> List[VideoRowConfig]:
    """Creates 30 diverse, pre-configured rows with distinct titles, durations, and library-only audio."""
    themes = [
        ("BLACK SCREEN", "10 HOURS ASMR RAIN", "SLEEP AFTER ONE MINUTES", "NO STROM THUNDERS", "Library Audio", "Pure Black Screen", 10, 0),
        ("BLACK SCREEN", "8 HOURS HEAVY RAIN ON ROOF", "DEEP SLEEP IN 2 MINUTES", "PURE RELAXING SOUNDS", "Library Audio", "Pure Black Screen", 8, 0),
        ("DARK RAIN SCREEN", "3 HOURS GENTLE NIGHT RAIN", "FALL ASLEEP INSTANTLY", "NO THUNDER NO ADS", "Library Audio", "Rain on Black", 3, 0),
        ("BLACK SCREEN", "5 HOURS RAIN ON WINDOW", "CALM YOUR MIND TONIGHT", "SOOTHING DROPLETS", "Library Audio", "Pure Black Screen", 5, 0),
        ("BLACK SCREEN", "10 HOURS DISTANT THUNDERSTORM", "COZY BEDTIME AMBIENCE", "DEEP RUMBLE & RAIN", "Library Mix", "Rain on Black", 10, 0),
        ("BLACK SCREEN", "6 HOURS FOREST CANOPY RAIN", "PEACEFUL NATURE SLEEP", "NO BRIGHT FLASHES", "Library Mix", "Pure Black Screen", 6, 0),
        ("DARK SCREEN ASMR", "4 HOURS STEADY DOWNPOUR", "STUDY & FOCUS WHITE NOISE", "PURE BLACK RELAXATION", "Library Audio", "Pure Black Screen", 4, 0),
        ("BLACK SCREEN", "9 HOURS COZY CABIN RAIN", "RELIEVE STRESS & INSOMNIA", "SOFT WIND & RAIN", "Library Audio", "Rain on Black", 9, 0),
        ("BLACK SCREEN", "7 HOURS MIDNIGHT DRIZZLE", "SLEEP LIKE A BABY", "NO STORM THUNDERS", "Library Audio", "Pure Black Screen", 7, 0),
        ("BLACK SCREEN", "2 HOURS POWER NAP RAIN", "QUICK DEEP RESTORATION", "GENTLE ASMR TEXTURE", "Library Audio", "Rain on Black", 2, 0),
    ]
    rows: List[VideoRowConfig] = []
    for idx in range(1, 31):
        t_idx = (idx - 1) % len(themes)
        title, sub, l1, l2, preset, vmode, _hrs, _mins = themes[t_idx]
        hrs = 8
        mins = 0
        if idx > 10:
            sub = "8 HOURS ASMR RAIN"
        icon_choice = ICON_OPTIONS[(idx - 1) % len(ICON_OPTIONS)]
        is_thunder = (t_idx == 4)
        row = VideoRowConfig(
            row_id=idx,
            enabled=True,
            output_filename=f"rain_asmr_{idx:02d}.mp4",
            duration_hours=hrs,
            duration_minutes=mins,
            duration_seconds=0,
            visual_mode=vmode,
            intro_enabled=True,
            intro_title=title,
            intro_subtitle=sub,
            intro_lower_text_1=l1,
            intro_lower_text_2=l2,
            countdown_start=10,
            seconds_per_number=1.0,
            left_rain_icon=icon_choice,
            right_rain_icon=icon_choice,
            icon_size=130,
            intro_video_fit="crop",
            intro_video_blur=1.0,
            intro_video_opacity=1.0,
            video_codec="h265",
            rate_control="cbr",
            video_bitrate_kbps=3500,
            audio_preset=preset,
            random_seed=1000 + idx * 37,
            rain_base_gain=1.0,
            droplet_gain=0.25 if preset == "Library Mix" else 0.0,
            wind_gain=0.20 if preset == "Library Mix" else 0.0,
            thunder_enabled=is_thunder,
            thunder_gain=0.65 if is_thunder else 0.0,
            procedural_gain=0.0,
            library_gain=1.0,
        )
        rows.append(row)
    return rows


def create_default_motion_rows(count: int = 10) -> List[VideoRowConfig]:
    """Tạo danh sách lô mặc định riêng cho tab Motion (16:9 Loop mặc định 8h • H.265 CBR + Sound Effect)."""
    rows: List[VideoRowConfig] = []
    for idx in range(1, max(1, int(count)) + 1):
        rows.append(
            VideoRowConfig(
                row_id=idx,
                enabled=True,
                output_filename=f"motion_rain_{idx:02d}.mp4",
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
                random_seed=2000 + idx * 37,
                rain_base_gain=1.0,
                procedural_gain=0.0,
                library_gain=1.0,
                master_gain=0.92,
                thunder_enabled=False,
                loop_audio=True,
            )
        )
    return rows
