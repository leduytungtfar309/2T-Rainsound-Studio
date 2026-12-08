"""Storage & Multi-Disk I/O Acceleration Engine — Auto-detects NVMe/SATA SSD vs HDD, SSD scratch routing, 1-pass moov_size, and multi-drive batch striping."""
from contextlib import contextmanager
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.runtime_paths import get_machine_fingerprint


STORAGE_MODES = ("auto_boost", "ssd_direct", "multi_disk_stripe", "standard")

STORAGE_MODE_LABELS_VN = {
    "auto_boost": "Tự động SSD Scratch + Chống nghẽn ổ (Khuyên dùng)",
    "ssd_direct": "Xuất thẳng ổ SSD nhanh nhất (Tốc độ đơn tối đa)",
    "multi_disk_stripe": "Chạy song song ĐA Ổ ĐĨA (Tối đa xuất lô)",
    "standard": "Tiêu chuẩn (Chỉ dùng 1 thư mục đã chọn)",
}

_STORAGE_CACHE_TTL_SEC = 12 * 3600
_DRIVE_CACHE_LOCK = threading.Lock()
_MEMORY_DRIVES: Optional[List[Dict[str, Any]]] = None

# Per-physical-disk mux concurrency gates (prevents spinning HDD head thrashing across parallel GPU workers!)
_MUX_GATES_LOCK = threading.Lock()
_MUX_GATES: Dict[str, threading.Semaphore] = {}


def _storage_cache_path(base_dir: Optional[Path]) -> Optional[Path]:
    if base_dir is None:
        return None
    return base_dir / "config" / "storage_cache.json"


def _drive_letter_of(path: Path) -> str:
    try:
        resolved = str(path.resolve())
    except Exception:
        resolved = str(path)
    if len(resolved) >= 2 and resolved[1] == ":":
        return resolved[0].upper()
    return ""


def _query_windows_drive_hardware() -> Dict[str, Dict[str, Any]]:
    """
    Maps Windows drive letters ('C', 'D', 'E', 'F'...) to physical disk metadata:
    disk_number, media_type ('NVMe SSD' | 'SATA SSD' | 'HDD' | 'Unknown'), bus_type, model, speed_tier.
    """
    mapping: Dict[str, Dict[str, Any]] = {}
    if sys.platform != "win32":
        return mapping
    ps_script = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$pds=@{};"
        "Get-PhysicalDisk | ForEach-Object { $pds[[string]$_.DeviceId] = $_ };"
        "$out=@();"
        "Get-Partition | Where-Object { $_.DriveLetter } | ForEach-Object {"
        "  $dl=[string]$_.DriveLetter;"
        "  $dn=[string]$_.DiskNumber;"
        "  $pd=$pds[$dn];"
        "  $mt=if($pd){[string]$pd.MediaType}else{'Unknown'};"
        "  $bt=if($pd){[string]$pd.BusType}else{'Unknown'};"
        "  $fn=if($pd){[string]$pd.FriendlyName}else{''};"
        "  $out += [PSCustomObject]@{Drive=$dl;Disk=$dn;Media=$mt;Bus=$bt;Model=$fn};"
        "};"
        "$out | ConvertTo-Json -Compress"
    )
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=flags,
        )
        if res.returncode == 0 and res.stdout.strip():
            raw = json.loads(res.stdout.strip())
            items = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
            for it in items:
                dl = str(it.get("Drive") or "").strip().upper()
                if not dl:
                    continue
                mt = str(it.get("Media") or "Unknown").strip()
                bt = str(it.get("Bus") or "Unknown").strip()
                model = str(it.get("Model") or "").strip()
                disk_num = str(it.get("Disk") or dl).strip()
                mt_low = mt.lower()
                bt_low = bt.lower()
                model_low = model.lower()

                is_nvme = "nvme" in bt_low or "nvme" in model_low
                is_ssd = is_nvme or ("ssd" in mt_low) or ("solid" in mt_low) or ("ssd" in model_low)
                is_hdd = (not is_ssd) and ("hdd" in mt_low or "hard" in mt_low or mt_low == "3")

                if is_nvme:
                    media_label = "NVMe SSD"
                    tier = 3
                    est_mbps = 1500
                elif is_ssd:
                    media_label = "SATA SSD"
                    tier = 2
                    est_mbps = 400
                elif is_hdd:
                    media_label = "HDD"
                    tier = 1
                    est_mbps = 125
                else:
                    media_label = "Disk"
                    tier = 1
                    est_mbps = 150

                mapping[dl] = {
                    "drive_letter": dl,
                    "disk_id": f"disk_{disk_num}",
                    "media_type": media_label,
                    "bus_type": bt,
                    "model": model,
                    "is_ssd": is_ssd,
                    "is_nvme": is_nvme,
                    "speed_tier": tier,
                    "est_write_mbps": est_mbps,
                }
    except Exception:
        pass
    return mapping


