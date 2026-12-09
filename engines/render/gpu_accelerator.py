"""Tăng tốc phần cứng NVIDIA GeForce GPU & khởi chạy bất đồng bộ siêu tốc cho Auto Rain ASMR Studio."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmapCache, QSurfaceFormat
from PySide6.QtWidgets import QApplication

from core.runtime_paths import get_machine_fingerprint
from engines.render.encoder_detection import EncoderDetector

_CACHE_TTL_SECONDS = 24 * 3600


def get_gl_msaa_format(samples: int = 2) -> QSurfaceFormat:
    """Tạo định dạng OpenGL 3D phần cứng chuẩn MSAA 2x + Alpha 8-bit + DoubleBuffer + VSync cho GPU NVIDIA GeForce."""
    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)
    fmt.setSwapInterval(1)  # VSync mượt không xé hình
    fmt.setAlphaBufferSize(8)
    fmt.setSamples(max(0, int(samples)))  # MSAA 2x cân bằng sắc nét & hiệu năng 120Hz
    return fmt


def configure_nvidia_gpu_environment() -> Dict[str, Any]:
    """
    Cấu hình ưu tiên kết xuất phần cứng trên GPU NVIDIA GeForce (Optimus / Desktop OpenGL / D3D11 RHI + VSync + MSAA 2x)
    trước khi khởi tạo QApplication để kích hoạt 3D Engine & Video Decode phần cứng mượt mà.
    Tự động bỏ qua OpenGL khi chạy test headless (offscreen).
    """
    is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen"
    result: Dict[str, Any] = {
        "offscreen": is_offscreen,
        "gpu_accelerated": False,
        "msaa_samples": 2,
        "backend": "software" if is_offscreen else "d3d11+opengl-msaa2x",
    }

    # Ưu tiên GPU rời hiệu năng cao cho Direct3D11 / OpenGL 3D Compositor (không khóa CUDA_VISIBLE_DEVICES để dùng toàn bộ GPU trên máy đa GPU)
    os.environ.setdefault("__NV_PRIME_RENDER_OFFLOAD", "1")
    os.environ.setdefault("__GLX_VENDOR_LIBRARY_NAME", "nvidia")
    os.environ.setdefault("DXGI_GPU_PREFERENCE", "HIGH_PERFORMANCE")
    os.environ.setdefault("QSG_RHI_PREFER_SOFTWARE_RENDERER", "0")

    if is_offscreen:
        return result

    if sys.platform == "win32":
        os.environ.setdefault("QT_OPENGL", "desktop")
        os.environ.setdefault("QSG_RHI_BACKEND", "d3d11")
        os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
        os.environ.setdefault("SHIM_MCCOMPAT", "0x800000001")

    try:
        if QApplication.instance() is None:
            fmt = get_gl_msaa_format(samples=2)
            QSurfaceFormat.setDefaultFormat(fmt)

            QApplication.setHighDpiScaleFactorRoundingPolicy(
                Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
            )
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseDesktopOpenGL, True)
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
        result["gpu_accelerated"] = True
    except Exception:
        pass

    return result


def configure_qt_gpu_compositor(app: Optional[QApplication] = None) -> None:
    """Tăng bộ nhớ đệm texture/pixmap (128MB) để thao tác cuộn, zoom và hoạt ảnh kính lỏng không bị khựng."""
    try:
        QPixmapCache.setCacheLimit(131072)  # 128 MB cache mượt mà cho Icon, khung 16:9 & sóng Tahoe
    except Exception:
        pass


def _shorten_gpu_name(raw_name: str) -> str:
    """Rút gọn tên GPU (NVIDIA / Intel / AMD) để hiển thị gọn gàng trên thanh Header."""
    name = (raw_name or "").strip()
    if not name:
        return ""
    m = re.search(r"\b((?:RTX|GTX|QUADRO|TITAN|MX)\s*\d+\w*(?:\s*(?:Ti|SUPER))?)", name, flags=re.IGNORECASE)
    if m:
        return m.group(1).upper().replace("  ", " ").strip()
    m_intel = re.search(r"\b((?:UHD|Iris\s*Xe|Arc)\s*(?:Graphics\s*)?\d*\w*)", name, flags=re.IGNORECASE)
    if m_intel:
        return re.sub(r"(?i)Graphics\s*", "", m_intel.group(1)).strip()
    m_amd = re.search(r"\b(RX\s*\d+\w*|Radeon\s+\w+)", name, flags=re.IGNORECASE)
    if m_amd:
        return m_amd.group(1).strip()
    cleaned = re.sub(r"(?i)^(?:NVIDIA\s+GeForce|Intel\(R\)|AMD\s+Radeon)\s+", "", name).strip()
    return cleaned[:16]


def detect_all_system_gpus() -> List[Dict[str, Any]]:
    """Liệt kê toàn bộ các GPU trên máy theo thứ tự Windows (GPU 0, GPU 1, ...)."""
    gpus: List[Dict[str, Any]] = []
    if sys.platform != "win32":
        return gpus
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        res = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join '|'",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout.strip():
            names = [n.strip() for n in res.stdout.strip().split("|") if n.strip()]
            for idx, n in enumerate(names):
                low = n.lower()
                vendor = "nvidia" if "nvidia" in low else ("intel" if "intel" in low else ("amd" if ("amd" in low or "radeon" in low) else "other"))
                gpus.append(
                    {
                        "index": idx,
                        "name": n,
                        "short_name": _shorten_gpu_name(n),
                        "vendor": vendor,
                    }
                )
    except Exception:
        pass
    return gpus


def normalize_video_codec(video_codec: str = "h265") -> str:
    vc = str(video_codec or "h265").strip().lower().replace(".", "")
    return "h264" if vc in ("h264", "avc", "avc1", "x264") else "h265"


def normalize_rate_control(rate_control: str = "vbr") -> str:
    rc = str(rate_control or "vbr").strip().lower()
    return "cbr" if rc == "cbr" else "vbr"


def resolve_video_tag_args(video_codec: str = "h265") -> List[str]:
    """Trả về cờ '-tag:v hvc1' cho H.265 (HEVC) để tương thích hoàn hảo Apple/Windows/YouTube; bỏ trống với H.264."""
    return ["-tag:v", "hvc1"] if normalize_video_codec(video_codec) == "h265" else []


def resolve_encoder_for_codec(encoder: str, video_codec: str = "h265") -> str:
    """Ánh xạ bộ mã hóa phần cứng/CPU theo chuẩn video đích (H.265 hoặc H.264)."""
    enc = (encoder or "libx265").strip().lower()
    codec = normalize_video_codec(video_codec)
    if codec == "h264":
        if enc in ("hevc_nvenc", "h264_nvenc"):
            return "h264_nvenc"
        if enc in ("hevc_qsv", "h264_qsv"):
            return "h264_qsv"
        if enc in ("hevc_amf", "h264_amf"):
            return "h264_amf"
        return "libx264"
    if enc in ("hevc_nvenc", "h264_nvenc"):
        return "hevc_nvenc"
    if enc in ("hevc_qsv", "h264_qsv"):
        return "hevc_qsv"
    if enc in ("hevc_amf", "h264_amf"):
        return "hevc_amf"
    return "libx265"


def build_hevc_encoder_args(
    encoder: str,
    fps: int,
    crf: int = 24,
    encoder_preset: str = "",
    gpu_device_index: int = -1,
    video_codec: str = "h265",
    rate_control: str = "vbr",
    video_bitrate_kbps: int = 3500,
    target_width: int = 1920,
    hw_surface_input: bool = False,
) -> List[str]:
    """Tạo bộ tham số FFmpeg tối ưu tốc độ & độ sắc nét tối đa cho 1080p / 2K / 4K trên NVENC, QSV, AMF hoặc CPU."""
    gop = max(24, int(fps) * 2)
    codec = normalize_video_codec(video_codec)
    rc_mode = normalize_rate_control(rate_control)
    br_k = max(300, min(50000, int(video_bitrate_kbps or 3500)))
    br_str = f"{br_k}k"
    buf_str = f"{min(100000, br_k * 2)}k"
    is_4k = int(target_width or 1920) >= 3000
    tag_args = resolve_video_tag_args(codec)
    enc = resolve_encoder_for_codec(encoder, codec)

    if enc in ("hevc_nvenc", "h264_nvenc"):
        nv_preset_map = {
            "ultrafast": "p1",
            "superfast": "p1",
            "veryfast": "p1",
            "faster": "p1",
            "fast": "p1",
            "medium": "p2",
            "slow": "p4",
        }
        preset = (
            encoder_preset
            if encoder_preset in ("p1", "p2", "p3", "p4", "p5", "p6", "p7")
            else nv_preset_map.get(str(encoder_preset or "").lower(), "p2")
        )
        if rc_mode == "cbr":
            rc_args = [
                "-rc", "cbr",
                "-b:v", br_str,
                "-minrate", br_str,
                "-maxrate", br_str,
                "-bufsize", buf_str,
            ]
        else:
            rc_args = [
                "-rc", "vbr",
                "-cq", str(crf),
                "-b:v", "0",
            ]
            # Ở 1080p & 2K bật spatial-aq để tăng sắc nét (300+ FPS); ở 4K tắt spatial-aq để tránh nghẽn nhân CUDA (tăng tốc 2.8x lên ~146 FPS!)
            if not is_4k:
                rc_args += ["-spatial-aq", "1"]
        pix_args = [] if hw_surface_input else ["-pix_fmt", "yuv420p"]
        args = [
            "-c:v", enc,
            "-preset", preset,
            *rc_args,
            "-g", str(gop),
            *pix_args,
            *tag_args,
        ]
        if int(gpu_device_index) >= 0:
            args[2:2] = ["-gpu", str(int(gpu_device_index))]
        return args

    if enc in ("hevc_qsv", "h264_qsv"):
        qsv_preset_map = {
            "ultrafast": "veryfast",
            "superfast": "veryfast",
            "veryfast": "veryfast",
            "faster": "faster",
            "fast": "fast",
            "medium": "fast",
            "slow": "medium",
            "slower": "slower",
            "veryslow": "veryslow",
        }
        preset = qsv_preset_map.get(str(encoder_preset or "").lower(), "fast")
        if rc_mode == "cbr":
            rc_args = [
                "-b:v", br_str,
                "-minrate", br_str,
                "-maxrate", br_str,
                "-bufsize", buf_str,
            ]
        else:
            rc_args = ["-global_quality", str(crf)]
        pix_args = [] if hw_surface_input else ["-pix_fmt", "nv12"]
        return [
            "-c:v", enc,
            "-preset", preset,
            *rc_args,
            "-look_ahead", "0",
            "-async_depth", "4",
            "-g", str(gop),
            *pix_args,
            *tag_args,
        ]

    if enc in ("hevc_amf", "h264_amf"):
        quality = encoder_preset if encoder_preset in ("speed", "balanced", "quality") else "speed"
        if rc_mode == "cbr":
            rc_args = [
                "-rc", "cbr",
                "-b:v", br_str,
                "-maxrate", br_str,
                "-bufsize", buf_str,
            ]
        else:
            rc_args = [
                "-rc", "cqp",
                "-qp_i", str(crf),
                "-qp_p", str(crf),
            ]
        return [
            "-c:v", enc,
            "-usage", "transcoding",
            "-quality", quality,
            *rc_args,
            "-g", str(gop),
            "-pix_fmt", "yuv420p",
            *tag_args,
        ]

    preset = encoder_preset if encoder_preset in ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow") else "fast"
    if enc == "libx264":
        if rc_mode == "cbr":
            return [
                "-c:v", "libx264",
                "-preset", preset,
                "-b:v", br_str,
                "-minrate", br_str,
                "-maxrate", br_str,
                "-bufsize", br_str,
                "-x264-params", "nal-hrd=cbr:force-cfr=1",
                "-g", str(gop),
                "-keyint_min", str(gop),
                "-sc_threshold", "0",
                "-pix_fmt", "yuv420p",
            ]
        return [
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", str(crf),
            "-g", str(gop),
            "-keyint_min", str(gop),
            "-sc_threshold", "0",
            "-pix_fmt", "yuv420p",
        ]

    if rc_mode == "cbr":
        return [
            "-c:v", "libx265",
            "-preset", preset,
            "-b:v", br_str,
            "-minrate", br_str,
            "-maxrate", br_str,
            "-bufsize", br_str,
            "-x265-params", f"keyint={gop}:min-keyint={gop}:scenecut=0:nal-hrd=cbr:vbv-maxrate={br_k}:vbv-bufsize={br_k}:log-level=error",
            "-pix_fmt", "yuv420p",
            "-tag:v", "hvc1",
        ]
    return [
        "-c:v", "libx265",
        "-preset", preset,
        "-crf", str(crf),
        "-x265-params", f"keyint={gop}:min-keyint={gop}:scenecut=0:log-level=error",
        "-pix_fmt", "yuv420p",
        "-tag:v", "hvc1",
    ]


build_video_encoder_args = build_hevc_encoder_args


_HW_DECODE_CACHE: Optional[Dict[str, bool]] = None
_HW_FILTERS_CACHE: Optional[Dict[str, bool]] = None


def probe_hw_video_decode(force_refresh: bool = False) -> Dict[str, bool]:
    """Kiểm tra phần cứng giải mã video GPU (NVIDIA NVDEC 'cuda', Intel 'qsv' & Windows 'd3d11va') qua FFmpeg."""
    global _HW_DECODE_CACHE
    if _HW_DECODE_CACHE is not None and not force_refresh:
        return dict(_HW_DECODE_CACHE)

    info = {"cuda": False, "qsv": False, "d3d11va": False}
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        res = subprocess.run(
            ["ffmpeg", "-hide_banner", "-hwaccels"],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout:
            lines = {ln.strip().lower() for ln in res.stdout.splitlines() if ln.strip()}
            info["cuda"] = "cuda" in lines
            info["qsv"] = "qsv" in lines
            info["d3d11va"] = "d3d11va" in lines
    except Exception:
        pass
    _HW_DECODE_CACHE = dict(info)
    return info


def probe_hw_video_filters(force_refresh: bool = False) -> Dict[str, bool]:
    """Kiểm tra bộ lọc phóng to/làm nét Zero-Copy trên GPU (scale_cuda, vpp_qsv, scale_qsv)."""
    global _HW_FILTERS_CACHE
    if _HW_FILTERS_CACHE is not None and not force_refresh:
        return dict(_HW_FILTERS_CACHE)

    info = {"scale_cuda": False, "vpp_qsv": False, "scale_qsv": False}
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        res = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout:
            txt = res.stdout
            info["scale_cuda"] = " scale_cuda " in txt
            info["vpp_qsv"] = " vpp_qsv " in txt
            info["scale_qsv"] = " scale_qsv " in txt
    except Exception:
        pass
    _HW_FILTERS_CACHE = dict(info)
    return info


def build_hw_decode_args(preferred_encoder: str = "hevc_nvenc", gpu_device_index: int = -1) -> List[str]:
    """
    Trả về cờ FFmpeg giải mã video bằng phần cứng GPU (Video Decode) tương ứng đúng GPU đang render:
    - NVIDIA NVENC -> ưu tiên NVIDIA NVDEC ('-hwaccel cuda' + '-hwaccel_device' nếu máy nhiều card NVIDIA).
    - Intel QSV / AMD AMF -> ưu tiên D3D11VA ('-hwaccel d3d11va') để không tranh chấp NVDEC của NVIDIA.
    """
    dec = probe_hw_video_decode()
    enc = (preferred_encoder or "").lower()
    if dec.get("cuda") and enc in ("hevc_nvenc", "multi_gpu", ""):
        args = ["-hwaccel", "cuda"]
        if int(gpu_device_index) >= 0:
            args += ["-hwaccel_device", str(int(gpu_device_index))]
        return args
    if dec.get("d3d11va"):
        return ["-hwaccel", "d3d11va"]
    if dec.get("cuda"):
        return ["-hwaccel", "cuda"]
    return []


def resolve_multi_gpu_workers(
    enc_info: Dict[str, Any],
    gpu_info: Optional[Dict[str, Any]] = None,
    max_throughput: bool = False,
) -> List[Dict[str, Any]]:
    """
    Tính toán danh sách luồng phần cứng GPU/CPU song song TỐI ĐA theo đúng cấu hình từng thiết bị Desktop:
    - Khi `max_throughput=True` (dùng khi xuất lô thực tế): khai thác tối đa đa phiên đồng thời trên mọi GPU
      (vd RTX 3060 12GB + Intel UHD QSV + 16 luồng CPU -> 4× NVENC + 2× QSV = 6 luồng GPU song song;
      Workstation đa card NVIDIA -> tới 8 luồng NVENC; xếp xen kẽ mọi GPU vật lý ở vòng 1 trước!).
    - Khi `max_throughput=False` (tương thích ngược mặc định): phân bổ chuẩn cân bằng đa GPU.
    """
    gpu = gpu_info or {}
    cpu_cores = int(gpu.get("cpu_cores") or (os.cpu_count() or 4))
    nv_gpus = gpu.get("nvidia_gpus") or []
    nv_count = max(len(nv_gpus), 1 if (gpu.get("available") or enc_info.get("hevc_nvenc_available")) else 0)
    vram_mb = int(gpu.get("vram_mb") or 0)

    has_nv = bool(enc_info.get("hevc_nvenc_available"))
    has_qsv = bool(enc_info.get("hevc_qsv_available"))
    has_amf = bool(enc_info.get("hevc_amf_available"))

    workers: List[Dict[str, Any]] = []
    # Lưu các phiên phụ theo từng vòng (round 2, round 3, round 4...) để mọi GPU vật lý chia tải đều tuyệt đối!
    extra_rounds: List[List[Dict[str, Any]]] = [[], [], [], []]

    if has_nv:
        if nv_count >= 2:
            if max_throughput:
                per_card = 3 if (cpu_cores >= 16 and vram_mb >= 10000) else (2 if cpu_cores >= 10 else 1)
                nv_cap = 8
            else:
                per_card = 2 if (cpu_cores >= 12 and nv_count == 2) else 1
                nv_cap = 4
            for card_idx in range(min(nv_count, 4)):
                card_name = nv_gpus[card_idx].get("short_name", f"NVIDIA #{card_idx}") if card_idx < len(nv_gpus) else f"NVIDIA #{card_idx}"
                workers.append(
                    {
                        "encoder": "hevc_nvenc",
                        "gpu_device_index": card_idx,
                        "label": f"NVIDIA {card_name} (GPU #{card_idx})",
                    }
                )
            added_nv = len(workers)
            for rnd in range(1, per_card):
                for card_idx in range(min(nv_count, 4)):
                    if added_nv < nv_cap:
                        card_name = nv_gpus[card_idx].get("short_name", f"NVIDIA #{card_idx}") if card_idx < len(nv_gpus) else f"NVIDIA #{card_idx}"
                        extra_rounds[min(rnd - 1, len(extra_rounds) - 1)].append(
                            {
                                "encoder": "hevc_nvenc",
                                "gpu_device_index": card_idx,
                                "label": f"NVIDIA {card_name} (GPU #{card_idx} #{rnd + 1})",
                            }
                        )
                        added_nv += 1
        else:
            nv_short = gpu.get("short_name") or "NVIDIA NVENC"
            if max_throughput:
                if has_qsv or has_amf:
                    nv_sessions = 4 if (vram_mb >= 10000 and cpu_cores >= 12) else (3 if (vram_mb >= 6000 and cpu_cores >= 8) else 2)
                else:
                    nv_sessions = 5 if (vram_mb >= 10000 and cpu_cores >= 12) else (3 if (vram_mb >= 6000 and cpu_cores >= 8) else 2)
            else:
                if has_qsv or has_amf:
                    nv_sessions = 2 if (vram_mb >= 6000 and cpu_cores >= 8) else 1
                else:
                    nv_sessions = 3 if (vram_mb >= 10000 and cpu_cores >= 12) else 2
            workers.append(
                {
                    "encoder": "hevc_nvenc",
                    "gpu_device_index": 0 if nv_count >= 1 else -1,
                    "label": f"{nv_short} NVENC" if nv_sessions == 1 else f"{nv_short} NVENC #1",
                }
            )
            for s_idx in range(1, nv_sessions):
                extra_rounds[min(s_idx - 1, len(extra_rounds) - 1)].append(
                    {
                        "encoder": "hevc_nvenc",
                        "gpu_device_index": 0 if nv_count >= 1 else -1,
                        "label": f"{nv_short} NVENC #{s_idx + 1}",
                    }
                )

    if has_amf:
        if max_throughput:
            amf_sessions = 2 if cpu_cores >= 8 else 1
        else:
            amf_sessions = 2 if (not has_nv and not has_qsv and cpu_cores >= 6) else 1
        workers.append(
            {
                "encoder": "hevc_amf",
                "gpu_device_index": -1,
                "label": "AMD AMF" if amf_sessions == 1 else "AMD AMF #1",
            }
        )
        for s_idx in range(1, amf_sessions):
            extra_rounds[min(s_idx - 1, len(extra_rounds) - 1)].append(
                {
                    "encoder": "hevc_amf",
                    "gpu_device_index": -1,
                    "label": f"AMD AMF #{s_idx + 1}",
                }
            )

    if has_qsv:
        if max_throughput:
            qsv_sessions = 2 if cpu_cores >= 8 else 1
        else:
            qsv_sessions = 2 if (not has_nv and not has_amf and cpu_cores >= 6) else 1
        workers.append(
            {
                "encoder": "hevc_qsv",
                "gpu_device_index": -1,
                "label": "Intel QSV" if qsv_sessions == 1 else "Intel QSV #1",
            }
        )
        for s_idx in range(1, qsv_sessions):
            extra_rounds[min(s_idx - 1, len(extra_rounds) - 1)].append(
                {
                    "encoder": "hevc_qsv",
                    "gpu_device_index": -1,
                    "label": f"Intel QSV #{s_idx + 1}",
                }
            )

    # Xếp luồng xen kẽ theo từng vòng: vòng 1 dùng ĐỒNG THỜI tất cả các GPU vật lý trước, vòng 2..4 tăng cường song song!
    for rnd_list in extra_rounds:
        workers.extend(rnd_list)

    if not workers:
        cpu_sessions = 3 if (max_throughput and cpu_cores >= 12) else (2 if cpu_cores >= 8 else 1)
        for s_idx in range(cpu_sessions):
            workers.append(
                {
                    "encoder": "libx265",
                    "gpu_device_index": -1,
                    "label": "CPU libx265" if cpu_sessions == 1 else f"CPU libx265 #{s_idx + 1}",
                }
            )

    return workers


def resolve_multi_gpu_slots(
    enc_info: Dict[str, Any],
    gpu_info: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Trả về danh sách tên bộ mã hóa cho từng luồng song song (tương thích ngược với API cũ)."""
    return [w["encoder"] for w in resolve_multi_gpu_workers(enc_info, gpu_info)]


