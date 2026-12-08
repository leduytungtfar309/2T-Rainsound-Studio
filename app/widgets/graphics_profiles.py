"""Hệ thống 3 Cấu Hình Đồ Họa Ứng Dụng (Cơ bản • Mượt • Turbo) tối ưu theo phần cứng thiết bị."""
from typing import Dict, Tuple

GRAPHICS_PROFILE_ORDER: Tuple[str, ...] = ("basic", "smooth", "turbo")

GRAPHICS_PROFILES: Dict[str, dict] = {
    "basic": {
        "key": "basic",
        "label": "Cơ bản",
        "menu_label": "Cơ bản • Tiết kiệm & Siêu nhẹ (30 Hz)",
        "icon": "mdi6.feather",
        "color": "#94A3B8",
        "summary": "Tắt sóng nền động & khúc xạ lăng kính • 30 Hz • Hoạt ảnh 0.5x • Tối ưu máy yếu / tiết kiệm pin",
        "liquid_glass_enabled": False,
        "refraction_enabled": False,
        "backdrop_intensity": 0.0,
        "backdrop_resolution": (160, 90),
        "ui_refresh_mode": 30,
        "animation_scale": 0.50,
        "msaa_samples": 0,
        "prefer_multi_gpu": False,
    },
    "smooth": {
        "key": "smooth",
        "label": "Mượt",
        "menu_label": "Mượt • Cân bằng Tahoe (60 Hz • Khúc xạ)",
        "icon": "mdi6.water-opacity",
        "color": "#38BDF8",
        "summary": "Sóng kính Tahoe 240×135 • Khúc xạ ánh sáng • 60 Hz/FPS • Hoạt ảnh 0.75x • Cân bằng mượt & mát máy",
        "liquid_glass_enabled": True,
        "refraction_enabled": True,
        "backdrop_intensity": 0.92,
        "backdrop_resolution": (240, 135),
        "ui_refresh_mode": 60,
        "animation_scale": 0.75,
        "msaa_samples": 2,
        "prefer_multi_gpu": False,
    },
    "turbo": {
        "key": "turbo",
        "label": "Turbo",
        "menu_label": "Turbo • Tối đa 120 Hz • Đa GPU & 3D MSAA 2x",
        "icon": "mdi6.rocket-launch-outline",
        "color": "#34D399",
        "summary": "Kính Lỏng độ nét cao 320×180 • Khúc xạ 3D toàn phần • Tự động tối đa 120 Hz • Hoạt ảnh 1.0x • Đa GPU",
        "liquid_glass_enabled": True,
        "refraction_enabled": True,
        "backdrop_intensity": 1.12,
        "backdrop_resolution": (320, 180),
        "ui_refresh_mode": "auto",
        "animation_scale": 1.00,
        "msaa_samples": 2,
        "prefer_multi_gpu": True,
    },
}


def normalize_graphics_profile(key: str) -> str:
    k = str(key or "").strip().lower()
    return k if k in GRAPHICS_PROFILES else "smooth"


def get_graphics_profile(key: str) -> dict:
    return dict(GRAPHICS_PROFILES[normalize_graphics_profile(key)])


def detect_recommended_graphics_profile(hardware_profile: dict, screen_hz: int = 60) -> str:
    """
    Tự động chọn cấu hình đồ họa tối ưu theo đúng phần cứng thực tế của thiết bị Desktop đang cài đặt:
    - Đa GPU, hoặc có card rời hiệu năng cao (NVIDIA GeForce/RTX/GTX/Quadro, AMD Radeon RX/Pro, Intel Arc),
      hoặc GPU phần cứng + màn hình >= 90Hz -> 'turbo' (Tự động khớp Hz màn hình tới 120Hz + Kính Lỏng 320x180 + MSAA 2x + Đa GPU)
    - Có ít nhất 1 GPU tích hợp phần cứng (Intel UHD/Iris Xe, AMD iGPU) hoặc >= 6 luồng CPU -> 'smooth' (60Hz + Kính Lỏng 240x135 + Khúc xạ)
    - Máy yếu / chỉ chạy CPU <= 4 luồng không có GPU phần cứng -> 'basic' (30Hz siêu nhẹ)
    """
    gpu = (hardware_profile or {}).get("gpu_info") or {}
    enc = (hardware_profile or {}).get("encoder_info") or {}
    hw_encs = enc.get("hardware_encoders") or []
    all_gpus = gpu.get("all_gpus") or []
    cpu_cores = int(gpu.get("cpu_cores") or 4)
    vram_mb = int(gpu.get("vram_mb") or 0)
    nv_count = int(gpu.get("nvidia_count") or (1 if gpu.get("available") else 0))

    has_nvidia = bool(gpu.get("available") or enc.get("hevc_nvenc_available") or nv_count >= 1)
    is_multi = bool(enc.get("multi_gpu_available") or len(hw_encs) >= 2 or nv_count >= 2)

    has_discrete_amd = False
    has_discrete_intel_arc = False
    for g in all_gpus:
        gname = str(g.get("name") or "").lower()
        if g.get("vendor") == "amd" and any(k in gname for k in ("rx ", "radeon pro", "vega 56", "vega 64", "vii")):
            has_discrete_amd = True
        if g.get("vendor") == "intel" and "arc" in gname:
            has_discrete_intel_arc = True
    if enc.get("hevc_amf_available") and cpu_cores >= 8 and int(screen_hz) >= 75:
        has_discrete_amd = True

    if (
        is_multi
        or has_nvidia
        or has_discrete_amd
        or has_discrete_intel_arc
        or vram_mb >= 4000
        or (bool(hw_encs) and int(screen_hz) >= 90)
    ):
        return "turbo"
    if hw_encs or cpu_cores >= 6:
        return "smooth"
    return "basic"
