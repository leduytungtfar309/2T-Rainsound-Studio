"""FFmpeg subprocess wrapper with progress parsing and cancellation support."""
import re
import subprocess
from typing import Callable, List, Optional


class FFmpegManager:
    DURATION_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")

    @classmethod
    def run_command_with_progress(
        cls,
        cmd: List[str],
        total_duration_sec: float,
        progress_callback: Optional[Callable[[float], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> tuple:
        """
        Executes an FFmpeg command, parses `time=HH:MM:SS.xx` from stderr to emit 0..100 progress,
        and terminates cleanly if `cancel_check()` returns True.
        """
        safe_cmd = list(cmd)
        if safe_cmd and safe_cmd[0].lower().endswith("ffmpeg") and "-nostdin" not in safe_cmd:
            safe_cmd.insert(1, "-nostdin")
        proc = subprocess.Popen(
            safe_cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )

        stderr_lines: List[str] = []
        try:
            if proc.stderr:
                for line in proc.stderr:
                    stderr_lines.append(line)
                    if cancel_check and cancel_check():
                        proc.kill()
                        return False, "Render cancelled by user."
                    m = cls.DURATION_RE.search(line)
                    if m and total_duration_sec > 0 and progress_callback:
                        hrs = int(m.group(1))
                        mins = int(m.group(2))
                        secs = float(m.group(3))
                        elapsed = hrs * 3600 + mins * 60 + secs
                        pct = min(99.0, max(0.0, (elapsed / total_duration_sec) * 100.0))
                        progress_callback(pct)
        except Exception as e:
            proc.kill()
            return False, f"FFmpeg execution exception: {e}"

        ret = proc.wait()
        if cancel_check and cancel_check():
            return False, "Render cancelled by user."
        if ret != 0:
            tail = "".join(stderr_lines[-20:]).strip()
            return False, f"FFmpeg exited with code {ret}: {tail}"
        if progress_callback:
            progress_callback(100.0)
        return True, "Success"

    @staticmethod
    def format_cmd_for_manifest(cmd: List[str]) -> str:
        return " ".join(f'"{c}"' if " " in c else c for c in cmd)