def _detect_windows_nvidia_gpu_slot() -> int:
    """Xác định vị trí GPU của card rời NVIDIA trên Windows (vd: GPU 0 = Intel UHD, GPU 1 = NVIDIA GeForce)."""
    if sys.platform != "win32":
        return 0
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        res = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join '|'",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout.strip():
            names = [n.strip() for n in res.stdout.strip().split("|") if n.strip()]
            for idx, n in enumerate(names):
                if "nvidia" in n.lower():
                    return idx
    except Exception:
        pass
    return 0


def query_nvidia_gpu_live() -> Dict[str, Any]:
    """Truy vấn thông tin TOÀN BỘ card rời NVIDIA GeForce thực tế qua nvidia-smi (hỗ trợ cả máy 1 GPU & đa GPU NVIDIA)."""
    gpu: Dict[str, Any] = {
        "available": False,
        "name": "",
        "short_name": "",
        "driver_version": "",
        "vram_mb": 0,
        "vram_gb_label": "",
        "windows_gpu_index": 0,
        "nvidia_count": 0,
        "total_vram_mb": 0,
        "nvidia_gpus": [],
    }
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,memory.total",
                "--format=csv,noheader,nounits",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout.strip():
            lines = [ln.strip() for ln in res.stdout.strip().splitlines() if ln.strip()]
            parsed_cards: List[Dict[str, Any]] = []
            total_vram = 0
            for idx, line in enumerate(lines):
                parts = [p.strip() for p in line.split(",")]
                if not parts or not parts[0]:
                    continue
                c_name = parts[0]
                c_drv = parts[1] if len(parts) >= 2 else ""
                c_mb = 0
                c_lbl = ""
                if len(parts) >= 3:
                    try:
                        c_mb = int(float(parts[2]))
                        gb = c_mb / 1024.0
                        c_lbl = f"{gb:.0f}GB" if gb >= 1.0 else f"{c_mb}MB"
                    except ValueError:
                        pass
                total_vram += c_mb
                parsed_cards.append(
                    {
                        "cuda_index": idx,
                        "name": c_name,
                        "short_name": _shorten_gpu_name(c_name),
                        "driver_version": c_drv,
                        "vram_mb": c_mb,
                        "vram_gb_label": c_lbl,
                    }
                )
            if parsed_cards:
                first = parsed_cards[0]
                gpu["available"] = True
                gpu["name"] = first["name"]
                gpu["short_name"] = first["short_name"]
                gpu["driver_version"] = first["driver_version"]
                gpu["vram_mb"] = first["vram_mb"]
                gpu["vram_gb_label"] = first["vram_gb_label"]
                gpu["windows_gpu_index"] = _detect_windows_nvidia_gpu_slot()
                gpu["nvidia_count"] = len(parsed_cards)
                gpu["total_vram_mb"] = total_vram
                gpu["nvidia_gpus"] = parsed_cards
    except Exception:
        pass
    return gpu


