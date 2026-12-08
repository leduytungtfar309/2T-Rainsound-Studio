"""Settings and batch persistence manager (JSON & CSV import/export)."""
import csv
import json
from pathlib import Path
from typing import Dict, List, Tuple
from core.project_model import (
    GlobalSettings,
    VideoRowConfig,
    AUDIO_PRESET_NAMES,
    COUNTDOWN_STYLE_OPTIONS,
    LEGACY_AUDIO_PRESET_MAP,
    STUDIO_MODES,
    create_default_30_rows,
    create_default_motion_rows,
)


class SettingsManager:
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.config_dir = base_dir / "config"
        self.config_dir.mkdir(parents=True, exist_ok=True)

        self.app_settings_path = self.config_dir / "app_settings.json"
        self.default_settings_path = self.config_dir / "default_settings.json"
        self.presets_path = self.config_dir / "audio_presets.json"
        self.last_batch_path = self.config_dir / "last_batch.json"
        self.last_motion_batch_path = self.config_dir / "last_motion_batch.json"
        self.ui_layout_path = self.config_dir / "ui_layout.json"

    def load_ui_layout(self) -> dict:
        if self.ui_layout_path.exists():
            try:
                data = json.loads(self.ui_layout_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def save_ui_layout(self, layout_data: dict):
        try:
            self.ui_layout_path.write_text(
                json.dumps(layout_data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except Exception:
            pass

    def load_global_settings(self) -> GlobalSettings:
        target = self.app_settings_path if self.app_settings_path.exists() else self.default_settings_path
        if target.exists():
            try:
                data = json.loads(target.read_text(encoding="utf-8"))
                return GlobalSettings.from_dict(data)
            except Exception:
                pass
        return GlobalSettings()

    def save_global_settings(self, settings: GlobalSettings):
        self.app_settings_path.write_text(
            json.dumps(settings.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def load_audio_presets(self) -> Dict[str, dict]:
        if self.presets_path.exists():
            try:
                return json.loads(self.presets_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def save_audio_presets(self, presets: Dict[str, dict]):
        self.presets_path.write_text(
            json.dumps(presets, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def load_last_batch(self) -> List[VideoRowConfig]:
        if self.last_batch_path.exists():
            try:
                raw = json.loads(self.last_batch_path.read_text(encoding="utf-8"))
                rows = [VideoRowConfig.from_dict(r) for r in raw.get("rows", [])]
                if rows:
                    return rows
            except Exception:
                pass
        rows = create_default_30_rows()
        self.save_last_batch(rows)
        return rows

    def save_last_batch(self, rows: List[VideoRowConfig]):
        payload = {"rows": [r.to_dict() for r in rows]}
        self.last_batch_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def load_last_motion_batch(self) -> List[VideoRowConfig]:
        if self.last_motion_batch_path.exists():
            try:
                raw = json.loads(self.last_motion_batch_path.read_text(encoding="utf-8"))
                rows = [VideoRowConfig.from_dict(r) for r in raw.get("rows", [])]
                if rows:
                    for r in rows:
                        r.studio_mode = "motion"
                        r.intro_enabled = False
                    return rows
            except Exception:
                pass
        rows = create_default_motion_rows(10)
        self.save_last_motion_batch(rows)
        return rows

    def save_last_motion_batch(self, rows: List[VideoRowConfig]):
        payload = {"rows": [r.to_dict() for r in rows]}
        self.last_motion_batch_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    def export_rows_csv(self, csv_path: Path, rows: List[VideoRowConfig]):
        if not rows:
            return
        fields = [
            "row_id",
            "enabled",
            "output_filename",
            "duration_hours",
            "duration_minutes",
            "duration_seconds",
            "studio_mode",
            "motion_video_path",
            "motion_video_fit",
            "motion_loop_video",
            "motion_mute_source_audio",
            "video_codec",
            "rate_control",
            "video_bitrate_kbps",
            "visual_mode",
            "audio_preset",
            "random_seed",
            "intro_enabled",
            "intro_title",
            "intro_subtitle",
            "intro_lower_text_1",
            "intro_lower_text_2",
            "font_name",
            "title_font_size",
            "subtitle_font_size",
            "countdown_font_size",
            "lower1_font_size",
            "lower2_font_size",
            "text_alignment",
            "text_margin_x",
            "title_offset_x",
            "title_offset_y",
            "subtitle_offset_x",
            "subtitle_offset_y",
            "lower1_offset_x",
            "lower1_offset_y",
            "lower2_offset_x",
            "lower2_offset_y",
            "text_color",
            "title_color",
            "subtitle_color",
            "countdown_color",
            "lower1_color",
            "lower2_color",
            "countdown_start",
            "seconds_per_number",
            "countdown_style",
            "countdown_offset_x",
            "countdown_offset_y",
            "left_rain_icon",
            "right_rain_icon",
            "icon_size",
            "left_icon_offset_x",
            "left_icon_offset_y",
            "right_icon_offset_x",
            "right_icon_offset_y",
            "intro_video_path",
            "intro_video_fit",
            "intro_video_blur",
            "intro_video_opacity",
            "rain_base_gain",
            "droplet_gain",
            "wind_gain",
            "thunder_gain",
            "library_gain",
            "master_gain",
            "thunder_enabled",
            "loop_audio",
            "locked_rain_audio",
        ]
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for r in rows:
                d = r.to_dict()
                d["locked_rain_audio"] = r.locked_assets.get("rain", "")
                writer.writerow({k: d.get(k, "") for k in fields})

    def import_rows_csv(self, csv_path: Path) -> List[VideoRowConfig]:
        rows: List[VideoRowConfig] = []
        with open(csv_path, "r", newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for idx, raw in enumerate(reader, start=1):
                row = VideoRowConfig(row_id=idx)
                row.enabled = str(raw.get("enabled", "True")).lower() in ("true", "1", "yes")
                row.output_filename = raw.get("output_filename") or f"video_{idx:02d}.mp4"
                row.duration_hours = int(float(raw.get("duration_hours", 1) or 0))
                row.duration_minutes = int(float(raw.get("duration_minutes", 0) or 0))
                row.duration_seconds = int(float(raw.get("duration_seconds", 0) or 0))
                raw_sm = (raw.get("studio_mode") or "black_screen").strip().lower()
                row.studio_mode = raw_sm if raw_sm in STUDIO_MODES else "black_screen"
                row.motion_video_path = (raw.get("motion_video_path") or "").strip()
                raw_mfit = (raw.get("motion_video_fit") or "cover").strip().lower()
                row.motion_video_fit = raw_mfit if raw_mfit in ("cover", "contain") else "cover"
                if "motion_loop_video" in raw and raw["motion_loop_video"] != "":
                    row.motion_loop_video = str(raw["motion_loop_video"]).lower() in ("true", "1", "yes")
                if "motion_mute_source_audio" in raw and raw["motion_mute_source_audio"] != "":
                    row.motion_mute_source_audio = str(raw["motion_mute_source_audio"]).lower() in ("true", "1", "yes")
                if raw.get("video_codec"):
                    vc_raw = str(raw["video_codec"]).strip().lower().replace(".", "")
                    row.video_codec = "h264" if vc_raw in ("h264", "avc", "avc1", "x264") else "h265"
                if raw.get("rate_control"):
                    rc_raw = str(raw["rate_control"]).strip().lower()
                    row.rate_control = "cbr" if rc_raw == "cbr" else "vbr"
                if raw.get("video_bitrate_kbps") not in (None, ""):
                    try:
                        row.video_bitrate_kbps = max(300, min(50000, int(float(raw["video_bitrate_kbps"]))))
                    except Exception:
                        row.video_bitrate_kbps = 3500
                row.visual_mode = raw.get("visual_mode") or "Pure Black Screen"
                raw_preset = raw.get("audio_preset") or "Library Audio"
                if raw_preset in LEGACY_AUDIO_PRESET_MAP:
                    row.audio_preset = LEGACY_AUDIO_PRESET_MAP[raw_preset]
                elif raw_preset in AUDIO_PRESET_NAMES:
                    row.audio_preset = raw_preset
                else:
                    row.audio_preset = "Library Audio"
                row.procedural_gain = 0.0
                row.random_seed = int(float(raw.get("random_seed", 1000 + idx) or (1000 + idx)))
                row.intro_enabled = str(raw.get("intro_enabled", "True")).lower() in ("true", "1", "yes")
                row.intro_title = raw.get("intro_title", "BLACK SCREEN")
                row.intro_subtitle = raw.get("intro_subtitle", "10 HOURS ASMR RAIN")
                row.intro_lower_text_1 = raw.get("intro_lower_text_1", "SLEEP AFTER ONE MINUTES")
                row.intro_lower_text_2 = raw.get("intro_lower_text_2", "NO STROM THUNDERS")
                if raw.get("font_name"):
                    row.font_name = raw["font_name"].strip()
                for fs_attr in ("title_font_size", "subtitle_font_size", "countdown_font_size", "lower1_font_size", "lower2_font_size"):
                    if raw.get(fs_attr):
                        setattr(row, fs_attr, max(18, min(220, int(float(raw[fs_attr])))))
                if raw.get("text_alignment") in ("left", "center", "right"):
                    row.text_alignment = raw["text_alignment"]
                if raw.get("text_margin_x"):
                    row.text_margin_x = max(20, min(420, int(float(raw["text_margin_x"]))))
                for col_attr in ("text_color", "title_color", "subtitle_color", "countdown_color", "lower1_color", "lower2_color"):
                    if raw.get(col_attr) is not None and raw[col_attr].strip():
                        setattr(row, col_attr, raw[col_attr].strip().upper())
                row.countdown_start = max(1, min(10, int(float(raw.get("countdown_start", 10) or 10))))
                row.seconds_per_number = float(raw.get("seconds_per_number", 1.0) or 1.0)
                raw_cd_style = (raw.get("countdown_style") or "classic").strip()
                row.countdown_style = raw_cd_style if raw_cd_style in COUNTDOWN_STYLE_OPTIONS else "classic"
                row.left_rain_icon = raw.get("left_rain_icon") or "rain_cloud.png"
                row.right_rain_icon = raw.get("right_rain_icon") or "rain_cloud.png"
                if raw.get("icon_size"):
                    row.icon_size = max(40, min(320, int(float(raw["icon_size"]))))
                for ox_attr in (
                    "left_icon_offset_x",
                    "right_icon_offset_x",
                    "countdown_offset_x",
                    "title_offset_x",
                    "subtitle_offset_x",
                    "lower1_offset_x",
                    "lower2_offset_x",
                ):
                    if raw.get(ox_attr) not in (None, ""):
                        setattr(row, ox_attr, max(-900, min(900, int(float(raw[ox_attr])))))
                for oy_attr in (
                    "left_icon_offset_y",
                    "right_icon_offset_y",
                    "countdown_offset_y",
                    "title_offset_y",
                    "subtitle_offset_y",
                    "lower1_offset_y",
                    "lower2_offset_y",
                ):
                    if raw.get(oy_attr) not in (None, ""):
                        setattr(row, oy_attr, max(-500, min(500, int(float(raw[oy_attr])))))
                row.intro_video_path = raw.get("intro_video_path", "")
                raw_ivf = (raw.get("intro_video_fit") or "crop").strip().lower()
                row.intro_video_fit = raw_ivf if raw_ivf in ("crop", "crop_bottom", "contain") else "crop"
                if "intro_video_blur" in raw and raw["intro_video_blur"] != "":
                    row.intro_video_blur = round(max(0.0, min(60.0, float(raw["intro_video_blur"]))), 2)
                if "intro_video_opacity" in raw and raw["intro_video_opacity"] != "":
                    row.intro_video_opacity = round(max(0.05, min(1.0, float(raw["intro_video_opacity"]))), 3)
                if "rain_base_gain" in raw and raw["rain_base_gain"] != "":
                    row.rain_base_gain = float(raw["rain_base_gain"])
                if "droplet_gain" in raw and raw["droplet_gain"] != "":
                    row.droplet_gain = float(raw["droplet_gain"])
                if "wind_gain" in raw and raw["wind_gain"] != "":
                    row.wind_gain = float(raw["wind_gain"])
                if "thunder_gain" in raw and raw["thunder_gain"] != "":
                    row.thunder_gain = float(raw["thunder_gain"])
                if "library_gain" in raw and raw["library_gain"] != "":
                    row.library_gain = float(raw["library_gain"])
                if "master_gain" in raw and raw["master_gain"] != "":
                    row.master_gain = float(raw["master_gain"])
                if "thunder_enabled" in raw and raw["thunder_enabled"] != "":
                    row.thunder_enabled = str(raw["thunder_enabled"]).lower() in ("true", "1", "yes")
                if "loop_audio" in raw and raw["loop_audio"] != "":
                    row.loop_audio = str(raw["loop_audio"]).lower() in ("true", "1", "yes")
                if raw.get("locked_rain_audio"):
                    row.locked_assets["rain"] = raw["locked_rain_audio"].strip()
                rows.append(row)
        return rows
