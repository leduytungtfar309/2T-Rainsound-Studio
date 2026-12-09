"""Pre-render Batch Validator checking FFmpeg, encoders, disk space, filenames, fonts, and source assets."""
import os
import re
import shutil
from pathlib import Path
from typing import List, Optional, Tuple

from core.project_model import GlobalSettings, VideoRowConfig, VISUAL_MODES
from engines.audio.audio_library import AudioLibraryManager
from engines.render.encoder_detection import EncoderDetector
from engines.visual.video_source import validate_video_file
from engines.visual.motion_video_engine import MOTION_LARGE_FILE_WARN_MB
from engines.visual.intro_renderer import IntroRenderer

INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*]')


class BatchValidator:
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.intro_renderer = IntroRenderer(base_dir)

    def validate_batch(
        self,
        rows: List[VideoRowConfig],
        settings: GlobalSettings,
        library: Optional[AudioLibraryManager] = None,
    ) -> Tuple[bool, List[str], List[str]]:
        """
        Validates the entire batch before rendering starts.
        Returns (is_valid, errors_list, warnings_list).
        """
        errors: List[str] = []
        warnings: List[str] = []

        # 1. FFmpeg & Encoder availability
        enc_info = EncoderDetector.detect()
        if not enc_info["ffmpeg_installed"] or not enc_info["ffprobe_installed"]:
            errors.append("FFmpeg and/or FFprobe not found on system PATH. Please install FFmpeg.")
        else:
            enc_choice = settings.encoder
            hw_encs = enc_info.get("hardware_encoders") or []
            if enc_choice == "multi_gpu":
                if not hw_encs:
                    if enc_info["libx265_available"]:
                        warnings.append("No hardware GPU encoder available; falling back to CPU libx265.")
                        settings.encoder = "libx265"
                    else:
                        errors.append("No supported H.265 encoder found in FFmpeg.")
            elif enc_choice == "hevc_nvenc" and not enc_info["hevc_nvenc_available"]:
                if enc_info.get("hevc_amf_available"):
                    warnings.append("NVIDIA NVENC unavailable; automatically switching to AMD AMF (hevc_amf).")
                    settings.encoder = "hevc_amf"
                elif enc_info.get("hevc_qsv_available"):
                    warnings.append("NVIDIA NVENC unavailable; automatically switching to Intel QuickSync (hevc_qsv).")
                    settings.encoder = "hevc_qsv"
                elif enc_info["libx265_available"]:
                    warnings.append(
                        "NVIDIA NVENC (hevc_nvenc) is not available on this hardware; automatically falling back to software libx265."
                    )
                    settings.encoder = "libx265"
                else:
                    errors.append("Neither hevc_nvenc nor libx265 encoder is available in FFmpeg.")
            elif enc_choice == "hevc_amf" and not enc_info.get("hevc_amf_available"):
                if enc_info["hevc_nvenc_available"]:
                    warnings.append("AMD AMF unavailable; automatically switching to NVIDIA NVENC.")
                    settings.encoder = "hevc_nvenc"
                elif enc_info.get("hevc_qsv_available"):
                    warnings.append("AMD AMF unavailable; automatically switching to Intel QuickSync (hevc_qsv).")
                    settings.encoder = "hevc_qsv"
                elif enc_info["libx265_available"]:
                    warnings.append("AMD AMF unavailable; falling back to CPU libx265.")
                    settings.encoder = "libx265"
                else:
                    errors.append("hevc_amf is not available in FFmpeg.")
            elif enc_choice == "hevc_qsv" and not enc_info.get("hevc_qsv_available"):
                if enc_info["hevc_nvenc_available"]:
                    warnings.append("Intel QuickSync unavailable; automatically switching to NVIDIA NVENC.")
                    settings.encoder = "hevc_nvenc"
                elif enc_info.get("hevc_amf_available"):
                    warnings.append("Intel QuickSync unavailable; automatically switching to AMD AMF.")
                    settings.encoder = "hevc_amf"
                elif enc_info["libx265_available"]:
                    warnings.append("Intel QuickSync unavailable; falling back to CPU libx265.")
                    settings.encoder = "libx265"
                else:
                    errors.append("hevc_qsv is not available in FFmpeg.")
            elif enc_choice == "libx265" and not enc_info["libx265_available"]:
                errors.append("libx265 software encoder is not available in the installed FFmpeg build.")

        # 2. Resolution & FPS checks
        if settings.resolution not in ("1920x1080", "2560x1440", "3840x2160"):
            errors.append(
                f"Unsupported resolution: {settings.resolution}. Must be 1920x1080 (1080p), 2560x1440 (2K QHD), or 3840x2160 (4K UHD)."
            )
        if settings.fps not in (24, 30):
            errors.append(f"Unsupported FPS: {settings.fps}. Must be 24 or 30.")

        # 3. Output directory writability & free disk space
        out_dir = Path(settings.output_folder)
        if not out_dir.is_absolute():
            out_dir = self.base_dir / out_dir
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            test_file = out_dir / ".write_test"
            test_file.write_text("ok", encoding="utf-8")
            test_file.unlink()
        except Exception as e:
            errors.append(f"Output directory is not writable ({out_dir}): {e}")

        enabled_rows = [r for r in rows if r.enabled]
        if not enabled_rows:
            errors.append("No enabled video rows in the batch. Enable at least one row to render.")
            return False, errors, warnings

        # Estimate required disk space
        total_hours = sum(r.total_duration_seconds / 3600.0 for r in enabled_rows)
        if settings.resolution == "3840x2160":
            est_mb_per_hour = 650.0
        elif settings.resolution == "2560x1440":
            est_mb_per_hour = 380.0
        else:
            est_mb_per_hour = 220.0
        est_required_bytes = int(total_hours * est_mb_per_hour * 1024 * 1024)
        try:
            usage = shutil.disk_usage(str(out_dir))
            if usage.free < max(200 * 1024 * 1024, est_required_bytes):
                warnings.append(
                    f"Low disk space warning: Free space is {usage.free / (1024**3):.2f} GB, "
                    f"estimated batch size is ~{est_required_bytes / (1024**3):.2f} GB."
                )
        except Exception:
            pass

        if settings.resolution == "3840x2160" and total_hours > 10.0:
            warnings.append(
                f"Batch includes {total_hours:.1f} total hours of 4K (3840x2160) video. "
                "Long 4K renders can consume substantial disk space and CPU/GPU time."
            )

        # 4. Row-by-row checks
        lib = library if library is not None else AudioLibraryManager(self.base_dir)
        has_any_library_audio = any(Path(a.path).is_file() for a in lib.assets)
        seen_filenames = set()
        for r in enabled_rows:
            prefix = f"Row #{r.row_id}"
            fname = (r.output_filename or "").strip()
            if not fname:
                errors.append(f"{prefix}: Output filename cannot be empty.")
            else:
                if not fname.lower().endswith(".mp4"):
                    fname += ".mp4"
                    r.output_filename = fname
                if INVALID_FILENAME_CHARS.search(fname):
                    errors.append(f"{prefix}: Output filename '{fname}' contains invalid Windows characters.")
                lower_name = fname.lower()
                if lower_name in seen_filenames:
                    errors.append(f"{prefix}: Duplicate output filename '{fname}' detected in batch.")
                seen_filenames.add(lower_name)

            if r.main_duration_seconds <= 0:
                errors.append(f"{prefix}: Thời lượng video phải lớn hơn 0 giây.")
            elif r.main_duration_seconds > 15 * 3600:
                errors.append(f"{prefix}: Thời lượng video tối đa là 15 giờ (15:00:00).")

            if r.is_motion_mode:
                mpath = (r.motion_video_path or "").strip()
                if not mpath:
                    errors.append(f"{prefix} (Motion): Chưa chọn file video 16:9 từ ổ cứng cho chế độ Motion.")
                else:
                    ok_mv, msg_mv = validate_video_file(mpath)
                    if not ok_mv:
                        errors.append(f"{prefix} (Motion): {msg_mv}")
                    else:
                        try:
                            mv_mb = Path(mpath).stat().st_size / (1024.0 * 1024.0)
                            if mv_mb > MOTION_LARGE_FILE_WARN_MB:
                                warnings.append(
                                    f"{prefix} (Motion): Video nguồn khá lớn ({mv_mb:.1f} MB > {MOTION_LARGE_FILE_WARN_MB:.0f} MB). "
                                    "Hệ thống sẽ tự chuẩn hóa GPU H.265 1 lần rồi ghép lặp siêu tốc (-c:v copy)."
                                )
                        except Exception:
                            pass
            else:
                if r.visual_mode not in VISUAL_MODES:
                    errors.append(f"{prefix}: Unsupported visual mode '{r.visual_mode}'.")

                if r.intro_enabled:
                    if r.countdown_start < 1 or r.countdown_start > 60:
                        errors.append(f"{prefix}: Countdown start ({r.countdown_start}) must be between 1 and 60.")
                    if r.seconds_per_number < 0.2 or r.seconds_per_number > 10.0:
                        errors.append(f"{prefix}: Seconds per number ({r.seconds_per_number}) must be between 0.2 and 10.0.")

                    # Custom font existence check
                    if r.font_name and self.intro_renderer.resolve_font_path(r.font_name) is None:
                        errors.append(f"{prefix}: Selected font file '{r.font_name}' does not exist.")

                    # Text overflow warning check
                    overflow_warns = self.intro_renderer.check_text_overflow_warnings(
                        r, width=settings.width, height=settings.height
                    )
                    for ow in overflow_warns:
                        warnings.append(f"{prefix}: {ow}")

                    # Optional intro video check
                    if r.intro_video_path and r.intro_video_path.strip():
                        ok, msg = validate_video_file(r.intro_video_path)
                        if not ok:
                            errors.append(f"{prefix}: {msg}")

            # Library-only audio check (no procedural DSP fallback)
            valid_locked = [p for p in r.locked_assets.values() if p and Path(p).is_file()]
            if not valid_locked and not has_any_library_audio:
                errors.append(
                    f"{prefix}: Kho âm thanh đang trống! Vui lòng nạp ít nhất 1 file âm thanh vào Kho Âm Thanh."
                )

            # Locked audio asset existence check
            for cat, apath in r.locked_assets.items():
                if apath and not Path(apath).is_file():
                    errors.append(f"{prefix}: Locked audio asset for '{cat}' not found: {apath}")

            # Non-blocking warning if loop_audio is OFF and primary audio file is shorter than video
            if not getattr(r, "loop_audio", True):
                primary_path = r.resolve_direct_audio_path()
                audio_dur_sec = None
                if primary_path:
                    matched = next((a for a in lib.assets if a.path == primary_path), None)
                    if matched and matched.duration_sec > 0:
                        audio_dur_sec = matched.duration_sec
                elif lib.get_by_category("rain"):
                    rain_list = lib.get_by_category("rain")
                    a_item = rain_list[max(0, int(r.row_id) - 1) % len(rain_list)]
                    if a_item.duration_sec > 0:
                        audio_dur_sec = a_item.duration_sec
                if audio_dur_sec is not None and audio_dur_sec + 1.0 < r.total_duration_seconds:
                    warnings.append(
                        f"{prefix}: Tệp âm thanh ({audio_dur_sec:.1f}s) ngắn hơn video ({r.total_duration_seconds:.0f}s) "
                        "và đang tắt 'Lặp âm thanh' — phần còn lại của video sẽ im lặng."
                    )

        return (len(errors) == 0), errors, warnings