def _cache_path(base_dir: Path) -> Path:
    return base_dir / "config" / "gpu_cache.json"


def load_cached_hardware_profile(base_dir: Path) -> Optional[Dict[str, Any]]:
    """Đọc cache GPU & NVENC để khởi chạy giao diện trong 0ms; tự làm mới nếu chuyển sang thiết bị Desktop khác."""
    cp = _cache_path(base_dir)
    if not cp.is_file():
        return None
    try:
        data = json.loads(cp.read_text(encoding="utf-8"))
        ts = float(data.get("timestamp", 0.0))
        if (time.time() - ts) > _CACHE_TTL_SECONDS:
            return None
        saved_fp = str(data.get("machine_fingerprint", "") or "")
        if saved_fp and saved_fp != get_machine_fingerprint():
            return None
        if isinstance(data.get("encoder_info"), dict) and isinstance(data.get("gpu_info"), dict):
            enc_d = data["encoder_info"]
            gpu_d = data["gpu_info"]
            # Tự làm mới cache nếu trước đó nvidia-smi/WMI bị timeout dẫn tới thiếu VRAM/all_gpus dù NVENC sẵn sàng
            if enc_d.get("hevc_nvenc_available") and int(gpu_d.get("vram_mb") or 0) <= 0 and not gpu_d.get("nvidia_gpus"):
                return None
            return data
    except Exception:
        return None
    return None


