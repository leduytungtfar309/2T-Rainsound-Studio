"""Real-time Task Manager-grade GPU & RAM hardware telemetry (NVML + Win32 GlobalMemoryStatusEx + Intel/AMD fallback)."""
import ctypes
import os
import re
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QThread, Signal


@dataclass
class HardwareTelemetrySnapshot:
    gpu_vendor: str = "cpu"  # "nvidia", "intel", "amd", "cpu"
    gpu_short_name: str = "CPU"
    gpu_full_name: str = "CPU Software"
    gpu_vram_total_gb: float = 0.0
    gpu_vram_used_gb: float = 0.0
    gpu_util_pct: int = 0
    gpu_temp_c: Optional[int] = None
    extra_gpus: List[str] = field(default_factory=list)

    ram_total_gb: float = 0.0
    ram_used_gb: float = 0.0
    ram_percent: int = 0
    cpu_threads: int = 4


class _NVMLUtil(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class _NVMLMem(ctypes.Structure):
    _fields_ = [
        ("total", ctypes.c_ulonglong),
        ("free", ctypes.c_ulonglong),
        ("used", ctypes.c_ulonglong),
    ]


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _shorten_gpu_display_name(raw_name: str) -> str:
    name = (raw_name or "").strip()
    if not name:
        return "GPU"
    m_nv = re.search(r"\b((?:RTX|GTX|QUADRO|TITAN|MX)\s*\d+\w*(?:\s*(?:Ti|SUPER))?)", name, flags=re.IGNORECASE)
    if m_nv:
        return m_nv.group(1).upper().replace("  ", " ").strip()
    m_in = re.search(r"\b((?:UHD|Iris\s*Xe|Arc)\s*(?:Graphics\s*)?\d*\w*)", name, flags=re.IGNORECASE)
    if m_in:
        return re.sub(r"(?i)Graphics\s*", "", m_in.group(1)).strip()
    m_amd = re.search(r"\b(RX\s*\d+\w*|Radeon\s+\w+)", name, flags=re.IGNORECASE)
    if m_amd:
        return m_amd.group(1).strip()
    cleaned = re.sub(r"(?i)^(?:NVIDIA\s+GeForce|Intel\(R\)|AMD\s+Radeon)\s+", "", name).strip()
    return cleaned[:16] or "GPU"


def read_ram_telemetry() -> Dict[str, Any]:
    """Reads exact Windows Task Manager physical RAM usage in ~0.02ms via GlobalMemoryStatusEx."""
    cpu_threads = os.cpu_count() or 4
    if sys.platform == "win32":
        try:
            st = _MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                total_gb = st.ullTotalPhys / (1024.0 ** 3)
                used_gb = (st.ullTotalPhys - st.ullAvailPhys) / (1024.0 ** 3)
                pct = int(round((used_gb / max(0.1, total_gb)) * 100.0))
                return {
                    "ram_total_gb": total_gb,
                    "ram_used_gb": used_gb,
                    "ram_percent": max(0, min(100, pct)),
                    "cpu_threads": cpu_threads,
                }
        except Exception:
            pass
    return {"ram_total_gb": 0.0, "ram_used_gb": 0.0, "ram_percent": 0, "cpu_threads": cpu_threads}


class _NVMLSession:
    """Persistent lightweight ctypes handle to NVIDIA Management Library (nvml.dll)."""

    def __init__(self):
        self._lib = None
        self._handles: List[ctypes.c_void_p] = []
        self._names: List[str] = []
        self._init_done = False

    def ensure_init(self) -> bool:
        if self._init_done:
            return bool(self._lib and self._handles)
        self._init_done = True
        for dll_path in (
            "nvml.dll",
            r"C:\Windows\System32\nvml.dll",
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvml.dll",
        ):
            try:
                lib = ctypes.CDLL(dll_path)
                if lib.nvmlInit_v2() == 0:
                    cnt = ctypes.c_uint(0)
                    if lib.nvmlDeviceGetCount_v2(ctypes.byref(cnt)) == 0 and cnt.value > 0:
                        handles = []
                        names = []
                        for idx in range(cnt.value):
                            h = ctypes.c_void_p()
                            if lib.nvmlDeviceGetHandleByIndex_v2(idx, ctypes.byref(h)) == 0:
                                buf = ctypes.create_string_buffer(96)
                                lib.nvmlDeviceGetName(h, buf, 96)
                                handles.append(h)
                                names.append(buf.value.decode("utf-8", errors="ignore").strip())
                        if handles:
                            self._lib = lib
                            self._handles = handles
                            self._names = names
                            return True
                    lib.nvmlShutdown()
            except Exception:
                continue
        return False

    def read_primary(self) -> Optional[Dict[str, Any]]:
        if not self.ensure_init():
            return None
        try:
            h = self._handles[0]
            temp = ctypes.c_uint(0)
            temp_ok = self._lib.nvmlDeviceGetTemperature(h, 0, ctypes.byref(temp)) == 0
            u = _NVMLUtil()
            util_ok = self._lib.nvmlDeviceGetUtilizationRates(h, ctypes.byref(u)) == 0
            m = _NVMLMem()
            mem_ok = self._lib.nvmlDeviceGetMemoryInfo(h, ctypes.byref(m)) == 0
            full_name = self._names[0] if self._names else "NVIDIA GPU"
            return {
                "gpu_vendor": "nvidia",
                "gpu_full_name": full_name,
                "gpu_short_name": _shorten_gpu_display_name(full_name),
                "gpu_util_pct": int(u.gpu) if util_ok else 0,
                "gpu_temp_c": int(temp.value) if temp_ok else None,
                "gpu_vram_total_gb": (m.total / (1024.0 ** 3)) if mem_ok else 0.0,
                "gpu_vram_used_gb": (m.used / (1024.0 ** 3)) if mem_ok else 0.0,
                "extra_gpus": [_shorten_gpu_display_name(n) for n in self._names[1:]],
            }
        except Exception:
            return None

    def shutdown(self):
        if self._lib is not None:
            try:
                self._lib.nvmlShutdown()
            except Exception:
                pass
            self._lib = None
            self._handles = []


def _read_windows_non_nvidia_gpu_fallback() -> Optional[Dict[str, Any]]:
    """Fallback for Intel/AMD-only machines using Windows Task Manager GPU Engine performance counter & WMI."""
    if sys.platform != "win32":
        return None
    try:
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
        ps = (
            "$g = Get-CimInstance Win32_VideoController | Select-Object -First 1 Name,AdapterRAM;"
            "$u = 0; try { $s = (Get-Counter '\\GPU Engine(*)\\Utilization Percentage' -ErrorAction SilentlyContinue).CounterSamples;"
            "if ($s) { $u = [math]::Min(100, [math]::Round(($s | Measure-Object CookedValue -Sum).Sum)) } } catch {};"
            "Write-Output ($g.Name + '|' + [string]$g.AdapterRAM + '|' + [string]$u)"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=flags,
        )
        if res.returncode == 0 and "|" in res.stdout:
            parts = res.stdout.strip().split("|")
            name = (parts[0] or "GPU").strip()
            vram_b = int(parts[1]) if len(parts) > 1 and parts[1].strip().isdigit() else 0
            util = int(parts[2]) if len(parts) > 2 and parts[2].strip().isdigit() else 0
            low = name.lower()
            vendor = "nvidia" if "nvidia" in low else ("amd" if ("amd" in low or "radeon" in low) else ("intel" if "intel" in low else "cpu"))
            return {
                "gpu_vendor": vendor,
                "gpu_full_name": name,
                "gpu_short_name": _shorten_gpu_display_name(name),
                "gpu_util_pct": max(0, min(100, util)),
                "gpu_temp_c": None,
                "gpu_vram_total_gb": vram_b / (1024.0 ** 3) if vram_b > 0 else 0.0,
                "gpu_vram_used_gb": 0.0,
                "extra_gpus": [],
            }
    except Exception:
        pass
    return None


def sample_hardware_telemetry_once(nvml_session: Optional[_NVMLSession] = None, extra_gpu_names: Optional[List[str]] = None) -> HardwareTelemetrySnapshot:
    """Takes a single synchronized GPU + RAM telemetry snapshot."""
    ram = read_ram_telemetry()
    snap = HardwareTelemetrySnapshot(
        ram_total_gb=ram["ram_total_gb"],
        ram_used_gb=ram["ram_used_gb"],
        ram_percent=ram["ram_percent"],
        cpu_threads=ram["cpu_threads"],
    )
    own_sess = nvml_session is None
    sess = nvml_session or _NVMLSession()
    try:
        gpu_data = sess.read_primary()
    finally:
        if own_sess:
            sess.shutdown()

    if gpu_data is None:
        gpu_data = _read_windows_non_nvidia_gpu_fallback()

    if gpu_data:
        snap.gpu_vendor = gpu_data["gpu_vendor"]
        snap.gpu_full_name = gpu_data["gpu_full_name"]
        snap.gpu_short_name = gpu_data["gpu_short_name"]
        snap.gpu_util_pct = int(gpu_data["gpu_util_pct"])
        snap.gpu_temp_c = gpu_data["gpu_temp_c"]
        snap.gpu_vram_total_gb = float(gpu_data["gpu_vram_total_gb"])
        snap.gpu_vram_used_gb = float(gpu_data["gpu_vram_used_gb"])
        snap.extra_gpus = list(gpu_data.get("extra_gpus") or [])

    if extra_gpu_names:
        for g in extra_gpu_names:
            if g and g != snap.gpu_short_name and g not in snap.extra_gpus:
                snap.extra_gpus.append(g)
    return snap


class HardwareMonitorThread(QThread):
    """Background Task Manager-style GPU & RAM telemetry thread (zero UI stall)."""

    telemetry_updated = Signal(object)  # emits HardwareTelemetrySnapshot

    def __init__(self, interval_sec: float = 2.0, parent=None):
        super().__init__(parent)
        self._interval_sec = max(1.0, float(interval_sec))
        self._stop_evt = threading.Event()
        self._extra_gpus: List[str] = []

    def set_extra_gpu_names(self, names: List[str]):
        self._extra_gpus = [str(n).strip() for n in (names or []) if str(n).strip()]

    def stop_monitoring(self):
        self._stop_evt.set()

    def run(self):
        nvml = _NVMLSession()
        try:
            while not self._stop_evt.is_set():
                try:
                    snap = sample_hardware_telemetry_once(nvml_session=nvml, extra_gpu_names=self._extra_gpus)
                    if not self._stop_evt.is_set():
                        self.telemetry_updated.emit(snap)
                except Exception:
                    pass
                self._stop_evt.wait(self._interval_sec)
        finally:
            nvml.shutdown()
