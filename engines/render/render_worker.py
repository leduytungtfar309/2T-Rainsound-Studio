"""End-to-end single-video render worker orchestrating Parallel Audio/Intro/Main Visual, SSD Scratch, 1-Pass Muxing & Verification."""
from concurrent.futures import ThreadPoolExecutor
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from core.project_model import GlobalSettings, VideoRowConfig
from core.logging_manager import LoggingManager
from engines.audio.audio_library import AudioLibraryManager
from engines.audio.audio_engine import AudioEngine
from engines.visual.intro_renderer import IntroRenderer
from engines.visual.black_screen import BlackScreenGenerator
from engines.visual.rain_visual_generator import RainVisualGenerator
from engines.visual.motion_video_engine import MotionVideoGenerator, capture_motion_thumbnail
from engines.visual.video_source import capture_video_first_frame
from engines.render.ffmpeg_manager import FFmpegManager
from engines.render.storage_accelerator import (
    acquire_physical_disk_mux_slot,
    get_drive_info_for_path,
    resolve_scratch_temp_root,
)
from engines.render.timeline_builder import TimelineBuilder
from engines.render.output_probe import OutputProbeVerifier


class SingleVideoRenderPipeline:
    def __init__(
        self,
        base_dir: Path,
        library: AudioLibraryManager,
        logger: LoggingManager,
    ):
        self.base_dir = base_dir
        self.library = library
        self.logger = logger
        self.intro_renderer = IntroRenderer(base_dir)
        self.black_gen = BlackScreenGenerator()
        self.rain_gen = RainVisualGenerator()
        self.motion_gen = MotionVideoGenerator()

    def render_row(
        self,
        row: VideoRowConfig,
        settings: GlobalSettings,
        batch_output_dir: Path,
        batch_log_file: Path,
        status_callback: Optional[Callable[[str, float], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
        test_render_max_main_sec: Optional[float] = None,
    ) -> Tuple[bool, Path, Dict[str, Any]]:
        """
        Executes the ultra-fast parallel pipeline for one VideoRowConfig:
        1. Smart Storage Routing: automatically places scratch/temp & shared caches on the fastest SSD
           (separate from spinning HDD destination) to eliminate Read/Write head contention.
        2. Parallel Prep (CPU + Multi-GPU): prepares Audio, Intro segment, and Main Visual Super-Tile
           CONCURRENTLY instead of sequentially!
        3. Single-Pass Faststart Muxing (`-moov_size` + Per-Physical-Disk I/O Governor): eliminates
           FFmpeg's slow 2nd-pass full-file rewrite and avoids HDD thrashing across parallel GPU workers.
        4. Post-Render Verification (FFprobe codec/duration + Pure Black frame pixel verification).
        """
        start_ts = datetime.now().isoformat(timespec="seconds")

        def emit(status_text: str, pct: float):
            row.status = status_text
            row.progress = pct
            if status_callback:
                status_callback(status_text, pct)

        batch_output_dir.mkdir(parents=True, exist_ok=True)
        default_temp_root = Path(settings.temp_folder)
        if not default_temp_root.is_absolute():
            default_temp_root = self.base_dir / default_temp_root

        storage_mode = str(getattr(settings, "storage_mode", "auto_boost") or "auto_boost").strip().lower()
        temp_root = resolve_scratch_temp_root(
            default_temp_root=default_temp_root,
            output_dir=batch_output_dir,
            storage_mode=storage_mode,
            base_dir=self.base_dir,
        )
        row_temp_dir = temp_root / f"row_{row.row_id:02d}"
        row_temp_dir.mkdir(parents=True, exist_ok=True)

        output_mp4 = batch_output_dir / row.output_filename
        if test_render_max_main_sec is not None:
            stem = Path(row.output_filename).stem
            output_mp4 = batch_output_dir / f"{stem}_test_{int(test_render_max_main_sec)}s.mp4"

        main_dur = (
            float(test_render_max_main_sec)
            if test_render_max_main_sec is not None
            else row.main_duration_seconds
        )
        intro_dur = row.intro_duration_seconds if row.effective_intro_enabled else 0.0
        total_dur = intro_dur + main_dur

        out_drive_info = get_drive_info_for_path(output_mp4, base_dir=self.base_dir)
        tmp_drive_info = get_drive_info_for_path(row_temp_dir, base_dir=self.base_dir)

        details: Dict[str, Any] = {
            "start_time": start_ts,
            "end_time": "",
            "selected_icons": {"left": row.left_rain_icon, "right": row.right_rain_icon},
            "selected_audio_assets": {},
            "ffmpeg_command": "",
            "thumbnail_path": "",
            "validation": {},
            "storage_mode": storage_mode,
            "output_drive": f"{out_drive_info.get('drive_letter', '?')}: ({out_drive_info.get('media_type', 'Disk')})",
            "scratch_drive": f"{tmp_drive_info.get('drive_letter', '?')}: ({tmp_drive_info.get('media_type', 'Disk')})",
        }

        try:
            if cancel_check and cancel_check():
                emit("Cancelled", 0.0)
                return False, output_mp4, details

            # Step 1+2+3 CONCURRENTLY: Audio Prep (CPU) + Intro Scene (GPU) + Main Visual Super-Tile (GPU)
            emit("Rendering Audio", 10.0)
            loop_audio_flag = bool(getattr(row, "loop_audio", True))
            loop_tag = "Loop=ON" if loop_audio_flag else "Loop=OFF"
            codec_tag = "H.264" if str(getattr(row, "video_codec", "h265")).lower() == "h264" else "H.265"
            rc_mode = str(getattr(row, "rate_control", "vbr")).lower()
            rc_tag = f"CBR {int(getattr(row, 'video_bitrate_kbps', 3500))}k" if rc_mode == "cbr" else f"VBR/CQ {settings.crf}"
            self.logger.log(
                f"Row #{row.row_id}: Parallel GPU+CPU Prep [Scratch={details['scratch_drive']} -> Out={details['output_drive']}] "
                f"({codec_tag} • {rc_tag}, Mode='{row.audio_preset}', {loop_tag}, Seed={row.random_seed})",
                log_file=batch_log_file,
            )

            audio_loop_wav = row_temp_dir / f"master_audio_loop_{row.row_id}.wav"
            shared_audio_dir = temp_root / "_audio_shared_cache"
            shared_motion_dir = temp_root / "_motion_shared_tiles"
            shared_black_dir = temp_root / "_black_shared_tiles"

            def _prep_audio() -> Tuple[Optional[Path], Dict[str, str]]:
                audio_engine = AudioEngine(library=self.library, sample_rate=settings.audio_sample_rate)
                # Fast-path: for long looped single-file Library Audio (>45s), pass source file directly to
                # TimelineBuilder's cached AAC encoder (skips writing a multi-GB intermediate WAV!).
                if loop_audio_flag and total_dur > 45.0:
                    direct_src = audio_engine.resolve_direct_library_source(row)
                    if direct_src is not None and direct_src.is_file():
                        return direct_src, {"library_file": str(direct_src.resolve())}
                loop_len = min(24.0, max(8.0, total_dur))
                _, sel_assets = audio_engine.render_master_loop_to_wav(
                    row=row,
                    output_wav_path=audio_loop_wav,
                    loop_duration_sec=loop_len,
                    max_source_duration_sec=total_dur,
                )
                return None, sel_assets

            def _prep_intro() -> Tuple[Optional[Path], Dict[str, str]]:
                if not row.effective_intro_enabled:
                    return None, {"left": row.left_rain_icon, "right": row.right_rain_icon}
                self.logger.log(
                    f"Row #{row.row_id}: Rendering intro scene ({intro_dur:.1f}s, Countdown {row.countdown_start}..0)",
                    log_file=batch_log_file,
                )
                intro_out = row_temp_dir / f"intro_segment_{row.row_id}.mp4"
                _, sel_icons = self.intro_renderer.render_intro_segment_mp4(
                    row=row,
                    settings=settings,
                    temp_dir=row_temp_dir,
                    output_intro_mp4=intro_out,
                )
                return intro_out, sel_icons

            def _prep_main_tile() -> Tuple[Path, float]:
                tile_out = row_temp_dir / f"main_tile_{row.row_id}.mp4"
                if row.is_motion_mode:
                    m_name = Path(row.motion_video_path).name if row.motion_video_path else "N/A"
                    loop_v_tag = "LoopVideo=ON" if getattr(row, "motion_loop_video", True) else "LoopVideo=OFF"
                    self.logger.log(
                        f"Row #{row.row_id} [MOTION 16:9]: Preparing GPU {codec_tag} tile from '{m_name}' ({loop_v_tag}, Fit={row.motion_video_fit})",
                        log_file=batch_log_file,
                    )
                    return self.motion_gen.render_motion_tile_mp4(
                        row=row,
                        settings=settings,
                        output_tile_mp4=tile_out,
                        target_total_duration_sec=main_dur,
                        shared_cache_dir=shared_motion_dir,
                    )
                if row.visual_mode == "Rain on Black":
                    t_dur = min(
                        max(4.0, float(row.rain_loop_seconds or settings.rain_loop_duration)),
                        max(4.0, main_dur),
                    )
                    self.logger.log(
                        f"Row #{row.row_id}: Generating seamless 'Rain on Black' visual loop ({t_dur:.1f}s)",
                        log_file=batch_log_file,
                    )
                    self.rain_gen.render_seamless_rain_loop_mp4(
                        row=row, settings=settings, output_loop_mp4=tile_out
                    )
                    return tile_out, t_dur
                base_dur = min(
                    max(4.0, float(row.rain_loop_seconds or settings.rain_loop_duration)),
                    max(4.0, main_dur),
                )
                self.logger.log(
                    f"Row #{row.row_id}: Preparing cached Pure Black Screen (RGB 0,0,0) super-tile",
                    log_file=batch_log_file,
                )
                return self.black_gen.render_or_get_fast_black_tile(
                    settings=settings,
                    output_tile_mp4=tile_out,
                    base_tile_sec=base_dur,
                    target_main_duration_sec=main_dur,
                    shared_cache_dir=shared_black_dir,
                    row=row,
                )

            emit("Rendering Intro" if row.effective_intro_enabled else "Rendering Main", 24.0)
            with ThreadPoolExecutor(max_workers=3) as prep_pool:
                f_audio = prep_pool.submit(_prep_audio)
                f_intro = prep_pool.submit(_prep_intro)
                f_main = prep_pool.submit(_prep_main_tile)
                direct_audio_src, selected_assets = f_audio.result()
                intro_mp4, selected_icons = f_intro.result()
                main_tile_mp4, tile_dur = f_main.result()

            details["selected_audio_assets"] = selected_assets
            details["selected_icons"] = selected_icons

            if cancel_check and cancel_check():
                emit("Cancelled", 55.0)
                return False, output_mp4, details

            # Step 4: Final Encoding & Single-Pass Faststart Muxing (governed per physical drive!)
            emit("Encoding", 62.0)
            cmd = TimelineBuilder.build_final_mux_command(
                row=row,
                settings=settings,
                temp_dir=row_temp_dir,
                intro_mp4_path=intro_mp4,
                main_tile_mp4_path=main_tile_mp4,
                tile_duration_sec=tile_dur,
                audio_loop_wav_path=audio_loop_wav,
                output_mp4_path=output_mp4,
                override_total_duration_sec=total_dur,
                shared_audio_cache_dir=shared_audio_dir,
                direct_source_audio_path=direct_audio_src,
            )
            details["ffmpeg_command"] = FFmpegManager.format_cmd_for_manifest(cmd)
            self.logger.log(
                f"Row #{row.row_id}: 1-Pass Faststart Muxing ({total_dur:.1f}s) -> {output_mp4} [{details['output_drive']}]",
                log_file=batch_log_file,
            )

            def on_ffmpeg_pct(ff_pct: float):
                overall = 65.0 + (ff_pct * 0.28)
                emit("Encoding", round(overall, 1))

            is_heavy_mux = bool(row.is_motion_mode and total_dur >= 1800.0)
            with acquire_physical_disk_mux_slot(output_mp4, base_dir=self.base_dir, heavy_write=is_heavy_mux):
                if cancel_check and cancel_check():
                    emit("Cancelled", 0.0)
                    return False, output_mp4, details
                ok, err_msg = FFmpegManager.run_command_with_progress(
                    cmd=cmd,
                    total_duration_sec=total_dur,
                    progress_callback=on_ffmpeg_pct,
                    cancel_check=cancel_check,
                )

            if not ok:
                if cancel_check and cancel_check():
                    emit("Cancelled", 0.0)
                    return False, output_mp4, details
                raise RuntimeError(err_msg)

            # Step 5: Post-Render Verification
            emit("Verifying", 95.0)
            self.logger.log(f"Row #{row.row_id}: Verifying output streams and duration...", log_file=batch_log_file)
            ver = OutputProbeVerifier.verify_rendered_mp4(
                output_file=output_mp4,
                row=row,
                settings=settings,
                expected_total_duration_sec=total_dur,
            )
            details["validation"] = ver
            details["end_time"] = datetime.now().isoformat(timespec="seconds")

            if not ver["passed"]:
                err_str = "; ".join(ver["errors"])
                raise RuntimeError(f"Post-render verification failed: {err_str}")

            # Optional Step 5b: Capture first-frame thumbnail alongside rendered MP4
            if getattr(settings, "auto_capture_thumbnail", True):
                thumb_path = output_mp4.with_name(f"{output_mp4.stem}_thumbnail.png")
                try:
                    if row.is_motion_mode:
                        capture_video_first_frame(output_mp4, thumb_path, timestamp_sec=0.5)
                    elif row.effective_intro_enabled:
                        self.intro_renderer.capture_first_frame_thumbnail(
                            row=row,
                            width=settings.width,
                            height=settings.height,
                            output_path=thumb_path,
                        )
                    else:
                        capture_video_first_frame(output_mp4, thumb_path, timestamp_sec=0.0)
                    details["thumbnail_path"] = str(thumb_path)
                    self.logger.log(
                        f"Row #{row.row_id}: Captured first-frame thumbnail -> {thumb_path.name}",
                        log_file=batch_log_file,
                    )
                except Exception as te:
                    self.logger.log(
                        f"Row #{row.row_id}: Thumbnail capture warning: {te}",
                        level="WARNING",
                        log_file=batch_log_file,
                    )

            row.last_output_path = str(output_mp4)
            row.error_message = ""
            emit("Completed", 100.0)
            self.logger.log(
                f"Row #{row.row_id}: Completed & Verified ({ver['actual_duration_sec']}s, {ver['video_codec']}/{ver['audio_codec']}, {details['output_drive']})",
                log_file=batch_log_file,
            )

            if not settings.keep_temp_files:
                shutil.rmtree(row_temp_dir, ignore_errors=True)

            return True, output_mp4, details

        except Exception as e:
            details["end_time"] = datetime.now().isoformat(timespec="seconds")
            row.error_message = str(e)
            emit("Failed", row.progress)
            self.logger.log(f"Row #{row.row_id} FAILED: {e}", level="ERROR", log_file=batch_log_file)
            return False, output_mp4, details