def _is_local_fixed_drive(root: str) -> bool:
    """Returns True only for local fixed disks (excludes network/cloud drives like Z:, CD-ROMs, and removable USB)."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        # DRIVE_FIXED = 3
        return int(ctypes.windll.kernel32.GetDriveTypeW(str(root))) == 3
    except Exception:
        return True


def _refresh_free_space(drives: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    refreshed: List[Dict[str, Any]] = []
    sys_drive = os.environ.get("SystemDrive", "C:").replace(":", "").strip().upper() or "C"
    for d in drives:
        dl = str(d.get("drive_letter") or "").upper()
        root = f"{dl}:\\" if dl else str(d.get("root") or "")
        if not root or not os.path.exists(root) or not _is_local_fixed_drive(root):
            continue
        try:
            usage = shutil.disk_usage(root)
            item = dict(d)
            item["root"] = root
            item["free_gb"] = round(usage.free / (1024.0 ** 3), 1)
            item["total_gb"] = round(usage.total / (1024.0 ** 3), 1)
            item["is_system_drive"] = (dl == sys_drive)
            refreshed.append(item)
        except Exception:
            continue
    refreshed.sort(key=lambda x: (-int(x.get("speed_tier", 1)), -float(x.get("free_gb", 0.0))))
    return refreshed


def detect_storage_drives(
    base_dir: Optional[Path] = None,
    force_refresh: bool = False,
) -> List[Dict[str, Any]]:
    """
    Detects all local writable drives with SSD/NVMe/HDD classification, physical disk ID, and live free GB.
    Uses a fast JSON cache for 0ms startup while refreshing free space dynamically.
    """
    global _MEMORY_DRIVES
    with _DRIVE_CACHE_LOCK:
        if _MEMORY_DRIVES is not None and not force_refresh:
            return _refresh_free_space(_MEMORY_DRIVES)

    cp = _storage_cache_path(base_dir)
    if not force_refresh and cp is not None and cp.is_file():
        try:
            data = json.loads(cp.read_text(encoding="utf-8"))
            ts = float(data.get("timestamp", 0.0))
            fp = str(data.get("machine_fingerprint", "") or "")
            if (time.time() - ts) <= _STORAGE_CACHE_TTL_SEC and (not fp or fp == get_machine_fingerprint()):
                cached_list = data.get("drives")
                if isinstance(cached_list, list) and cached_list:
                    with _DRIVE_CACHE_LOCK:
                        _MEMORY_DRIVES = list(cached_list)
                    return _refresh_free_space(cached_list)
        except Exception:
            pass

    hw_map = _query_windows_drive_hardware()
    drives: List[Dict[str, Any]] = []
    if sys.platform == "win32":
        import string

        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if not os.path.exists(root) or not _is_local_fixed_drive(root):
                continue
            try:
                usage = shutil.disk_usage(root)
                if usage.total < 1024 ** 3:
                    continue
                hw = hw_map.get(letter) or {
                    "drive_letter": letter,
                    "disk_id": f"drive_{letter}",
                    "media_type": "Disk",
                    "bus_type": "Unknown",
                    "model": "",
                    "is_ssd": False,
                    "is_nvme": False,
                    "speed_tier": 1,
                    "est_write_mbps": 150,
                }
                entry = dict(hw)
                entry["root"] = root
                entry["free_gb"] = round(usage.free / (1024.0 ** 3), 1)
                entry["total_gb"] = round(usage.total / (1024.0 ** 3), 1)
                drives.append(entry)
            except Exception:
                continue
    else:
        usage = shutil.disk_usage("/")
        drives.append(
            {
                "drive_letter": "/",
                "root": "/",
                "disk_id": "disk_0",
                "media_type": "SSD",
                "bus_type": "POSIX",
                "model": "",
                "is_ssd": True,
                "is_nvme": False,
                "speed_tier": 2,
                "est_write_mbps": 400,
                "free_gb": round(usage.free / (1024.0 ** 3), 1),
                "total_gb": round(usage.total / (1024.0 ** 3), 1),
            }
        )

    drives = _refresh_free_space(drives)
    with _DRIVE_CACHE_LOCK:
        _MEMORY_DRIVES = list(drives)
    if cp is not None and drives:
        try:
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(
                json.dumps(
                    {
                        "timestamp": time.time(),
                        "machine_fingerprint": get_machine_fingerprint(),
                        "drives": drives,
                    },
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass
    return drives


def get_drive_info_for_path(path: Path, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Returns physical disk info for the drive containing `path`."""
    dl = _drive_letter_of(path)
    drives = detect_storage_drives(base_dir=base_dir, force_refresh=False)
    for d in drives:
        if str(d.get("drive_letter") or "").upper() == dl:
            return d
    return {
        "drive_letter": dl or "?",
        "root": f"{dl}:\\" if dl else str(path.anchor or "."),
        "disk_id": f"drive_{dl or 'default'}",
        "media_type": "Disk",
        "is_ssd": False,
        "is_nvme": False,
        "speed_tier": 1,
        "est_write_mbps": 140,
        "free_gb": 50.0,
        "total_gb": 500.0,
        "is_system_drive": False,
    }