def save_hardware_profile_cache(base_dir: Path, profile: Dict[str, Any]) -> None:
    cp = _cache_path(base_dir)
    try:
        cp.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "timestamp": time.time(),
            "machine_fingerprint": get_machine_fingerprint(),
            "gpu_info": profile.get("gpu_info", {}),
            "encoder_info": profile.get("encoder_info", {}),
        }
        cp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def probe_hardware_profile(base_dir: Path, force_refresh: bool = False) -> Dict[str, Any]:
    """Quét SONG SONG toàn bộ GPU (Intel/NVIDIA/AMD) + nvidia-smi + FFmpeg NVENC/QSV và lưu cache tăng tốc lần mở sau."""
    if not force_refresh:
        cached = load_cached_hardware_profile(base_dir)
        if cached is not None:
            return cached

    from concurrent.futures import ThreadPoolExecutor
    from engines.render.storage_accelerator import detect_storage_drives

    with ThreadPoolExecutor(max_workers=5) as pool:
        f_all = pool.submit(detect_all_system_gpus)
        f_nv = pool.submit(query_nvidia_gpu_live)
        f_enc = pool.submit(EncoderDetector.detect, force_refresh)
        f_dec = pool.submit(probe_hw_video_decode, force_refresh)
        f_drv = pool.submit(detect_storage_drives, base_dir, force_refresh)
        all_gpus = f_all.result()
        gpu_info = f_nv.result()
        enc_info = f_enc.result()
        hw_dec = f_dec.result()
        try:
            f_drv.result()
        except Exception:
            pass

    if all_gpus:
        gpu_info["all_gpus"] = all_gpus
        for g in all_gpus:
            if g.get("vendor") == "nvidia":
                gpu_info["windows_gpu_index"] = g["index"]
                break
    else:
        gpu_info["all_gpus"] = []
    gpu_info["cpu_cores"] = os.cpu_count() or 4
    gpu_info["hw_decode"] = hw_dec
    gpu_info["msaa_samples"] = 2

    profile = {
        "timestamp": time.time(),
        "gpu_info": gpu_info,
        "encoder_info": enc_info,
    }
    save_hardware_profile_cache(base_dir, profile)
    return profile


