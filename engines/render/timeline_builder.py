"""Timeline Builder — Ultra-Fast 1-Pass MP4 (-moov_size), Zero-Reencode Video & Super-Chunk Cached AAC Stream-Copy."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import math
import subprocess
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.project_model import GlobalSettings, VideoRowConfig
from engines.render.gpu_accelerator import resolve_video_tag_args
from engines.render.storage_accelerator import estimate_mp4_moov_size

_AUDIO_CACHE_LOCKS_GUARD = threading.Lock()
_AUDIO_CACHE_LOCKS: Dict[str, threading.Lock] = {}


def _get_audio_lock(key: str) -> threading.Lock:
    with _AUDIO_CACHE_LOCKS_GUARD:
        lk = _AUDIO_CACHE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _AUDIO_CACHE_LOCKS[key] = lk
        return lk


def _probe_media_duration(media_path: Path, default_sec: float = 20.0) -> float:
    try:
        import soundfile as sf

        if media_path.suffix.lower() in (".wav", ".flac", ".ogg"):
            info = sf.info(str(media_path))
            return max(0.5, float(info.duration))
    except Exception:
        pass
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(media_path),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=12,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout.strip():
            return max(0.5, float(res.stdout.strip()))
    except Exception:
        pass
    return default_sec


class TimelineBuilder:
    @staticmethod
    def _encode_aac_clip(
        src_path: Path,
        out_m4a: Path,
        settings: GlobalSettings,
        af_chain: str = "",
        max_dur_sec: Optional[float] = None,
    ) -> bool:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-threads",
            "0",
            "-v",
            "error",
            "-i",
            str(src_path.resolve()),
        ]
        if max_dur_sec is not None and max_dur_sec > 0.5:
            cmd += ["-t", f"{float(max_dur_sec):.3f}"]
        if af_chain:
            cmd += ["-af", af_chain]
        cmd += [
            "-vn",
            "-c:a",
            settings.audio_codec,
            "-b:a",
            settings.audio_bitrate,
            "-ar",
            str(settings.audio_sample_rate),
            "-ac",
            "2",
            str(out_m4a),
        ]
        res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, creationflags=flags)
        return res.returncode == 0 and out_m4a.is_file() and out_m4a.stat().st_size >= 1024

    @staticmethod
    def _build_audio_super_chunk(body_m4a: Path, body_dur: float, super_m4a: Path, target_chunk_sec: float = 300.0) -> Tuple[Path, float]:
        """Combines short AAC loop (e.g. 10s) via `-c:a copy` (~0.02s) into a 300s super-chunk to slash concat opens 30x."""
        if body_dur >= 60.0:
            return body_m4a, body_dur
        reps = max(2, int(round(target_chunk_sec / max(1.0, body_dur))))
        list_txt = super_m4a.with_name(f"{super_m4a.stem}_list.txt")
        safe_body = str(body_m4a.resolve()).replace("\\", "/")
        try:
            list_txt.write_text(
                "ffconcat version 1.0\n" + "".join(f"file '{safe_body}'\n" for _ in range(reps)),
                encoding="utf-8",
            )
            flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
            res = subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(list_txt),
                    "-c:a",
                    "copy",
                    str(super_m4a),
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                creationflags=flags,
            )
            if res.returncode == 0 and super_m4a.is_file() and super_m4a.stat().st_size >= 1024:
                return super_m4a, float(reps * body_dur)
        finally:
            list_txt.unlink(missing_ok=True)
        return body_m4a, body_dur

    @staticmethod
    def _prepare_aac_stream_copy_concat(
        row: VideoRowConfig,
        settings: GlobalSettings,
        temp_dir: Path,
        audio_loop_wav_path: Path,
        total_dur: float,
        shared_audio_cache_dir: Optional[Path] = None,
        direct_source_audio_path: Optional[Path] = None,
    ) -> Optional[Tuple[str, Path]]:
        """
        Ultra-fast AAC stream-copy preparation for 1h–10h videos:
        - Supports direct source audio -> AAC (skipping multi-GB intermediate WAV for long MP3/FLAC files!).
        - Encodes `head_m4a` (fade-in) and `body_m4a` IN PARALLEL on 2 CPU threads (or ONLY `head_m4a` if clip >= total_dur!).
        - Assembles a 300s `body_super.m4a` via `-c:a copy` (30x fewer concat file opens!).
        - Caches prepared `.m4a` assets across batch rows in `shared_audio_cache_dir` (on SSD!).
        Returns `("direct_loop", m4a_path)` or `("concat", concat_txt_path)`.
        """
        use_direct_src = (
            direct_source_audio_path is not None
            and direct_source_audio_path.is_file()
            and row.audio_preset in ("Library Audio", "Direct Audio File")
        )
        src_audio = direct_source_audio_path if use_direct_src else audio_loop_wav_path
        src_dur = _probe_media_duration(src_audio, default_sec=20.0)
        vol = max(0.05, min(2.0, float(row.rain_base_gain))) if use_direct_src else 1.0

        base_filters: List[str] = []
        if use_direct_src and abs(vol - 1.0) > 0.005:
            base_filters.append(f"volume={vol:.3f}")
            if vol > 1.0:
                base_filters.append("alimiter=limit=0.96")

        need_fade = row.audio_fade_in_sec > 0.05
        clip_covers_all = src_dur >= (total_dur - 0.25)
        need_body = not (clip_covers_all and need_fade)

        body_af = ",".join(base_filters)
        head_filters = list(base_filters)
        if need_fade:
            head_filters.append(f"afade=t=in:st=0:d={row.audio_fade_in_sec:.2f}")
        head_af = ",".join(head_filters)

        # Shared SSD cache key across rows using the same source audio + gain + fade + codec
        cache_prefix: Optional[Path] = None
        lock_key: Optional[str] = None
        if shared_audio_cache_dir is not None and src_audio.is_file():
            try:
                st = src_audio.stat()
                max_cap = f"{total_dur:.0f}" if clip_covers_all else "full"
                sig = (
                    f"{src_audio.resolve()}|{st.st_size}|{st.st_mtime_ns}|"
                    f"{settings.audio_codec}|{settings.audio_bitrate}|{settings.audio_sample_rate}|"
                    f"{body_af}|{head_af}|{max_cap}"
                )
                lock_key = hashlib.sha1(sig.encode("utf-8", errors="ignore")).hexdigest()[:16]
                shared_audio_cache_dir.mkdir(parents=True, exist_ok=True)
                cache_prefix = shared_audio_cache_dir / f"aud_{lock_key}"
            except Exception:
                cache_prefix = None

        def _prepare_files(prefix: Path) -> Tuple[Optional[Path], Optional[Path], float, float]:
            """Returns `(head_m4a, body_chunk_m4a, head_dur_sec, body_chunk_dur_sec)`."""
            body_m4a = prefix.with_name(f"{prefix.name}_body.m4a")
            head_m4a = prefix.with_name(f"{prefix.name}_head.m4a")
            super_m4a = prefix.with_name(f"{prefix.name}_super.m4a")

            max_enc = total_dur if clip_covers_all else None
            # Tối ưu siêu tốc cho file âm thanh dài (>30s, vd 7 phút - 8 giờ):
            # Chỉ nén đoạn đầu `fade_slice` (~8-10s) để áp fade-in thay vì nén lại toàn bộ 7 phút-8 giờ 2 lần!
            short_head_mode = bool(need_fade and need_body and src_dur > 30.0)
            head_enc_dur = min(src_dur, max(10.0, float(row.audio_fade_in_sec) + 4.0)) if short_head_mode else max_enc

            tasks = []
            if need_body and not (body_m4a.is_file() and body_m4a.stat().st_size >= 1024):
                tasks.append(("body", body_m4a, body_af, max_enc))
            if need_fade and not (head_m4a.is_file() and head_m4a.stat().st_size >= 1024):
                tasks.append(("head", head_m4a, head_af, head_enc_dur))

            if len(tasks) == 2:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futs = {
                        tag: pool.submit(
                            TimelineBuilder._encode_aac_clip, src_audio, dst, settings, af, mdur
                        )
                        for tag, dst, af, mdur in tasks
                    }
                    ok_map = {tag: fut.result() for tag, fut in futs.items()}
                if not ok_map.get("body", True):
                    return None, None, 0.0, src_dur
            else:
                for tag, dst, af, mdur in tasks:
                    ok = TimelineBuilder._encode_aac_clip(src_audio, dst, settings, af, mdur)
                    if tag == "body" and not ok:
                        return None, None, 0.0, src_dur

            head_out = head_m4a if (need_fade and head_m4a.is_file() and head_m4a.stat().st_size >= 1024) else None
            head_dur_val = (head_enc_dur if (short_head_mode and head_enc_dur) else min(src_dur, total_dur)) if head_out is not None else 0.0
            if not need_body:
                return head_out, None, head_dur_val, min(src_dur, total_dur)

            if not (body_m4a.is_file() and body_m4a.stat().st_size >= 1024):
                return None, None, 0.0, src_dur

            actual_body_dur = src_dur
            if src_dur < 60.0 and total_dur >= 600.0:
                if super_m4a.is_file() and super_m4a.stat().st_size >= 1024:
                    super_dur = _probe_media_duration(super_m4a, default_sec=300.0)
                    return head_out, super_m4a, head_dur_val, super_dur
                super_out, super_dur = TimelineBuilder._build_audio_super_chunk(body_m4a, src_dur, super_m4a, 300.0)
                return head_out, super_out, head_dur_val, super_dur
            return head_out, body_m4a, head_dur_val, actual_body_dur

        if cache_prefix is not None and lock_key is not None:
            with _get_audio_lock(lock_key):
                head_m4a, body_chunk_m4a, head_dur_sec, body_chunk_dur = _prepare_files(cache_prefix)
        else:
            local_prefix = temp_dir / f"audio_loop_{row.row_id}"
            head_m4a, body_chunk_m4a, head_dur_sec, body_chunk_dur = _prepare_files(local_prefix)

        if head_m4a is None and body_chunk_m4a is None:
            return None

        # Ultra-fast single-handle direct loop when no separate head fade-in is required!
        if head_m4a is None and body_chunk_m4a is not None:
            return ("direct_loop", body_chunk_m4a)

        a_lines = ["ffconcat version 1.0"]
        remaining = total_dur
        if head_m4a is not None:
            safe_head = str(head_m4a.resolve()).replace("\\", "/")
            a_lines.append(f"file '{safe_head}'")
            remaining = max(0.0, total_dur - head_dur_sec)

        if body_chunk_m4a is not None and remaining > 0.1:
            reps = max(1, int(math.ceil(remaining / max(1.0, body_chunk_dur))) + 1)
            safe_body = str(body_chunk_m4a.resolve()).replace("\\", "/")
            for _ in range(reps):
                a_lines.append(f"file '{safe_body}'")

        audio_concat_txt = temp_dir / f"final_audio_concat_{row.row_id}.txt"
        audio_concat_txt.write_text("\n".join(a_lines), encoding="utf-8")
        return ("concat", audio_concat_txt)

    @staticmethod
    def build_final_mux_command(
        row: VideoRowConfig,
        settings: GlobalSettings,
        temp_dir: Path,
        intro_mp4_path: Optional[Path],
        main_tile_mp4_path: Path,
        tile_duration_sec: float,
        audio_loop_wav_path: Path,
        output_mp4_path: Path,
        override_total_duration_sec: Optional[float] = None,
        shared_audio_cache_dir: Optional[Path] = None,
        direct_source_audio_path: Optional[Path] = None,
    ) -> List[str]:
        """
        Builds the ultra-fast FFmpeg mux command:
        - Video stream: zero-reencode (`-c:v copy`) using direct `-stream_loop -1` (Motion/no-intro)
          or compact super-tile concat (Black Screen with Intro).
        - Audio stream: pre-encoded cached AAC `.m4a` with 300s super-chunk packet copy (`-c:a copy`).
        - MP4 faststart: uses single-pass `-moov_size` for videos >= 60s (cuts Disk I/O by 67% — zero 2nd-pass rewrite!)
          and `-movflags +faststart` for short clips (< 60s).
        """
        total_dur = override_total_duration_sec if override_total_duration_sec is not None else row.total_duration_seconds
        has_intro = bool(row.effective_intro_enabled and intro_mp4_path and intro_mp4_path.exists())
        intro_dur = row.intro_duration_seconds if has_intro else 0.0
        main_dur = max(1.0, total_dur - intro_dur)

        loop_video = bool(getattr(row, "motion_loop_video", True)) if row.is_motion_mode else True
        use_direct_video_loop = (not has_intro) and loop_video

        if not use_direct_video_loop:
            if loop_video:
                repeats = max(1, int(math.ceil(main_dur / max(0.5, tile_duration_sec))) + 1)
            else:
                repeats = 1

            concat_lines = ["ffconcat version 1.0"]
            if has_intro and intro_mp4_path is not None:
                safe_intro = str(intro_mp4_path.resolve()).replace("\\", "/")
                concat_lines.append(f"file '{safe_intro}'")

            safe_main = str(main_tile_mp4_path.resolve()).replace("\\", "/")
            for _ in range(repeats):
                concat_lines.append(f"file '{safe_main}'")

            concat_list_path = temp_dir / f"final_video_concat_{row.row_id}.txt"
            concat_list_path.write_text("\n".join(concat_lines), encoding="utf-8")

        loop_audio = bool(getattr(row, "loop_audio", True))

        # Fast AAC stream-copy path for long looped exports (1m–10h)
        aac_prepared: Optional[Tuple[str, Path]] = None
        if loop_audio and total_dur > 45.0 and (
            (direct_source_audio_path is not None and direct_source_audio_path.is_file())
            or audio_loop_wav_path.is_file()
        ):
            aac_prepared = TimelineBuilder._prepare_aac_stream_copy_concat(
                row=row,
                settings=settings,
                temp_dir=temp_dir,
                audio_loop_wav_path=audio_loop_wav_path,
                total_dur=total_dur,
                shared_audio_cache_dir=shared_audio_cache_dir,
                direct_source_audio_path=direct_source_audio_path,
            )

        # Single-pass front-moov for long videos (>= 60s) eliminates 2nd-pass full-file HDD/SSD copy!
        if total_dur >= 60.0:
            mp4_faststart_args = ["-moov_size", str(estimate_mp4_moov_size(total_dur, settings.fps))]
        else:
            mp4_faststart_args = ["-movflags", "+faststart"]

        cmd: List[str] = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-hide_banner",
            "-threads",
            "0",
        ]
        if use_direct_video_loop:
            cmd += [
                "-stream_loop",
                "-1",
                "-i",
                str(main_tile_mp4_path.resolve()),
            ]
        else:
            cmd += [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list_path.resolve()),
            ]

        v_tag_args = resolve_video_tag_args(getattr(row, "video_codec", "h265"))
        if aac_prepared is not None:
            prep_mode, prep_path = aac_prepared
            if prep_mode == "direct_loop":
                cmd += [
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(prep_path.resolve()),
                ]
            else:
                cmd += [
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(prep_path.resolve()),
                ]
            cmd += [
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-t",
                f"{total_dur:.3f}",
                "-c:v",
                "copy",
                *v_tag_args,
                "-c:a",
                "copy",
                *mp4_faststart_args,
                str(output_mp4_path.resolve()),
            ]
            return cmd

        if loop_audio:
            cmd += ["-stream_loop", "-1"]
        cmd += [
            "-i",
            str(audio_loop_wav_path.resolve()),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-t",
            f"{total_dur:.3f}",
            "-c:v",
            "copy",
            *v_tag_args,
        ]

        af_filters: List[str] = []
        if row.audio_fade_in_sec > 0.05:
            af_filters.append(f"afade=t=in:st=0:d={row.audio_fade_in_sec:.2f}")
        if not loop_audio:
            af_filters.append(f"apad=whole_dur={total_dur:.3f}")
        if af_filters:
            cmd += ["-af", ",".join(af_filters)]

        cmd += [
            "-c:a",
            settings.audio_codec,
            "-b:a",
            settings.audio_bitrate,
            "-ar",
            str(settings.audio_sample_rate),
            *mp4_faststart_args,
            str(output_mp4_path.resolve()),
        ]
        return cmd
