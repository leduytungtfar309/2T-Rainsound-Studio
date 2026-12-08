"""Pure Black Screen main-scene segment generator (RGB 0,0,0) with 300s stream-copy super-tile & shared GPU batch cache."""
import hashlib
import subprocess
import threading
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.project_model import GlobalSettings, VideoRowConfig
from engines.render.gpu_accelerator import (
    build_hevc_encoder_args,
    normalize_rate_control,
    normalize_video_codec,
    resolve_video_tag_args,
)

_BLACK_CACHE_LOCKS_GUARD = threading.Lock()
_BLACK_CACHE_LOCKS: Dict[str, threading.Lock] = {}


def _get_black_lock(key: str) -> threading.Lock:
    with _BLACK_CACHE_LOCKS_GUARD:
        lk = _BLACK_CACHE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _BLACK_CACHE_LOCKS[key] = lk
        return lk


class BlackScreenGenerator:
    def render_black_tile_mp4(
        self,
        settings: GlobalSettings,
        output_tile_mp4: Path,
        tile_duration_sec: float = 10.0,
        row: Optional[VideoRowConfig] = None,
    ) -> Path:
        """
        Generates a pure black (RGB 0,0,0) video tile of `tile_duration_sec`
        with identical codec parameters, resolution, FPS, and GOP structure as the intro.
        """
        output_tile_mp4.parent.mkdir(parents=True, exist_ok=True)
        w, h = settings.width, settings.height
        fps = settings.fps
        v_codec = normalize_video_codec(getattr(row, "video_codec", "h265") if row is not None else "h265")
        rc_mode = normalize_rate_control(getattr(row, "rate_control", "vbr") if row is not None else "vbr")
        v_br = int(getattr(row, "video_bitrate_kbps", 3500) or 3500) if row is not None else 3500

        cmd: List[str] = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-threads",
            "0",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={w}x{h}:r={fps}:d={tile_duration_sec:.4f}",
            "-color_range",
            "tv",
            "-an",
        ]

        cmd += build_hevc_encoder_args(
            encoder=settings.encoder,
            fps=fps,
            crf=settings.crf,
            encoder_preset=settings.encoder_preset,
            gpu_device_index=getattr(settings, "gpu_device_index", -1),
            video_codec=v_codec,
            rate_control=rc_mode,
            video_bitrate_kbps=v_br,
        )
        cmd.append(str(output_tile_mp4))
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Black screen tile render failed: {res.stderr.strip()}")
        return output_tile_mp4

    def render_or_get_fast_black_tile(
        self,
        settings: GlobalSettings,
        output_tile_mp4: Path,
        base_tile_sec: float = 10.0,
        target_main_duration_sec: float = 10.0,
        shared_cache_dir: Optional[Path] = None,
        row: Optional[VideoRowConfig] = None,
    ) -> Tuple[Path, float]:
        """
        Ultra-fast Pure Black Screen tile builder for 1h–10h videos:
        1. Encodes a tiny 10s base tile ONCE on GPU (~0.3s).
        2. For long videos (>= 120s), instantaneously packet-copies (`-c:v copy`, ~0.02s) into a
           300-second (5-minute) super-tile (~650 KB) so 4h–10h concat opens 30× fewer file handles!
        3. Shares the super-tile across all parallel GPU workers via `shared_cache_dir` (on SSD!).
        """
        want_super = target_main_duration_sec >= 120.0
        effective_dur = 300.0 if (want_super and target_main_duration_sec >= 300.0) else (
            120.0 if want_super else max(4.0, float(base_tile_sec))
        )
        v_codec = normalize_video_codec(getattr(row, "video_codec", "h265") if row is not None else "h265")
        rc_mode = normalize_rate_control(getattr(row, "rate_control", "vbr") if row is not None else "vbr")
        v_br = int(getattr(row, "video_bitrate_kbps", 3500) or 3500) if row is not None else 3500

        if shared_cache_dir is not None:
            br_key = f"cbr{v_br}" if rc_mode == "cbr" else f"crf{settings.crf}"
            sig = f"black|{settings.width}x{settings.height}|{settings.fps}|{settings.encoder}|{v_codec}|{br_key}|{effective_dur:.0f}"
            h_key = hashlib.sha1(sig.encode("utf-8")).hexdigest()[:14]
            shared_cache_dir.mkdir(parents=True, exist_ok=True)
            cached_path = shared_cache_dir / f"black_shared_{h_key}.mp4"
            lock = _get_black_lock(h_key)
            with lock:
                if cached_path.is_file() and cached_path.stat().st_size > 1024:
                    return cached_path, effective_dur
                return self._build_super_black_tile(
                    settings=settings,
                    final_tile_path=cached_path,
                    base_tile_sec=max(4.0, min(10.0, float(base_tile_sec))),
                    effective_dur=effective_dur,
                    row=row,
                )

        return self._build_super_black_tile(
            settings=settings,
            final_tile_path=output_tile_mp4,
            base_tile_sec=max(4.0, min(10.0, float(base_tile_sec))),
            effective_dur=effective_dur,
            row=row,
        )

    def _build_super_black_tile(
        self,
        settings: GlobalSettings,
        final_tile_path: Path,
        base_tile_sec: float,
        effective_dur: float,
        row: Optional[VideoRowConfig] = None,
    ) -> Tuple[Path, float]:
        if effective_dur <= base_tile_sec + 0.5:
            self.render_black_tile_mp4(settings, final_tile_path, tile_duration_sec=effective_dur, row=row)
            return final_tile_path, effective_dur

        base_tmp = final_tile_path.with_name(f"{final_tile_path.stem}_base10s.mp4")
        concat_txt = final_tile_path.with_name(f"{final_tile_path.stem}_concat.txt")
        v_codec = normalize_video_codec(getattr(row, "video_codec", "h265") if row is not None else "h265")
        tag_args = resolve_video_tag_args(v_codec)
        try:
            self.render_black_tile_mp4(settings, base_tmp, tile_duration_sec=base_tile_sec, row=row)
            reps = max(1, int(round(effective_dur / base_tile_sec)))
            safe_base = str(base_tmp.resolve()).replace("\\", "/")
            concat_txt.write_text(
                "ffconcat version 1.0\n" + "".join(f"file '{safe_base}'\n" for _ in range(reps)),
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
                    str(concat_txt),
                    "-c:v",
                    "copy",
                    *tag_args,
                    "-an",
                    str(final_tile_path),
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                creationflags=flags,
            )
            if res.returncode == 0 and final_tile_path.is_file() and final_tile_path.stat().st_size > 1024:
                return final_tile_path, float(reps * base_tile_sec)
            # Clean fallback to base tile
            base_tmp.replace(final_tile_path)
            return final_tile_path, base_tile_sec
        finally:
            base_tmp.unlink(missing_ok=True)
            concat_txt.unlink(missing_ok=True)