def _is_writable_dir(candidate: Path) -> bool:
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / f".2t_wtest_{os.getpid()}_{threading.get_ident()}"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def pick_fastest_ssd_drive(
    base_dir: Optional[Path] = None,
    min_free_gb: float = 10.0,
    prefer_non_system: bool = True,
) -> Optional[Dict[str, Any]]:
    """Picks the fastest SSD/NVMe drive with at least `min_free_gb` free space."""
    drives = detect_storage_drives(base_dir=base_dir, force_refresh=False)
    ssds = [d for d in drives if d.get("is_ssd") and float(d.get("free_gb", 0.0)) >= min_free_gb]
    if not ssds:
        return None
    if prefer_non_system:
        non_sys = [d for d in ssds if not d.get("is_system_drive")]
        if non_sys:
            non_sys.sort(key=lambda x: (-int(x.get("speed_tier", 2)), -float(x.get("free_gb", 0.0))))
            return non_sys[0]
    ssds.sort(key=lambda x: (-int(x.get("speed_tier", 2)), -float(x.get("free_gb", 0.0))))
    return ssds[0]


def resolve_scratch_temp_root(
    default_temp_root: Path,
    output_dir: Path,
    storage_mode: str = "auto_boost",
    base_dir: Optional[Path] = None,
    min_free_gb: float = 6.0,
) -> Path:
    """
    Resolves the optimal Temp/Scratch root directory:
    - 'standard': strictly uses `default_temp_root`.
    - 'auto_boost' / 'ssd_direct' / 'multi_disk_stripe':
      1. Prefers the fastest SSD with >= `min_free_gb` free (e.g., F:\\2T_Rainsound_Cache)
         so FFmpeg reads tiles/audio from SSD without fighting the output HDD head!
      2. If no SSD has enough space, picks a DIFFERENT physical disk from `output_dir` so reads & writes
         occur on separate physical spindles!
      3. Falls back cleanly to `default_temp_root`.
    """
    mode = str(storage_mode or "auto_boost").strip().lower()
    if mode == "standard":
        default_temp_root.mkdir(parents=True, exist_ok=True)
        return default_temp_root

    # 1. Fastest available SSD
    ssd = pick_fastest_ssd_drive(base_dir=base_dir, min_free_gb=min_free_gb, prefer_non_system=True)
    if ssd is not None:
        cand = Path(ssd["root"]) / "2T_Rainsound_Cache"
        if _is_writable_dir(cand):
            return cand

    # 2. Separate physical spindle from output_dir
    out_info = get_drive_info_for_path(output_dir, base_dir=base_dir)
    out_disk_id = out_info.get("disk_id", "")
    drives = detect_storage_drives(base_dir=base_dir, force_refresh=False)
    others = [
        d
        for d in drives
        if d.get("disk_id") != out_disk_id
        and not d.get("is_system_drive")
        and float(d.get("free_gb", 0.0)) >= min_free_gb
    ]
    if others:
        cand = Path(others[0]["root"]) / "2T_Rainsound_Cache"
        if _is_writable_dir(cand):
            return cand

    default_temp_root.mkdir(parents=True, exist_ok=True)
    return default_temp_root


