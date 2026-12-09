"""Motion 16:9 Video Engine — GPU-accelerated ~30s (up to ~100MB+) source probing, fast preview strip, 16:9 thumbnails & zero-reencode loop tile."""
import hashlib
import io
import json
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image

from core.project_model import GlobalSettings, VideoRowConfig
from engines.render.gpu_accelerator import (
    build_hevc_encoder_args,
    build_hw_decode_args,
    normalize_rate_control,
    normalize_video_codec,
    probe_hw_video_decode,
    probe_hw_video_filters,
    resolve_encoder_for_codec,
    resolve_video_tag_args,
)


MOTION_RECOMMENDED_SIZE_MB: float = 100.0
MOTION_LARGE_FILE_WARN_MB: float = 150.0

_META_CACHE: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
_SHARED_TILE_LOCKS_GUARD = threading.Lock()
_SHARED_TILE_LOCKS: Dict[str, threading.Lock] = {}


def _get_shared_tile_lock(key: str) -> threading.Lock:
    with _SHARED_TILE_LOCKS_GUARD:
        lk = _SHARED_TILE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _SHARED_TILE_LOCKS[key] = lk
        return lk


def get_cached_motion_video_metadata(video_path: str) -> Optional[Dict[str, Any]]:
    """Tra cứu nhanh thông số video đã lưu trong bộ nhớ đệm (0.01ms, không gọi ffprobe trên luồng UI)."""
    if not video_path or not str(video_path).strip():
        return None
    p = Path(str(video_path).strip())
    if not p.is_file():
        return None
    try:
        st = p.stat()
        cache_key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
        cached = _META_CACHE.get(cache_key)
        return dict(cached) if cached is not None else None
    except Exception:
        return None


