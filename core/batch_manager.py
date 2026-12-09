"""Multi-GPU Parallel & Sequential Batch Render Manager with Qt worker thread and signals."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import shutil
from datetime import datetime
from pathlib import Path
import queue
import threading
from typing import Dict, List, Optional
from PySide6.QtCore import QThread, Signal

from core.project_model import GlobalSettings, VideoRowConfig
from core.settings_manager import SettingsManager
from core.logging_manager import LoggingManager
from core.manifest import ManifestManager
from engines.audio.audio_library import AudioLibraryManager
from engines.render.encoder_detection import EncoderDetector
from engines.render.gpu_accelerator import (
    load_cached_hardware_profile,
    probe_hardware_profile,
    resolve_multi_gpu_workers,
)
from engines.render.render_worker import SingleVideoRenderPipeline
from engines.render.storage_accelerator import (
    resolve_batch_output_directories,
    resolve_scratch_temp_root,
)


class BatchRenderWorkerThread(QThread):
    row_status_changed = Signal(int, str, float)  # (row_index, status, progress_pct)
    batch_progress_changed = Signal(int, int, float, str)  # (completed_count, total_count, overall_pct, current_name)
    batch_finished = Signal(str, int, int)  # (batch_dir_path, succeeded_count, failed_count)
    log_emitted = Signal(str)

    def __init__(
        self,
        base_dir: Path,
        rows: List[VideoRowConfig],
        target_indices: List[int],
        settings: GlobalSettings,
        settings_manager: SettingsManager,
        library: AudioLibraryManager,
        logger: LoggingManager,
        test_render_max_main_sec: Optional[float] = None,
        existing_batch_dir: Optional[Path] = None,
    ):
        super().__init__()
        self.base_dir = base_dir
        self.rows = rows
        self.target_indices = target_indices
        self.settings = settings
        self.settings_manager = settings_manager
        self.library = library
        self.logger = logger
        self.test_render_max_main_sec = test_render_max_main_sec
        self.existing_batch_dir = existing_batch_dir

        self._cancel_current = False
        self._stop_after_current = False

    def request_cancel_current(self):
        self._cancel_current = True
        self._stop_after_current = True

    def request_stop_after_current(self):
        self._stop_after_current = True

    def is_cancelled(self) -> bool:
        return self._cancel_current

    def run(self):
        out_root = Path(self.settings.output_folder)
        if not out_root.is_absolute():
            out_root = self.base_dir / out_root
        out_root.mkdir(parents=True, exist_ok=True)

        if self.existing_batch_dir is not None:
            primary_batch_dir = self.existing_batch_dir
        else:
            ts_folder = datetime.now().strftime("batch_%Y%m%d_%H%M%S")
            primary_batch_dir = out_root / ts_folder

        storage_mode = str(getattr(self.settings, "storage_mode", "auto_boost") or "auto_boost").strip().lower()
        extra_drives = list(getattr(self.settings, "extra_output_drives", []) or [])
        output_targets = resolve_batch_output_directories(
            primary_batch_dir=primary_batch_dir,
            storage_mode=storage_mode,
            extra_drives=extra_drives,
            base_dir=self.base_dir,
        )
        batch_dir = output_targets[0]["dir"]
        batch_dir.mkdir(parents=True, exist_ok=True)

        batch_log_file = batch_dir / "batch.log"
        manifest = ManifestManager(batch_dir)
        total_targets = len(self.target_indices)

        # Nạp tức thì thông số GPU/Encoder từ cache (tự làm mới nếu cache cũ thiếu VRAM!)
        cached_hw = load_cached_hardware_profile(self.base_dir)
        if cached_hw is None:
            cached_hw = probe_hardware_profile(self.base_dir, force_refresh=False)
        enc_info = cached_hw.get("encoder_info") or EncoderDetector.detect()
        gpu_info = cached_hw.get("gpu_info") or {}
        if self.settings.encoder == "multi_gpu":
            gpu_workers = resolve_multi_gpu_workers(enc_info, gpu_info, max_throughput=True)
            # Bảo vệ ổn định VRAM & I/O đĩa ở 4K UHD (mỗi luồng 4K nặng gấp 4x 1080p): giới hạn tối đa 3 luồng 4K song song
            if self.settings.width >= 3000 and len(gpu_workers) > 3:
                gpu_workers = gpu_workers[:3]
        else:
            gpu_workers = [
                {
                    "encoder": self.settings.encoder,
                    "gpu_device_index": getattr(self.settings, "gpu_device_index", -1),
                    "label": self.settings.encoder,
                }
            ]

        use_parallel_multi_gpu = (
            self.settings.encoder == "multi_gpu"
            and total_targets > 1
            and len(gpu_workers) >= 2
        )

        # Xây dựng danh sách thư mục lưu XEN KẼ THEO TỪNG VÒNG (Round 1: mỗi ổ vật lý 1 việc trước -> Round 2: NVMe/SSD nhận thêm!)
        # Đảm bảo 3 video chạy trên 3 ổ F: + E: + D: song song 100%, không bao giờ dồn 2 việc nặng lên 1 ổ trong khi ổ khác rảnh!
        weighted_out_dirs: List[Path] = []
        max_w = max((max(1, int(t.get("weight", 1))) for t in output_targets), default=1)
        for rnd in range(max_w):
            for t_spec in output_targets:
                if rnd < max(1, int(t_spec.get("weight", 1))):
                    weighted_out_dirs.append(Path(t_spec["dir"]))
        if not weighted_out_dirs:
            weighted_out_dirs = [batch_dir]

        drives_summary = " + ".join(
            f"{t['drive_letter']}:({t['media_type']})" for t in output_targets
        )
        self.logger.log(
            f"Storage Acceleration: mode='{storage_mode}' | Output Drives: {drives_summary}",
            log_file=batch_log_file,
        )

        if use_parallel_multi_gpu:
            self._run_parallel_multi_gpu(
                batch_dir, batch_log_file, manifest, gpu_workers, enc_info, weighted_out_dirs
            )
        else:
            primary = gpu_workers[0] if gpu_workers else {"encoder": "libx265", "gpu_device_index": -1, "label": "CPU libx265"}
            self._run_sequential(
                batch_dir, batch_log_file, manifest, primary, enc_info, weighted_out_dirs
            )

        # Dọn toàn bộ cache tile/audio dùng chung trên cả temp mặc định lẫn SSD scratch sau khi hoàn tất batch
        if not getattr(self.settings, "keep_temp_files", False):
            default_temp_root = Path(self.settings.temp_folder)
            if not default_temp_root.is_absolute():
                default_temp_root = self.base_dir / default_temp_root
            scratch_root = resolve_scratch_temp_root(
                default_temp_root=default_temp_root,
                output_dir=batch_dir,
                storage_mode=storage_mode,
                base_dir=self.base_dir,
            )
            for root_dir in {default_temp_root, scratch_root}:
                for sub_name in ("_motion_shared_tiles", "_black_shared_tiles", "_audio_shared_cache"):
                    sub = root_dir / sub_name
                    if sub.exists():
                        shutil.rmtree(sub, ignore_errors=True)

    @staticmethod
    def _pick_fallback_encoder(failed_encoder: str, enc_info: Dict) -> Optional[str]:
        """Chọn bộ mã hóa dự phòng khỏe mạnh nếu 1 GPU gặp giới hạn phiên (session limit) hoặc lỗi driver trên máy đích."""
        failed = (failed_encoder or "").strip().lower()
        candidates = []
        for enc_name, flag_key in (
            ("hevc_nvenc", "hevc_nvenc_available"),
            ("hevc_amf", "hevc_amf_available"),
            ("hevc_qsv", "hevc_qsv_available"),
            ("libx265", "libx265_available"),
        ):
            if enc_name != failed and enc_info.get(flag_key):
                candidates.append(enc_name)
        return candidates[0] if candidates else None

    def _run_sequential(
        self,
        batch_dir: Path,
        batch_log_file: Path,
        manifest: ManifestManager,
        primary_worker: Dict,
        enc_info: Dict,
        weighted_out_dirs: Optional[List[Path]] = None,
    ):
        pipeline = SingleVideoRenderPipeline(
            base_dir=self.base_dir, library=self.library, logger=self.logger
        )
        effective_encoder = primary_worker.get("encoder", "libx265")
        run_settings = copy.copy(self.settings)
        run_settings.encoder = effective_encoder
        run_settings.gpu_device_index = int(primary_worker.get("gpu_device_index", -1))

        total_targets = len(self.target_indices)
        succeeded = 0
        failed = 0

        self.logger.log(
            f"=== Starting Batch Render ({total_targets} video(s), Encoder={primary_worker.get('label', effective_encoder)}) -> {batch_dir} ===",
            log_file=batch_log_file,
        )

        for q_pos, row_idx in enumerate(self.target_indices, start=1):
            if self._stop_after_current and q_pos > 1:
                self.logger.log("Stopped batch queue after previous video as requested.", log_file=batch_log_file)
                break

            self._cancel_current = False
            row = self.rows[row_idx]
            # Chụp bản sao độc lập (snapshot) cấu hình tại thời điểm bắt đầu xuất dòng này
            # để thao tác chuyển tab / sửa UI trong lúc đang render không bao giờ làm sai lệch video hoặc manifest.json
            row_snap = copy.deepcopy(row)

            def on_row_status(st: str, pct: float, r_i=row_idx, qp=q_pos, r_name=row_snap.output_filename, r_orig=row):
                r_orig.status = st
                r_orig.progress = pct
                self.row_status_changed.emit(r_i, st, pct)
                overall = ((qp - 1) * 100.0 + pct) / max(1, total_targets)
                self.batch_progress_changed.emit(qp - 1, total_targets, round(overall, 1), r_name)

            on_row_status("Validating", 2.0)

            used_settings = run_settings
            row_out_dir = (
                weighted_out_dirs[(q_pos - 1) % len(weighted_out_dirs)]
                if weighted_out_dirs
                else batch_dir
            )
            ok, out_file, details = pipeline.render_row(
                row=row_snap,
                settings=used_settings,
                batch_output_dir=row_out_dir,
                batch_log_file=batch_log_file,
                status_callback=on_row_status,
                cancel_check=self.is_cancelled,
                test_render_max_main_sec=self.test_render_max_main_sec,
            )
            if not ok and not self.is_cancelled() and row_snap.status != "Cancelled":
                fb_enc = self._pick_fallback_encoder(used_settings.encoder, enc_info)
                if fb_enc:
                    self.logger.log(
                        f"Row #{row_snap.row_id}: Encoder '{used_settings.encoder}' encountered a hardware/driver error — auto-retrying with '{fb_enc}'...",
                        log_file=batch_log_file,
                    )
                    fb_settings = copy.copy(used_settings)
                    fb_settings.encoder = fb_enc
                    fb_settings.gpu_device_index = -1
                    used_settings = fb_settings
                    ok, out_file, details = pipeline.render_row(
                        row=row_snap,
                        settings=used_settings,
                        batch_output_dir=row_out_dir,
                        batch_log_file=batch_log_file,
                        status_callback=on_row_status,
                        cancel_check=self.is_cancelled,
                        test_render_max_main_sec=self.test_render_max_main_sec,
                    )

            row.status = row_snap.status
            row.progress = row_snap.progress
            row.error_message = row_snap.error_message
            row.last_output_path = row_snap.last_output_path

            manifest.record_video_result(
                row=row_snap,
                settings=used_settings,
                output_file=out_file,
                selected_icons=details["selected_icons"],
                selected_audio_assets=details["selected_audio_assets"],
                start_time=details["start_time"],
                end_time=details["end_time"],
                ffmpeg_command=details["ffmpeg_command"],
                validation_result=details["validation"],
                thumbnail_path=details.get("thumbnail_path", ""),
            )

            is_motion_batch = any(getattr(r, "is_motion_mode", False) for r in self.rows)
            if is_motion_batch and hasattr(self.settings_manager, "save_last_motion_batch"):
                self.settings_manager.save_last_motion_batch(self.rows)
            else:
                self.settings_manager.save_last_batch(self.rows)

            if ok:
                succeeded += 1
            elif row.status != "Cancelled":
                failed += 1

            overall_done = (q_pos * 100.0) / max(1, total_targets)
            self.batch_progress_changed.emit(q_pos, total_targets, round(overall_done, 1), row.output_filename)

            if self._stop_after_current:
                break

        self.logger.log(
            f"=== Batch Finished: {succeeded} completed, {failed} failed. Output: {batch_dir} ===",
            log_file=batch_log_file,
        )
        self.batch_finished.emit(str(batch_dir), succeeded, failed)

    def _run_parallel_multi_gpu(
        self,
        batch_dir: Path,
        batch_log_file: Path,
        manifest: ManifestManager,
        gpu_workers: List[Dict],
        enc_info: Dict,
        weighted_out_dirs: Optional[List[Path]] = None,
    ):
        """Chạy song song đồng thời trên TOÀN BỘ các GPU + ĐA Ổ ĐĨA của thiết bị (NVENC + QSV + AMF + SSD/HDD Striping)."""
        total_targets = len(self.target_indices)
        worker_count = min(total_targets, len(gpu_workers))
        active_workers = gpu_workers[:worker_count]
        labels_str = " + ".join(f"{w.get('label', w.get('encoder', ''))} [{w.get('encoder', '')}]" for w in active_workers)

        self.logger.log(
            f"=== Starting Multi-GPU Parallel Render ({total_targets} video(s) across {worker_count} GPU/HW slots: {labels_str}) -> {batch_dir} ===",
            log_file=batch_log_file,
        )

        job_q: queue.Queue = queue.Queue()
        out_dirs_pool = weighted_out_dirs if weighted_out_dirs else [batch_dir]
        for job_seq, row_idx in enumerate(self.target_indices):
            assigned_out_dir = out_dirs_pool[job_seq % len(out_dirs_pool)]
            job_q.put((row_idx, assigned_out_dir))

        lock = threading.Lock()
        row_pcts: Dict[int, float] = {idx: 0.0 for idx in self.target_indices}
        completed_count = 0
        succeeded = 0
        failed = 0

        def _gpu_worker(slot_id: int, worker_spec: Dict):
            nonlocal completed_count, succeeded, failed
            pipeline = SingleVideoRenderPipeline(
                base_dir=self.base_dir, library=self.library, logger=self.logger
            )
            slot_encoder = worker_spec.get("encoder", "libx265")
            slot_gpu_idx = int(worker_spec.get("gpu_device_index", -1))
            gpu_tag = worker_spec.get("label") or (
                "NVIDIA NVENC"
                if slot_encoder == "hevc_nvenc"
                else ("Intel QSV" if slot_encoder == "hevc_qsv" else ("AMD AMF" if slot_encoder == "hevc_amf" else slot_encoder))
            )
            slot_settings = copy.copy(self.settings)
            slot_settings.encoder = slot_encoder
            slot_settings.gpu_device_index = slot_gpu_idx

            while not self._stop_after_current:
                try:
                    row_idx, row_out_dir = job_q.get_nowait()
                except queue.Empty:
                    break

                row = self.rows[row_idx]
                row_snap = copy.deepcopy(row)
                self.logger.log(
                    f"[Multi-GPU Slot #{slot_id + 1} • {gpu_tag}] Rendering Video #{row_snap.row_id:02d} ({row_snap.output_filename})",
                    log_file=batch_log_file,
                )

                def on_row_status(st: str, pct: float, r_i=row_idx, r_name=row_snap.output_filename, r_orig=row):
                    r_orig.status = st
                    r_orig.progress = pct
                    self.row_status_changed.emit(r_i, st, pct)
                    with lock:
                        row_pcts[r_i] = pct
                        overall = sum(row_pcts.values()) / max(1, total_targets)
                        done_snapshot = completed_count
                    self.batch_progress_changed.emit(
                        done_snapshot, total_targets, round(overall, 1), f"{r_name} ({gpu_tag})"
                    )

                on_row_status("Validating", 2.0)

                used_settings = slot_settings
                ok, out_file, details = pipeline.render_row(
                    row=row_snap,
                    settings=used_settings,
                    batch_output_dir=row_out_dir,
                    batch_log_file=batch_log_file,
                    status_callback=on_row_status,
                    cancel_check=self.is_cancelled,
                    test_render_max_main_sec=self.test_render_max_main_sec,
                )

                if not ok and not self.is_cancelled() and row_snap.status != "Cancelled":
                    fb_enc = self._pick_fallback_encoder(used_settings.encoder, enc_info)
                    if fb_enc:
                        self.logger.log(
                            f"[Multi-GPU Slot #{slot_id + 1}] Video #{row_snap.row_id:02d}: '{used_settings.encoder}' failed/busy -> auto-fallback to '{fb_enc}'",
                            log_file=batch_log_file,
                        )
                        fb_settings = copy.copy(used_settings)
                        fb_settings.encoder = fb_enc
                        fb_settings.gpu_device_index = -1
                        used_settings = fb_settings
                        ok, out_file, details = pipeline.render_row(
                            row=row_snap,
                            settings=used_settings,
                            batch_output_dir=row_out_dir,
                            batch_log_file=batch_log_file,
                            status_callback=on_row_status,
                            cancel_check=self.is_cancelled,
                            test_render_max_main_sec=self.test_render_max_main_sec,
                        )

                with lock:
                    row.status = row_snap.status
                    row.progress = row_snap.progress
                    row.error_message = row_snap.error_message
                    row.last_output_path = row_snap.last_output_path
                    manifest.record_video_result(
                        row=row_snap,
                        settings=used_settings,
                        output_file=out_file,
                        selected_icons=details["selected_icons"],
                        selected_audio_assets=details["selected_audio_assets"],
                        start_time=details["start_time"],
                        end_time=details["end_time"],
                        ffmpeg_command=details["ffmpeg_command"],
                        validation_result=details["validation"],
                        thumbnail_path=details.get("thumbnail_path", ""),
                    )
                    is_motion_batch = any(getattr(r, "is_motion_mode", False) for r in self.rows)
                    if is_motion_batch and hasattr(self.settings_manager, "save_last_motion_batch"):
                        self.settings_manager.save_last_motion_batch(self.rows)
                    else:
                        self.settings_manager.save_last_batch(self.rows)
                    completed_count += 1
                    row_pcts[row_idx] = 100.0 if ok else row_pcts[row_idx]
                    if ok:
                        succeeded += 1
                    elif row.status != "Cancelled":
                        failed += 1
                    overall = sum(row_pcts.values()) / max(1, total_targets)
                    done_snapshot = completed_count

                self.batch_progress_changed.emit(
                    done_snapshot, total_targets, round(overall, 1), f"{row.output_filename} ({gpu_tag})"
                )
                job_q.task_done()

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = [pool.submit(_gpu_worker, i, spec) for i, spec in enumerate(active_workers)]
            for f in as_completed(futures):
                f.result()

        self.logger.log(
            f"=== Multi-GPU Batch Finished: {succeeded} completed, {failed} failed. Output: {batch_dir} ===",
            log_file=batch_log_file,
        )
        self.batch_finished.emit(str(batch_dir), succeeded, failed)