def resolve_batch_output_directories(
    primary_batch_dir: Path,
    storage_mode: str = "auto_boost",
    extra_drives: Optional[List[str]] = None,
    base_dir: Optional[Path] = None,
    min_free_gb: float = 12.0,
) -> List[Dict[str, Any]]:
    """
    Resolves weighted physical output targets for a batch export:
    - 'standard' / 'auto_boost': returns `[primary_batch_dir]`.
    - 'ssd_direct': routes directly to the fastest SSD (`<SSD>:\\2T_Rainsound_Output\\<batch_name>`) if available.
    - 'multi_disk_stripe': returns weighted physical drive targets across ALL eligible distinct physical disks
      (e.g., SSD F: weight=2, HDD E: weight=1, HDD D: weight=1 -> concurrent GPU workers write across ALL drives simultaneously!).
    """
    mode = str(storage_mode or "auto_boost").strip().lower()
    batch_folder_name = primary_batch_dir.name or "batch_export"

    if mode == "ssd_direct":
        ssd = pick_fastest_ssd_drive(base_dir=base_dir, min_free_gb=min_free_gb, prefer_non_system=True)
        if ssd is not None:
            ssd_dir = Path(ssd["root"]) / "2T_Rainsound_Output" / batch_folder_name
            if _is_writable_dir(ssd_dir):
                return [
                    {
                        "dir": ssd_dir,
                        "drive_letter": ssd["drive_letter"],
                        "disk_id": ssd["disk_id"],
                        "media_type": ssd["media_type"],
                        "is_ssd": True,
                        "weight": 3 if ssd.get("is_nvme") else 2,
                    }
                ]

    if mode == "multi_disk_stripe":
        drives = detect_storage_drives(base_dir=base_dir, force_refresh=False)
        wanted_letters = {
            str(x).replace(":", "").replace("\\", "").replace("/", "").strip().upper()
            for x in (extra_drives or [])
            if str(x).strip()
        }
        primary_info = get_drive_info_for_path(primary_batch_dir, base_dir=base_dir)
        primary_dl = str(primary_info.get("drive_letter") or "").upper()

        targets: List[Dict[str, Any]] = []
        seen_disks = set()

        # Sort drives fastest first (NVMe -> SATA SSD -> HDD)
        for d in drives:
            dl = str(d.get("drive_letter") or "").upper()
            disk_id = str(d.get("disk_id") or dl)
            if disk_id in seen_disks:
                continue
            if float(d.get("free_gb", 0.0)) < min_free_gb:
                continue
            # Avoid filling near-full system drive unless user explicitly selected it
            if d.get("is_system_drive") and dl not in wanted_letters and dl != primary_dl:
                if float(d.get("free_gb", 0.0)) < 40.0:
                    continue
            if wanted_letters and dl not in wanted_letters and dl != primary_dl:
                continue

            if dl == primary_dl:
                out_p = primary_batch_dir
            else:
                out_p = Path(d["root"]) / "2T_Rainsound_Output" / batch_folder_name
            if _is_writable_dir(out_p):
                seen_disks.add(disk_id)
                weight = 3 if d.get("is_nvme") else (2 if d.get("is_ssd") else 1)
                targets.append(
                    {
                        "dir": out_p,
                        "drive_letter": dl,
                        "disk_id": disk_id,
                        "media_type": d.get("media_type", "Disk"),
                        "is_ssd": bool(d.get("is_ssd")),
                        "weight": weight,
                    }
                )
        if targets:
            return targets

    primary_batch_dir.mkdir(parents=True, exist_ok=True)
    p_info = get_drive_info_for_path(primary_batch_dir, base_dir=base_dir)
    return [
        {
            "dir": primary_batch_dir,
            "drive_letter": p_info.get("drive_letter", "?"),
            "disk_id": p_info.get("disk_id", "disk_0"),
            "media_type": p_info.get("media_type", "Disk"),
            "is_ssd": bool(p_info.get("is_ssd")),
            "weight": 2 if p_info.get("is_ssd") else 1,
        }
    ]


