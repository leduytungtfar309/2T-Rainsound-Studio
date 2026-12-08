"""Trình quản lý thư viện file âm thanh tiếng Việt với Vector Icons, hỗ trợ thêm từ ổ cứng, đổi tên file và nghe thử mọi định dạng."""
import os
import subprocess
import winsound
from pathlib import Path
from typing import Optional
import qtawesome as qta
import soundfile as sf
from PySide6.QtCore import Qt, Signal, QEvent, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QPushButton,
    QComboBox,
    QLineEdit,
    QLabel,
    QFileDialog,
    QAbstractItemView,
    QAbstractItemDelegate,
    QStyledItemDelegate,
    QMenu,
    QMessageBox,
)

from engines.audio.audio_library import AudioLibraryManager, CATEGORIES
from app.widgets.studio_ux import AsyncAudioPreviewPlayer

CAT_VN = {
    "rain": "Tiếng mưa (rain)",
    "wind": "Tiếng gió (wind)",
    "thunder": "Tiếng sấm (thunder)",
    "droplets": "Giọt nước rơi (droplets)",
    "ambience": "Không gian rừng/đêm (ambience)",
}


def _norm_path(p: str) -> str:
    try:
        return os.path.normcase(str(Path(p).resolve()))
    except Exception:
        return os.path.normcase(str(p))


class _AudioNameEditDelegate(QStyledItemDelegate):
    """Inline editor delegate for column 0 ('Tên file') — selects filename stem like Windows Explorer."""

    rename_submitted = Signal(str, str, str)  # (old_path, old_name, new_text)

    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        editor.setStyleSheet(
            "QLineEdit {"
            "  background-color: #0F172A;"
            "  color: #F8FAFC;"
            "  border: 2px solid #38BDF8;"
            "  border-radius: 4px;"
            "  padding: 0px 6px;"
            "  min-height: 0px;"
            "  selection-background-color: #2563EB;"
            "  selection-color: #FFFFFF;"
            "}"
        )
        return editor

    def setEditorData(self, editor, index):
        if not isinstance(editor, QLineEdit):
            return super().setEditorData(editor, index)
        full_name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        editor.setText(full_name)
        p = Path(full_name)
        stem_len = len(p.stem) if p.suffix else len(full_name)
        editor.setSelection(0, stem_len)
        QTimer.singleShot(0, lambda ed=editor, n=stem_len: self._select_stem_safe(ed, n))

    @staticmethod
    def _select_stem_safe(editor: QLineEdit, stem_len: int):
        try:
            if editor is not None:
                editor.setSelection(0, stem_len)
        except RuntimeError:
            pass

    def setModelData(self, editor, model, index):
        if not isinstance(editor, QLineEdit):
            return super().setModelData(editor, model, index)
        new_text = editor.text()
        old_path = str(index.data(Qt.ItemDataRole.UserRole) or "")
        old_name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        if old_path:
            self.rename_submitted.emit(old_path, old_name, new_text)

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect)

    def eventFilter(self, editor, event):
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.commitData.emit(editor)
                self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)
                return True
            if key == Qt.Key.Key_Escape:
                self.closeEditor.emit(
                    editor, QAbstractItemDelegate.EndEditHint.RevertModelCache
                )
                return True
        return super().eventFilter(editor, event)


