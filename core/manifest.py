"""Manifest generation and saving for each batch and rendered video."""
import json
from pathlib import Path
from typing import Any, Dict, List
from core.project_model import GlobalSettings, VideoRowConfig


class ManifestManager:
    def __init__(self, batch_output_dir: Path):
        self.batch_output_dir = batch_output_dir
        self.manifest_path = batch_output_dir / "manifest.json"
        self.data: Dict[str, Any] = {
            "batch_directory": str(batch_output_dir),
            "videos": [],
        }

    def record_video_result(
        self,
        row: VideoRowConfig,
        settings: GlobalSettings,
        output_file: Path,
        selected_icons: Dict[str, str],
        selected_audio_assets: Dict[str, str],
        start_time: str,
        end_time: str,
        ffmpeg_command: str,
        validation_result: Dict[str, Any],
        thumbnail_path: str = "",
    ):
        entry = {
            "row_id": row.row_id,
            "output_filename": output_file.name,
            "output_path": str(output_file),
            "thumbnail_path": thumbnail_path,
            "main_duration_seconds": row.main_duration_seconds,
            "intro_duration_seconds": row.intro_duration_seconds,
            "total_duration_seconds": row.total_duration_seconds,
            "resolution": settings.resolution,
            "fps": settings.fps,
            "video_codec": getattr(row, "video_codec", "h265"),
            "video_encoder": settings.encoder,
            "rate_control": getattr(row, "rate_control", "vbr"),
            "video_bitrate_kbps": int(getattr(row, "video_bitrate_kbps", 3500)) if getattr(row, "rate_control", "vbr") == "cbr" else 0,
            "audio_codec": settings.audio_codec,
            "audio_bitrate": settings.audio_bitrate,
            "audio_sample_rate": settings.audio_sample_rate,
            "visual_mode": row.visual_mode,
            "intro": {
                "enabled": row.intro_enabled,
                "title": row.intro_title,
                "subtitle": row.intro_subtitle,
                "lower_text_1": row.intro_lower_text_1,
                "lower_text_2": row.intro_lower_text_2,
                "countdown_start": row.countdown_start,
                "seconds_per_number": row.seconds_per_number,
                "selected_icons": selected_icons,
                "icon_size": row.icon_size,
                "text_alignment": row.text_alignment,
                "text_margin_x": row.text_margin_x,
                "text_color": row.text_color,
                "title_color": row.title_color,
                "subtitle_color": row.subtitle_color,
                "countdown_color": row.countdown_color,
                "lower1_color": row.lower1_color,
                "lower2_color": row.lower2_color,
                "intro_video_source": row.intro_video_path,
                "intro_video_fit": row.intro_video_fit,
                "intro_video_blur": row.intro_video_blur,
                "intro_video_opacity": row.intro_video_opacity,
            },
            "audio": {
                "preset": row.audio_preset,
                "loop_audio": bool(row.loop_audio),
                "random_seed": row.random_seed,
                "selected_assets": selected_audio_assets,
                "mix_gains": {
                    "rain_base_gain": row.rain_base_gain,
                    "droplet_gain": row.droplet_gain,
                    "wind_gain": row.wind_gain,
                    "thunder_gain": row.thunder_gain,
                    "procedural_gain": row.procedural_gain,
                    "library_gain": row.library_gain,
                    "master_gain": row.master_gain,
                    "stereo_width": row.stereo_width,
                    "thunder_enabled": row.thunder_enabled,
                },
            },
            "render_timestamps": {
                "start": start_time,
                "end": end_time,
            },
            "ffmpeg_command": ffmpeg_command,
            "validation": validation_result,
        }
        # Replace existing entry for row_id if retried
        self.data["videos"] = [v for v in self.data["videos"] if v.get("row_id") != row.row_id]
        self.data["videos"].append(entry)
        self.save()

    def save(self):
        self.batch_output_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8"
        )