def estimate_mp4_moov_size(total_duration_sec: float, fps: int = 24) -> int:
    """
    Computes a safe generous MP4 front `moov` atom reservation in bytes for single-pass `-moov_size` faststart.
    Eliminates FFmpeg's slow 2nd-pass full-file read+rewrite (`-movflags +faststart`), cutting disk I/O by ~67%!
    - Video sample tables: ~24 bytes/frame
    - Audio AAC sample tables (48kHz / 1024 = 46.875 pkt/s): ~550 bytes/sec
    - Generous 2 MB safety headroom.
    """
    dur = max(1.0, float(total_duration_sec))
    fps_safe = max(1, int(fps))
    per_sec = fps_safe * 24 + 560
    return int(dur * per_sec) + 2_000_000


@contextmanager
def acquire_physical_disk_mux_slot(
    output_path: Path,
    base_dir: Optional[Path] = None,
    heavy_write: bool = False,
):
    """
    Per-physical-disk I/O concurrency governor for heavy final MP4 muxing:
    - Spinning HDD: 1 sequential mux writer per physical spindle at a time (keeps peak 150+ MB/s instead of 20 MB/s thrashing!).
    - SATA SSD: 1 writer for giant multi-GB Motion files (prevents DRAM-less TLC SLC-cache collapse), 2 for lighter streams.
    - NVMe SSD: up to 4 concurrent mux writers.
    GPU encoding, Intro rendering, and Audio prep still run 100% unconstrained in parallel across all GPUs!
    """
    info = get_drive_info_for_path(output_path, base_dir=base_dir)
    disk_key = str(info.get("disk_id") or info.get("drive_letter") or "default")
    if info.get("is_nvme"):
        limit = 4
    elif info.get("is_ssd"):
        limit = 1 if heavy_write else 2
    else:
        limit = 1

    gate_key = f"{disk_key}:{'h' if (info.get('is_ssd') and not info.get('is_nvme') and heavy_write) else 'std'}"
    with _MUX_GATES_LOCK:
        sem = _MUX_GATES.get(gate_key)
        if sem is None:
            sem = threading.Semaphore(limit)
            _MUX_GATES[gate_key] = sem

    sem.acquire()
    try:
        yield info
    finally:
        sem.release()


def format_storage_tooltip(base_dir: Optional[Path] = None, storage_mode: str = "auto_boost") -> str:
    """Builds a concise Vietnamese tooltip listing all detected SSD/HDD drives and active acceleration mode."""
    drives = detect_storage_drives(base_dir=base_dir, force_refresh=False)
    mode_lbl = STORAGE_MODE_LABELS_VN.get(storage_mode, storage_mode)
    lines = [f"Tăng tốc Ổ đĩa I/O: {mode_lbl}"]
    if drives:
        agg_mbps = sum(
            int(d.get("est_write_mbps", 125))
            for d in drives
            if float(d.get("free_gb", 0.0)) >= 10.0 and not (d.get("is_system_drive") and float(d.get("free_gb", 0.0)) < 25.0)
        )
        lines.append(f"Tổng băng thông ghi khả dụng: ~{agg_mbps} MB/s ({len(drives)} ổ đĩa):")
        for d in drives:
            tag = " [Hệ thống]" if d.get("is_system_drive") else ""
            lines.append(
                f"• Ổ {d['drive_letter']}: {d['media_type']} — Trống {d['free_gb']:.1f}/{d['total_gb']:.0f} GB (~{d['est_write_mbps']} MB/s){tag}"
            )
    lines.append("• Tự động dùng 1-Pass MP4 Faststart (-moov_size) giảm 67% lượng ghi ổ cứng!")
    return "\n".join(lines)


