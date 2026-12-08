"""Application entry point inside app/ package (hỗ trợ cả mã nguồn .venv & gói EXE độc lập trên mọi Desktop)."""
import os
import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parent.parent
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from core.runtime_paths import get_app_base_dir, sync_bundled_resources_if_frozen

BASE_DIR = get_app_base_dir()

# Hỗ trợ chế độ an toàn (--safe) cho các máy Desktop đời cũ có driver OpenGL lỗi
if "--safe" in sys.argv:
    os.environ["QT_OPENGL"] = "software"
    os.environ["2T_SAFE_MODE"] = "1"

from engines.render.gpu_accelerator import (
    configure_nvidia_gpu_environment,
    configure_qt_gpu_compositor,
)

# Cấu hình ưu tiên card rời NVIDIA GeForce & Qt Desktop OpenGL MSAA 2x / D3D11 RHI trước khi khởi tạo QApplication
if os.environ.get("2T_SAFE_MODE") != "1":
    configure_nvidia_gpu_environment()

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QSplashScreen

from app.main_window import MainWindow
from app.theme import load_san_francisco_fonts
from core.version import APP_VERSION
from engines.render.encoder_detection import EncoderDetector


def _set_windows_app_user_model_id() -> None:
    """Đăng ký AppUserModelID riêng để thanh Taskbar Windows luôn hiển thị đúng logo 2T sắc nét."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("2T.Rainsound.Studio.v3")
    except Exception:
        pass


def _load_app_icon(base_dir: Path) -> QIcon:
    ico = base_dir / "assets" / "icons" / "app_icon.ico"
    png = base_dir / "assets" / "icons" / "app_logo.png"
    if ico.is_file():
        ic = QIcon(str(ico))
        if not ic.isNull():
            return ic
    if png.is_file():
        return QIcon(str(png))
    return QIcon()


def _create_startup_splash(base_dir: Path, font_family: str = "") -> QSplashScreen | None:
    """Hiển thị màn hình logo 2T bo góc kính tối siêu nhẹ khi khởi động ứng dụng."""
    logo_path = base_dir / "assets" / "icons" / "app_logo.png"
    if not logo_path.is_file():
        return None
    logo_pm = QPixmap(str(logo_path))
    if logo_pm.isNull():
        return None

    dpr = 2.0
    w, h = 360, 232
    canvas = QPixmap(int(w * dpr), int(h * dpr))
    canvas.setDevicePixelRatio(dpr)
    canvas.fill(Qt.GlobalColor.transparent)

    p = QPainter(canvas)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    card = QPainterPath()
    card.addRoundedRect(2, 2, w - 4, h - 4, 22, 22)
    bg = QLinearGradient(0, 0, w, h)
    bg.setColorAt(0.0, QColor(10, 18, 36, 246))
    bg.setColorAt(0.55, QColor(13, 24, 48, 246))
    bg.setColorAt(1.0, QColor(8, 15, 30, 248))
    p.fillPath(card, bg)

    border_pen = QPen(QColor(96, 165, 250, 150), 1.5)
    p.setPen(border_pen)
    p.drawPath(card)

    # Vẽ logo 2T sắc nét chính giữa phần trên
    logo_size = 112
    scaled_logo = logo_pm.scaled(
        int(logo_size * dpr),
        int(logo_size * dpr),
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    scaled_logo.setDevicePixelRatio(dpr)
    p.drawPixmap((w - logo_size) // 2, 22, scaled_logo)

    # Tên ứng dụng + phiên bản
    fam = font_family or "Segoe UI"
    title_font = QFont(fam, 13, QFont.Weight.Bold)
    p.setFont(title_font)
    p.setPen(QColor(248, 250, 252))
    p.drawText(0, 146, w, 26, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, f"2T RAINSOUND STUDIO v{APP_VERSION}")

    sub_font = QFont(fam, 9, QFont.Weight.Medium)
    p.setFont(sub_font)
    p.setPen(QColor(125, 211, 252))
    p.drawText(0, 174, w, 22, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, "Đang khởi động không gian Đa GPU & Đa Ổ đĩa...")

    p.end()

    splash = QSplashScreen(canvas, Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.FramelessWindowHint)
    splash.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    return splash


def main():
    sync_bundled_resources_if_frozen(BASE_DIR)
    EncoderDetector.ensure_ffmpeg_on_path()

    # Chế độ --prewarm: quét SONG SONG Đa GPU + Ổ đĩa SSD/HDD trên máy mới giúp lần mở đầu siêu nhanh!
    if "--prewarm" in sys.argv:
        from concurrent.futures import ThreadPoolExecutor
        from engines.render.gpu_accelerator import probe_hardware_profile
        from engines.render.storage_accelerator import detect_storage_drives

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_gpu = pool.submit(probe_hardware_profile, BASE_DIR, True)
            f_drv = pool.submit(detect_storage_drives, BASE_DIR, True)
            f_gpu.result()
            f_drv.result()
        sys.exit(0)

    # Bảo đảm đủ bộ icon, mũi tên giao diện, font và âm thanh mẫu trong lần chạy đầu trên máy mới
    icons_dir = BASE_DIR / "assets" / "icons"
    rain_dir = BASE_DIR / "assets" / "rain"
    need_icons = (
        not (icons_dir / "rain_cloud.png").exists()
        or not (icons_dir / "win_cloud_rain.png").exists()
        or not (icons_dir / "ui_arrow_down.png").exists()
    )
    need_audio = not rain_dir.exists() or not any(rain_dir.glob("*.wav"))
    if need_icons or need_audio:
        try:
            import setup_assets
            if need_icons:
                setup_assets.create_icons()
                setup_assets.copy_fonts()
            if need_audio:
                setup_assets.generate_default_audio_assets()
        except Exception as e:
            print(f"Asset setup notice: {e}")

    _set_windows_app_user_model_id()
    qapp = QApplication(sys.argv)
    qapp.setApplicationName("2T Rainsound Studio")
    app_icon = _load_app_icon(BASE_DIR)
    if not app_icon.isNull():
        qapp.setWindowIcon(app_icon)
    configure_qt_gpu_compositor(qapp)
    loaded_font = load_san_francisco_fonts(BASE_DIR, qapp)

    splash = None
    is_interactive = (
        "--self-check" not in sys.argv
        and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
    )
    if is_interactive:
        splash = _create_startup_splash(BASE_DIR, font_family=loaded_font)
        if splash is not None:
            splash.show()
            qapp.processEvents()

    window = MainWindow(BASE_DIR)
    if not app_icon.isNull():
        window.setWindowIcon(app_icon)
    if os.environ.get("2T_SAFE_MODE") == "1":
        window.set_graphics_profile("basic", save=False, notify=False)
    if "--self-check" in sys.argv:
        import json
        import shutil
        import soundfile
        from engines.render.gpu_accelerator import probe_hardware_profile, resolve_multi_gpu_workers
        from engines.render.hardware_monitor import sample_hardware_telemetry_once
        from engines.render.storage_accelerator import detect_storage_drives

        qapp.processEvents()
        hw = probe_hardware_profile(BASE_DIR, force_refresh=True)
        drives = detect_storage_drives(base_dir=BASE_DIR, force_refresh=True)
        snap = sample_hardware_telemetry_once()
        window._apply_hardware_profile_to_ui(hw)
        window._on_hardware_telemetry_updated(snap)
        window.intro_preview._render_frame_at_current_time()
        qapp.processEvents()
        enc_info = hw.get("encoder_info") or {}
        workers = resolve_multi_gpu_workers(enc_info, hw.get("gpu_info") or {}, max_throughput=True)
        report = {
            "ok": True,
            "app_version": window.APP_VERSION,
            "frozen": bool(getattr(sys, "frozen", False)),
            "base_dir": str(BASE_DIR),
            "ffmpeg_path": shutil.which("ffmpeg") or "",
            "ffprobe_path": shutil.which("ffprobe") or "",
            "soundfile_libsndfile": getattr(soundfile, "__libsndfile_version__", ""),
            "graphics_profile": window._graphics_profile,
            "encoder": window.settings.encoder,
            "storage_mode": window.settings.storage_mode,
            "storage_drives": [f"{d['drive_letter']}:({d['media_type']})" for d in drives],
            "gpu_slots": [w["label"] for w in workers],
            "gpu_telemetry": f"{snap.gpu_short_name} ({snap.gpu_vram_total_gb:.0f}GB, {snap.gpu_util_pct}%, {snap.gpu_temp_c}C)",
            "ram_telemetry": f"{snap.ram_used_gb:.1f}/{snap.ram_total_gb:.0f}GB ({snap.ram_percent}%)",
            "icons_ok": (BASE_DIR / "assets" / "icons" / "rain_cloud.png").is_file(),
            "app_logo_ok": (BASE_DIR / "assets" / "icons" / "app_logo.png").is_file()
            and (BASE_DIR / "assets" / "icons" / "app_icon.ico").is_file(),
            "nvidia_icon_ok": (BASE_DIR / "assets" / "icons" / "gpu_nvidia.png").is_file(),
            "reset_icon_ok": (BASE_DIR / "assets" / "icons" / "ui_reset_arrows.png").is_file(),
            "arrows_ok": (BASE_DIR / "assets" / "icons" / "ui_arrow_down.png").is_file(),
            "audio_ok": any((BASE_DIR / "assets" / "rain").glob("*.wav")),
            "v34_ui_ok": bool(
                hasattr(window, "effects_lib_btn")
                and hasattr(window, "hw_telemetry_strip")
                and hasattr(window, "export_confirm_bar")
                and hasattr(window.row_editor, "audio_waveform_bar")
                and hasattr(window.row_editor, "video_codec_combo")
                and hasattr(window.row_editor, "rate_control_combo")
                and hasattr(window.row_editor, "reset_detail_btn")
            ),
            "safe_mode": os.environ.get("2T_SAFE_MODE") == "1",
        }
        if "--verify-export" in sys.argv:
            import subprocess as _sp
            import tempfile as _tf
            import time as _t
            from core.batch_manager import BatchRenderWorkerThread
            from core.project_model import GlobalSettings, VideoRowConfig

            (BASE_DIR / "temp").mkdir(parents=True, exist_ok=True)
            vtmp = Path(_tf.mkdtemp(prefix="2t_exe_verify_", dir=str(BASE_DIR / "temp")))
            try:
                # 1. Kiểm thử tự thích ứng 3 mức đồ họa theo 6 cấu hình máy giả lập (yếu -> mạnh)
                from app.widgets.graphics_profiles import detect_recommended_graphics_profile

                tier_checks = {
                    "cpu_only_4t": detect_recommended_graphics_profile(
                        {"gpu_info": {"available": False, "cpu_cores": 4, "vram_mb": 0, "all_gpus": []}, "encoder_info": {"hardware_encoders": []}}, 60
                    ),
                    "intel_igpu_60hz": detect_recommended_graphics_profile(
                        {"gpu_info": {"available": False, "cpu_cores": 8, "vram_mb": 1024, "all_gpus": [{"vendor": "intel", "name": "Intel UHD 750"}]}, "encoder_info": {"hardware_encoders": ["hevc_qsv"]}}, 60
                    ),
                    "rtx_multi_gpu_120hz": detect_recommended_graphics_profile(
                        {"gpu_info": {"available": True, "cpu_cores": 16, "vram_mb": 12288, "nvidia_count": 1}, "encoder_info": {"hardware_encoders": ["hevc_nvenc", "hevc_qsv"], "multi_gpu_available": True}}, 120
                    ),
                }
                report["device_auto_tuning"] = tier_checks

                # 2. Tạo clip Motion nguồn 1080p 5s bằng chính FFmpeg nhúng kèm gói EXE
                m_src = vtmp / "motion_verify.mp4"
                _sp.run(
                    [
                        report["ffmpeg_path"], "-y", "-v", "error",
                        "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=24:duration=5",
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-pix_fmt", "yuv420p", "-an",
                        str(m_src),
                    ],
                    check=True,
                )

                # 3. Xuất SONG SONG 3 video thực tế trên Đa GPU (Black Screen H.265 CBR + Motion H.265 VBR + Motion H.264 CBR)
                v_rows = [
                    VideoRowConfig(
                        row_id=1, output_filename="verify_bs_h265_cbr.mp4",
                        studio_mode="black_screen", visual_mode="Pure Black Screen",
                        intro_enabled=True, countdown_start=2, seconds_per_number=1.0,
                        duration_hours=0, duration_minutes=0, duration_seconds=5,
                        video_codec="h265", rate_control="cbr", video_bitrate_kbps=3000,
                    ),
                    VideoRowConfig(
                        row_id=2, output_filename="verify_motion_h265_vbr.mp4",
                        studio_mode="motion", intro_enabled=False,
                        motion_video_path=str(m_src), motion_loop_video=True,
                        duration_hours=0, duration_minutes=0, duration_seconds=8,
                        video_codec="h265", rate_control="vbr",
                    ),
                    VideoRowConfig(
                        row_id=3, output_filename="verify_motion_h264_cbr.mp4",
                        studio_mode="motion", intro_enabled=False,
                        motion_video_path=str(m_src), motion_loop_video=True,
                        duration_hours=0, duration_minutes=0, duration_seconds=8,
                        video_codec="h264", rate_control="cbr", video_bitrate_kbps=3500,
                    ),
                ]
                v_settings = GlobalSettings(
                    output_folder=str(vtmp / "out"),
                    temp_folder=str(vtmp / "work"),
                    resolution="1920x1080",
                    fps=24,
                    encoder="multi_gpu",
                    storage_mode="auto_boost",
                    auto_capture_thumbnail=True,
                )
                done_box = {}
                bw = BatchRenderWorkerThread(
                    base_dir=BASE_DIR,
                    rows=v_rows,
                    target_indices=[0, 1, 2],
                    settings=v_settings,
                    library=window.library,
                    logger=window.logger,
                    settings_manager=window.settings_mgr,
                )
                bw.batch_finished.connect(lambda od, s, f: done_box.update({"out_dir": od, "succ": int(s), "fail": int(f)}))
                t_exp = _t.perf_counter()
                bw.start()
                while bw.isRunning():
                    qapp.processEvents()
                    _t.sleep(0.04)
                bw.wait(5000)
                qapp.processEvents()
                exp_sec = round(_t.perf_counter() - t_exp, 2)
                report["frozen_export_verify"] = {
                    "passed": bool(done_box.get("succ") == 3 and done_box.get("fail") == 0),
                    "succeeded": done_box.get("succ", 0),
                    "failed": done_box.get("fail", 0),
                    "parallel_elapsed_sec": exp_sec,
                    "per_video_sec": round(exp_sec / 3.0, 2),
                    "outputs": [
                        {
                            "file": Path(r.last_output_path).name if r.last_output_path else "",
                            "codec": r.video_codec,
                            "rc": r.rate_control,
                            "exists": bool(r.last_output_path and Path(r.last_output_path).is_file()),
                            "thumb_exists": bool(
                                r.last_output_path
                                and Path(r.last_output_path).with_name(f"{Path(r.last_output_path).stem}_thumbnail.png").is_file()
                            ),
                        }
                        for r in v_rows
                    ],
                }
            finally:
                shutil.rmtree(vtmp, ignore_errors=True)

        (BASE_DIR / "self_check_report.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        window.close()
        qapp.processEvents()
        sys.exit(0)
    window.show()
    if splash is not None:
        splash.finish(window)
    sys.exit(qapp.exec())


if __name__ == "__main__":
    main()
