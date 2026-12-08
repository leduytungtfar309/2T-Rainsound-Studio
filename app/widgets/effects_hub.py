"""Kho Hiệu Ứng hợp nhất (gộp Kho Âm Thanh & Kho Icon vào 1 trung tâm đa nhiệm Kính Lỏng gọn gàng)."""
from pathlib import Path
from typing import Optional

import qtawesome as qta
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from engines.audio.audio_library import AudioLibraryManager
from app.widgets.audio_library import AudioLibraryWidget
from app.widgets.icon_library import IconLibraryWidget


class EffectsHubWidget(QWidget):
    """Trung tâm Kho Hiệu Ứng hợp nhất 2 tab: Kho Âm Thanh & Kho Icon."""

    active_tab_changed = Signal(str)  # "audio" | "icon"

    def __init__(self, base_dir: Path, library: AudioLibraryManager, parent=None):
        super().__init__(parent)
        self.base_dir = base_dir
        self.library = library
        self._active_tab = "audio"
        self.setStyleSheet("background: transparent;")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Thanh chuyển tab gọn gàng (Kho Âm Thanh | Kho Icon)
        tab_bar = QFrame()
        tab_bar.setObjectName("glassMultitaskBar")
        t_lay = QHBoxLayout(tab_bar)
        t_lay.setContentsMargins(6, 5, 8, 5)
        t_lay.setSpacing(6)

        self.tab_audio_btn = QPushButton(" Kho Âm Thanh")
        self.tab_audio_btn.setObjectName("viewToggleBtn")
        self.tab_audio_btn.setCheckable(True)
        self.tab_audio_btn.setChecked(True)
        self.tab_audio_btn.setMinimumHeight(30)
        self.tab_audio_btn.setIcon(qta.icon("mdi6.music-box-multiple-outline", color="#38BDF8"))
        self.tab_audio_btn.clicked.connect(lambda: self.switch_tab("audio"))
        t_lay.addWidget(self.tab_audio_btn)

        self.tab_icon_btn = QPushButton(" Kho Icon")
        self.tab_icon_btn.setObjectName("viewToggleBtn")
        self.tab_icon_btn.setCheckable(True)
        self.tab_icon_btn.setChecked(False)
        self.tab_icon_btn.setMinimumHeight(30)
        self.tab_icon_btn.setIcon(qta.icon("mdi6.weather-pouring", color="#34D399"))
        self.tab_icon_btn.clicked.connect(lambda: self.switch_tab("icon"))
        t_lay.addWidget(self.tab_icon_btn)

        t_lay.addStretch()

        hint = QLabel("Gộp Kho Âm Thanh & Kho Icon • Đa nhiệm không khóa cửa sổ chính")
        hint.setObjectName("fieldLabel")
        t_lay.addWidget(hint)

        root.addWidget(tab_bar)

        self.stack = QStackedWidget()
        self.audio_widget = AudioLibraryWidget(self.library, parent=self, selection_mode=False)
        self.icon_widget = IconLibraryWidget(self.base_dir, parent=self)
        self.stack.addWidget(self.audio_widget)
        self.stack.addWidget(self.icon_widget)
        root.addWidget(self.stack, stretch=1)

    def switch_tab(self, tab: str):
        norm = "icon" if str(tab or "").strip().lower() in ("icon", "icons", "1") else "audio"
        self._active_tab = norm
        is_icon = norm == "icon"
        self.tab_audio_btn.blockSignals(True)
        self.tab_icon_btn.blockSignals(True)
        self.tab_audio_btn.setChecked(not is_icon)
        self.tab_icon_btn.setChecked(is_icon)
        self.tab_audio_btn.blockSignals(False)
        self.tab_icon_btn.blockSignals(False)
        self.stack.setCurrentIndex(1 if is_icon else 0)
        self.active_tab_changed.emit(norm)

    def current_tab(self) -> str:
        return self._active_tab