class AudioLibraryWidget(QFrame):
    library_changed = Signal()
    asset_chosen = Signal(str, str)  # (path, category)
    asset_renamed = Signal(str, str)  # (old_path, new_path)

    def __init__(
        self,
        library: AudioLibraryManager,
        parent=None,
        initial_category: str = "All",
        selection_mode: bool = False,
    ):
        super().__init__(parent)
        self.setObjectName("studioCard")
        self.library = library
        self.selection_mode = selection_mode
        self._pending_rename = False
        self._playing_path: Optional[str] = None
        self._audio_player = AsyncAudioPreviewPlayer(library.base_dir, library, self)
        self._audio_player.playback_started.connect(self._on_async_playback_started)
        self._audio_player.playback_error.connect(self._on_async_playback_error)
        music_dir = Path.home() / "Music"
        self._last_browse_dir = str(music_dir if music_dir.exists() else Path.home())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        # Hàng 1: Lọc theo nhóm & Tìm kiếm rộng rãi (không bị bóp hẹp)
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(8)

        lbl_filter = QLabel("Lọc theo nhóm:")
        lbl_filter.setObjectName("fieldLabel")
        filter_bar.addWidget(lbl_filter)

        self.cat_filter = QComboBox()
        self.cat_filter.setMinimumWidth(190)
        self.cat_filter.addItem("Tất cả các nhóm", "All")
        for c in CATEGORIES:
            self.cat_filter.addItem(CAT_VN.get(c, c), c)
        idx_init = self.cat_filter.findData(initial_category)
        if idx_init >= 0:
            self.cat_filter.setCurrentIndex(idx_init)
        self.cat_filter.currentIndexChanged.connect(lambda _: self.refresh_table())
        filter_bar.addWidget(self.cat_filter)

        self.search_edit = QLineEdit()
        self.search_edit.setMinimumWidth(200)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText("Tìm kiếm theo tên file âm thanh...")
        self.search_edit.textChanged.connect(lambda _: self.refresh_table())
        filter_bar.addWidget(self.search_edit, stretch=1)
        layout.addLayout(filter_bar)

        # Hàng 2: Nạp file / thư mục vào nhóm & Làm mới
        add_bar = QHBoxLayout()
        add_bar.setSpacing(8)

        lbl_add = QLabel("Thêm vào nhóm:")
        lbl_add.setObjectName("fieldLabel")
        add_bar.addWidget(lbl_add)

        self.add_cat_combo = QComboBox()
        self.add_cat_combo.setMinimumWidth(190)
        for c in CATEGORIES:
            self.add_cat_combo.addItem(CAT_VN.get(c, c), c)
        idx_add = self.add_cat_combo.findData(initial_category)
        if idx_add >= 0:
            self.add_cat_combo.setCurrentIndex(idx_add)
        add_bar.addWidget(self.add_cat_combo)

        self.add_file_btn = QPushButton(" Thêm File từ Ổ Cứng")
        self.add_file_btn.setAutoDefault(False)
        self.add_file_btn.setIcon(qta.icon("mdi6.file-music-outline", color="#38BDF8"))
        self.add_file_btn.clicked.connect(self._on_add_files)
        add_bar.addWidget(self.add_file_btn)

        self.add_folder_btn = QPushButton(" Thêm Thư Mục")
        self.add_folder_btn.setAutoDefault(False)
        self.add_folder_btn.setIcon(qta.icon("mdi6.folder-music-outline", color="#38BDF8"))
        self.add_folder_btn.clicked.connect(self._on_add_folder)
        add_bar.addWidget(self.add_folder_btn)

        add_bar.addStretch()

        self.reload_btn = QPushButton(" Làm Mới")
        self.reload_btn.setAutoDefault(False)
        self.reload_btn.setIcon(qta.icon("mdi6.refresh", color="#94A3B8"))
        self.reload_btn.clicked.connect(self._on_reload_library)
        add_bar.addWidget(self.reload_btn)

        layout.addLayout(add_bar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Tên file", "Nhóm âm thanh", "Thời lượng", "Tần số mẫu", "Kênh", "Đường dẫn đầy đủ"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_table_context_menu)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 260)
        self.table.setColumnWidth(1, 165)
        self.table.setColumnWidth(2, 98)
        self.table.setColumnWidth(3, 96)
        self.table.setColumnWidth(4, 94)

        self._name_delegate = _AudioNameEditDelegate(self.table)
        self._name_delegate.rename_submitted.connect(self._on_inline_rename_submitted)
        self.table.setItemDelegateForColumn(0, self._name_delegate)
        self.table.cellDoubleClicked.connect(self._on_cell_double_clicked)

        self._f2_shortcut = QShortcut(QKeySequence(Qt.Key.Key_F2), self.table)
        self._f2_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._f2_shortcut.activated.connect(self._on_rename_selected)

        self._space_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Space), self.table)
        self._space_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._space_shortcut.activated.connect(self._on_toggle_preview_selected)

        layout.addWidget(self.table)

        self._default_hint_text = (
            "Mẹo: Nhấn đúp để chọn file cho video • Click chuột phải (hoặc Space) để nghe thử / dừng • F2 đổi tên."
            if self.selection_mode
            else "Mẹo: Nhấn đúp tên file / F2 để đổi tên • Click chuột phải (hoặc Space) để nghe thử / dừng âm thanh."
        )
        self.status_hint_lbl = QLabel(self._default_hint_text)
        self.status_hint_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout.addWidget(self.status_hint_lbl)

        bot_bar = QHBoxLayout()
        self.rename_btn = QPushButton(" Đổi Tên File")
        self.rename_btn.setAutoDefault(False)
        self.rename_btn.setIcon(qta.icon("mdi6.rename-box", color="#38BDF8"))
        self.rename_btn.setToolTip("Đổi tên file âm thanh đang chọn (Nhấn đúp vào tên file, nhấn F2 hoặc click chuột phải)")
        self.rename_btn.clicked.connect(self._on_rename_selected)

        self.remove_btn = QPushButton(" Gỡ Khỏi Thư Viện (Giữ file trên ổ cứng)")
        self.remove_btn.setAutoDefault(False)
        self.remove_btn.setIcon(qta.icon("mdi6.trash-can-outline", color="#F87171"))
        self.remove_btn.clicked.connect(self._on_remove_selected)

        bot_bar.addWidget(self.rename_btn)
        bot_bar.addWidget(self.remove_btn)
        bot_bar.addStretch()

        if self.selection_mode:
            self.choose_btn = QPushButton(" Chọn File Này cho Video")
            self.choose_btn.setObjectName("successBtn")
            self.choose_btn.setAutoDefault(False)
            self.choose_btn.setIcon(qta.icon("mdi6.check-circle-outline", color="#FFFFFF"))
            self.choose_btn.clicked.connect(self._on_choose_selected)
            bot_bar.addWidget(self.choose_btn)

        layout.addLayout(bot_bar)

        self.refresh_table()

    def _set_status_hint(self, text: str, success: bool = False, info: bool = False):
        self.status_hint_lbl.setText(text)
        if success:
            self.status_hint_lbl.setStyleSheet("color: #34D399; font-size: 11px; font-weight: 600;")
        elif info:
            self.status_hint_lbl.setStyleSheet("color: #38BDF8; font-size: 11px; font-weight: 600;")
        else:
            self.status_hint_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")

    def refresh_table(self, select_path: Optional[str] = None):
        cat = self.cat_filter.currentData() or "All"
        q = self.search_edit.text().strip().lower()
        filtered = []
        for a in self.library.assets:
            if cat != "All" and a.category != cat:
                continue
            if q and q not in a.name.lower():
                continue
            filtered.append(a)

        select_key = _norm_path(select_path) if select_path else None
        selected_row = -1

        self.table.setRowCount(len(filtered))
        for idx, a in enumerate(filtered):
            name_item = QTableWidgetItem(a.name)
            name_item.setData(Qt.ItemDataRole.UserRole, a.path)
            name_item.setFlags(name_item.flags() | Qt.ItemFlag.ItemIsEditable)
            if self.selection_mode:
                name_item.setToolTip(f"{a.name}\nClick chuột phải hoặc nhấn F2 để đổi tên file")
            else:
                name_item.setToolTip(f"{a.name}\nNhấn đúp vào tên file, nhấn F2 hoặc click chuột phải để đổi tên")
            self.table.setItem(idx, 0, name_item)

            cat_item = QTableWidgetItem(CAT_VN.get(a.category, a.category))
            cat_item.setData(Qt.ItemDataRole.UserRole, a.category)
            cat_item.setFlags(cat_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(idx, 1, cat_item)

            dur_item = QTableWidgetItem(f"{a.duration_sec:.1f} giây")
            dur_item.setFlags(dur_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(idx, 2, dur_item)

            sr_item = QTableWidgetItem(f"{a.sample_rate} Hz")
            sr_item.setFlags(sr_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(idx, 3, sr_item)

            ch_item = QTableWidgetItem("Stereo (2)" if a.channels == 2 else str(a.channels))
            ch_item.setFlags(ch_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(idx, 4, ch_item)

            path_item = QTableWidgetItem(a.path)
            path_item.setFlags(path_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            path_item.setToolTip(a.path)
            self.table.setItem(idx, 5, path_item)

            if select_key and _norm_path(a.path) == select_key:
                selected_row = idx

        if selected_row >= 0:
            self.table.selectRow(selected_row)
            self.table.setCurrentCell(selected_row, 0)
            target_item = self.table.item(selected_row, 0)
            if target_item is not None:
                self.table.scrollToItem(target_item)

    def _on_cell_double_clicked(self, row: int, col: int):
        if row < 0 or row >= self.table.rowCount():
            return
        if self.selection_mode:
            self.table.selectRow(row)
            self._on_choose_selected()
        elif col == 0:
            self._start_rename_row(row)

    def _on_table_context_menu(self, pos):
        item = self.table.itemAt(pos)
        if item is None:
            return
        row = item.row()
        self.table.selectRow(row)
        self.table.setCurrentCell(row, 0)

        menu = QMenu(self)
        if self.selection_mode:
            act_choose = menu.addAction(
                qta.icon("mdi6.check-circle-outline", color="#34D399"),
                "Chọn file này cho Video",
            )
            act_choose.triggered.connect(self._on_choose_selected)
            menu.addSeparator()

        act_play = menu.addAction(
            qta.icon("mdi6.play", color="#38BDF8"),
            "Nghe thử file này (Space)",
        )
        act_play.triggered.connect(self._on_preview_selected)

        act_stop = menu.addAction(
            qta.icon("mdi6.stop", color="#94A3B8"),
            "Dừng nghe",
        )
        act_stop.triggered.connect(self._stop_playback)

        menu.addSeparator()

        act_rename = menu.addAction(
            qta.icon("mdi6.rename-box", color="#38BDF8"),
            "Đổi tên file (F2)",
        )
        act_rename.triggered.connect(
            lambda _checked=False, r=row: QTimer.singleShot(0, lambda: self._start_rename_row(r))
        )

        menu.addSeparator()

        act_folder = menu.addAction(
            qta.icon("mdi6.folder-open-outline", color="#94A3B8"),
            "Mở thư mục chứa file",
        )
        act_folder.triggered.connect(lambda: self._open_file_folder(row))

        act_remove = menu.addAction(
            qta.icon("mdi6.trash-can-outline", color="#F87171"),
            "Gỡ khỏi thư viện (giữ file trên ổ cứng)",
        )
        act_remove.triggered.connect(self._on_remove_selected)

        menu.exec(self.table.viewport().mapToGlobal(pos))

    def _on_rename_selected(self):
        if self.table.state() == QAbstractItemView.State.EditingState:
            return
        sel = self.table.selectionModel().selectedRows()
        if not sel:
            QMessageBox.information(
                self, "Chưa chọn file", "Vui lòng chọn một file âm thanh để đổi tên."
            )
            return
        self._start_rename_row(sel[0].row())

    def _start_rename_row(self, row: int):
        if row < 0 or row >= self.table.rowCount():
            return
        name_item = self.table.item(row, 0)
        if name_item is None:
            return
        self.table.setFocus()
        self.table.selectRow(row)
        self.table.setCurrentCell(row, 0)
        self.table.scrollToItem(name_item)
        self.table.editItem(name_item)

    def _on_inline_rename_submitted(self, old_path: str, old_name: str, new_text: str):
        QTimer.singleShot(
            0,
            lambda op=old_path, on=old_name, nt=new_text: self._perform_rename(op, on, nt),
        )

    def _perform_rename(self, old_path: str, old_name: str, new_text: str):
        if self._pending_rename:
            return
        if (new_text or "").strip() == old_name:
            return
        self._pending_rename = True
        try:
            self._stop_playback()
            ok, msg, updated = self.library.rename_asset(old_path, new_text)
            if not ok:
                QMessageBox.warning(self, "Không thể đổi tên file", msg)
                self.refresh_table(select_path=old_path)
                return
            if updated is not None and updated.path != old_path:
                self.refresh_table(select_path=updated.path)
                self._set_status_hint(f"Đã đổi tên file thành: {updated.name}", success=True)
                self.asset_renamed.emit(old_path, updated.path)
                self.library_changed.emit()
        finally:
            self._pending_rename = False

    def _open_file_folder(self, row: int):
        path_item = self.table.item(row, 5)
        if not path_item:
            return
        target = Path(path_item.text())
        if target.exists():
            try:
                subprocess.Popen(["explorer", f"/select,{target}"])
            except Exception as e:
                QMessageBox.warning(self, "Không thể mở thư mục", str(e))
        elif target.parent.exists():
            try:
                os.startfile(str(target.parent))
            except Exception as e:
                QMessageBox.warning(self, "Không thể mở thư mục", str(e))
        else:
            QMessageBox.warning(
                self, "Không tìm thấy file", f"File không tồn tại trên ổ cứng:\n{target}"
            )

    def _on_choose_selected(self):
        sel = self.table.selectionModel().selectedRows()
        if not sel:
            QMessageBox.information(self, "Chưa chọn file", "Vui lòng chọn một file âm thanh trong danh sách.")
            return
        row_idx = sel[0].row()
        cat_item = self.table.item(row_idx, 1)
        path_item = self.table.item(row_idx, 5)
        if cat_item and path_item:
            self._stop_playback()
            cat = cat_item.data(Qt.ItemDataRole.UserRole) or "rain"
            self.asset_chosen.emit(path_item.text(), cat)

    def _on_reload_library(self):
        self.library.reload()
        self.refresh_table()
        self.library_changed.emit()

    def _on_add_files(self):
        cat = self.add_cat_combo.currentData() or "rain"
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Chọn file âm thanh từ ổ cứng để thêm vào thư viện",
            self._last_browse_dir,
            "File Âm Thanh (*.wav *.flac *.mp3 *.ogg *.m4a);;Tất cả file (*.*)",
        )
        if not files:
            return
        self._last_browse_dir = str(Path(files[0]).parent)
        added = 0
        for f in files:
            if self.library.add_file(Path(f), cat):
                added += 1
        self.refresh_table()
        self.library_changed.emit()
        if added > 0:
            QMessageBox.information(
                self,
                "Đã thêm âm thanh",
                f"Đã thêm thành công {added}/{len(files)} file vào nhóm '{CAT_VN.get(cat, cat)}'.",
            )
        else:
            QMessageBox.warning(
                self,
                "Không thể đọc file",
                "Không có file âm thanh hợp lệ nào được thêm. Vui lòng kiểm tra định dạng (.wav, .flac, .mp3, .ogg, .m4a).",
            )

    def _on_add_folder(self):
        cat = self.add_cat_combo.currentData() or "rain"
        folder = QFileDialog.getExistingDirectory(
            self, "Chọn thư mục chứa file âm thanh trên ổ cứng", self._last_browse_dir
        )
        if folder:
            self._last_browse_dir = folder
            added = self.library.add_folder(Path(folder), cat)
            self.refresh_table()
            self.library_changed.emit()
            QMessageBox.information(
                self,
                "Đã quét thư mục âm thanh",
                f"Đã thêm {added} file âm thanh từ thư mục vào nhóm '{CAT_VN.get(cat, cat)}'.",
            )

    def _on_toggle_preview_selected(self):
        if self.table.state() == QAbstractItemView.State.EditingState:
            return
        sel = self.table.selectionModel().selectedRows()
        if not sel:
            return
        path_item = self.table.item(sel[0].row(), 5)
        if not path_item:
            return
        cur_p = path_item.text()
        if self._playing_path and _norm_path(self._playing_path) == _norm_path(cur_p):
            self._stop_playback()
        else:
            self._on_preview_selected()

    def _on_preview_selected(self):
        sel = self.table.selectionModel().selectedRows()
        if not sel:
            return
        path_item = self.table.item(sel[0].row(), 5)
        if not path_item:
            return
        target = Path(path_item.text())
        if not target.exists():
            QMessageBox.warning(self, "Không tìm thấy file", f"File không tồn tại trên ổ cứng:\n{target}")
            return
        self._playing_path = str(target)
        self._set_status_hint(f"Đang nạp âm thanh: {target.name}...", info=True)
        self._audio_player.play_file(target, max_duration_sec=15.0)

    def _on_async_playback_started(self, label: str):
        self._set_status_hint(
            f"Đang nghe thử: {label}  —  Click chuột phải hoặc nhấn Space để dừng.",
            info=True,
        )

    def _on_async_playback_error(self, err: str):
        self._playing_path = None
        self._set_status_hint(self._default_hint_text)
        QMessageBox.warning(self, "Lỗi nghe thử", f"Không thể phát file âm thanh:\n{err}")

    def _stop_playback(self):
        self._audio_player.stop()
        if self._playing_path is not None:
            self._playing_path = None
            self._set_status_hint(self._default_hint_text)

    def hideEvent(self, event):
        self._stop_playback()
        super().hideEvent(event)

    def closeEvent(self, event):
        self._audio_player.shutdown()
        super().closeEvent(event)

    def _on_remove_selected(self):
        sel = self.table.selectionModel().selectedRows()
        if not sel:
            return
        path_item = self.table.item(sel[0].row(), 5)
        if path_item:
            self._stop_playback()
            self.library.remove_asset(path_item.text())
            self.refresh_table()
            self.library_changed.emit()
