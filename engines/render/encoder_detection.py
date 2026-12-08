"""Runtime FFmpeg & Multi-GPU H.265 encoder detection (NVENC, Intel QSV, AMD AMF, libx265) with parallel probing."""
from concurrent.futures import ThreadPoolExecutor
import os
import shutil
import subprocess
from typing import Dict, List, Tuple


class EncoderDetector:
    _cached_info: Dict[str, any] = {}

    @classmethod
    def ensure_ffmpeg_on_path(cls) -> None:
        """
        Ưu tiên nạp thư mục bin/ đi kèm bộ cài đặt (portable ffmpeg.exe/ffprobe.exe cạnh ứng dụng),
        sau đó làm mới PATH từ Windows Registry nếu chưa có ffmpeg/ffprobe.
        """
        try:
            from core.runtime_paths import get_app_base_dir, get_bundle_dir

            portable_bins = []
            for root in (get_app_base_dir(), get_bundle_dir()):
                bdir = root / "bin"
                if bdir.is_dir():
                    portable_bins.append(str(bdir))
            if portable_bins:
                cur = os.environ.get("PATH", "")
                cur_parts = [p for p in cur.split(os.pathsep) if p]
                seen_p = {os.path.normcase(os.path.normpath(p)) for p in cur_parts}
                prepend = [b for b in portable_bins if os.path.normcase(os.path.normpath(b)) not in seen_p]
                if prepend:
                    os.environ["PATH"] = os.pathsep.join(prepend + cur_parts)
        except Exception:
            pass

        if shutil.which("ffmpeg") and shutil.which("ffprobe"):
            return
        if os.name != "nt":
            return
        try:
            import winreg

            extra_dirs: List[str] = []
            reg_locations = [
                (winreg.HKEY_CURRENT_USER, r"Environment"),
                (
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
                ),
            ]
            for hive, subkey in reg_locations:
                try:
                    with winreg.OpenKey(hive, subkey) as key:
                        val, _ = winreg.QueryValueEx(key, "Path")
                        if isinstance(val, str):
                            for entry in val.split(";"):
                                expanded = os.path.expandvars(entry.strip().strip('"'))
                                if expanded and os.path.isdir(expanded):
                                    extra_dirs.append(expanded)
                except OSError:
                    continue

            current_parts = [p for p in os.environ.get("PATH", "").split(";") if p]
            seen = {os.path.normcase(os.path.normpath(p)) for p in current_parts}
            added: List[str] = []
            for d in extra_dirs:
                norm_d = os.path.normcase(os.path.normpath(d))
                if norm_d not in seen:
                    seen.add(norm_d)
                    added.append(d)
            if added:
                os.environ["PATH"] = os.pathsep.join(current_parts + added)
        except Exception:
            pass

    @classmethod
    def detect(cls, force_refresh: bool = False) -> Dict[str, any]:
        if cls._cached_info and not force_refresh:
            return cls._cached_info

        cls.ensure_ffmpeg_on_path()
        ffmpeg_path = shutil.which("ffmpeg")
        ffprobe_path = shutil.which("ffprobe")
        info = {
            "ffmpeg_installed": bool(ffmpeg_path),
            "ffprobe_installed": bool(ffprobe_path),
            "ffmpeg_path": ffmpeg_path or "",
            "libx265_available": False,
            "hevc_nvenc_available": False,
            "hevc_qsv_available": False,
            "hevc_amf_available": False,
            "hardware_encoders": [],
            "multi_gpu_available": False,
            "available_encoders": [],
            "recommended_encoder": "libx265",
            "status_message": "",
        }

        if not ffmpeg_path:
            info["status_message"] = "FFmpeg executable not found on system PATH."
            cls._cached_info = info
            return info

        # Probe all 4 encoders IN PARALLEL for ~3x faster hardware discovery!
        targets = ("hevc_nvenc", "hevc_qsv", "hevc_amf", "libx265")
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = dict(zip(targets, pool.map(cls._probe_encoder, targets)))

        info["hevc_nvenc_available"] = bool(results["hevc_nvenc"])
        info["hevc_qsv_available"] = bool(results["hevc_qsv"])
        info["hevc_amf_available"] = bool(results["hevc_amf"])
        info["libx265_available"] = bool(results["libx265"])

        hw_encs: List[str] = []
        for enc_name in ("hevc_nvenc", "hevc_qsv", "hevc_amf"):
            if results[enc_name]:
                hw_encs.append(enc_name)
                info["available_encoders"].append(enc_name)
        if results["libx265"]:
            info["available_encoders"].append("libx265")

        info["hardware_encoders"] = hw_encs
        info["multi_gpu_available"] = len(hw_encs) >= 2
        info["parallel_gpu_capable"] = len(hw_encs) >= 1

        if info["multi_gpu_available"]:
            info["recommended_encoder"] = "multi_gpu"
            info["status_message"] = f"FFmpeg OK | Multi-GPU ready ({' + '.join(hw_encs)})."
        elif info["hevc_nvenc_available"]:
            info["recommended_encoder"] = "multi_gpu"
            info["status_message"] = "FFmpeg OK | NVIDIA NVENC (hevc_nvenc • Auto Max-GPU parallel) available."
        elif info["hevc_amf_available"]:
            info["recommended_encoder"] = "multi_gpu"
            info["status_message"] = "FFmpeg OK | AMD AMF (hevc_amf • Auto Max-GPU parallel) available."
        elif info["hevc_qsv_available"]:
            info["recommended_encoder"] = "multi_gpu"
            info["status_message"] = "FFmpeg OK | Intel QuickSync (hevc_qsv • Auto Max-GPU parallel) available."
        elif info["libx265_available"]:
            info["recommended_encoder"] = "libx265"
            info["status_message"] = "FFmpeg OK | libx265 software H.265 available."
        else:
            info["status_message"] = "FFmpeg found, but no H.265 encoder could encode a test stream."

        cls._cached_info = info
        return info

    @staticmethod
    def _probe_encoder(encoder_name: str) -> bool:
        try:
            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=256x256:d=0.1:r=24",
                "-c:v",
                encoder_name,
                "-f",
                "null",
                "-",
            ]
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            return res.returncode == 0
        except Exception:
            return False
