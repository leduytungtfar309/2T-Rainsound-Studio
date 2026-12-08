"""Hộp thoại thông báo cập nhật 1-Click & cấu hình nguồn GitHub Releases chuẩn Studio v3.4 Liquid Glass."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

import qtawesome as qta
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from core.auto_updater import (
    UpdateConfig,
    UpdateDownloadWorkerThread,
    UpdateReleaseInfo,
    can_self_update_in_place,
    check_for_update_smart,
    launch_self_restart,
    launch_staged_installer,
    load_update_config,
    save_update_config,
)
from core.version import APP_VERSION


_DIALOG_STYLE = """
QDialog {
    background-color: #0B1222;
    color: #E2E8F0;
}
QFrame#updateCard {
    background-color: rgba(15, 25, 46, 220);
    border: 1px solid rgba(56, 189, 248, 0.30);
    border-radius: 12px;
}
QLabel#updateTitle {
    color: #F8FAFC;
    font-size: 16px;
    font-weight: 700;
}
QLabel#updateSub {
    color: #94A3B8;
    font-size: 12px;
}
QLabel#verPillOld {
    background-color: rgba(148, 163, 184, 0.16);
    color: #CBD5E1;
    border: 1px solid rgba(148, 163, 184, 0.35);
    border-radius: 9px;
    padding: 3px 10px;
    font-weight: 600;
}
QLabel#verPillNew {
    background-color: rgba(16, 185, 129, 0.20);
    color: #34D399;
    border: 1px solid rgba(52, 211, 153, 0.55);
    border-radius: 9px;
    padding: 3px 10px;
    font-weight: 700;
}
QLabel#pkgPill {
    background-color: rgba(56, 189, 248, 0.16);
    color: #38BDF8;
    border: 1px solid rgba(56, 189, 248, 0.42);
    border-radius: 9px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}
