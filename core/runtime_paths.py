"""Quản lý đường dẫn chạy ổn định cho cả mã nguồn (.venv) lẫn gói cài đặt EXE (PyInstaller) trên mọi máy Desktop."""
import os
import platform
import shutil
import sys
from pathlib import Path


def is_frozen_app() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_bundle_dir() -> Path:
    """Thư mục chứa tài nguyên đóng gói kèm ứng dụng (sys._MEIPASS khi chạy EXE, hoặc thư mục gốc mã nguồn)."""
    if is_frozen_app() and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS).resolve()
    return Path(__file__).resolve().parent.parent


def get_app_base_dir() -> Path:
    """
    Thư mục làm việc chính có quyền ghi (config/, output/, temp/, assets/ tùy chỉnh):
    - Khi chạy EXE đóng gói: thư mục chứa file 2T_Rainsound.exe.
    - Khi chạy từ mã nguồn: thư mục gốc dự án.
    """
    if is_frozen_app():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_machine_fingerprint() -> str:
    """Định danh nhẹ máy hiện tại để tự làm mới gpu_cache.json khi mang ứng dụng sang thiết bị Desktop khác."""
    node = (platform.node() or "unknown").strip().lower()
    proc = (platform.processor() or "").strip().lower()[:32]
    cores = os.cpu_count() or 1
    return f"{node}|{cores}|{proc}"


def sync_bundled_resources_if_frozen(base_dir: Path) -> None:
    """
    Khi chạy dưới dạng gói EXE độc lập lần đầu trên máy khác:
    tự động chép sẵn assets/ và config mặc định (không chép cache máy cũ) ra cạnh file EXE nếu chưa có.
    """
    if not is_frozen_app():
        return
    bundle_dir = get_bundle_dir()
    if bundle_dir == base_dir:
        return

    # 1. Bảo đảm thư mục assets (fonts, icons, audio mẫu) tồn tại cạnh EXE để người dùng có thể thêm icon/nhạc
    src_assets = bundle_dir / "assets"
    dst_assets = base_dir / "assets"
    if src_assets.is_dir():
        for root, _dirs, files in os.walk(src_assets):
            rel = Path(root).relative_to(src_assets)
            target_dir = dst_assets / rel
            target_dir.mkdir(parents=True, exist_ok=True)
            for fname in files:
                src_f = Path(root) / fname
                dst_f = target_dir / fname
                if not dst_f.exists():
                    try:
                        shutil.copy2(src_f, dst_f)
                    except Exception:
                        pass

    # 2. Bảo đảm config mặc định & thư mục làm việc output/, temp/ tồn tại sẵn trên máy mới
    (base_dir / "output").mkdir(parents=True, exist_ok=True)
    (base_dir / "temp").mkdir(parents=True, exist_ok=True)
    src_cfg = bundle_dir / "config"
    dst_cfg = base_dir / "config"
    dst_cfg.mkdir(parents=True, exist_ok=True)
    for cfg_name in ("default_settings.json", "audio_presets.json", "update_config.json", "live_sync_state.json"):
        src_f = src_cfg / cfg_name
        dst_f = dst_cfg / cfg_name
        if src_f.is_file() and not dst_f.exists():
            try:
                shutil.copy2(src_f, dst_f)
            except Exception:
                pass