def probe_motion_video_metadata(video_path: str) -> Dict[str, Any]:
    """Đọc nhanh thông số video nguồn từ ổ cứng (độ phân giải, thời lượng, FPS, codec, dung lượng MB) kèm cache theo mtime."""
    empty: Dict[str, Any] = {
        "valid": False,
        "duration_sec": 0.0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "codec_name": "",
        "pix_fmt": "",
        "size_bytes": 0,
        "size_mb": 0.0,
        "bitrate_mbps": 0.0,
        "has_audio": False,
        "error": "",
    }
    if not video_path or not str(video_path).strip():
        empty["error"] = "Chưa chọn video nguồn."
        return empty

    p = Path(str(video_path).strip())
    if not p.is_file():
        empty["error"] = f"Không tìm thấy file: {p}"
        return empty

    try:
        st = p.stat()
        cache_key = (str(p.resolve()), int(st.st_mtime_ns), int(st.st_size))
        if cache_key in _META_CACHE:
            return dict(_META_CACHE[cache_key])
    except Exception:
        cache_key = None
        st = None

    try:
        cmd = [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,pix_fmt",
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
            empty["error"] = res.stderr.strip() or "FFprobe không đọc được file video."
            return empty

        data = json.loads(res.stdout or "{}")
        streams = data.get("streams") or []
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
        if not v_stream:
            empty["error"] = "File không chứa luồng hình ảnh (video stream) hợp lệ."
            return empty

        fps_val = 0.0
        r_fps = str(v_stream.get("r_frame_rate") or "0/1")
        if "/" in r_fps:
            num, den = r_fps.split("/", 1)
            fps_val = round(float(num) / max(1.0, float(den)), 2)
        else:
            fps_val = round(float(r_fps or 0.0), 2)

        dur = float((data.get("format") or {}).get("duration") or 0.0)
        size_b = int(st.st_size) if st is not None else int(p.stat().st_size)
        dur_safe = max(0.1, dur)
        bitrate_mbps = round((size_b * 8.0) / (dur_safe * 1_000_000.0), 2)

        info = {
            "valid": True,
            "duration_sec": round(dur_safe, 2),
            "width": int(v_stream.get("width") or 0),
            "height": int(v_stream.get("height") or 0),
            "fps": fps_val,
            "codec_name": str(v_stream.get("codec_name") or "").lower(),
            "pix_fmt": str(v_stream.get("pix_fmt") or "").lower(),
            "size_bytes": size_b,
            "size_mb": round(size_b / (1024.0 * 1024.0), 1),
            "bitrate_mbps": bitrate_mbps,
            "has_audio": a_stream is not None,
            "error": "",
        }
        if cache_key is not None:
            if len(_META_CACHE) > 64:
                _META_CACHE.clear()
            _META_CACHE[cache_key] = dict(info)
        return info
    except Exception as e:
        empty["error"] = str(e)
        return empty


def build_16x9_scale_filter(width: int, height: int, fit_mode: str = "cover", sharpen_upscale: bool = False) -> str:
    """Trả về chuỗi bộ lọc FFmpeg chuẩn khung 16:9 ('cover' phủ kín không viền đen, 'contain' giữ nguyên tỷ lệ)."""
    w = (max(64, int(width)) // 2) * 2
    h = (max(64, int(height)) // 2) * 2
    sharp_tail = ",unsharp=3:3:0.35:3:3:0.0" if sharpen_upscale else ""
    if str(fit_mode or "cover").strip().lower() == "contain":
        return (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos+accurate_rnd,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1{sharp_tail}"
        )
    return (
        f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos+accurate_rnd,"
        f"crop={w}:{h},setsar=1{sharp_tail}"
    )


def extract_motion_preview_frame(
    video_path: str,
    width: int = 960,
    height: int = 540,
    timestamp_sec: float = 0.0,
    fit_mode: str = "cover",
) -> Optional[Image.Image]:
    """Trích xuất nhanh 1 khung hình 16:9 sắc nét từ video Motion bằng GPU Video Decode (NVDEC/D3D11VA)."""
    if not video_path or not Path(video_path).is_file():
        return None
    vf = build_16x9_scale_filter(width, height, fit_mode)
    hw_dec = build_hw_decode_args("hevc_nvenc")
    seeks = [f"{max(0.0, float(timestamp_sec)):.3f}"]
    if float(timestamp_sec) > 0.05:
        seeks.append("0.000")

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
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                vf,
                "-f",
                "image2pipe",
                "-vcodec",
                "png",
                "-",
            ]
            try:
                res = subprocess.run(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=20,
                    creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
                )
                if res.returncode == 0 and res.stdout:
                    return Image.open(io.BytesIO(res.stdout)).convert("RGBA")
            except Exception:
                continue
    return None


def extract_motion_preview_strip(
    video_path: str,
    width: int = 640,
    height: int = 360,
    fit_mode: str = "cover",
    max_frames: int = 24,
) -> Tuple[List[Image.Image], float]:
    """
    Trích xuất nhanh dải khung hình xem trước (tối đa 24 frame 16:9) chỉ trong 1 lượt chạy FFmpeg GPU Decode
    để phát mượt trong khung mô phỏng 16:9 mà không tốn RAM ngay cả với video nguồn ~100MB+ (tới 500MB).
    """
    meta = probe_motion_video_metadata(video_path)
    if not meta.get("valid"):
        return [], 0.0

    dur = max(0.5, float(meta["duration_sec"]))
    size_mb = float(meta.get("size_mb", 0.0) or 0.0)
    # Với file lớn >= 80MB (~100MB+ bitrate cao), giới hạn cửa sổ quét xem trước tối đa 30s để giải mã GPU siêu nhanh & ít RAM
    scan_dur = min(dur, 30.0 if size_mb >= 80.0 else 45.0)
    sample_count = max(4, min(int(max_frames), int(round(scan_dur * 1.5))))
    sample_fps = max(0.25, min(6.0, sample_count / max(0.5, scan_dur)))
    w = (max(160, int(width)) // 2) * 2
    h = (max(90, int(height)) // 2) * 2
    vf = f"fps={sample_fps:.3f}," + build_16x9_scale_filter(w, h, fit_mode)
    frame_bytes = w * h * 3

    hw_dec = build_hw_decode_args("hevc_nvenc")
    raw_bytes = b""
    for dec_flags in ((hw_dec, []) if hw_dec else ([],)):
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            *dec_flags,
            "-i",
            str(video_path),
            "-t",
            f"{scan_dur:.2f}",
            "-vf",
            vf,
            "-frames:v",
            str(max_frames),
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
                timeout=35,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            if res.returncode == 0 and len(res.stdout) >= frame_bytes:
                raw_bytes = res.stdout
                break
        except Exception:
            continue

    frames: List[Image.Image] = []
    if raw_bytes:
        n_got = min(max_frames, len(raw_bytes) // frame_bytes)
        for i in range(n_got):
            chunk = raw_bytes[i * frame_bytes : (i + 1) * frame_bytes]
            frames.append(Image.frombytes("RGB", (w, h), chunk).convert("RGBA"))
    if not frames:
        single = extract_motion_preview_frame(video_path, w, h, timestamp_sec=0.0, fit_mode=fit_mode)
        if single is not None:
            frames.append(single)
    return frames, dur


def capture_motion_thumbnail(
    row: VideoRowConfig,
    width: int,
    height: int,
    output_path: Path,
) -> Path:
    """Chụp ảnh Thumbnail độ phân giải gốc (1080p / 4K) chuẩn khung 16:9 từ video Motion đang chọn."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    mpath = (getattr(row, "motion_video_path", "") or "").strip()
    fit_mode = getattr(row, "motion_video_fit", "cover") or "cover"
    img = extract_motion_preview_frame(mpath, width=width, height=height, timestamp_sec=0.5, fit_mode=fit_mode)
    if img is None:
        img = Image.new("RGBA", (width, height), (0, 0, 0, 255))
    ext = output_path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        img.convert("RGB").save(output_path, format="JPEG", quality=95)
    else:
        img.convert("RGB").save(output_path, format="PNG")
    return output_path


class MotionVideoGenerator:
    """
    Chuẩn hóa 1 lần video nguồn Motion (~30s, tới ~100MB+) sang mảnh lặp H.265 (motion_tile.mp4) bằng tăng tốc phần cứng GPU:
    - Nếu file nguồn đã chuẩn H.265 + đúng độ phân giải + đúng FPS + yuv420p + bitrate gọn -> stream-copy tức thì (< 0.2s)!
    - Nếu file nguồn dung lượng lớn (~100MB bitrate cao) hoặc khác codec/độ phân giải/FPS -> giải mã NVDEC/D3D11VA + mã hóa GPU H.265
      (NVENC/QSV/AMF) 1 lần duy nhất với trần bitrate tối ưu (4M 1080p / 12M 4K), sau đó TimelineBuilder ghép lặp hàng giờ (1h–10h)
      bằng '-c:v copy' + '-c:a copy' siêu tốc không phình ổ cứng!
    """

    def render_motion_tile_mp4(
        self,
        row: VideoRowConfig,
        settings: GlobalSettings,
        output_tile_mp4: Path,
        target_total_duration_sec: float,
        shared_cache_dir: Optional[Path] = None,
    ) -> Tuple[Path, float]:
        mpath = (getattr(row, "motion_video_path", "") or "").strip()
        if not mpath or not Path(mpath).is_file():
            raise RuntimeError(f"Video nguồn Motion không tồn tại: {mpath}")

        meta = probe_motion_video_metadata(mpath)
        if not meta.get("valid"):
            raise RuntimeError(f"Không thể đọc video nguồn Motion: {meta.get('error', mpath)}")

        output_tile_mp4.parent.mkdir(parents=True, exist_ok=True)
        w, h = settings.width, settings.height
        fps = int(settings.fps)
        src_dur = max(0.5, float(meta["duration_sec"]))
        loop_video = bool(getattr(row, "motion_loop_video", True))
        fit_mode = getattr(row, "motion_video_fit", "cover") or "cover"
        mute_src = bool(getattr(row, "motion_mute_source_audio", True))
        video_codec = normalize_video_codec(getattr(row, "video_codec", "h265"))
        rate_control = normalize_rate_control(getattr(row, "rate_control", "vbr"))
        video_bitrate_kbps = max(300, min(50000, int(getattr(row, "video_bitrate_kbps", 3500) or 3500)))

        # Cache dùng chung theo lô (Batch Shared Tile Cache):
        # Nếu nhiều dòng trong cùng 1 lô dùng chung file nguồn ~100MB với cùng độ phân giải/FPS/Fit/Codec/CBR -> chỉ GPU encode ĐÚNG 1 LẦN!
        if shared_cache_dir is not None and loop_video and target_total_duration_sec >= src_dur:
            src_stat = Path(mpath).stat()
            rc_sig = f"cbr{video_bitrate_kbps}" if rate_control == "cbr" else f"crf{settings.crf}"
            cache_sig = (
                f"{Path(mpath).resolve()}|{src_stat.st_size}|{src_stat.st_mtime_ns}|"
                f"{w}x{h}|{fps}|{fit_mode}|{video_codec}|{rc_sig}"
            )
            cache_hash = hashlib.sha1(cache_sig.encode("utf-8", errors="ignore")).hexdigest()[:16]
            shared_cache_dir.mkdir(parents=True, exist_ok=True)
            cached_tile = shared_cache_dir / f"motion_shared_{cache_hash}.mp4"
            lock = _get_shared_tile_lock(cache_hash)
            with lock:
                if cached_tile.is_file() and cached_tile.stat().st_size > 1024:
                    t_meta = probe_motion_video_metadata(str(cached_tile))
                    return cached_tile, float(t_meta.get("duration_sec") or src_dur)
                tile_p, tile_d = self._build_single_tile(
                    mpath=mpath,
                    meta=meta,
                    settings=settings,
                    output_tile_mp4=cached_tile,
                    target_total_duration_sec=target_total_duration_sec,
                    loop_video=loop_video,
                    fit_mode=fit_mode,
                    mute_src=mute_src,
                    video_codec=video_codec,
                    rate_control=rate_control,
                    video_bitrate_kbps=video_bitrate_kbps,
                )
                return tile_p, tile_d

        return self._build_single_tile(
            mpath=mpath,
            meta=meta,
            settings=settings,
            output_tile_mp4=output_tile_mp4,
            target_total_duration_sec=target_total_duration_sec,
            loop_video=loop_video,
            fit_mode=fit_mode,
            mute_src=mute_src,
            video_codec=video_codec,
            rate_control=rate_control,
            video_bitrate_kbps=video_bitrate_kbps,
        )

    def _build_single_tile(
        self,
        mpath: str,
        meta: Dict[str, Any],
        settings: GlobalSettings,
        output_tile_mp4: Path,
        target_total_duration_sec: float,
        loop_video: bool,
        fit_mode: str,
        mute_src: bool,
        video_codec: str = "h265",
        rate_control: str = "vbr",
        video_bitrate_kbps: int = 3500,
    ) -> Tuple[Path, float]:
        w, h = settings.width, settings.height
        fps = int(settings.fps)
        src_dur = max(0.5, float(meta["duration_sec"]))
        codec = normalize_video_codec(video_codec)
        rc_mode = normalize_rate_control(rate_control)
        tag_args = resolve_video_tag_args(codec)
        expected_src_codecs = ("hevc", "h265") if codec == "h265" else ("h264", "avc", "avc1")

        # Fast-Path Stream Copy: chỉ copy trực tiếp khi nguồn đã khớp chuẩn Codec (H.265/H.264) + độ phân giải/FPS + VBR gọn
        # (khi bật CBR sẽ mã hóa GPU 1 lần để khóa đúng bitrate cố định)
        src_bitrate_mbps = float(meta.get("bitrate_mbps") or 0.0)
        if src_bitrate_mbps <= 0.0 and meta.get("size_bytes", 0) > 0:
            src_bitrate_mbps = (float(meta["size_bytes"]) * 8.0) / (max(0.5, src_dur) * 1_000_000.0)
        fast_copy_max_mbps = 18.0 if w >= 3000 else (10.5 if w >= 2400 else 6.0)
        can_fast_copy = (
            loop_video
            and rc_mode != "cbr"
            and meta["codec_name"] in expected_src_codecs
            and meta["width"] == w
            and meta["height"] == h
            and abs(meta["fps"] - float(fps)) <= 0.15
            and meta["pix_fmt"] in ("yuv420p", "nv12")
            and src_bitrate_mbps <= fast_copy_max_mbps
            and src_dur <= max(120.0, target_total_duration_sec + 1.0)
        )
        if can_fast_copy:
            cmd_copy = [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-v",
                "error",
                "-i",
                str(Path(mpath).resolve()),
                "-map",
                "0:v:0",
                "-c:v",
                "copy",
                *tag_args,
            ]
            if mute_src:
                cmd_copy.append("-an")
            if target_total_duration_sec < src_dur:
                cmd_copy += ["-t", f"{target_total_duration_sec:.3f}"]
            cmd_copy.append(str(output_tile_mp4))
            res_copy = subprocess.run(
                cmd_copy,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            if res_copy.returncode == 0 and output_tile_mp4.is_file() and output_tile_mp4.stat().st_size > 1024:
                tile_meta = probe_motion_video_metadata(str(output_tile_mp4))
                actual_dur = float(tile_meta.get("duration_sec") or min(src_dur, target_total_duration_sec))
                return output_tile_mp4, actual_dur

        # === TỐI ƯU TĂNG TỐC PHẦN CỨNG GPU ZERO-COPY CHO MOTION 1080p / 2K QHD / 4K UHD ===
        src_w = max(1, int(meta.get("width") or w))
        src_h = max(1, int(meta.get("height") or h))
        need_scale = (src_w != w or src_h != h)
        is_upscale = (w > src_w or h > src_h)
        need_fps = abs(float(meta.get("fps") or fps) - float(fps)) > 0.15
        tile_target_dur = min(src_dur, target_total_duration_sec) if loop_video else target_total_duration_sec
        need_tpad = (not loop_video) and (target_total_duration_sec > src_dur + 0.1)
        same_aspect = abs((src_w / float(src_h)) - (w / float(h))) <= 0.03

        resolved_enc = resolve_encoder_for_codec(settings.encoder, codec)
        gpu_idx = getattr(settings, "gpu_device_index", -1)
        hw_dec_caps = probe_hw_video_decode()
        hw_flt_caps = probe_hw_video_filters()

        def _append_vbr_caps(base_args: List[str]) -> List[str]:
            if rc_mode != "cbr" and resolved_enc in (
                "hevc_nvenc", "h264_nvenc", "hevc_qsv", "h264_qsv", "hevc_amf", "h264_amf"
            ):
                if w >= 3000:
                    max_br, buf_sz = "18M", "36M"
                elif w >= 2400:
                    max_br, buf_sz = "10M", "20M"
                else:
                    max_br, buf_sz = "5M", "10M"
                return list(base_args) + ["-maxrate", max_br, "-bufsize", buf_sz]
            return list(base_args)

        # Xây dựng danh sách phương án thực thi theo thứ tự: Zero-Copy 100% VRAM -> HW Decode + CPU Lanczos -> Pure Software Decode + GPU Encode
        attempts: List[Tuple[List[str], Optional[str], List[str]]] = []

        # Phương án 1 (NHANH NHẤT - 0% tải CPU): Zero-Copy NVIDIA CUDA (NVDEC -> scale_cuda Lanczos -> NVENC)
        if (
            resolved_enc in ("hevc_nvenc", "h264_nvenc")
            and hw_dec_caps.get("cuda")
            and same_aspect
            and not need_tpad
            and not need_fps
            and ((not need_scale) or hw_flt_caps.get("scale_cuda"))
        ):
            cuda_dec = ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
            if int(gpu_idx) >= 0:
                cuda_dec += ["-hwaccel_device", str(int(gpu_idx))]
            cuda_vf = f"scale_cuda={w}:{h}:interp_algo=lanczos:format=nv12" if need_scale else None
            cuda_enc = _append_vbr_caps(
                build_hevc_encoder_args(
                    encoder=settings.encoder,
                    fps=fps,
                    crf=settings.crf,
                    encoder_preset=settings.encoder_preset,
                    gpu_device_index=gpu_idx,
                    video_codec=codec,
                    rate_control=rc_mode,
                    video_bitrate_kbps=video_bitrate_kbps,
                    target_width=w,
                    hw_surface_input=True,
                )
            )
            attempts.append((cuda_dec, cuda_vf, cuda_enc))

        # Phương án 1B (NHANH NHẤT CHO INTEL QSV): Zero-Copy QSV (QSV Decode -> vpp_qsv tăng nét phần cứng -> QSV Encode)
        if (
            resolved_enc in ("hevc_qsv", "h264_qsv")
            and hw_dec_caps.get("qsv")
            and same_aspect
            and not need_tpad
            and not need_fps
            and ((not need_scale) or hw_flt_caps.get("vpp_qsv") or hw_flt_caps.get("scale_qsv"))
        ):
            qsv_dec = ["-hwaccel", "qsv", "-hwaccel_output_format", "qsv"]
            if need_scale:
                if hw_flt_caps.get("vpp_qsv"):
                    # Phần cứng Intel VPP tăng nhẹ chi tiết (detail=16) khi upscale 2K/4K sắc nét hơn
                    qsv_vf = f"vpp_qsv=w={w}:h={h}:detail={16 if is_upscale else 0}"
                else:
                    qsv_vf = f"scale_qsv={w}:{h}"
            else:
                qsv_vf = None
            qsv_enc = _append_vbr_caps(
                build_hevc_encoder_args(
                    encoder=settings.encoder,
                    fps=fps,
                    crf=settings.crf,
                    encoder_preset=settings.encoder_preset,
                    gpu_device_index=gpu_idx,
                    video_codec=codec,
                    rate_control=rc_mode,
                    video_bitrate_kbps=video_bitrate_kbps,
                    target_width=w,
                    hw_surface_input=True,
                )
            )
            attempts.append((qsv_dec, qsv_vf, qsv_enc))

        # Phương án 2 & 3 (Dự phòng đa năng hỗ trợ mọi tỷ lệ khung / 10-bit / FPS lẻ / tpad):
        vf_parts: List[str] = []
        if need_scale:
            vf_parts.append(build_16x9_scale_filter(w, h, fit_mode, sharpen_upscale=is_upscale))
        else:
            vf_parts.append("setsar=1")
        if need_fps:
            vf_parts.append(f"fps={fps}")
        if need_tpad:
            pad_sec = max(0.0, target_total_duration_sec - src_dur)
            vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_sec:.3f}")
        cpu_vf_chain = ",".join(vf_parts)

        std_enc_args = _append_vbr_caps(
            build_hevc_encoder_args(
                encoder=settings.encoder,
                fps=fps,
                crf=settings.crf,
                encoder_preset=settings.encoder_preset,
                gpu_device_index=gpu_idx,
                video_codec=codec,
                rate_control=rc_mode,
                video_bitrate_kbps=video_bitrate_kbps,
                target_width=w,
                hw_surface_input=False,
            )
        )
        hw_dec = build_hw_decode_args(settings.encoder, gpu_device_index=gpu_idx)
        if hw_dec:
            attempts.append((hw_dec, cpu_vf_chain, std_enc_args))
        attempts.append(([], cpu_vf_chain, std_enc_args))

        last_err = ""
        for dec_flags, vf_opt, enc_opt in attempts:
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-threads",
                "0",
                "-v",
                "error",
                *dec_flags,
                "-i",
                str(Path(mpath).resolve()),
                "-map",
                "0:v:0",
            ]
            if vf_opt:
                cmd += ["-vf", vf_opt]
            cmd.append("-an")
            if (not loop_video) or target_total_duration_sec < src_dur:
                cmd += ["-t", f"{tile_target_dur:.3f}"]
            cmd += enc_opt + [str(output_tile_mp4)]

            res = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            if res.returncode == 0 and output_tile_mp4.is_file() and output_tile_mp4.stat().st_size > 1024:
                tile_meta = probe_motion_video_metadata(str(output_tile_mp4))
                actual_dur = float(tile_meta.get("duration_sec") or tile_target_dur)
                return output_tile_mp4, actual_dur
            last_err = res.stderr.strip()

        raise RuntimeError(f"Motion tile GPU render failed: {last_err}")
