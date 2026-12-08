"""Subtle, seamlessly looping 'Rain on Black' visual generator."""
import subprocess
from pathlib import Path
from typing import List
import numpy as np
from PIL import Image, ImageDraw

from core.project_model import GlobalSettings, VideoRowConfig


class RainVisualGenerator:
    def generate_particles(self, row: VideoRowConfig, width: int, height: int):
        """
        Generates deterministic rain particle trajectories that wrap an integer number
        of cycles over `n_frames` so frame 0 and frame N are 100% seamlessly periodic.
        """
        rng = np.random.default_rng(int(row.random_seed) + 999)
        base_count = max(25, int(row.rain_particle_count * max(0.2, row.rain_density * 1.6)))
        scale = height / 1080.0

        x0 = rng.uniform(0, width, size=base_count)
        y0 = rng.uniform(0, height, size=base_count)

        # Integer vertical cycles per loop (between 2 and 6 full screen drops per loop)
        min_cycles = max(1, int(2 + row.rain_speed * 2))
        max_cycles = max(min_cycles + 1, int(4 + row.rain_speed * 5))
        cycles_y = rng.integers(min_cycles, max_cycles + 1, size=base_count)

        # Length and thickness of subtle rain streaks
        lengths = rng.uniform(22.0, 68.0, size=base_count) * (0.6 + 0.8 * row.rain_drop_size) * scale
        max_alpha = int(255 * max(0.06, min(0.65, row.rain_opacity)))
        alphas = rng.integers(max(12, max_alpha // 3), max(18, max_alpha + 1), size=base_count)
        widths = np.where(rng.uniform(0, 1, size=base_count) > 0.72, max(1, int(2 * scale)), 1)

        return x0, y0, cycles_y, lengths, alphas, widths

    def render_preview_frame(
        self, row: VideoRowConfig, width: int = 1920, height: int = 1080, phase: float = 0.25
    ) -> Image.Image:
        """Renders a single preview frame of Rain on Black (or Pure Black Screen)."""
        img = Image.new("RGBA", (width, height), (0, 0, 0, 255))
        if row.visual_mode == "Pure Black Screen":
            return img

        x0, y0, cycles_y, lengths, alphas, widths = self.generate_particles(row, width, height)
        draw = ImageDraw.Draw(img)

        for i in range(len(x0)):
            cy = (y0[i] + phase * cycles_y[i] * height) % height
            cx = (x0[i] - phase * cycles_y[i] * 36.0) % width
            L = float(lengths[i])
            dx = -L * 0.08
            dy = L
            a = int(alphas[i])
            color = (185, 205, 230, a)
            draw.line([(cx, cy), (cx + dx, cy + dy)], fill=color, width=int(widths[i]))
            if cy + dy > height:
                # Wrap streak across top boundary so loop boundary is seamless
                draw.line([(cx, cy - height), (cx + dx, cy - height + dy)], fill=color, width=int(widths[i]))

        return img

    def render_seamless_rain_loop_mp4(
        self,
        row: VideoRowConfig,
        settings: GlobalSettings,
        output_loop_mp4: Path,
    ) -> Path:
        """
        Streams seamlessly looping Rain-on-Black frames directly into FFmpeg via rawvideo pipe
        and encodes a compact H.265 loop tile matching the intro's codec parameters.
        """
        output_loop_mp4.parent.mkdir(parents=True, exist_ok=True)
        w, h = settings.width, settings.height
        fps = settings.fps
        gop = fps * 2
        loop_sec = max(4.0, float(row.rain_loop_seconds or settings.rain_loop_duration))
        n_frames = int(round(loop_sec * fps))

        x0, y0, cycles_y, lengths, alphas, widths = self.generate_particles(row, w, h)

        cmd: List[str] = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-r",
            str(fps),
            "-i",
            "-",
            "-an",
        ]

        from engines.render.gpu_accelerator import build_hevc_encoder_args

        cmd += build_hevc_encoder_args(
            encoder=settings.encoder,
            fps=fps,
            crf=settings.crf,
            encoder_preset=settings.encoder_preset,
            gpu_device_index=getattr(settings, "gpu_device_index", -1),
            video_codec=getattr(row, "video_codec", "h265"),
            rate_control=getattr(row, "rate_control", "vbr"),
            video_bitrate_kbps=getattr(row, "video_bitrate_kbps", 3500),
        )
        cmd.append(str(output_loop_mp4))

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
        )

        from concurrent.futures import ThreadPoolExecutor
        import os as _os

        def _render_rain_frame(f_idx: int) -> bytes:
            phase = f_idx / float(n_frames)
            img = Image.new("RGB", (w, h), (0, 0, 0))
            draw = ImageDraw.Draw(img)
            for i in range(len(x0)):
                cy = (y0[i] + phase * cycles_y[i] * h) % h
                cx = (x0[i] - phase * cycles_y[i] * 36.0) % w
                L = float(lengths[i])
                dx = -L * 0.08
                dy = L
                val = int(alphas[i] * 0.82)
                color = (int(val * 0.85), int(val * 0.92), val)
                draw.line([(cx, cy), (cx + dx, cy + dy)], fill=color, width=int(widths[i]))
                if cy + dy > h:
                    draw.line([(cx, cy - h), (cx + dx, cy - h + dy)], fill=color, width=int(widths[i]))
            return img.tobytes()

        workers = max(2, min(8, _os.cpu_count() or 4))
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                batch_sz = workers * 2
                for start_f in range(0, n_frames, batch_sz):
                    batch_indices = range(start_f, min(n_frames, start_f + batch_sz))
                    for raw_bytes in pool.map(_render_rain_frame, batch_indices):
                        if proc.stdin:
                            proc.stdin.write(raw_bytes)
            if proc.stdin:
                proc.stdin.close()
        except Exception as e:
            proc.kill()
            raise RuntimeError(f"Error streaming rain frames to FFmpeg: {e}")

        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"Rain loop encoding failed: {stderr_bytes.decode('utf-8', errors='ignore')}")
        return output_loop_mp4
