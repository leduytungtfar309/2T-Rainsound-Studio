"""Loudness normalization, stereo width, and soft limiting utilities."""
import numpy as np


def apply_stereo_width(audio: np.ndarray, width: float = 1.0) -> np.ndarray:
    """Adjusts stereo width using Mid-Side processing."""
    if audio.ndim != 2 or audio.shape[1] != 2 or abs(width - 1.0) < 1e-3:
        return audio
    mid = 0.5 * (audio[:, 0] + audio[:, 1])
    side = 0.5 * (audio[:, 0] - audio[:, 1]) * float(width)
    left = mid + side
    right = mid - side
    return np.column_stack([left, right]).astype(np.float32)


def normalize_and_limit(
    audio: np.ndarray,
    master_gain: float = 0.90,
    normalize_rms: bool = True,
    target_rms_db: float = -18.5,
) -> np.ndarray:
    """Normalizes RMS level for soothing ASMR consistency and applies soft-knee peak limiting."""
    out = audio.astype(np.float32).copy()
    if normalize_rms:
        rms = float(np.sqrt(np.mean(out ** 2)) + 1e-9)
        target_rms = 10.0 ** (target_rms_db / 20.0)
        gain = min(3.5, target_rms / rms)
        out *= gain

    out *= float(master_gain)

    # Soft tanh saturation above 0.85 to guarantee zero digital clipping
    peak = float(np.max(np.abs(out)) + 1e-9)
    if peak > 0.85:
        out = 0.88 * np.tanh(out / 0.88)
    return np.clip(out, -0.98, 0.98).astype(np.float32)
