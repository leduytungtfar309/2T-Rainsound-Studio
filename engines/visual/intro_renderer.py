"""Intro Scene Renderer — Exact 16:9 vertical composition and MP4 segment builder."""
import os
import random
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

from core.project_model import GlobalSettings, VideoRowConfig, ICON_OPTIONS, ICON_LABELS_VN
from engines.visual.countdown_renderer import render_countdown_row_onto
from engines.visual.video_source import (
    build_intro_video_strip_filter,
    compute_intro_video_strip_rect,
    extract_blurred_video_strip_preview,
    normalize_intro_video_params,
)
from engines.visual.rain_visual_generator import RainVisualGenerator


FONT_LABELS_VN = {
    "SF-Pro-Display-Bold.otf": "San Francisco Pro Bold (Chuẩn Apple)",
    "SF-Pro-Display-Semibold.otf": "San Francisco Pro Semibold (Chuẩn Apple)",
    "SF-Pro-Display-Regular.otf": "San Francisco Pro Regular (Thanh thoát)",
    "SF-Pro-Text-Bold.otf": "SF Pro Text Bold (Gọn sắc nét)",
    "SF-Pro-Text-Semibold.otf": "SF Pro Text Semibold",
    "SF-Pro-Text-Medium.otf": "SF Pro Text Medium",
    "SF-Pro-Text-Regular.otf": "SF Pro Text Regular",
    "Arial-Bold.ttf": "Arial Bold (Mặc định sắc nét)",
    "Arial-Regular.ttf": "Arial Regular (Thanh gọn)",
    "Arial-Black.ttf": "Arial Black (Siêu đậm nổi bật)",
    "SegoeUI-Bold.ttf": "Segoe UI Bold (Hiện đại chuẩn Windows)",
    "SegoeUI-Regular.ttf": "Segoe UI Regular (Nhẹ nhàng)",
    "SegoeUI-Black.ttf": "Segoe UI Black (Đậm chắc)",
    "SegoeUI-Light.ttf": "Segoe UI Light (Mảnh thư giãn)",
    "Montserrat-Regular.ttf": "Montserrat (Tối giản sang trọng)",
    "Lato-Bold.ttf": "Lato Bold (Mềm mại cân đối)",
    "Lato-Black.ttf": "Lato Black (Tiêu đề lớn)",
    "Oswald-Regular.ttf": "Oswald (Cao gọn kiểu Poster)",
    "Averta-Bold.otf": "Averta Bold (Bo tròn hiện đại)",
    "Averta-ExtraBold.otf": "Averta ExtraBold (Nổi bật)",
    "SourceSansPro-Semibold.ttf": "Source Sans Pro Semibold",
    "SourceSansPro-Black.otf": "Source Sans Pro Black",
    "AdobeCleanBold.otf": "Adobe Clean Bold",
    "AdobeCleanSerifBold.otf": "Adobe Clean Serif Bold (Cổ điển)",
    "Bahnschrift.ttf": "Bahnschrift (Kỹ thuật hiện đại)",
    "Calibri-Bold.ttf": "Calibri Bold (Bo nhẹ)",
    "Georgia-Bold.ttf": "Georgia Bold (Serif sang trọng)",
    "Times-Bold.ttf": "Times New Roman Bold (Cổ điển)",
    "Rockwell-Bold.ttf": "Rockwell Bold (Slab Serif)",
    "Trebuchet-Bold.ttf": "Trebuchet MS Bold",
    "Verdana-Bold.ttf": "Verdana Bold (Rộng dễ đọc)",
    "Impact.ttf": "Impact (Siêu dày mạnh mẽ)",
    "Consolas-Bold.ttf": "Consolas Bold (Monospace)",
}


