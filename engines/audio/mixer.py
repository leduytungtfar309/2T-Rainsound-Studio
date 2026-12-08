"""Library-only Audio Mixer — uses exclusively pre-loaded audio files from AudioLibraryManager (no procedural DSP)."""
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import numpy as np
import soundfile as sf

from core.project_model import VideoRowConfig
from engines.audio.audio_library import AudioLibraryManager
from engines.audio.crossfade import make_seamless_loop, tile_with_offset
from engines.audio.loudness import apply_stereo_width, normalize_and_limit


class HybridAudioMixer:
    """Mixes seamless master loops strictly from pre-loaded audio library recordings (zero DSP synthesis)."""

    def __init__(self, library: AudioLibraryManager, sample_rate: int = 48000):
        self.library = library
        self.sample_rate = sample_rate

    def load_audio_file_stereo(
        self, file_path: Path, max_duration_sec: Optional[float] = 60.0
    ) -> Optional[np.ndarray]:
        """Loads an audio file (capped at max_duration_sec) into a stereo float32 array."""
        if not file_path.exists():
            return None
        try:
            with sf.SoundFile(str(file_path)) as f:
                sr = int(f.samplerate)
                max_frames = int(sr * max_duration_sec) if max_duration_sec else -1
                data = f.read(frames=max_frames, dtype="float32", always_2d=True)
            if sr != self.sample_rate and len(data) > 1:
                n_out = max(1, int(len(data) * (self.sample_rate / float(sr))))
                x_old = np.linspace(0.0, 1.0, len(data), dtype=np.float32)
                x_new = np.linspace(0.0, 1.0, n_out, dtype=np.float32)
                c0 = np.interp(x_new, x_old, data[:, 0])
                c1 = np.interp(x_new, x_old, data[:, 1] if data.shape[1] > 1 else data[:, 0])
                data = np.column_stack([c0, c1]).astype(np.float32)
            elif data.shape[1] == 1:
                data = np.column_stack([data[:, 0], data[:, 0]]).astype(np.float32)
            elif data.shape[1] > 2:
                data = data[:, :2].astype(np.float32)
            return data
        except Exception:
            # Decode via FFmpeg pipe if format is m4a/aac/mp3/etc.
            try:
                cmd = [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(file_path),
                ]
                if max_duration_sec:
                    cmd += ["-t", f"{float(max_duration_sec):.2f}"]
                cmd += [
                    "-f",
                    "f32le",
                    "-acodec",
                    "pcm_f32le",
                    "-ar",
                    str(self.sample_rate),
                    "-ac",
                    "2",
                    "-",
                ]
                res = subprocess.run(
                    cmd,
                    capture_output=True,
                    timeout=20,
                    creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
                )
                if res.returncode == 0 and res.stdout:
                    arr = np.frombuffer(res.stdout, dtype=np.float32)
                    return arr.reshape((-1, 2))
            except Exception:
                pass
        return None

    def pick_category_asset(
        self, category: str, row: VideoRowConfig, rng: np.random.Generator
    ) -> Optional[Path]:
        if category in row.locked_assets and row.locked_assets[category]:
            p = Path(row.locked_assets[category])
            if p.exists():
                return p
        candidates = self.library.get_by_category(category)
        if not candidates:
            return None
        chosen = candidates[int(rng.integers(0, len(candidates)))]
        return Path(chosen.path)

    def resolve_primary_library_file(self, row: VideoRowConfig) -> Optional[Path]:
        """Resolves a single pre-loaded audio file for Library Audio mode (locked first, then library rain/any)."""
        direct = row.resolve_direct_audio_path()
        if direct:
            p = Path(direct)
            if p.is_file():
                return p
        rain_assets = self.library.get_by_category("rain")
        if rain_assets:
            idx = max(0, int(row.row_id) - 1) % len(rain_assets)
            return Path(rain_assets[idx].path)
        all_existing = [a for a in self.library.assets if Path(a.path).is_file()]
        if all_existing:
            idx = max(0, int(row.row_id) - 1) % len(all_existing)
            return Path(all_existing[idx].path)
        return None

    def build_seamless_master_loop(
        self, row: VideoRowConfig, loop_duration_sec: float = 24.0
    ) -> Tuple[np.ndarray, Dict[str, str]]:
        """
        Mixes a seamless master loop tile of `loop_duration_sec` strictly from
        pre-loaded user/library recordings (NO procedural/synthetic DSP rain generation).
        Returns (stereo_loop_array, selected_asset_paths_dict).
        """
        rng = np.random.default_rng(int(row.random_seed))
        cf_sec = min(2.5, max(0.5, loop_duration_sec * 0.2))
        raw_dur = loop_duration_sec + cf_sec
        n_raw = int(self.sample_rate * raw_dur)

        jitter = lambda: float(rng.uniform(0.95, 1.05))

        selected_assets: Dict[str, str] = {}
        lib_mix = np.zeros((n_raw, 2), dtype=np.float32)

        cat_gains: List[Tuple[str, float]] = [
            ("rain", max(row.rain_base_gain, 0.70) if row.locked_assets.get("rain") else max(row.rain_base_gain, 0.65)),
        ]
        if row.locked_assets.get("wind") or row.wind_gain > 0.01:
            cat_gains.append(("wind", max(row.wind_gain, 0.35) if row.locked_assets.get("wind") else row.wind_gain))
        if row.locked_assets.get("droplets") or row.droplet_gain > 0.01:
            cat_gains.append(("droplets", max(row.droplet_gain, 0.35) if row.locked_assets.get("droplets") else row.droplet_gain))
        if row.locked_assets.get("thunder") or (row.thunder_enabled and row.thunder_gain > 0.01):
            t_gain = max(row.thunder_gain, 0.55) if row.locked_assets.get("thunder") else max(row.thunder_gain, 0.50)
            cat_gains.append(("thunder", t_gain))
        if row.locked_assets.get("ambience"):
            cat_gains.append(("ambience", 0.45))

        for cat, c_gain in cat_gains:
            if c_gain <= 0.01:
                continue
            asset_path = self.pick_category_asset(cat, row, rng)
            if asset_path is not None:
                audio_data = self.load_audio_file_stereo(asset_path)
                if audio_data is not None and len(audio_data) > 100:
                    selected_assets[cat] = str(asset_path)
                    looped_clip = make_seamless_loop(audio_data, self.sample_rate, crossfade_sec=1.0)
                    offset = int(rng.integers(0, len(looped_clip)))
                    tiled = tile_with_offset(looped_clip, n_raw, offset_samples=offset)
                    lib_mix += tiled * float(c_gain) * jitter()

        # Fallback to any available library asset if none of the requested categories had files
        if not selected_assets:
            fallback = self.resolve_primary_library_file(row)
            if fallback is not None:
                audio_data = self.load_audio_file_stereo(fallback)
                if audio_data is not None and len(audio_data) > 100:
                    selected_assets["library"] = str(fallback)
                    looped_clip = make_seamless_loop(audio_data, self.sample_rate, crossfade_sec=1.0)
                    tiled = tile_with_offset(looped_clip, n_raw, offset_samples=0)
                    lib_mix += tiled * max(0.2, float(row.rain_base_gain))

        if not selected_assets:
            raise ValueError(
                "Kho âm thanh đang trống hoặc không đọc được file nào! "
                "Vui lòng nạp file âm thanh vào Kho Âm Thanh trước khi nghe thử hoặc xuất video."
            )

        total_raw = lib_mix * max(0.1, float(row.library_gain or 1.0))
        total_raw = apply_stereo_width(total_raw, width=row.stereo_width)
        seamless_tile = make_seamless_loop(total_raw, self.sample_rate, crossfade_sec=cf_sec)
        seamless_tile = normalize_and_limit(
            seamless_tile,
            master_gain=row.master_gain,
            normalize_rms=row.normalize_loudness,
        )
        return seamless_tile, selected_assets

    def build_non_looping_mix(
        self, row: VideoRowConfig, max_duration_sec: Optional[float] = None
    ) -> Tuple[np.ndarray, Dict[str, str]]:
        """
        Mixes selected library audio recordings ONCE from t=0 without looping or repeating.
        If all selected tracks are shorter than `max_duration_sec`, output length equals the
        longest single track (capped at `max_duration_sec`).
        """
        rng = np.random.default_rng(int(row.random_seed))
        jitter = lambda: float(rng.uniform(0.95, 1.05))
        load_cap = float(max_duration_sec) if (max_duration_sec and max_duration_sec > 0) else 600.0

        selected_assets: Dict[str, str] = {}
        loaded_tracks: List[Tuple[np.ndarray, float]] = []

        cat_gains: List[Tuple[str, float]] = [
            ("rain", max(row.rain_base_gain, 0.70) if row.locked_assets.get("rain") else max(row.rain_base_gain, 0.65)),
        ]
        if row.locked_assets.get("wind") or row.wind_gain > 0.01:
            cat_gains.append(("wind", max(row.wind_gain, 0.35) if row.locked_assets.get("wind") else row.wind_gain))
        if row.locked_assets.get("droplets") or row.droplet_gain > 0.01:
            cat_gains.append(("droplets", max(row.droplet_gain, 0.35) if row.locked_assets.get("droplets") else row.droplet_gain))
        if row.locked_assets.get("thunder") or (row.thunder_enabled and row.thunder_gain > 0.01):
            t_gain = max(row.thunder_gain, 0.55) if row.locked_assets.get("thunder") else max(row.thunder_gain, 0.50)
            cat_gains.append(("thunder", t_gain))
        if row.locked_assets.get("ambience"):
            cat_gains.append(("ambience", 0.45))

        for cat, c_gain in cat_gains:
            if c_gain <= 0.01:
                continue
            asset_path = self.pick_category_asset(cat, row, rng)
            if asset_path is not None:
                audio_data = self.load_audio_file_stereo(asset_path, max_duration_sec=load_cap)
                if audio_data is not None and len(audio_data) > 100:
                    selected_assets[cat] = str(asset_path)
                    loaded_tracks.append((audio_data, float(c_gain) * jitter()))

        if not loaded_tracks:
            fallback = self.resolve_primary_library_file(row)
            if fallback is not None:
                audio_data = self.load_audio_file_stereo(fallback, max_duration_sec=load_cap)
                if audio_data is not None and len(audio_data) > 100:
                    selected_assets["library"] = str(fallback)
                    loaded_tracks.append((audio_data, max(0.2, float(row.rain_base_gain))))

        if not loaded_tracks:
            raise ValueError(
                "Kho âm thanh đang trống hoặc không đọc được file nào! "
                "Vui lòng nạp file âm thanh vào Kho Âm Thanh trước khi nghe thử hoặc xuất video."
            )

        max_samples = max(len(arr) for arr, _ in loaded_tracks)
        if max_duration_sec and max_duration_sec > 0:
            max_samples = min(max_samples, int(round(self.sample_rate * float(max_duration_sec))))
        mix = np.zeros((max_samples, 2), dtype=np.float32)
        for arr, gain in loaded_tracks:
            n = min(len(arr), max_samples)
            mix[:n] += arr[:n] * gain

        total_raw = mix * max(0.1, float(row.library_gain or 1.0))
        total_raw = apply_stereo_width(total_raw, width=row.stereo_width)
        total_out = normalize_and_limit(
            total_raw,
            master_gain=row.master_gain,
            normalize_rms=row.normalize_loudness,
        )
        return total_out, selected_assets