def format_gpu_header_badge(profile: Dict[str, Any]) -> tuple:
    """Trả về (badge_text, tooltip_text) gọn gàng hiển thị toàn bộ GPU + CPU trên Header 2T Rainsound."""
    gpu = profile.get("gpu_info") or {}
    enc = profile.get("encoder_info") or {}
    all_gpus = gpu.get("all_gpus") or []
    cpu_cores = int(gpu.get("cpu_cores") or (os.cpu_count() or 4))
    short_gpu = gpu.get("short_name", "")
    full_gpu = gpu.get("name", "")
    vram = gpu.get("vram_gb_label", "")
    drv = gpu.get("driver_version", "")
    gpu_idx = int(gpu.get("windows_gpu_index", 0) or 0)
    gpu_tag = f"GPU {gpu_idx} • {short_gpu}" if short_gpu and gpu_idx > 0 else short_gpu

    hw_encs = enc.get("hardware_encoders") or []
    workers = resolve_multi_gpu_workers(enc, gpu, max_throughput=True)
    worker_summary = " + ".join(w["label"] for w in workers)
    nv_count = int(gpu.get("nvidia_count") or (1 if gpu.get("available") else 0))

    if enc.get("multi_gpu_available") or nv_count >= 2 or len(hw_encs) >= 2:
        gpu_names_short: List[str] = []
        for g in all_gpus:
            sn = g.get("short_name")
            if sn and sn not in gpu_names_short:
                gpu_names_short.append(sn)
        if short_gpu and short_gpu not in gpu_names_short:
            gpu_names_short.insert(0, short_gpu)
        gpu_cnt = max(2, len(all_gpus), len(hw_encs), nv_count)
        if len(gpu_names_short) >= 2:
            badge = f"{gpu_cnt} GPU • {gpu_names_short[0]} + {gpu_names_short[1]}"
        elif short_gpu and nv_count >= 2:
            badge = f"{nv_count}× {short_gpu} MULTI-GPU"
        else:
            badge = f"{gpu_cnt} GPU • MULTI-GPU"
        tip_parts = [
            f"Tăng tốc Đa GPU Phần Cứng ({gpu_cnt} GPU + {cpu_cores} luồng CPU • VSync 30–120Hz)"
        ]
        for g in all_gpus:
            extra = f" ({vram} VRAM • Driver {drv})" if (g.get("vendor") == "nvidia" and vram) else ""
            enc_lbl = "NVENC H.265" if g.get("vendor") == "nvidia" else ("Intel QuickSync H.265" if g.get("vendor") == "intel" else "AMD AMF H.265")
            tip_parts.append(f"• GPU {g['index']}: {g['name']}{extra} → {enc_lbl}")
        hw_dec = gpu.get("hw_decode") or {}
        dec_tags = [k.upper() for k, ok in (("nvdec/cuda", hw_dec.get("cuda")), ("d3d11va", hw_dec.get("d3d11va"))) if ok]
        dec_str = " + ".join(dec_tags) if dec_tags else "Auto"
        tip_parts.append(f"• Luồng xuất song song tối đa ({len(workers)}): {worker_summary}")
        tip_parts.append(f"• Tăng tốc 3D OpenGL MSAA 2x • Video Decode ({dec_str})")
        return badge, "\n".join(tip_parts)

    if enc.get("hevc_nvenc_available"):
        badge = f"{gpu_tag} NVENC" if gpu_tag else "NVENC H.265 READY"
        tip_parts = [f"Kết xuất phần cứng GPU {gpu_idx} NVIDIA GeForce ({cpu_cores} luồng CPU • 128MB Cache)"]
        if full_gpu:
            tip_parts.append(f"• Card rời: GPU {gpu_idx} — {full_gpu}" + (f" ({vram} VRAM)" if vram else ""))
        if drv:
            tip_parts.append(f"• Driver NVIDIA: {drv}")
        tip_parts.append(f"• Luồng xuất song song tối đa ({len(workers)}): {worker_summary}")
        return badge, "\n".join(tip_parts)

    if enc.get("hevc_amf_available"):
        amd_short = next((g.get("short_name") for g in all_gpus if g.get("vendor") == "amd" and g.get("short_name")), "Radeon")
        badge = f"AMD {amd_short} AMF"
        return badge, (
            f"Tăng tốc phần cứng AMD Radeon AMF H.265 ({cpu_cores} luồng CPU)\n"
            f"• Luồng xuất song song tối đa ({len(workers)}): {worker_summary}"
        )

    if enc.get("hevc_qsv_available"):
        intel_short = next((g.get("short_name") for g in all_gpus if g.get("vendor") == "intel" and g.get("short_name")), "Intel QSV")
        badge = f"GPU 0 • {intel_short}"
        return badge, (
            f"Tăng tốc phần cứng Intel QuickSync H.265 ({cpu_cores} luồng CPU)\n"
            f"• Luồng xuất song song tối đa ({len(workers)}): {worker_summary}"
        )

    if enc.get("libx265_available"):
        badge = f"{gpu_tag} • x265" if gpu_tag else "CPU libx265 READY"
        tip = (
            f"FFmpeg sẵn sàng (CPU libx265 • {cpu_cores} luồng • {len(workers)} luồng song song)"
            + (f" • GPU {gpu_idx}: {full_gpu}" if full_gpu else "")
        )
        return badge, tip

    return "THIẾU FFMPEG", "Không tìm thấy FFmpeg trên hệ thống PATH."


class AsyncHardwareProbeThread(QThread):
    """Luồng nền siêu nhẹ quét NVIDIA GeForce GPU + FFmpeg NVENC không gây đứng giao diện khi khởi chạy."""

    probe_ready = Signal(dict)

    def __init__(self, base_dir: Path, force_refresh: bool = False, parent=None):
        super().__init__(parent)
        self.base_dir = base_dir
        self.force_refresh = force_refresh

    def run(self):
        try:
            profile = probe_hardware_profile(self.base_dir, force_refresh=self.force_refresh)
            self.probe_ready.emit(profile)
        except Exception:
            pass
