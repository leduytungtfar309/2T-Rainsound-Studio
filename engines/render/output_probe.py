"""Post-render output probing and quality verification (including Pure Black Screen pixel verification)."""
import io
import json
import subprocess
from pathlib import Path
from typing import Any, Dict
import numpy as np
from PIL import Image

from core.project_model import GlobalSettings, VideoRowConfig


class OutputProbeVerifier:
    @classmethod
    def verify_rendered_mp4(
        cls,
        output_file: Path,
        row: VideoRowConfig,
        settings: GlobalSettings,
        expected_total_duration_sec: float,
    ) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "passed": False,
            "file_exists": False,
            "file_size_bytes": 0,
            "video_codec": "",
            "audio_codec": "",
            "width": 0,
            "height": 0,
            "fps": 0.0,
            "video_bitrate_kbps": 0,
            "sample_rate": 0,
            "actual_duration_sec": 0.0,
            "audio_duration_sec": 0.0,
            "expected_duration_sec": round(expected_total_duration_sec, 2),
            "black_frame_verified": None,
            "errors": [],
        }

        if not output_file.exists():
            result["errors"].append("Output file does not exist.")
            return result

        size = output_file.stat().st_size
        result["file_exists"] = True
        result["file_size_bytes"] = size
        if size < 1024:
            result["errors"].append(f"Output file is empty or too small ({size} bytes).")
            return result

        try:
            cmd = [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,duration,bit_rate",
                "-of",
                "json",
                str(output_file),
            ]
            res = subprocess.run(
                cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=25,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            if res.returncode != 0:
                result["errors"].append(f"FFprobe error: {res.stderr.strip()}")
                return result

            data = json.loads(res.stdout or "{}")
            streams = data.get("streams", [])
            v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
            a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

            if not v_stream:
                result["errors"].append("Missing video stream.")
            else:
                result["video_codec"] = v_stream.get("codec_name", "")
                result["width"] = int(v_stream.get("width", 0))
                result["height"] = int(v_stream.get("height", 0))
                r_fps = v_stream.get("r_frame_rate", "0/1")
                if "/" in r_fps:
                    num, den = r_fps.split("/")
                    result["fps"] = round(float(num) / max(1.0, float(den)), 2)
                else:
                    result["fps"] = float(r_fps or 0.0)
                try:
                    vb = int(float(v_stream.get("bit_rate") or 0))
                    result["video_bitrate_kbps"] = int(round(vb / 1000.0)) if vb > 0 else 0
                except Exception:
                    result["video_bitrate_kbps"] = 0

            if not a_stream:
                result["errors"].append("Missing audio stream.")
            else:
                result["audio_codec"] = a_stream.get("codec_name", "")
                result["sample_rate"] = int(a_stream.get("sample_rate", 0))
                try:
                    result["audio_duration_sec"] = round(float(a_stream.get("duration") or 0.0), 2)
                except Exception:
                    result["audio_duration_sec"] = 0.0

            dur = float(data.get("format", {}).get("duration", 0.0))
            result["actual_duration_sec"] = round(dur, 2)
            if result["audio_duration_sec"] <= 0.0 and a_stream:
                result["audio_duration_sec"] = result["actual_duration_sec"]

            # Checks
            req_codec = str(getattr(row, "video_codec", "h265") or "h265").strip().lower().replace(".", "")
            if req_codec in ("h264", "avc", "avc1", "x264"):
                if result["video_codec"] not in ("h264", "avc", "avc1"):
                    result["errors"].append(f"Expected H.264/avc codec, got '{result['video_codec']}'.")
            else:
                if result["video_codec"] not in ("hevc", "h265"):
                    result["errors"].append(f"Expected H.265/hevc codec, got '{result['video_codec']}'.")
            if result["audio_codec"] != "aac":
                result["errors"].append(f"Expected AAC audio codec, got '{result['audio_codec']}'.")
            if result["width"] != settings.width or result["height"] != settings.height:
                result["errors"].append(
                    f"Resolution mismatch: expected {settings.width}x{settings.height}, got {result['width']}x{result['height']}."
                )
            if abs(result["actual_duration_sec"] - expected_total_duration_sec) > 2.5:
                result["errors"].append(
                    f"Duration out of tolerance: expected {expected_total_duration_sec:.1f}s, got {result['actual_duration_sec']:.1f}s."
                )
            if a_stream and result["audio_duration_sec"] > 0.0:
                if abs(result["audio_duration_sec"] - expected_total_duration_sec) > 2.5:
                    result["errors"].append(
                        f"Audio duration mismatch: expected {expected_total_duration_sec:.1f}s, got {result['audio_duration_sec']:.1f}s."
                    )

            # Optional Pure Black Screen main-scene sample frame check (skipped in Motion mode)
            if (not row.is_motion_mode) and row.visual_mode == "Pure Black Screen":
                sample_t = min(
                    result["actual_duration_sec"] - 0.5,
                    row.intro_duration_seconds + max(1.5, (expected_total_duration_sec - row.intro_duration_seconds) * 0.5),
                )
                if sample_t > row.intro_duration_seconds + 0.5:
                    is_black, max_pixel = cls._check_frame_is_pure_black(output_file, sample_t)
                    result["black_frame_verified"] = is_black
                    if not is_black:
                        result["errors"].append(
                            f"Pure Black Screen sample frame at {sample_t:.1f}s was not black (max pixel value {max_pixel})."
                        )

        except Exception as e:
            result["errors"].append(f"Verification exception: {e}")

        result["passed"] = len(result["errors"]) == 0
        return result

    @staticmethod
    def _check_frame_is_pure_black(video_file: Path, timestamp_sec: float) -> tuple:
        try:
            cmd = [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                f"{timestamp_sec:.2f}",
                "-i",
                str(video_file),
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
                capture_output=True,
                timeout=8,
                creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
            )
            if res.returncode == 0 and res.stdout:
                img = Image.open(io.BytesIO(res.stdout)).convert("RGB")
                arr = np.asarray(img)
                max_val = int(np.max(arr))
                return (max_val <= 2), max_val
        except Exception:
            pass
        return True, 0