class IntroRenderer:
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.icons_dir = base_dir / "assets" / "icons"
        self.fonts_dir = base_dir / "assets" / "fonts"

    def resolve_font_path(self, font_name: str) -> Optional[Path]:
        if not font_name:
            return None
        p = Path(font_name)
        if p.is_file():
            return p
        local_user_fonts = Path(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts"))
        for folder in (self.fonts_dir, Path("C:/Windows/Fonts"), local_user_fonts):
            cand = folder / font_name
            if cand.is_file():
                return cand
        return None

    def list_available_fonts(self) -> List[Tuple[str, str]]:
        """Returns [(display_label, font_filename_or_path), ...] from assets/fonts."""
        self.fonts_dir.mkdir(parents=True, exist_ok=True)
        found: Dict[str, Path] = {}
        for ext in ("*.ttf", "*.otf", "*.TTF", "*.OTF"):
            for p in self.fonts_dir.glob(ext):
                if p.is_file():
                    found[p.name] = p

        ordered_keys: List[str] = [k for k in FONT_LABELS_VN if k in found]
        extra_keys = sorted(k for k in found if k not in FONT_LABELS_VN)
        result: List[Tuple[str, str]] = []
        for k in ordered_keys + extra_keys:
            label = FONT_LABELS_VN.get(k, Path(k).stem.replace("-", " ").replace("_", " "))
            result.append((label, k))
        return result

    def _load_font(self, font_name: str, size: int) -> ImageFont.FreeTypeFont:
        candidates: List[Path] = []
        resolved = self.resolve_font_path(font_name)
        if resolved is not None:
            candidates.append(resolved)
        candidates.extend([
            self.fonts_dir / "Arial-Bold.ttf",
            Path("C:/Windows/Fonts/arialbd.ttf"),
            Path("C:/Windows/Fonts/segoeuib.ttf"),
        ])
        for c in candidates:
            if c.exists():
                try:
                    return ImageFont.truetype(str(c), size=max(12, size))
                except Exception:
                    pass
        return ImageFont.load_default()

    def list_available_icons(self) -> List[Tuple[str, str]]:
        """Returns [(display_label, icon_filename), ...] with Studio + Microsoft Windows + custom PNGs (excludes ui_*)."""
        self.icons_dir.mkdir(parents=True, exist_ok=True)
        existing = {
            p.name
            for p in self.icons_dir.glob("*.png")
            if p.is_file() and not p.name.lower().startswith("ui_")
        }
        ordered = [name for name in ICON_OPTIONS if name in existing]
        extras = sorted(name for name in existing if name not in ICON_OPTIONS)
        result: List[Tuple[str, str]] = []
        for fname in ordered + extras:
            label = ICON_LABELS_VN.get(fname, Path(fname).stem.replace("_", " ").title())
            result.append((label, fname))
        if not result:
            for fname in ICON_OPTIONS:
                result.append((ICON_LABELS_VN.get(fname, fname), fname))
        return result

    def resolve_row_icons(self, row: VideoRowConfig) -> Tuple[str, str]:
        """Resolves left and right icon filenames (supporting deterministic random mode and Windows/custom icons)."""
        avail = [fname for _, fname in self.list_available_icons()]
        if row.random_icons and avail:
            rng = random.Random(int(row.random_seed) + 77)
            left = rng.choice(avail)
            right = rng.choice(avail)
            return left, right
        left = row.left_rain_icon if (self.icons_dir / row.left_rain_icon).is_file() else "rain_cloud.png"
        right = row.right_rain_icon if (self.icons_dir / row.right_rain_icon).is_file() else "rain_cloud.png"
        return left, right

    def _draw_aligned_text(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont,
        center_y: int,
        canvas_width: int,
        alignment: str = "center",
        scale: float = 1.0,
        fill_color: Tuple[int, int, int, int] = (255, 255, 255, 255),
        margin_x: int = 110,
        offset_x: int = 0,
        offset_y: int = 0,
        canvas_height: Optional[int] = None,
    ) -> Optional[Tuple[int, int, int, int]]:
        if not text:
            return None
        margin = int(max(20, min(420, int(margin_x))) * scale)
        max_w = max(int(200 * scale), canvas_width - 2 * margin)

        # Auto-wrap onto 2 lines if a single line is wider than safe canvas margins
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        lines = [text]
        if tw > max_w and " " in text:
            words = text.split(" ")
            mid = len(words) // 2
            lines = [" ".join(words[:mid]), " ".join(words[mid:])]

        line_heights = []
        line_widths = []
        bboxes = []
        for ln in lines:
            bb = draw.textbbox((0, 0), ln, font=font)
            bboxes.append(bb)
            line_widths.append(bb[2] - bb[0])
            line_heights.append(bb[3] - bb[1])

        gap = int(12 * scale)
        total_h = sum(line_heights) + gap * (len(lines) - 1)
        dx = int(round(int(offset_x) * scale))
        dy = int(round(int(offset_y) * scale))

        top_y = center_y + dy - total_h // 2
        if canvas_height is not None:
            top_y = max(4, min(max(4, canvas_height - total_h - 4), top_y))

        curr_y = top_y
        min_x = canvas_width
        max_x = 0

        for ln, lw, lh, bb in zip(lines, line_widths, line_heights, bboxes):
            if alignment == "left":
                tx = margin
            elif alignment == "right":
                tx = canvas_width - margin - lw
            else:
                tx = (canvas_width - lw) // 2
            tx = max(4, min(max(4, canvas_width - lw - 4), tx + dx))
            draw.text((tx, curr_y - bb[1]), ln, font=font, fill=fill_color)
            min_x = min(min_x, tx)
            max_x = max(max_x, tx + lw)
            curr_y += lh + gap

        return (int(min_x), int(top_y), max(1, int(max_x - min_x)), max(1, int(total_h)))

    def render_intro_overlay_frame(
        self,
        row: VideoRowConfig,
        countdown_value: int,
        width: int = 1920,
        height: int = 1080,
        transparent_for_video_composite: bool = False,
        include_preview_video_strip: bool = True,
        out_boxes: Optional[Dict[str, Tuple[int, int, int, int]]] = None,
        sub_progress: float = 0.0,
        precomputed_video_strip: Optional[Image.Image] = None,
        video_timestamp_sec: float = 0.0,
    ) -> Image.Image:
        """
        Renders a single frame of the Intro Scene at (width, height):
        1. Large top title
        2. Smaller subtitle directly underneath
        3. Countdown row: [Left Rain Icon]   [Countdown Number]   [Right Rain Icon]
        4. Large lower text line 1
        5. Smaller lower text line 2
        6. Optional blurred user-provided video strip near the bottom edge
        """
        scale = height / 1080.0
        bg_alpha = 0 if transparent_for_video_composite else 255
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, bg_alpha))

        # 6. Optional blurred intro video strip near the bottom edge (exact shared geometry & params)
        has_video = bool(row.intro_video_path and Path(row.intro_video_path).is_file())
        strip_x, strip_y, strip_w, strip_h = compute_intro_video_strip_rect(width, height)

        if not transparent_for_video_composite:
            strip_img: Optional[Image.Image] = None
            if precomputed_video_strip is not None:
                strip_img = precomputed_video_strip
                if strip_img.size != (strip_w, strip_h):
                    strip_img = strip_img.resize((strip_w, strip_h), Image.Resampling.BILINEAR)
                if strip_img.mode != "RGBA":
                    strip_img = strip_img.convert("RGBA")
            elif has_video and include_preview_video_strip:
                fit_mode, scaled_blur, opacity = normalize_intro_video_params(
                    fit_mode=row.intro_video_fit,
                    blur_radius=row.intro_video_blur,
                    opacity=row.intro_video_opacity,
                    canvas_height=height,
                )
                strip_img = extract_blurred_video_strip_preview(
                    row.intro_video_path,
                    target_width=strip_w,
                    strip_height=strip_h,
                    blur_radius=scaled_blur,
                    opacity=opacity,
                    fit_mode=fit_mode,
                    timestamp_sec=video_timestamp_sec,
                )
            if strip_img is not None:
                canvas.alpha_composite(strip_img, dest=(strip_x, strip_y))

        draw = ImageDraw.Draw(canvas)

        f_title = self._load_font(row.font_name, int(row.title_font_size * scale))
        f_sub = self._load_font(row.font_name, int(row.subtitle_font_size * scale))
        f_count = self._load_font(row.font_name, int(row.countdown_font_size * scale))
        f_low1 = self._load_font(row.font_name, int(row.lower1_font_size * scale))
        f_low2 = self._load_font(row.font_name, int(row.lower2_font_size * scale))

        # Vertical coordinates matching the reference layout
        y_title = int(height * 0.15)
        y_sub = int(height * 0.25)
        y_countdown = int(height * 0.44)
        y_low1 = int(height * 0.62)
        y_low2 = int(height * 0.71)

        # 1. Top Title
        b_title = self._draw_aligned_text(
            draw,
            row.intro_title,
            f_title,
            y_title,
            width,
            row.text_alignment,
            scale,
            fill_color=row.resolve_text_color_rgba("title"),
            margin_x=row.text_margin_x,
            offset_x=int(getattr(row, "title_offset_x", 0)),
            offset_y=int(getattr(row, "title_offset_y", 0)),
            canvas_height=height,
        )
        # 2. Subtitle
        b_sub = self._draw_aligned_text(
            draw,
            row.intro_subtitle,
            f_sub,
            y_sub,
            width,
            row.text_alignment,
            scale,
            fill_color=row.resolve_text_color_rgba("subtitle"),
            margin_x=row.text_margin_x,
            offset_x=int(getattr(row, "subtitle_offset_x", 0)),
            offset_y=int(getattr(row, "subtitle_offset_y", 0)),
            canvas_height=height,
        )

        # 3. Countdown Row between two rain icons (with custom icon offsets)
        left_icon_name, right_icon_name = self.resolve_row_icons(row)
        cd_boxes = render_countdown_row_onto(
            canvas=canvas,
            draw=draw,
            countdown_value=countdown_value,
            left_icon_path=self.icons_dir / left_icon_name,
            right_icon_path=self.icons_dir / right_icon_name,
            font=f_count,
            center_y=y_countdown,
            scale=scale,
            icon_size=row.icon_size,
            number_color=row.resolve_text_color_rgba("countdown"),
            left_offset=(
                int(getattr(row, "left_icon_offset_x", 0)),
                int(getattr(row, "left_icon_offset_y", 0)),
            ),
            right_offset=(
                int(getattr(row, "right_icon_offset_x", 0)),
                int(getattr(row, "right_icon_offset_y", 0)),
            ),
            countdown_offset=(
                int(getattr(row, "countdown_offset_x", 0)),
                int(getattr(row, "countdown_offset_y", 0)),
            ),
            countdown_style=str(getattr(row, "countdown_style", "classic") or "classic"),
            countdown_start=max(1, min(10, int(getattr(row, "countdown_start", 10)))),
            sub_progress=float(sub_progress),
        )

        # 4. Lower Text Line 1
        b_low1 = self._draw_aligned_text(
            draw,
            row.intro_lower_text_1,
            f_low1,
            y_low1,
            width,
            row.text_alignment,
            scale,
            fill_color=row.resolve_text_color_rgba("lower1"),
            margin_x=row.text_margin_x,
            offset_x=int(getattr(row, "lower1_offset_x", 0)),
            offset_y=int(getattr(row, "lower1_offset_y", 0)),
            canvas_height=height,
        )
        # 5. Lower Text Line 2
        b_low2 = self._draw_aligned_text(
            draw,
            row.intro_lower_text_2,
            f_low2,
            y_low2,
            width,
            row.text_alignment,
            scale,
            fill_color=row.resolve_text_color_rgba("lower2"),
            margin_x=row.text_margin_x,
            offset_x=int(getattr(row, "lower2_offset_x", 0)),
            offset_y=int(getattr(row, "lower2_offset_y", 0)),
            canvas_height=height,
        )

        if out_boxes is not None:
            out_boxes.clear()
            if b_title is not None:
                out_boxes["title"] = b_title
            if b_sub is not None:
                out_boxes["subtitle"] = b_sub
            out_boxes.update(cd_boxes)
            if b_low1 is not None:
                out_boxes["lower1"] = b_low1
            if b_low2 is not None:
                out_boxes["lower2"] = b_low2

        return canvas

    def capture_first_frame_thumbnail(
        self,
        row: VideoRowConfig,
        width: int,
        height: int,
        output_path: Path,
    ) -> Path:
        """
        Captures the crisp full-opacity first frame of the video as a YouTube thumbnail (PNG/JPG).
        - If intro is enabled: renders the exact first frame (countdown_start) with icons, text,
          and blurred bottom video strip at full resolution without fade-in darkening.
        - If intro is disabled: renders the first frame of the main scene (Rain on Black or Pure Black).
        """
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if row.intro_enabled:
            cd_style = str(getattr(row, "countdown_style", "classic") or "classic")
            img = self.render_intro_overlay_frame(
                row=row,
                countdown_value=max(0, min(10, int(row.countdown_start))),
                width=width,
                height=height,
                transparent_for_video_composite=False,
                include_preview_video_strip=True,
                sub_progress=0.25 if cd_style != "classic" else 0.0,
                video_timestamp_sec=0.5,
            )
        elif row.visual_mode == "Rain on Black":
            img = RainVisualGenerator().render_preview_frame(
                row=row, width=width, height=height, phase=0.0
            )
        else:
            img = Image.new("RGBA", (width, height), (0, 0, 0, 255))

        ext = output_path.suffix.lower()
        if ext in (".jpg", ".jpeg"):
            img.convert("RGB").save(output_path, format="JPEG", quality=95, subsampling=0)
        else:
            img.convert("RGB").save(output_path, format="PNG", optimize=True)
        return output_path

    def check_text_overflow_warnings(self, row: VideoRowConfig, width: int = 1920, height: int = 1080) -> List[str]:
        """Checks if any of the 4 intro text lines exceeds safe single-line width."""
        scale = height / 1080.0
        max_w = width - int(220 * scale)
        dummy = Image.new("RGBA", (64, 64))
        draw = ImageDraw.Draw(dummy)
        warnings = []
        checks = [
            ("Intro Title", row.intro_title, int(row.title_font_size * scale)),
            ("Intro Subtitle", row.intro_subtitle, int(row.subtitle_font_size * scale)),
            ("Lower Line 1", row.intro_lower_text_1, int(row.lower1_font_size * scale)),
            ("Lower Line 2", row.intro_lower_text_2, int(row.lower2_font_size * scale)),
        ]
        for label, txt, fsize in checks:
            if not txt:
                continue
            font = self._load_font(row.font_name, fsize)
            bb = draw.textbbox((0, 0), txt, font=font)
            if (bb[2] - bb[0]) > max_w:
                warnings.append(f"{label} exceeds single-line width and will wrap.")
        return warnings

    def render_intro_segment_mp4(
        self,
        row: VideoRowConfig,
        settings: GlobalSettings,
        temp_dir: Path,
        output_intro_mp4: Path,
    ) -> Tuple[Path, Dict[str, str]]:
        """
        Renders the complete Intro Scene video segment (video-only MP4, no audio) at target resolution & FPS.
        - Displays countdown from `countdown_start` down to `0` inclusive (`seconds_per_number` each).
        - If `row.intro_video_path` is provided, composites the live blurred, dimmed video strip at the bottom
          while completely discarding the source video's audio (`-an`).
        - Applies optional intro fade-in and fade-out so the transition to the main scene is clean.
        """
        temp_dir.mkdir(parents=True, exist_ok=True)
        output_intro_mp4.parent.mkdir(parents=True, exist_ok=True)

        w, h = settings.width, settings.height
        fps = settings.fps
        start_val = max(0, int(row.countdown_start))
        sec_per_num = max(0.2, float(row.seconds_per_number))
        total_intro_dur = row.intro_duration_seconds

        left_icon, right_icon = self.resolve_row_icons(row)
        selected_icons = {"left": left_icon, "right": right_icon}

        has_user_video = bool(row.intro_video_path and Path(row.intro_video_path).is_file())

        # Generate PNG frame(s) per countdown step:
        # - Classic text: 1 PNG per step (ultra fast)
        # - Styled animated clocks: smooth 10 FPS rendered IN PARALLEL across multi-core CPU!
        cd_style = str(getattr(row, "countdown_style", "classic") or "classic")
        sub_steps = 1 if cd_style == "classic" else max(4, min(12, int(round(sec_per_num * 10))))
        step_dur = sec_per_num / float(sub_steps)

        tasks = []
        frame_counter = 0
        for val in range(start_val, -1, -1):
            for s_idx in range(sub_steps):
                sub_p = s_idx / float(sub_steps) if sub_steps > 1 else 0.0
                p_path = temp_dir / f"intro_step_{row.row_id}_{frame_counter:04d}.png"
                tasks.append((val, sub_p, p_path))
                frame_counter += 1

        def _render_single_step(item):
            val_i, sub_p_i, out_p = item
            img = self.render_intro_overlay_frame(
                row=row,
                countdown_value=val_i,
                width=w,
                height=h,
                transparent_for_video_composite=has_user_video,
                include_preview_video_strip=False,
                sub_progress=sub_p_i,
            )
            img.save(out_p, compress_level=1)
            return out_p

        png_paths: List[Path] = []
        if len(tasks) >= 8:
            from concurrent.futures import ThreadPoolExecutor
            import os as _os
            workers = max(2, min(8, _os.cpu_count() or 4))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                png_paths = list(pool.map(_render_single_step, tasks))
        else:
            for item in tasks:
                png_paths.append(_render_single_step(item))

        concat_lines = ["ffconcat version 1.0"]
        for p_path in png_paths:
            safe_p = str(p_path.resolve()).replace("\\", "/")
            concat_lines.append(f"file '{safe_p}'")
            concat_lines.append(f"duration {step_dur:.4f}")

        # Repeat last file entry for FFmpeg concat demuxer compatibility
        if png_paths:
            safe_last = str(png_paths[-1].resolve()).replace("\\", "/")
            concat_lines.append(f"file '{safe_last}'")

        concat_txt = temp_dir / f"intro_steps_{row.row_id}.txt"
        concat_txt.write_text("\n".join(concat_lines), encoding="utf-8")

        fade_filters = []
        if row.intro_fade_in > 0.05:
            fade_filters.append(f"fade=t=in:st=0:d={row.intro_fade_in:.2f}")
        if row.intro_fade_out > 0.05 and total_intro_dur > row.intro_fade_out:
            st_out = max(0.0, total_intro_dur - row.intro_fade_out)
            fade_filters.append(f"fade=t=out:st={st_out:.2f}:d={row.intro_fade_out:.2f}")

        enc_args = self._encoder_args(settings, row)
        flags = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0

        if not has_user_video:
            vf_chain = f"fps={fps},setsar=1,scale=in_range=auto:out_range=tv,format=yuv420p"
            if fade_filters:
                vf_chain = (
                    f"fps={fps},"
                    + ",".join(fade_filters)
                    + ",setsar=1,scale=in_range=auto:out_range=tv,format=yuv420p"
                )
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-threads",
                "0",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_txt),
                "-t",
                f"{total_intro_dur:.4f}",
                "-vf",
                vf_chain,
                "-color_range",
                "tv",
                "-an",
            ]
            res = subprocess.run(
                cmd + enc_args + [str(output_intro_mp4)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                creationflags=flags,
            )
            if res.returncode != 0:
                raise RuntimeError(f"Intro render failed: {res.stderr.strip()}")
            return output_intro_mp4, selected_icons

        # Composite live blurred dimmed user video at bottom of black canvas, then overlay transparent text/icons
        strip_x, strip_y, strip_w, strip_h = compute_intro_video_strip_rect(w, h)
        fit_mode, scaled_blur, opacity = normalize_intro_video_params(
            fit_mode=row.intro_video_fit,
            blur_radius=row.intro_video_blur,
            opacity=row.intro_video_opacity,
            canvas_height=h,
        )
        vid_filter = build_intro_video_strip_filter(
            strip_w=strip_w,
            strip_h=strip_h,
            blur_sigma=scaled_blur,
            opacity=opacity,
            fit_mode=fit_mode,
            fps=fps,
        )

        post_fade = ("," + ",".join(fade_filters)) if fade_filters else ""
        filter_complex = (
            f"color=c=black:s={w}x{h}:r={fps}:d={total_intro_dur:.4f}[bg];"
            f"[1:v]{vid_filter},format=yuv420p[vid];"
            f"[bg][vid]overlay={strip_x}:{strip_y}:eof_action=repeat[bgvid];"
            f"[0:v]setpts=PTS-STARTPTS,fps={fps},format=rgba[ovr];"
            f"[bgvid][ovr]overlay=0:0:eof_action=repeat{post_fade},"
            f"trim=duration={total_intro_dur:.4f},setpts=PTS-STARTPTS,"
            f"setsar=1,scale=in_range=auto:out_range=tv,format=yuv420p[vout]"
        )
        from engines.render.gpu_accelerator import build_hw_decode_args

        hw_dec = build_hw_decode_args(
            settings.encoder,
            gpu_device_index=getattr(settings, "gpu_device_index", -1),
        )
        src_video_resolved = str(Path(row.intro_video_path).resolve())

        # Try GPU HW decode first; cleanly fall back to CPU decode (stripping ALL hwaccel flags incl. -hwaccel_device)
        last_err = ""
        for dec_flags in ((hw_dec, []) if hw_dec else ([],)):
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-threads",
                "0",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_txt),
                *dec_flags,
                "-stream_loop",
                "-1",
                "-i",
                src_video_resolved,
                "-t",
                f"{total_intro_dur:.4f}",
                "-filter_complex",
                filter_complex,
                "-map",
                "[vout]",
                "-color_range",
                "tv",
                "-an",
            ]
            res = subprocess.run(
                cmd + enc_args + [str(output_intro_mp4)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                creationflags=flags,
            )
            if res.returncode == 0 and output_intro_mp4.is_file() and output_intro_mp4.stat().st_size > 1024:
                return output_intro_mp4, selected_icons
            last_err = res.stderr.strip()

        raise RuntimeError(f"Intro render failed: {last_err}")

    def _encoder_args(self, settings: GlobalSettings, row: Optional[VideoRowConfig] = None) -> List[str]:
        from engines.render.gpu_accelerator import build_hevc_encoder_args

        return build_hevc_encoder_args(
            encoder=settings.encoder,
            fps=settings.fps,
            crf=settings.crf,
            encoder_preset=settings.encoder_preset,
            gpu_device_index=getattr(settings, "gpu_device_index", -1),
            video_codec=getattr(row, "video_codec", "h265") if row is not None else "h265",
            rate_control=getattr(row, "rate_control", "vbr") if row is not None else "vbr",
            video_bitrate_kbps=getattr(row, "video_bitrate_kbps", 3500) if row is not None else 3500,
        )