def prune_stale_caches(
    base_dir: Optional[Path] = None,
    max_cache_age_hours: float = 24.0,
    max_total_cache_mb: float = 256.0,
    clear_previews: bool = False,
) -> Dict[str, Any]:
    """
    Tự động tối ưu bộ nhớ đệm (LRU + giới hạn dung lượng) cho toàn bộ ổ đĩa & thư mục temp:
    - Xóa các thư mục `row_*` bị bỏ sót sau khi hủy render.
    - Giới hạn bộ nhớ đệm nghe thử `temp/previews` (<= 24 MB hoặc dọn sạch khi đóng app).
    - Giới hạn bộ nhớ đệm shared tile/audio (`2T_Rainsound_Cache` trên các ổ + `temp/`) theo tuổi & trần dung lượng LRU.
    """
    freed_bytes = 0
    removed_items = 0
    now = time.time()
    max_age_sec = max(60.0, float(max_cache_age_hours) * 3600.0)
    max_bytes = int(max(16.0, float(max_total_cache_mb)) * 1024 * 1024)

    cache_roots: List[Path] = []
    if base_dir is not None:
        tdir = Path(base_dir) / "temp"
        if tdir.is_dir():
            cache_roots.append(tdir)
    for d in detect_storage_drives(base_dir=base_dir, force_refresh=False):
        croot = Path(d["root"]) / "2T_Rainsound_Cache"
        if croot.is_dir() and croot not in cache_roots:
            cache_roots.append(croot)

    # 1. Xử lý bộ nhớ đệm nghe thử WAV (temp/previews)
    if base_dir is not None:
        prev_dir = Path(base_dir) / "temp" / "previews"
        if prev_dir.is_dir():
            wavs = sorted(
                (p for p in prev_dir.iterdir() if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            acc_prev = 0
            for p in wavs:
                try:
                    st = p.stat()
                    too_old = (now - st.st_mtime) > max_age_sec
                    over_cap = (acc_prev + st.st_size) > (24 * 1024 * 1024)
                    if clear_previews or too_old or over_cap:
                        p.unlink(missing_ok=True)
                        freed_bytes += st.st_size
                        removed_items += 1
                    else:
                        acc_prev += st.st_size
                except Exception:
                    continue

    # 2. Dọn thư mục tạm `row_*` bị bỏ sót và gom danh sách file cache dùng chung để kiểm soát trần LRU
    shared_files: List[Tuple[float, int, Path]] = []
    for root in cache_roots:
        try:
            for entry in list(root.iterdir()):
                if entry.is_dir() and entry.name.startswith("row_"):
                    try:
                        sz = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
                        shutil.rmtree(entry, ignore_errors=True)
                        freed_bytes += sz
                        removed_items += 1
                    except Exception:
                        pass
                elif entry.is_dir() and entry.name in ("_audio_shared_cache", "_motion_shared_tiles", "_black_shared_tiles"):
                    for f in entry.iterdir():
                        if f.is_file():
                            try:
                                st = f.stat()
                                if (now - st.st_mtime) > max_age_sec:
                                    f.unlink(missing_ok=True)
                                    freed_bytes += st.st_size
                                    removed_items += 1
                                else:
                                    shared_files.append((st.st_mtime, st.st_size, f))
                            except Exception:
                                continue
        except Exception:
            continue

    # 3. Cắt LRU nếu tổng bộ nhớ đệm shared tile vượt quá `max_total_cache_mb`
    shared_files.sort(key=lambda x: x[0], reverse=True)
    kept_bytes = 0
    for _mtime, sz, fpath in shared_files:
        if kept_bytes + sz > max_bytes:
            try:
                fpath.unlink(missing_ok=True)
                freed_bytes += sz
                removed_items += 1
            except Exception:
                pass
        else:
            kept_bytes += sz

    return {
        "freed_mb": round(freed_bytes / (1024.0 * 1024.0), 2),
        "removed_items": removed_items,
        "kept_cache_mb": round(kept_bytes / (1024.0 * 1024.0), 2),
    }
