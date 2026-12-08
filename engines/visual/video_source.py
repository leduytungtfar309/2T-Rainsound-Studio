"""Utilities for validating, probing, and extracting synced blurred bottom-strip frames from intro video files."""
import io
import json
import subprocess
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageEnhance, ImageFilter


INTRO_STRIP_WIDTH_RATIO: float = 0.68
INTRO_STRIP_HEIGHT_RATIO: float = 0.16
INTRO_STRIP_Y_RATIO: float = 0.81

INTRO_VIDEO_FIT_OPTIONS = ("crop", "crop_bottom", "contain")
INTRO_VIDEO_BLUR_MIN: float = 0.0
INTRO_VIDEO_BLUR_MAX: float = 60.0
INTRO_VIDEO_OPACITY_MIN: float = 0.05
INTRO_VIDEO_OPACITY_MAX: float = 1.00

_META_LOCK = threading.Lock()
_INTRO_META_CACHE: Dict[Tuple[str, int, int], Dict[str, Any]] = {}

_PREVIEW_LOCK = threading.Lock()
_PREVIEW_FRAME_CACHE: "OrderedDict[tuple, Image.Image]" = OrderedDict()
_PREVIEW_FRAME_CACHE_MAX = 24


def compute_intro_video_strip_rect(width: int, height: int) -> Tuple[int, int, int, int]:
    """
    Returns exact (x, y, strip_w, strip_h) for the bottom blurred intro video strip.
    Shared identically across GUI Preview, Placeholder, Thumbnail, and FFmpeg Export.
    """
    w = max(16, int(width))
    h = max(16, int(height))
    strip_w = max(2, (int(w * INTRO_STRIP_WIDTH_RATIO) // 2) * 2)
    strip_h = max(2, (int(h * INTRO_STRIP_HEIGHT_RATIO) // 2) * 2)
    strip_x = max(0, (w - strip_w) // 2)
    strip_y = max(0, min(h - strip_h, int(h * INTRO_STRIP_Y_RATIO)))
    return strip_x, strip_y, strip_w, strip_h


def normalize_intro_video_params(
    fit_mode: str = "crop",
    blur_radius: float = 18.0,
    opacity: float = 0.35,
    canvas_height: int = 1080,
) -> Tuple[str, float, float]:
    """
    Normalizes intro video fit mode, resolution-scaled blur sigma, and opacity.
    Blur radius is defined in 1080p pixels and scaled proportionally to `canvas_height / 1080.0`
    so Preview (540p), 1080p export, and 4K export look visually identical.
    """
    fit = str(fit_mode or "crop").strip().lower()
    if fit not in INTRO_VIDEO_FIT_OPTIONS:
        fit = "crop"
    try:
        base_blur = float(blur_radius)
    except Exception:
        base_blur = 18.0
    base_blur = max(INTRO_VIDEO_BLUR_MIN, min(INTRO_VIDEO_BLUR_MAX, base_blur))
    scale = max(0.1, float(canvas_height) / 1080.0)
    scaled_blur = round(base_blur * scale, 2) if base_blur >= 0.25 else 0.0

    try:
        op = float(opacity)
    except Exception:
        op = 0.35
    op = round(max(INTRO_VIDEO_OPACITY_MIN, min(INTRO_VIDEO_OPACITY_MAX, op)), 3)
    return fit, scaled_blur, op


def build_intro_video_strip_filter(
    strip_w: int,
    strip_h: int,
    blur_sigma: float = 18.0,
    opacity: float = 0.35,
    fit_mode: str = "crop",
    fps: Optional[float] = None,
) -> str:
    """
    Canonical FFmpeg video filter chain for the blurred bottom intro strip.
    Used identically by BOTH Preview frame extraction and Final MP4 Export so colors,
    brightness, blur strength, and crop/contain framing match 100%.
    """
    sw = max(2, (int(strip_w) // 2) * 2)
    sh = max(2, (int(strip_h) // 2) * 2)
    fit = str(fit_mode or "crop").strip().lower()
    if fit not in INTRO_VIDEO_FIT_OPTIONS:
        fit = "crop"
    sigma = max(0.0, float(blur_sigma))
    op = max(INTRO_VIDEO_OPACITY_MIN, min(INTRO_VIDEO_OPACITY_MAX, float(opacity)))

    parts: List[str] = ["setpts=PTS-STARTPTS"]
    if fps is not None and float(fps) > 0.0:
        parts.append(f"fps={float(fps):.3f}")

    if fit == "contain":
        parts.append(f"scale={sw}:{sh}:force_original_aspect_ratio=decrease:flags=lanczos")
        parts.append(f"pad={sw}:{sh}:(ow-iw)/2:(oh-ih)/2:black")
    elif fit == "crop_bottom":
        parts.append(f"scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=lanczos")
        parts.append(f"crop={sw}:{sh}:(iw-ow)/2:ih-oh")
    else:
        parts.append(f"scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=lanczos")
        parts.append(f"crop={sw}:{sh}")

    parts.append("setsar=1")
    parts.append("format=rgb24")
    if sigma >= 0.3:
        parts.append(f"gblur=sigma={sigma:.2f}")
    if op < 0.995:
        parts.append(f"colorlevels=romax={op:.3f}:gomax={op:.3f}:bomax={op:.3f}")
    return ",".join(parts)


def get_cached_intro_video_metadata(video_path: str) -> Optional[Dict[str, Any]]:
    """Fast O(1) cache lookup for intro video metadata without spawning ffprobe on the UI thread."""
    if not video_path or not str(video_path).strip():
        return None
    p = Path(str(video_path).strip())
    if not p.is_file():
        return None
    try:
        st = p.stat()
        key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
        with _META_LOCK:
            cached = _INTRO_META_CACHE.get(key)
            return dict(cached) if cached is not None else None
    except Exception:
        return None


def probe_intro_video_metadata(video_path: str) -> Dict[str, Any]:
    """Probes duration, dimensions, fps, codec, and size of an intro bottom video with mtime caching."""
    empty: Dict[str, Any] = {
        "valid": False,
        "duration_sec": 0.0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "codec_name": "",
        "size_mb": 0.0,
        "error": "",
    }
    if not video_path or not str(video_path).strip():
        empty["error"] = "Chưa chọn video mờ đáy."
        return empty
    p = Path(str(video_path).strip())
    if not p.is_file():
        empty["error"] = f"Không tìm thấy file: {p.name}"
        return empty

    cache_key: Optional[Tuple[str, int, int]] = None
    st = None
    try:
        st = p.stat()
        cache_key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
        with _META_LOCK:
            if cache_key in _INTRO_META_CACHE:
                return dict(_INTRO_META_CACHE[cache_key])
    except Exception:
        cache_key = None

    try:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "format=duration:stream=codec_name,width,height,r_frame_rate,duration",
            "-of",
            "json",
            str(p),
        ]
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )
        if res.returncode != 0:
            empty["error"] = f"FFprobe could not read video stream: {res.stderr.strip()}"
            return empty
        data = json.loads(res.stdout or "{}")
        streams = data.get("streams") or []
        if not streams:
            empty["error"] = f"File contains no valid video stream: {video_path}"
            return empty
        vs = streams[0]
        r_fps = str(vs.get("r_frame_rate") or "0/1")
        if "/" in r_fps:
            num, den = r_fps.split("/", 1)
            fps_val = round(float(num) / max(1.0, float(den)), 2)
        else:
            fps_val = round(float(r_fps or 0.0), 2)

        raw_dur = (data.get("format") or {}).get("duration") or vs.get("duration") or 0.0
        try:
            dur_val = max(0.1, float(raw_dur))
        except Exception:
            dur_val = 1.0
        size_b = int(st.st_size) if st is not None else int(p.stat().st_size)
        info = {
            "valid": True,
            "duration_sec": round(dur_val, 2),
            "width": int(vs.get("width") or 0),
            "height": int(vs.get("height") or 0),
            "fps": fps_val,
            "codec_name": str(vs.get("codec_name") or "").lower(),
            "size_mb": round(size_b / (1024.0 * 1024.0), 1),
            "error": "",
        }
        if cache_key is not None:
            with _META_LOCK:
                if len(_INTRO_META_CACHE) > 64:
                    _INTRO_META_CACHE.clear()
                _INTRO_META_CACHE[cache_key] = dict(info)
        return info
    except Exception as e:
        empty["error"] = f"Error probing intro video: {e}"
        return empty


def validate_video_file(video_path: str) -> Tuple[bool, str]:
    """Checks if a local video file exists and can be decoded by FFprobe/FFmpeg."""
    if not video_path or not video_path.strip():
        return True, "No intro video specified (optional)."
    p = Path(video_path.strip())
    if not p.exists() or not p.is_file():
        return False, f"Intro video file does not exist: {video_path}"
    meta = probe_intro_video_metadata(str(p))
    if not meta.get("valid"):
        return False, str(meta.get("error") or f"Invalid video file: {video_path}")
    return True, "Valid video source."


def _fallback_pil_strip(
    frame: Image.Image,
    target_width: int,
    strip_height: int,
    blur_radius: float,
    opacity: float,
    fit_mode: str,
) -> Image.Image:
    """PIL fallback matching build_intro_video_strip_filter if FFmpeg raw filter fails."""
    fw, fh = frame.size
    fit = str(fit_mode or "crop").strip().lower()
    if fit == "contain":
        scale = min(target_width / max(1, fw), strip_height / max(1, fh))
        nw, nh = max(1, int(fw * scale)), max(1, int(fh * scale))
        resized = frame.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (target_width, strip_height), (0, 0, 0, 255))
        canvas.paste(resized, ((target_width - nw) // 2, (strip_height - nh) // 2))
        strip = canvas
    else:
        scale = max(target_width / max(1, fw), strip_height / max(1, fh))
        nw, nh = max(1, int(fw * scale)), max(1, int(fh * scale))
        resized = frame.resize((nw, nh), Image.Resampling.LANCZOS)
        left = (nw - target_width) // 2
        top = (nh - strip_height) if fit == "crop_bottom" else (nh - strip_height) // 2
        strip = resized.crop((left, top, left + target_width, top + strip_height))

    strip_rgb = strip.convert("RGB")
    if blur_radius >= 0.3:
        strip_rgb = strip_rgb.filter(ImageFilter.GaussianBlur(radius=float(blur_radius)))
    op = max(INTRO_VIDEO_OPACITY_MIN, min(INTRO_VIDEO_OPACITY_MAX, float(opacity)))
    if op < 0.995:
        strip_rgb = ImageEnhance.Brightness(strip_rgb).enhance(op)
    return strip_rgb.convert("RGBA")


def extract_blurred_video_strip_preview(
    video_path: str,
    target_width: int,
    strip_height: int,
    blur_radius: float = 18.0,
    opacity: float = 0.35,
    fit_mode: str = "crop",
    timestamp_sec: float = 0.0,
) -> Optional[Image.Image]:
    """
    Extracts a single blurred & dimmed bottom-strip frame from `video_path` using the exact
    same FFmpeg filter chain as Final Export (`build_intro_video_strip_filter`), with GPU
    Video Decode + CPU fallback and an in-memory LRU cache.
    """
    if not video_path or not Path(video_path).is_file():
        return None
    tw = max(2, int(target_width))
    th = max(2, int(strip_height))
    sw = (tw // 2) * 2
    sh = (th // 2) * 2
    fit = str(fit_mode or "crop").strip().lower()
    if fit not in INTRO_VIDEO_FIT_OPTIONS:
        fit = "crop"
    sigma = max(0.0, float(blur_radius))
    op = max(INTRO_VIDEO_OPACITY_MIN, min(INTRO_VIDEO_OPACITY_MAX, float(opacity)))
    ts = max(0.0, float(timestamp_sec))

    p = Path(video_path)
    cache_key = None
    try:
        st = p.stat()
        cache_key = (
            str(p.resolve()),
            int(st.st_mtime_ns),
            int(st.st_size),
            tw,
            th,
            round(sigma, 2),
            round(op, 3),
            fit,
            round(ts, 2),
        )
        with _PREVIEW_LOCK:
            hit = _PREVIEW_FRAME_CACHE.get(cache_key)
            if hit is not None:
                _PREVIEW_FRAME_CACHE.move_to_end(cache_key)
                return hit.copy()
    except Exception:
        cache_key = None

    try:
        from engines.render.gpu_accelerator import build_hw_decode_args

        hw_dec = build_hw_decode_args("hevc_nvenc")
        vf = build_intro_video_strip_filter(
            strip_w=sw,
            strip_h=sh,
            blur_sigma=sigma,
            opacity=op,
            fit_mode=fit,
            fps=None,
        )
        frame_bytes = sw * sh * 3
        seeks = [f"{ts:.3f}"]
        if ts > 0.05:
            seeks.append("0.000")

        img: Optional[Image.Image] = None
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        for seek_ts in seeks:
            for dec_flags in ((hw_dec, []) if hw_dec else ([],)):
                cmd = [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    *dec_flags,
                    "-ss",
                    seek_ts,
                    "-i",
                    str(p),
                    "-frames:v",
                    "1",
                    "-vf",
                    vf,
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-",
                ]
                res = subprocess.run(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=20,
                    creationflags=flags,
                )
                if res.returncode == 0 and len(res.stdout) >= frame_bytes:
                    img = Image.frombytes("RGB", (sw, sh), res.stdout[:frame_bytes]).convert("RGBA")
                    if (sw, sh) != (tw, th):
                        img = img.resize((tw, th), Image.Resampling.BILINEAR)
                    break
            if img is not None:
                break

        # Fallback: decode raw frame as PNG and blur via PIL if filter chain failed
        if img is None:
            for seek_ts in seeks:
                cmd = [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-ss",
                    seek_ts,
                    "-i",
                    str(p),
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "-",
                ]
                res = subprocess.run(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=20,
                    creationflags=flags,
                )
                if res.returncode == 0 and res.stdout:
                    raw_frame = Image.open(io.BytesIO(res.stdout)).convert("RGBA")
                    img = _fallback_pil_strip(raw_frame, tw, th, sigma, op, fit)
                    break

        if img is not None and cache_key is not None:
            with _PREVIEW_LOCK:
                _PREVIEW_FRAME_CACHE[cache_key] = img.copy()
                _PREVIEW_FRAME_CACHE.move_to_end(cache_key)
                while len(_PREVIEW_FRAME_CACHE) > _PREVIEW_FRAME_CACHE_MAX:
                    _PREVIEW_FRAME_CACHE.popitem(last=False)
        return img
    except Exception:
        return None


def extract_blurred_video_strip_frames(
    video_path: str,
    target_width: int,
    strip_height: int,
    blur_radius: float = 18.0,
    opacity: float = 0.35,
    fit_mode: str = "crop",
    max_frames: int = 60,
    max_duration_sec: float = 15.0,
) -> Tuple[List[Image.Image], float]:
    """
    Extracts an animated sequence of blurred & dimmed bottom-strip frames in ONE fast GPU-decoded
    FFmpeg pass using the EXACT same filter chain as Final Export (`build_intro_video_strip_filter`).

    Returns `(frames, effective_clip_duration_sec)` where `frames[i]` corresponds linearly to
    `t in [0, effective_clip_duration_sec)` so live preview playback loops identically to `-stream_loop -1`.
    """
    meta = probe_intro_video_metadata(video_path)
    if not meta.get("valid"):
        return [], 0.0

    src_dur = max(0.25, float(meta.get("duration_sec") or 1.0))
    scan_dur = min(src_dur, max(1.0, float(max_duration_sec)))
    # Choose sample FPS so smooth motion (up to 12 fps) fits within max_frames budget (~10-14 MB RAM)
    target_fps = min(12.0, max(2.0, float(max_frames) / max(0.25, scan_dur)))
    if meta.get("fps", 0.0) > 0.5:
        target_fps = min(target_fps, float(meta["fps"]))

    sw = max(2, (int(target_width) // 2) * 2)
    sh = max(2, (int(strip_height) // 2) * 2)
    vf = build_intro_video_strip_filter(
        strip_w=sw,
        strip_h=sh,
        blur_sigma=blur_radius,
        opacity=opacity,
        fit_mode=fit_mode,
        fps=target_fps,
    )
    frame_bytes = sw * sh * 3

    from engines.render.gpu_accelerator import build_hw_decode_args

    hw_dec = build_hw_decode_args("hevc_nvenc")
    flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
    raw_bytes = b""
    for dec_flags in ((hw_dec, []) if hw_dec else ([],)):
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            *dec_flags,
            "-i",
            str(Path(video_path)),
            "-t",
            f"{scan_dur:.3f}",
            "-vf",
            vf,
            "-frames:v",
            str(max(1, int(max_frames))),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
        try:
            res = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=30,
                creationflags=flags,
            )
            if res.returncode == 0 and len(res.stdout) >= frame_bytes:
                raw_bytes = res.stdout
                break
        except Exception:
            continue

    frames: List[Image.Image] = []
    if raw_bytes:
        n_got = min(max(1, int(max_frames)), len(raw_bytes) // frame_bytes)
        for i in range(n_got):
            chunk = raw_bytes[i * frame_bytes : (i + 1) * frame_bytes]
            frames.append(Image.frombytes("RGB", (sw, sh), chunk).convert("RGBA"))

    if not frames:
        single = extract_blurred_video_strip_preview(
            video_path=video_path,
            target_width=sw,
            strip_height=sh,
            blur_radius=blur_radius,
            opacity=opacity,
            fit_mode=fit_mode,
            timestamp_sec=0.0,
        )
        if single is not None:
            frames.append(single)

    return frames, scan_dur


def capture_video_first_frame(
    video_path: Path, output_image_path: Path, timestamp_sec: float = 0.0
) -> Path:
    """Extracts the first visible frame from a rendered video into a PNG/JPG thumbnail (with GPU Video Decode)."""
    output_image_path.parent.mkdir(parents=True, exist_ok=True)
    from engines.render.gpu_accelerator import build_hw_decode_args

    hw_dec = build_hw_decode_args("hevc_nvenc")
    last_err = ""
    for dec_flags in (hw_dec, []) if hw_dec else ([],):
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-v",
            "error",
            *dec_flags,
            "-ss",
            f"{max(0.0, float(timestamp_sec)):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            str(output_image_path),
        ]
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=25,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )
        if res.returncode == 0 and output_image_path.exists():
            return output_image_path
        last_err = res.stderr.strip()
    raise RuntimeError(f"Không thể capture khung hình đầu từ video: {last_err}")
