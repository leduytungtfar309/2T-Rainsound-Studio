"""Equal-power crossfade utilities for seamless audio looping without clicks."""
import numpy as np


def make_seamless_loop(audio: np.ndarray, sample_rate: int, crossfade_sec: float = 2.5) -> np.ndarray:
    """
    Takes a 2D stereo array (N, 2) of duration T + crossfade_sec and returns a seamless loop
    of duration T by blending the tail with the head using an equal-power sin/cos curve.
    """
    if audio.ndim == 1:
        audio = np.column_stack([audio, audio])
    cf_samples = int(sample_rate * crossfade_sec)
    n = len(audio)
    if n <= cf_samples * 2:
        cf_samples = max(1, n // 4)

    head = audio[:cf_samples].copy()
    tail = audio[n - cf_samples :].copy()
    body = audio[cf_samples : n - cf_samples].copy()

    theta = np.linspace(0.0, np.pi / 2.0, cf_samples, dtype=np.float32)[:, None]
    fade_in = np.sin(theta)
    fade_out = np.cos(theta)

    blended_start = tail * fade_out + head * fade_in
    return np.vstack([blended_start, body]).astype(np.float32)


def tile_with_offset(loop_audio: np.ndarray, target_samples: int, offset_samples: int = 0) -> np.ndarray:
    """Tiles a seamless loop buffer to match target_samples starting at a random phase offset."""
    n = len(loop_audio)
    if n == 0:
        return np.zeros((target_samples, 2), dtype=np.float32)
    rolled = np.roll(loop_audio, -int(offset_samples % n), axis=0)
    if n == target_samples:
        return rolled.copy()
    repeats = (target_samples // n) + 2
    tiled = np.tile(rolled, (repeats, 1))
    return tiled[:target_samples].astype(np.float32)
