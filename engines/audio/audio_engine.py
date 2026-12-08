"""High-level Library-Only Audio Engine for preview generation and render-ready loop files."""
import subprocess
from pathlib import Path
from typing import Dict, Optional, Tuple
import numpy as np
import soundfile as sf

from core.project_model import VideoRowConfig
from engines.audio.audio_library import AudioLibraryManager
from engines.audio.mixer import HybridAudioMixer


class AudioEngine:
    """Produces audio strictly from pre-loaded Audio Library files (no procedural rain synthesis)."""

    def __init__(self, library: AudioLibraryManager, sample_rate: int = 48000):
        self.library = library
        self.sample_rate = sample_rate
        self.mixer = HybridAudioMixer(library=library, sample_rate=sample_rate)

    def _render_direct_file_to_wav(
        self,
        source_path: Path,
        output_wav_path: Path,
        volume_gain: float = 1.0,
        max_duration_sec: Optional[float] = None,
        preview_fade: bool = False,
        loop_if_shorter: bool = False,
    ) -> Path:
        if not source_path.is_file():
            raise FileNotFoundError(f"Không tìm thấy file âm thanh trong kho: {source_path}")
        output_wav_path.parent.mkdir(parents=True, exist_ok=True)
        vol = max(0.05, min(2.0, float(volume_gain)))
        filters = [f"volume={vol:.3f}"]
        if vol > 1.0:
            filters.append("alimiter=limit=0.96")
        if preview_fade and max_duration_sec and max_duration_sec >= 1.2:
            st_out = max(0.4, float(max_duration_sec) - 0.4)
            filters.append("afade=t=in:st=0:d=0.40")
            if loop_if_shorter:
                filters.append(f"afade=t=out:st={st_out:.2f}:d=0.40")

        cmd = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-threads",
            "0",
            "-v",
            "error",
        ]
        if loop_if_shorter and max_duration_sec is not None and max_duration_sec > 0:
            cmd += ["-stream_loop", "-1"]
        cmd += [
            "-i",
            str(source_path),
        ]
        if max_duration_sec is not None and max_duration_sec > 0:
            cmd += ["-t", f"{float(max_duration_sec):.3f}"]
        cmd += [
            "-ar",
            str(self.sample_rate),
            "-ac",
            "2",
            "-af",
            ",".join(filters),
            "-c:a",
            "pcm_s16le",
            str(output_wav_path),
        ]
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Không thể giải mã file âm thanh '{source_path.name}': {res.stderr.strip()}")
        return output_wav_path

    def _is_single_library_file_mode(self, row: VideoRowConfig) -> bool:
        return row.audio_preset in ("Library Audio", "Direct Audio File")

    def resolve_direct_library_source(self, row: VideoRowConfig) -> Optional[Path]:
        """Returns the primary library audio file if row is in single-file Library Audio mode."""
        if not self._is_single_library_file_mode(row):
            return None
        return self.mixer.resolve_primary_library_file(row)

    def render_master_loop_to_wav(
        self,
        row: VideoRowConfig,
        output_wav_path: Path,
        loop_duration_sec: float = 24.0,
        max_source_duration_sec: Optional[float] = None,
    ) -> Tuple[Path, Dict[str, str]]:
        """
        Produces a render-ready WAV strictly from pre-loaded audio library files:
        - 'Library Audio': directly decodes the selected (or STT-assigned) library audio file.
        - 'Library Mix': mixes multiple pre-loaded audio library categories seamlessly.
        """
        output_wav_path.parent.mkdir(parents=True, exist_ok=True)
        if self._is_single_library_file_mode(row):
            src = self.mixer.resolve_primary_library_file(row)
            if src is None:
                raise ValueError(
                    "Kho âm thanh chưa có file nào! Vui lòng mở 'Kho Âm Thanh' để nạp file âm thanh trước khi xuất."
                )
            self._render_direct_file_to_wav(
                source_path=src,
                output_wav_path=output_wav_path,
                volume_gain=row.rain_base_gain,
                max_duration_sec=max_source_duration_sec,
                preview_fade=False,
                loop_if_shorter=False,
            )
            return output_wav_path, {"library_file": str(src.resolve())}

        if bool(getattr(row, "loop_audio", True)):
            loop_audio, selected_assets = self.mixer.build_seamless_master_loop(
                row=row, loop_duration_sec=loop_duration_sec
            )
        else:
            loop_audio, selected_assets = self.mixer.build_non_looping_mix(
                row=row, max_duration_sec=max_source_duration_sec
            )
        sf.write(str(output_wav_path), loop_audio, self.sample_rate, subtype="PCM_16")
        return output_wav_path, selected_assets

    def render_preview_wav(
        self, row: VideoRowConfig, preview_wav_path: Path, duration_sec: float = 6.0
    ) -> Path:
        """Generates a quick audio preview WAV strictly from the pre-loaded Audio Library."""
        preview_wav_path.parent.mkdir(parents=True, exist_ok=True)
        loop_enabled = bool(getattr(row, "loop_audio", True))
        if self._is_single_library_file_mode(row):
            src = self.mixer.resolve_primary_library_file(row)
            if src is None:
                raise ValueError(
                    "Kho âm thanh chưa có file nào để nghe thử! Vui lòng nạp file vào Kho Âm Thanh."
                )
            return self._render_direct_file_to_wav(
                source_path=src,
                output_wav_path=preview_wav_path,
                volume_gain=row.rain_base_gain,
                max_duration_sec=duration_sec,
                preview_fade=True,
                loop_if_shorter=loop_enabled,
            )

        if loop_enabled:
            loop_audio, _ = self.mixer.build_seamless_master_loop(
                row=row, loop_duration_sec=max(4.0, duration_sec)
            )
        else:
            loop_audio, _ = self.mixer.build_non_looping_mix(
                row=row, max_duration_sec=duration_sec
            )
        n_target = int(self.sample_rate * duration_sec)
        clip = loop_audio[:n_target].copy()
        fade_len = min(int(0.4 * self.sample_rate), len(clip) // 4)
        if fade_len > 0:
            clip[:fade_len] *= np.linspace(0.0, 1.0, fade_len, dtype=np.float32)[:, None]
            clip[-fade_len:] *= np.linspace(1.0, 0.0, fade_len, dtype=np.float32)[:, None]
        sf.write(str(preview_wav_path), clip, self.sample_rate, subtype="PCM_16")
        return preview_wav_path
