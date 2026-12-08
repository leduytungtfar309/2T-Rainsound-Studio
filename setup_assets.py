"""Generate bundled icon PNGs, default fonts, and baseline audio samples."""
import math
import os
import shutil
from pathlib import Path
import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
ICONS_DIR = ASSETS_DIR / "icons"
FONTS_DIR = ASSETS_DIR / "fonts"


def draw_cloud(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale: float, color=(235, 242, 255, 255)):
    """Draws a smooth stylized cloud centered around (cx, cy)."""
    circles = [
        (cx - int(55 * scale), cy + int(10 * scale), int(42 * scale)),
        (cx - int(20 * scale), cy - int(22 * scale), int(52 * scale)),
        (cx + int(30 * scale), cy - int(12 * scale), int(46 * scale)),
        (cx + int(62 * scale), cy + int(12 * scale), int(38 * scale)),
    ]
    for x, y, r in circles:
        draw.ellipse([x - r, y - r, x + r, y + r], fill=color)
    draw.rounded_rectangle(
        [cx - int(80 * scale), cy - int(5 * scale), cx + int(85 * scale), cy + int(48 * scale)],
        radius=int(24 * scale),
        fill=color,
    )


def draw_raindrop(draw: ImageDraw.ImageDraw, x: int, y: int, size: int = 16, color=(100, 185, 255, 255)):
    """Draws a raindrop pointing upwards/diagonal."""
    r = size // 2
    draw.ellipse([x - r, y, x + r, y + size], fill=color)
    draw.polygon([(x, y - int(size * 0.7)), (x - r, y + r // 2), (x + r, y + r // 2)], fill=color)


def create_icons():
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    size = 256

    # 1. rain_cloud.png
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_cloud(d, 128, 95, 0.95, (230, 238, 250, 255))
    for dx, dy in [(-45, 165), (-15, 190), (15, 165), (45, 190)]:
        draw_raindrop(d, 128 + dx, dy, 20, (90, 180, 255, 255))
    img.save(ICONS_DIR / "rain_cloud.png")

    # 2. heavy_rain_cloud.png
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_cloud(d, 128, 90, 0.95, (185, 200, 220, 255))
    for dx, dy in [(-55, 160), (-28, 195), (0, 162), (28, 195), (55, 160), (-14, 222), (18, 222)]:
        d.line(
            [(128 + dx, dy - 12), (128 + dx - 10, dy + 16)],
            fill=(75, 170, 255, 255),
            width=7,
        )
    img.save(ICONS_DIR / "heavy_rain_cloud.png")

    # 3. umbrella_rain.png
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Canopy
    d.pieslice([36, 55, 220, 215], start=180, end=360, fill=(110, 180, 255, 255))
    # Handle
    d.line([(128, 135), (128, 210)], fill=(235, 240, 250, 255), width=8)
    d.arc([104, 195, 132, 228], start=0, end=180, fill=(235, 240, 250, 255), width=7)
    for dx, dy in [(-50, 32), (0, 22), (50, 32)]:
        draw_raindrop(d, 128 + dx, dy, 16, (130, 200, 255, 255))
    img.save(ICONS_DIR / "umbrella_rain.png")

    # 4. raindrops.png
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_raindrop(d, 90, 120, 44, (85, 175, 255, 255))
    draw_raindrop(d, 165, 85, 36, (125, 200, 255, 255))
    draw_raindrop(d, 155, 175, 28, (70, 155, 245, 255))
    img.save(ICONS_DIR / "raindrops.png")

    # 5. storm_cloud.png
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    draw_cloud(d, 128, 90, 0.95, (150, 165, 185, 255))
    bolt = [(135, 138), (105, 185), (130, 185), (112, 232), (160, 175), (134, 175)]
    d.polygon(bolt, fill=(255, 215, 70, 255))
    draw_raindrop(d, 72, 175, 18, (90, 180, 255, 255))
    draw_raindrop(d, 182, 175, 18, (90, 180, 255, 255))
    img.save(ICONS_DIR / "storm_cloud.png")

    # 6. night_rain.png
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # Crescent moon
    d.ellipse([135, 28, 215, 108], fill=(255, 235, 145, 255))
    d.ellipse([155, 20, 225, 95], fill=(0, 0, 0, 0))
    draw_cloud(d, 118, 102, 0.88, (210, 222, 240, 255))
    for dx, dy in [(-40, 170), (0, 188), (40, 170)]:
        draw_raindrop(d, 118 + dx, dy, 18, (95, 185, 255, 255))
    img.save(ICONS_DIR / "night_rain.png")

    create_windows_icons()
    create_ui_arrows()


def create_ui_arrows():
    """Tạo mũi tên vector sắc nét cho SpinBox & ComboBox (ui_arrow_up.png, ui_arrow_down.png)."""
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    for fname, is_up in (("ui_arrow_up.png", True), ("ui_arrow_down.png", False)):
        im = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        if is_up:
            pts = [(6, 21), (16, 10), (26, 21)]
        else:
            pts = [(6, 11), (16, 22), (26, 11)]
        d.line(pts, fill=(226, 232, 240, 245), width=4, joint="curve")
        im.resize((16, 16), Image.Resampling.LANCZOS).save(ICONS_DIR / fname)


WINDOWS_EMOJI_ICONS = [
    ("win_cloud_rain.png", "\U0001F327"),
    ("win_cloud_lightning_rain.png", "\u26C8"),
    ("win_cloud_lightning.png", "\U0001F329"),
    ("win_sun_behind_rain.png", "\U0001F326"),
    ("win_umbrella_rain.png", "\u2614"),
    ("win_umbrella.png", "\u2602"),
    ("win_droplet.png", "\U0001F4A7"),
    ("win_droplets.png", "\U0001F4A6"),
    ("win_cloud.png", "\u2601"),
    ("win_fog.png", "\U0001F32B"),
    ("win_wind.png", "\U0001F32C"),
    ("win_crescent_moon.png", "\U0001F319"),
    ("win_night_stars.png", "\U0001F303"),
    ("win_milky_way.png", "\U0001F30C"),
    ("win_snowflake.png", "\u2744"),
    ("win_water_wave.png", "\U0001F30A"),
    ("win_evergreen_tree.png", "\U0001F332"),
    ("win_fire.png", "\U0001F525"),
    ("win_zzz.png", "\U0001F4A4"),
    ("win_headphones.png", "\U0001F3A7"),
    ("win_muted_speaker.png", "\U0001F507"),
    ("win_sparkles.png", "\u2728"),
]


def create_windows_icons():
    """Renders official Microsoft Windows Segoe UI Emoji (Fluent Color) icons to centered 256x256 PNGs."""
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    win_emoji_font = Path("C:/Windows/Fonts/seguiemj.ttf")
    if not win_emoji_font.exists():
        return
    try:
        font = ImageFont.truetype(str(win_emoji_font), 210)
    except Exception:
        return

    target_size = 256
    inner_max = 216
    for fname, glyph in WINDOWS_EMOJI_ICONS:
        out_path = ICONS_DIR / fname
        try:
            scratch = Image.new("RGBA", (340, 340), (0, 0, 0, 0))
            d = ImageDraw.Draw(scratch)
            d.text((170, 170), glyph, font=font, anchor="mm", embedded_color=True)
            bbox = scratch.getbbox()
            if not bbox:
                continue
            cropped = scratch.crop(bbox)
            cw, ch = cropped.size
            scale = min(inner_max / max(1, cw), inner_max / max(1, ch))
            nw = max(1, int(round(cw * scale)))
            nh = max(1, int(round(ch * scale)))
            resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
            final_img = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
            final_img.alpha_composite(
                resized,
                dest=((target_size - nw) // 2, (target_size - nh) // 2),
            )
            final_img.save(out_path)
        except Exception:
            continue


def copy_fonts():
    FONTS_DIR.mkdir(parents=True, exist_ok=True)
    win_fonts = Path("C:/Windows/Fonts")
    candidates = [
        ("arialbd.ttf", "Arial-Bold.ttf"),
        ("arial.ttf", "Arial-Regular.ttf"),
        ("ariblk.ttf", "Arial-Black.ttf"),
        ("segoeuib.ttf", "SegoeUI-Bold.ttf"),
        ("segoeui.ttf", "SegoeUI-Regular.ttf"),
        ("seguibl.ttf", "SegoeUI-Black.ttf"),
        ("segoeuil.ttf", "SegoeUI-Light.ttf"),
        ("Montserrat-Regular.ttf", "Montserrat-Regular.ttf"),
        ("Lato-Bold.ttf", "Lato-Bold.ttf"),
        ("Lato-Black.ttf", "Lato-Black.ttf"),
        ("Oswald-Regular.ttf", "Oswald-Regular.ttf"),
        ("Averta-Bold.otf", "Averta-Bold.otf"),
        ("Averta-ExtraBold.otf", "Averta-ExtraBold.otf"),
        ("SourceSansPro-Semibold.ttf", "SourceSansPro-Semibold.ttf"),
        ("SourceSansPro-Black.otf", "SourceSansPro-Black.otf"),
        ("AdobeCleanBold.otf", "AdobeCleanBold.otf"),
        ("AdobeCleanSerifBold.otf", "AdobeCleanSerifBold.otf"),
        ("bahnschrift.ttf", "Bahnschrift.ttf"),
        ("calibrib.ttf", "Calibri-Bold.ttf"),
        ("georgiab.ttf", "Georgia-Bold.ttf"),
        ("timesbd.ttf", "Times-Bold.ttf"),
        ("ROCKB.TTF", "Rockwell-Bold.ttf"),
        ("trebucbd.ttf", "Trebuchet-Bold.ttf"),
        ("verdanab.ttf", "Verdana-Bold.ttf"),
        ("impact.ttf", "Impact.ttf"),
        ("consolab.ttf", "Consolas-Bold.ttf"),
    ]
    for src_name, dst_name in candidates:
        src = win_fonts / src_name
        dst = FONTS_DIR / dst_name
        if src.exists() and not dst.exists():
            shutil.copy2(src, dst)


def make_seamless_loop(data: np.ndarray, crossfade_samples: int) -> np.ndarray:
    """Applies an equal-power crossfade between head and tail so the file loops seamlessly."""
    n = len(data)
    if n <= crossfade_samples * 2:
        return data
    head = data[:crossfade_samples].copy()
    tail = data[n - crossfade_samples :].copy()
    main = data[crossfade_samples : n - crossfade_samples].copy()

    t = np.linspace(0.0, np.pi / 2.0, crossfade_samples, dtype=np.float32)[:, None]
    fade_in = np.sin(t)
    fade_out = np.cos(t)
    blended = tail * fade_out + head * fade_in
    return np.vstack([blended, main])


def generate_default_audio_assets():
    sr = 48000
    dur = 12.0  # 12 seconds pre-crossfade -> ~10s seamless loop
    n_samples = int(sr * dur)
    cf = int(sr * 2.0)
    rng = np.random.default_rng(2026)

    # 1. rain/steady_gentle_rain.wav
    rain_dir = ASSETS_DIR / "rain"
    rain_dir.mkdir(parents=True, exist_ok=True)
    white_l = rng.standard_normal(n_samples).astype(np.float32)
    white_r = rng.standard_normal(n_samples).astype(np.float32)
    # Spectral shaping via FFT for velvet pink/rain profile
    freqs = np.fft.rfftfreq(n_samples, d=1.0 / sr)
    env = 1.0 / np.sqrt(np.maximum(freqs, 20.0) / 100.0)
    env *= np.exp(-((freqs / 6500.0) ** 2))  # Soft roll-off above 6.5kHz
    env[freqs < 95.0] *= (freqs[freqs < 95.0] / 95.0) ** 2
    spec_l = np.fft.rfft(white_l) * env
    spec_r = np.fft.rfft(white_r) * env
    rain_l = np.fft.irfft(spec_l, n=n_samples).astype(np.float32)
    rain_r = np.fft.irfft(spec_r, n=n_samples).astype(np.float32)
    rain = np.column_stack([rain_l, rain_r])
    rain /= np.max(np.abs(rain)) + 1e-8
    rain *= 0.25
    rain_loop = make_seamless_loop(rain, cf)
    sf.write(rain_dir / "steady_gentle_rain.wav", rain_loop, sr, subtype="PCM_16")

    # 2. rain/heavy_roof_rain.wav
    env_heavy = 1.0 / (np.maximum(freqs, 30.0) / 120.0) ** 0.65
    env_heavy *= np.exp(-((freqs / 4800.0) ** 2))
    env_heavy[freqs < 65.0] *= (freqs[freqs < 65.0] / 65.0) ** 2
    hl = np.fft.irfft(np.fft.rfft(rng.standard_normal(n_samples)) * env_heavy, n=n_samples).astype(np.float32)
    hr = np.fft.irfft(np.fft.rfft(rng.standard_normal(n_samples)) * env_heavy, n=n_samples).astype(np.float32)
    heavy = np.column_stack([hl, hr])
    heavy /= np.max(np.abs(heavy)) + 1e-8
    heavy *= 0.32
    sf.write(rain_dir / "heavy_roof_rain.wav", make_seamless_loop(heavy, cf), sr, subtype="PCM_16")

    # 3. wind/soft_night_wind.wav
    wind_dir = ASSETS_DIR / "wind"
    wind_dir.mkdir(parents=True, exist_ok=True)
    env_wind = np.exp(-(((freqs - 260.0) / 180.0) ** 2)) + 0.5 * np.exp(-(((freqs - 110.0) / 70.0) ** 2))
    env_wind[freqs < 35.0] = 0.0
    wl = np.fft.irfft(np.fft.rfft(rng.standard_normal(n_samples)) * env_wind, n=n_samples).astype(np.float32)
    wr = np.fft.irfft(np.fft.rfft(rng.standard_normal(n_samples)) * env_wind, n=n_samples).astype(np.float32)
    t_arr = np.linspace(0.0, 2.0 * np.pi, n_samples, dtype=np.float32)
    sway_l = 0.65 + 0.35 * np.sin(t_arr * 2.0)
    sway_r = 0.65 + 0.35 * np.cos(t_arr * 2.0)
    wind = np.column_stack([wl * sway_l, wr * sway_r])
    wind /= np.max(np.abs(wind)) + 1e-8
    wind *= 0.22
    sf.write(wind_dir / "soft_night_wind.wav", make_seamless_loop(wind, cf), sr, subtype="PCM_16")

    # 4. droplets/window_droplets.wav
    drop_dir = ASSETS_DIR / "droplets"
    drop_dir.mkdir(parents=True, exist_ok=True)
    drops = np.zeros((n_samples, 2), dtype=np.float32)
    for _ in range(180):
        pos = int(rng.integers(0, n_samples - 2400))
        freq = float(rng.uniform(900.0, 2600.0))
        length = int(rng.integers(600, 1800))
        pan = float(rng.uniform(0.2, 0.8))
        amp = float(rng.uniform(0.04, 0.14))
        dt = np.arange(length, dtype=np.float32) / sr
        chirp = np.sin(2.0 * np.pi * (freq + 400.0 * dt / (length / sr)) * dt) * np.exp(-dt * 45.0) * amp
        drops[pos : pos + length, 0] += chirp * (1.0 - pan)
        drops[pos : pos + length, 1] += chirp * pan
    sf.write(drop_dir / "window_droplets.wav", make_seamless_loop(drops, cf), sr, subtype="PCM_16")

    # 5. thunder/distant_rumble.wav
    th_dir = ASSETS_DIR / "thunder"
    th_dir.mkdir(parents=True, exist_ok=True)
    env_th = np.exp(-((freqs / 115.0) ** 2))
    env_th[freqs < 22.0] *= (freqs[freqs < 22.0] / 22.0) ** 2
    tl = np.fft.irfft(np.fft.rfft(rng.standard_normal(n_samples)) * env_th, n=n_samples).astype(np.float32)
    tr = np.fft.irfft(np.fft.rfft(rng.standard_normal(n_samples)) * env_th, n=n_samples).astype(np.float32)
    t_sec = np.linspace(0.0, dur, n_samples, dtype=np.float32)
    # Smooth thunder envelope peaking at 3.5s and decaying gently
    th_env = np.exp(-(((t_sec - 3.5) / 1.8) ** 2)) + 0.45 * np.exp(-(((t_sec - 6.2) / 2.4) ** 2))
    thunder = np.column_stack([tl * th_env, tr * th_env])
    thunder /= np.max(np.abs(thunder)) + 1e-8
    thunder *= 0.35
    sf.write(th_dir / "distant_rumble.wav", make_seamless_loop(thunder, cf), sr, subtype="PCM_16")

    # 6. ambience/forest_canopy_ambience.wav
    amb_dir = ASSETS_DIR / "ambience"
    amb_dir.mkdir(parents=True, exist_ok=True)
    env_amb = np.exp(-(((freqs - 1200.0) / 900.0) ** 2)) * 0.4 + 0.6 / np.sqrt(np.maximum(freqs, 40.0) / 80.0)
    env_amb *= np.exp(-((freqs / 5200.0) ** 2))
    al = np.fft.irfft(np.fft.rfft(rng.standard_normal(n_samples)) * env_amb, n=n_samples).astype(np.float32)
    ar = np.fft.irfft(np.fft.rfft(rng.standard_normal(n_samples)) * env_amb, n=n_samples).astype(np.float32)
    amb = np.column_stack([al, ar])
    amb /= np.max(np.abs(amb)) + 1e-8
    amb *= 0.20
    sf.write(amb_dir / "forest_canopy_ambience.wav", make_seamless_loop(amb, cf), sr, subtype="PCM_16")


def write_portable_launchers(dist_dir: Path) -> None:
    """Tạo bộ công cụ 1-Click tối ưu hóa tải, thiết lập & khởi động siêu tốc cho gói Portable v3.4 trên máy mới."""
    dist_dir.mkdir(parents=True, exist_ok=True)
    safe_bat = (
        "@echo off\r\n"
        "start \"\" \"%~dp02T_Rainsound.exe\" --safe\r\n"
    )
    (dist_dir / "Chay_Che_Do_An_Toan.bat").write_text(safe_bat, encoding="utf-8")

    quick_setup_bat = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal\r\n"
        "echo ========================================================================\r\n"
        "echo   2T RAINSOUND STUDIO v3.4 - THIET LAP NHANH 1-CLICK TREN MAY MOI\r\n"
        "echo ========================================================================\r\n"
        "set \"APP_EXE=%~dp02T_Rainsound.exe\"\r\n"
        "set \"APP_ICO=%~dp0assets\\icons\\app_icon.ico\"\r\n"
        "if not exist \"%SystemRoot%\\System32\\vcruntime140_1.dll\" (\r\n"
        "    echo [1/4] Dang cai Visual C++ Redistributable x64...\r\n"
        "    winget install --id Microsoft.VCRedist.2015+.x64 -e --silent --accept-package-agreements --accept-source-agreements >nul 2>nul\r\n"
        ") else (\r\n"
        "    echo [1/4] [OK] Visual C++ Redistributable x64 da san sang.\r\n"
        ")\r\n"
        "echo [2/4] Dang dang ky uu tien GPU roi High Performance tren Windows...\r\n"
        "reg add \"HKCU\\Software\\Microsoft\\DirectX\\UserGpuPreferences\" /v \"%APP_EXE%\" /t REG_SZ /d \"GpuPreference=2;\" /f >nul 2>nul\r\n"
        "echo [3/4] Dang quet truoc Da GPU (NVENC/QSV/AMF) & O dia SSD/HDD cua may...\r\n"
        "\"%APP_EXE%\" --prewarm >nul 2>nul\r\n"
        "echo       [OK] Da luu cau hinh phan cung toi uu cho thiet bi nay.\r\n"
        "echo [4/4] Dang tao bieu tuong 2T Rainsound Studio v3.4 ngoai Desktop...\r\n"
        "powershell -NoProfile -Command \"$ws=New-Object -ComObject WScript.Shell; $sc=$ws.CreateShortcut([Environment]::GetFolderPath('Desktop')+'\\2T Rainsound Studio v3.4.lnk'); $sc.TargetPath='%APP_EXE%'; $sc.WorkingDirectory='%~dp0'; if (Test-Path '%APP_ICO%') { $sc.IconLocation='%APP_ICO%' }; $sc.Description='2T Rainsound Studio v3.4 — Da GPU & Da O Dia'; $sc.Save()\"\r\n"
        "echo.\r\n"
        "echo [HOAN TAT] San sang su dung 100%% (KHONG CAN CAI PYTHON / FFMPEG)!\r\n"
        "if /i not \"%~1\"==\"--no-launch\" start \"\" \"%APP_EXE%\"\r\n"
        "endlocal\r\n"
    )
    (dist_dir / "Cai_Dat_Nhanh_Tren_May_Moi.bat").write_text(quick_setup_bat, encoding="utf-8")

    readme_quick = (
        "========================================================================\r\n"
        "  2T RAINSOUND STUDIO v3.4 — PORTABLE ALL-IN-ONE (WINDOWS 64-BIT)\r\n"
        "========================================================================\r\n\r\n"
        "KHONG CAN CAI PYTHON • KHONG CAN CAI FFMPEG • CHAY DOC LAP 100%\r\n\r\n"
        "HUONG DAN NHANH TREN THIET BI MOI (3 BUOC):\r\n"
        "  1. Giai nen toan bo file ZIP vao 1 thu muc tren o dia con nhieu dung luong\r\n"
        "     (khuyen nghi o D:, E: hoac F: thay vi Desktop/C: neu xuat video 4h-10h).\r\n"
        "  2. Lan dau tien, bam dup file: Cai_Dat_Nhanh_Tren_May_Moi.bat\r\n"
        "     -> Tu dong kiem tra VC++, bat GPU roi High Performance, quet san Da GPU\r\n"
        "        (NVIDIA NVENC / Intel QSV / AMD AMF) & O dia SSD/HDD, tao icon Desktop.\r\n"
        "  3. Cac lan sau chi can mo truc tiep 2T_Rainsound.exe hoac icon ngoai Desktop!\r\n\r\n"
        "TINH NANG NOI BAT v3.4:\r\n"
        "  • 2 khong gian tach biet: Black Screen (Intro + Video mo day) & Motion 16:9.\r\n"
        "  • Tuy chon H.265 / H.264 & VBR / CBR co dinh tung video, nut Reset 1 cham.\r\n"
        "  • Tang toc Da GPU dong thoi + Da O Dia song song (1-Pass Faststart).\r\n"
        "  • Do nhiet do GPU (NVML), % tai GPU & RAM truc tiep kieu Task Manager.\r\n"
        "  • Kho Hieu Ung hop nhat (Kho Am Thanh + Kho Icon), song nhac dong & vong %.\r\n\r\n"
        "MEO XU LY NEU MAY DOI CU LOI DRIVER OPENGL:\r\n"
        "  • Chay file: Chay_Che_Do_An_Toan.bat (tu dong chuyen sang do hoa an toan).\r\n"
    )
    (dist_dir / "DOC_TRUOC_KHI_CHAY.txt").write_text(readme_quick, encoding="utf-8")


if __name__ == "__main__":
    import sys as _sys

    if "--write-dist-launchers" in _sys.argv:
        idx = _sys.argv.index("--write-dist-launchers")
        target = Path(_sys.argv[idx + 1]) if idx + 1 < len(_sys.argv) else (BASE_DIR / "dist" / "2T_Rainsound")
        write_portable_launchers(target)
        print(f"Portable 1-click launchers written to: {target}")
        _sys.exit(0)

    create_icons()
    copy_fonts()
    if not (ASSETS_DIR / "rain").exists() or not any((ASSETS_DIR / "rain").glob("*.wav")):
        generate_default_audio_assets()
    print("Bundled Studio + Microsoft Windows icons, UI arrows, fonts & baseline audio generated successfully.")