QPlainTextEdit {
    background-color: rgba(9, 15, 29, 215);
    color: #E2E8F0;
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 8px;
    padding: 8px;
    font-size: 12px;
}
QProgressBar {
    background-color: rgba(15, 23, 42, 210);
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 7px;
    height: 16px;
    text-align: center;
    color: #F8FAFC;
    font-size: 11px;
    font-weight: 700;
}
QProgressBar::chunk {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284C7, stop:1 #10B981);
    border-radius: 6px;
}
QPushButton#primaryUpdateBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0EA5E9, stop:1 #10B981);
    color: #FFFFFF;
    border: 1px solid rgba(52, 211, 153, 0.65);
    border-radius: 8px;
    padding: 7px 16px;
    font-weight: 700;
}
QPushButton#primaryUpdateBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #38BDF8, stop:1 #34D399);
}
QPushButton#primaryUpdateBtn:disabled {
    background: rgba(51, 65, 85, 0.65);
    color: #94A3B8;
    border-color: rgba(148, 163, 184, 0.25);
}
QPushButton#secondaryUpdateBtn {
    background-color: rgba(30, 41, 59, 0.85);
    color: #E2E8F0;
    border: 1px solid rgba(148, 163, 184, 0.30);
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton#secondaryUpdateBtn:hover {
    background-color: rgba(51, 65, 85, 0.95);
    border-color: rgba(56, 189, 248, 0.55);
}
QLineEdit, QSpinBox {
    background-color: rgba(9, 15, 29, 215);
    color: #F8FAFC;
    border: 1px solid rgba(148, 163, 184, 0.30);
    border-radius: 7px;
    padding: 6px 9px;
}
QLineEdit:focus, QSpinBox:focus {
    border-color: #38BDF8;
}
"""


class UpdateNotificationDialog(QDialog):
    """Hộp thoại thông báo phiên bản mới, hiển thị ghi chú & tải cài đặt 1-Click."""

    install_ready_to_restart = Signal(str)  # staged ps1 script path
    version_skipped = Signal(str)

    def __init__(
        self,
        base_dir: Path,
        release: UpdateReleaseInfo,
        current_version: str = APP_VERSION,
        is_export_busy_cb: Optional[Callable[[], bool]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.base_dir = base_dir
        self.release = release
        self.current_version = current_version
        self._is_export_busy_cb = is_export_busy_cb
        self._dl_worker: Optional[UpdateDownloadWorkerThread] = None

        self.setWindowTitle(f"Cập nhật 2T Rainsound Studio v{release.version}")
        self.setMinimumSize(540, 410)
        self.setStyleSheet(_DIALOG_STYLE)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        card = QFrame()
        card.setObjectName("updateCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        # Header
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(qta.icon("mdi6.rocket-launch-outline", color="#34D399").pixmap(28, 28))
        hdr.addWidget(ic)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_lbl = QLabel(self.release.title or f"Có phiên bản mới v{self.release.version}")
        title_lbl.setObjectName("updateTitle")
        title_col.addWidget(title_lbl)

        pub_date = (self.release.published_at or "")[:10]
        sub_txt = f"Phát hành từ GitHub • Giữ nguyên 100% cài đặt, kho nhạc/icon & video đã xuất"
        if pub_date:
            sub_txt = f"Phát hành ngày {pub_date} • " + sub_txt
        sub_lbl = QLabel(sub_txt)
        sub_lbl.setObjectName("updateSub")
        title_col.addWidget(sub_lbl)
        hdr.addLayout(title_col, stretch=1)
        cl.addLayout(hdr)

        # Version & Package pills
        pills = QHBoxLayout()
        pills.setSpacing(8)
        old_p = QLabel(f"Hiện tại: v{self.current_version}")
        old_p.setObjectName("verPillOld")
        pills.addWidget(old_p)

        arr = QLabel()
        arr.setPixmap(qta.icon("mdi6.arrow-right-bold", color="#38BDF8").pixmap(16, 16))
        pills.addWidget(arr)

        new_lbl_txt = (
            f"Commit mới: {self.release.tag_name}"
            if self.release.sync_kind == "git_branch"
            else f"Bản mới: v{self.release.version}"
        )
        new_p = QLabel(new_lbl_txt)
        new_p.setObjectName("verPillNew")
        pills.addWidget(new_p)

        if self.release.sync_kind == "git_branch":
            pkg_desc = f"Hot-Sync trực tiếp ({len(self.release.changed_files)} tệp • {self.release.size_human})"
        elif self.release.is_light_patch:
            pkg_desc = f"Gói cập nhật nhẹ ({self.release.size_mb:.1f} MB • giữ FFmpeg)"
        else:
            pkg_desc = f"Gói đầy đủ ({self.release.size_mb:.1f} MB)"
        pkg_p = QLabel(pkg_desc)
        pkg_p.setObjectName("pkgPill")
        pills.addWidget(pkg_p)
        pills.addStretch()
        cl.addLayout(pills)

        # Release notes
        notes_hdr = QLabel("Nội dung thay đổi trong bản cập nhật:")
        notes_hdr.setStyleSheet("color: #CBD5E1; font-weight: 600; font-size: 12px;")
        cl.addWidget(notes_hdr)

        self.notes_box = QPlainTextEdit()
        self.notes_box.setReadOnly(True)
        self.notes_box.setPlainText(self.release.release_notes or "Cập nhật hiệu năng và tính năng mới.")
        self.notes_box.setMinimumHeight(145)
        cl.addWidget(self.notes_box, stretch=1)

        # Progress area (ẩn cho đến khi bấm Cập nhật ngay)
        self.progress_wrap = QFrame()
        self.progress_wrap.setStyleSheet("background: transparent;")
        pl = QVBoxLayout(self.progress_wrap)
        pl.setContentsMargins(0, 4, 0, 0)
        pl.setSpacing(5)

        self.status_lbl = QLabel("Sẵn sàng tải xuống...")
        self.status_lbl.setStyleSheet("color: #38BDF8; font-size: 12px; font-weight: 600;")
        pl.addWidget(self.status_lbl)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        pl.addWidget(self.progress_bar)
        self.progress_wrap.setVisible(False)
        cl.addWidget(self.progress_wrap)

        root.addWidget(card, stretch=1)

        # Action Buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.skip_btn = QPushButton("Bỏ qua bản này")
        self.skip_btn.setObjectName("secondaryUpdateBtn")
        self.skip_btn.clicked.connect(self._on_skip_clicked)
        btn_row.addWidget(self.skip_btn)

        btn_row.addStretch()

        self.later_btn = QPushButton("Để sau")
        self.later_btn.setObjectName("secondaryUpdateBtn")
        self.later_btn.clicked.connect(self._on_later_or_cancel)
        btn_row.addWidget(self.later_btn)

        self.update_btn = QPushButton(" Cập nhật ngay")
        self.update_btn.setObjectName("primaryUpdateBtn")
        self.update_btn.setIcon(qta.icon("mdi6.cloud-download-outline", color="#FFFFFF"))
        self.update_btn.clicked.connect(self._on_start_update)
        btn_row.addWidget(self.update_btn)

        root.addLayout(btn_row)

    def _on_skip_clicked(self):
        cfg = load_update_config(self.base_dir)
        cfg.skipped_version = self.release.update_identity
        save_update_config(self.base_dir, cfg)
        self.version_skipped.emit(self.release.update_identity)
        self.reject()

    def _on_later_or_cancel(self):
        if self._dl_worker is not None and self._dl_worker.isRunning():
            self._dl_worker.request_cancel()
            self.later_btn.setEnabled(False)
            self.status_lbl.setText("Đang hủy tải xuống...")
            return
        self.reject()

    def _on_start_update(self):
        if self._is_export_busy_cb is not None and self._is_export_busy_cb():
            QMessageBox.warning(
                self,
                "Đang xuất video",
                "Ứng dụng đang xuất video trong hàng đợi.\n"
                "Hãy đợi lô xuất hoàn tất rồi bấm 'Cập nhật ngay' để không làm gián đoạn file đang render.",
            )
            return

        if not can_self_update_in_place(self.base_dir, self.release):
            QMessageBox.information(
                self,
                "Đang chạy từ mã nguồn (.venv)",
                "Chế độ cập nhật gói ZIP chỉ áp dụng trên máy khách chạy bản EXE đóng gói.",
            )
            return

        cfg = load_update_config(self.base_dir)
        self.progress_wrap.setVisible(True)
        self.update_btn.setEnabled(False)
        self.skip_btn.setEnabled(False)
        self.later_btn.setText("Hủy tải")

        self._dl_worker = UpdateDownloadWorkerThread(
            base_dir=self.base_dir,
            release=self.release,
            token=cfg.github_token,
            current_version=self.current_version,
            parent=self,
        )
        self._dl_worker.progress_changed.connect(self._on_download_progress)
        self._dl_worker.download_finished.connect(self._on_download_finished)
        self._dl_worker.start()

    def _on_download_progress(self, done: int, total: int, speed_mbps: float, phase: str):
        if total > 0:
            pct = max(0, min(100, int((done * 100) / total)))
            self.progress_bar.setValue(pct)
            if total < 1024 * 1024:
                done_kb = done / 1024.0
                tot_kb = total / 1024.0
                self.status_lbl.setText(f"{phase}  ({done_kb:.0f} / {tot_kb:.0f} KB)")
            else:
                done_mb = done / (1024.0 * 1024.0)
                tot_mb = total / (1024.0 * 1024.0)
                if speed_mbps > 0:
                    self.status_lbl.setText(f"{phase}  {done_mb:.1f} / {tot_mb:.1f} MB  ({speed_mbps:.1f} MB/s)")
                else:
                    self.status_lbl.setText(phase)
        else:
            self.status_lbl.setText(phase)

    def _on_download_finished(self, ok: bool, staged_ps1: str, err_msg: str):
        if not ok:
            self.update_btn.setEnabled(True)
            self.skip_btn.setEnabled(True)
            self.later_btn.setEnabled(True)
            self.later_btn.setText("Đóng")
            self.status_lbl.setText(f"Lỗi: {err_msg}")
            self.status_lbl.setStyleSheet("color: #F87171; font-size: 12px; font-weight: 600;")
            if "Đã hủy" not in err_msg:
                QMessageBox.warning(self, "Không thể cập nhật", err_msg)
            return

        self.progress_bar.setValue(100)
        self.status_lbl.setStyleSheet("color: #34D399; font-size: 12px; font-weight: 700;")
        self.status_lbl.setText("Cập nhật & xác thực hoàn tất! Đang khởi động lại để áp dụng bản mới...")
        try:
            if staged_ps1 == "__GIT_RESTART__":
                launch_self_restart(self.base_dir)
            else:
                launch_staged_installer(Path(staged_ps1))
            self.install_ready_to_restart.emit(staged_ps1)
            self.accept()
        except Exception as e:
            self.update_btn.setEnabled(True)
            self.later_btn.setEnabled(True)
            self.later_btn.setText("Đóng")
            QMessageBox.critical(self, "Lỗi khởi chạy lại ứng dụng", f"Không thể tự khởi động lại:\n{e}")

    def closeEvent(self, event):
        if self._dl_worker is not None and self._dl_worker.isRunning():
            self._dl_worker.request_cancel()
            self._dl_worker.wait(2500)
        super().closeEvent(event)


class UpdateSettingsDialog(QDialog):
    """Hộp thoại cấu hình kho GitHub cập nhật (hỗ trợ cả Private Repo nội bộ & Public Repo)."""

    config_saved = Signal(object)

    def __init__(self, base_dir: Path, parent=None):
        super().__init__(parent)
        self.base_dir = base_dir
        self.setWindowTitle("Cấu hình Nguồn Cập Nhật GitHub")
        self.setMinimumWidth(480)
        self.setStyleSheet(_DIALOG_STYLE)
        self._cfg = load_update_config(base_dir)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        card = QFrame()
        card.setObjectName("updateCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        title = QLabel("Nguồn cập nhật tự động từ GitHub Releases")
        title.setObjectName("updateTitle")
        cl.addWidget(title)

        desc = QLabel(
            "Dùng chung cho team nội bộ (Private Repo cần Fine-grained Token chỉ-đọc) "
            "hoặc Public Repo (để trống ô Token)."
        )
        desc.setWordWrap(True)
        desc.setObjectName("updateSub")
        cl.addWidget(desc)

        cl.addWidget(QLabel("Chế độ cập nhật:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Đồng bộ thư mục GitHub trực tiếp (Hot-Sync • chỉ tải file vừa sửa)", "git_branch")
        self.mode_combo.addItem("Tải gói GitHub Releases ZIP (nâng cấp trọn bộ binary EXE)", "release_zip")
        cur_idx = 0 if self._cfg.update_mode != "release_zip" else 1
        self.mode_combo.setCurrentIndex(cur_idx)
        cl.addWidget(self.mode_combo)

        repo_row = QHBoxLayout()
        repo_row.setSpacing(6)
        self.repo_edit = QLineEdit(self._cfg.github_repo)
        self.repo_edit.setPlaceholderText("Ví dụ: leduytungtfar309/2T-Rainsound-Studio")
        repo_row.addWidget(self.repo_edit, stretch=3)

        self.branch_edit = QLineEdit(self._cfg.github_branch or "main")
        self.branch_edit.setPlaceholderText("main")
        self.branch_edit.setFixedWidth(92)
        self.branch_edit.setToolTip("Tên nhánh GitHub để đồng bộ (mặc định: main)")
        repo_row.addWidget(self.branch_edit, stretch=1)
        cl.addWidget(QLabel("Kho GitHub (owner/repo) & Nhánh:"))
        cl.addLayout(repo_row)

        cl.addWidget(QLabel("GitHub Token chỉ-đọc (để trống nếu là kho Public):"))
        tok_row = QHBoxLayout()
        tok_row.setSpacing(6)
        self.token_edit = QLineEdit(self._cfg.github_token)
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("github_pat_... (quyền Contents: Read-only)")
        tok_row.addWidget(self.token_edit, stretch=1)

        self.show_tok_btn = QPushButton()
        self.show_tok_btn.setObjectName("secondaryUpdateBtn")
        self.show_tok_btn.setCheckable(True)
        self.show_tok_btn.setFixedWidth(38)
        self.show_tok_btn.setIcon(qta.icon("mdi6.eye-outline", color="#94A3B8"))
        self.show_tok_btn.toggled.connect(
            lambda ch: self.token_edit.setEchoMode(QLineEdit.EchoMode.Normal if ch else QLineEdit.EchoMode.Password)
        )
        tok_row.addWidget(self.show_tok_btn)
        cl.addLayout(tok_row)

        self.enabled_chk = QCheckBox("Bật tự động thông báo khi có bản mới trên GitHub")
        self.enabled_chk.setChecked(self._cfg.enabled)
        cl.addWidget(self.enabled_chk)

        self.startup_chk = QCheckBox("Tự kiểm tra ngay khi khởi động ứng dụng")
        self.startup_chk.setChecked(self._cfg.check_on_startup)
        cl.addWidget(self.startup_chk)

        self.light_chk = QCheckBox("Ưu tiên tải gói Update nhẹ (~110 MB, giữ FFmpeg có sẵn)")
        self.light_chk.setChecked(self._cfg.prefer_light_patch)
        cl.addWidget(self.light_chk)

        int_row = QHBoxLayout()
        int_row.addWidget(QLabel("Kiểm tra ngầm định kỳ mỗi:"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(5, 1440)
        self.interval_spin.setSuffix(" phút")
        self.interval_spin.setValue(int(self._cfg.check_interval_minutes or 30))
        int_row.addWidget(self.interval_spin)
        int_row.addStretch()
        cl.addLayout(int_row)

        self.test_status_lbl = QLabel("")
        self.test_status_lbl.setWordWrap(True)
        self.test_status_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
        cl.addWidget(self.test_status_lbl)

        root.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.test_btn = QPushButton(" Kiểm tra kết nối")
        self.test_btn.setObjectName("secondaryUpdateBtn")
        self.test_btn.setIcon(qta.icon("mdi6.lan-connect", color="#38BDF8"))
        self.test_btn.clicked.connect(self._on_test_connection)
        btn_row.addWidget(self.test_btn)

        btn_row.addStretch()

        cancel_btn = QPushButton("Hủy")
        cancel_btn.setObjectName("secondaryUpdateBtn")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton(" Lưu cấu hình")
        save_btn.setObjectName("primaryUpdateBtn")
        save_btn.setIcon(qta.icon("mdi6.content-save-outline", color="#FFFFFF"))
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn)

        root.addLayout(btn_row)

    def _collect_cfg(self) -> UpdateConfig:
        repo = self.repo_edit.text().strip()
        if "github.com/" in repo.lower():
            repo = repo.split("github.com/", 1)[1].strip("/")
            if repo.lower().endswith(".git"):
                repo = repo[:-4]
        return UpdateConfig(
            enabled=self.enabled_chk.isChecked(),
            update_mode=str(self.mode_combo.currentData() or "git_branch"),
            github_repo=repo,
            github_branch=self.branch_edit.text().strip() or "main",
            github_token=self.token_edit.text().strip(),
            api_base_url=self._cfg.api_base_url,
            check_on_startup=self.startup_chk.isChecked(),
            check_interval_minutes=int(self.interval_spin.value()),
            prefer_light_patch=self.light_chk.isChecked(),
            skipped_version="",
            last_checked_at=self._cfg.last_checked_at,
        )

    def _on_test_connection(self):
        cfg = self._collect_cfg()
        if not cfg.is_configured:
            self.test_status_lbl.setStyleSheet("color: #FBBF24; font-size: 12px;")
            self.test_status_lbl.setText("Vui lòng nhập kho GitHub đúng dạng: ten-tai-khoan/ten-repo")
            return
        self.test_status_lbl.setStyleSheet("color: #38BDF8; font-size: 12px;")
        self.test_status_lbl.setText("Đang kiểm tra kết nối tới GitHub...")
        self.test_btn.setEnabled(False)
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        info, has_upd, msg = check_for_update_smart(self.base_dir, cfg=cfg, timeout=12.0)
        self.test_btn.setEnabled(True)
        if info is not None:
            color = "#34D399" if has_upd else "#38BDF8"
            self.test_status_lbl.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: 600;")
            self.test_status_lbl.setText(f"Kết nối OK • {msg}")
        else:
            self.test_status_lbl.setStyleSheet("color: #F87171; font-size: 12px;")
            self.test_status_lbl.setText(msg)

    def _on_save(self):
        cfg = self._collect_cfg()
        save_update_config(self.base_dir, cfg)
        self.config_saved.emit(cfg)
        self.accept()
