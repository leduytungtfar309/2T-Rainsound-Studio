"""Visual Task Manager-style GPU (NVIDIA/Intel/AMD) & RAM Telemetry Header Cards."""
from pathlib import Path
from typing import Optional

import qtawesome as qta
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from engines.render.hardware_monitor import HardwareTelemetrySnapshot


class HardwareTelemetryBadge(QFrame):
    """Compact 2-line frosted glass telemetry card matching Studio top-right GPU & RAM pills."""

    def __init__(self, icon_size: int = 24, parent=None):
        super().__init__(parent)
        self.setObjectName("hwTelemetryCard")
        self.setFixedHeight(38)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 3, 10, 3)
        lay.setSpacing(8)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(icon_size, icon_size)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_lbl.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(self.icon_lbl)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(0)

        self.top_lbl = QLabel("")
        self.top_lbl.setObjectName("hwTelemetryTop")
        self.top_lbl.setTextFormat(Qt.TextFormat.RichText)
        text_col.addWidget(self.top_lbl)

        self.bottom_lbl = QLabel("")
        self.bottom_lbl.setObjectName("hwTelemetrySub")
        self.bottom_lbl.setTextFormat(Qt.TextFormat.RichText)
        text_col.addWidget(self.bottom_lbl)

        lay.addLayout(text_col)


class HardwareTelemetryStrip(QWidget):
    """Top-right visual GPU (NVIDIA logo + % + °C) and RAM (used/total GB + %) live monitor strip."""

    def __init__(self, base_dir: Path, parent=None):
        super().__init__(parent)
        self.base_dir = base_dir
        self.setStyleSheet("background: transparent;")
        self._last_vendor = ""

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self.gpu_card = HardwareTelemetryBadge(icon_size=24, parent=self)
        self.gpu_card.setObjectName("hwGpuCard")
        self.ram_card = HardwareTelemetryBadge(icon_size=22, parent=self)
        self.ram_card.setObjectName("hwRamCard")

        self.ram_card.icon_lbl.setPixmap(qta.icon("mdi6.memory", color="#22C55E").pixmap(22, 22))
        self._set_gpu_vendor_icon("nvidia")

        # Initial placeholders before first NVML tick
        self.gpu_card.top_lbl.setText("<b>GPU</b> <span style='color:#94A3B8;'>Đang quét...</span>")
        self.gpu_card.bottom_lbl.setText("<span style='color:#38BDF8;'>--%</span> <span style='color:#475569;'>|</span> <span style='color:#94A3B8;'>--°C</span>")
        self.ram_card.top_lbl.setText("<b>RAM</b>")
        self.ram_card.bottom_lbl.setText("<span style='color:#94A3B8;'>-- / -- GB</span>")

        lay.addWidget(self.gpu_card)
        lay.addWidget(self.ram_card)

    def _set_gpu_vendor_icon(self, vendor: str):
        v = (vendor or "cpu").lower()
        if v == self._last_vendor:
            return
        self._last_vendor = v
        if v == "nvidia":
            nv_png = self.base_dir / "assets" / "icons" / "gpu_nvidia.png"
            if nv_png.is_file():
                pm = QPixmap(str(nv_png)).scaled(
                    24,
                    24,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.gpu_card.icon_lbl.setPixmap(pm)
                return
            self.gpu_card.icon_lbl.setPixmap(qta.icon("mdi6.expansion-card", color="#76B900").pixmap(22, 22))
        elif v == "intel":
            self.gpu_card.icon_lbl.setPixmap(qta.icon("mdi6.chip", color="#38BDF8").pixmap(22, 22))
        elif v == "amd":
            self.gpu_card.icon_lbl.setPixmap(qta.icon("mdi6.expansion-card", color="#EF4444").pixmap(22, 22))
        else:
            self.gpu_card.icon_lbl.setPixmap(qta.icon("mdi6.cpu-64-bit", color="#94A3B8").pixmap(22, 22))

    def update_snapshot(self, snap: HardwareTelemetrySnapshot):
        self._set_gpu_vendor_icon(snap.gpu_vendor)

        vram_part = f" <span style='color:#94A3B8; font-weight:500;'>({snap.gpu_vram_total_gb:.0f}GB)</span>" if snap.gpu_vram_total_gb >= 0.5 else ""
        self.gpu_card.top_lbl.setText(f"<span style='color:#F1F5F9; font-weight:700;'>{snap.gpu_short_name}</span>{vram_part}")

        util_col = "#34D399" if snap.gpu_util_pct < 70 else ("#FBBF24" if snap.gpu_util_pct < 92 else "#F87171")
        if snap.gpu_temp_c is not None:
            t_c = int(snap.gpu_temp_c)
            temp_col = "#34D399" if t_c < 65 else ("#FBBF24" if t_c < 80 else "#F87171")
            temp_html = f"<span style='color:{temp_col}; font-weight:700;'>{t_c}°C</span>"
        else:
            temp_html = "<span style='color:#94A3B8;'>Hoạt động</span>"

        self.gpu_card.bottom_lbl.setText(
            f"<span style='color:{util_col}; font-weight:700;'>{snap.gpu_util_pct}%</span>"
            f" <span style='color:#475569;'>|</span> {temp_html}"
        )

        # Rich Task Manager-style tooltip
        tip_lines = [
            f"GPU chính: {snap.gpu_full_name}",
            f"Tải GPU: {snap.gpu_util_pct}%",
        ]
        if snap.gpu_temp_c is not None:
            tip_lines.append(f"Nhiệt độ GPU: {snap.gpu_temp_c}°C")
        if snap.gpu_vram_total_gb >= 0.5:
            tip_lines.append(f"VRAM đang dùng: {snap.gpu_vram_used_gb:.1f} / {snap.gpu_vram_total_gb:.0f} GB")
        if snap.extra_gpus:
            tip_lines.append(f"GPU phụ song song: {', '.join(snap.extra_gpus)}")
        tip_lines.append(f"CPU: {snap.cpu_threads} luồng xử lý")
        self.gpu_card.setToolTip("\n".join(tip_lines))

        # RAM card
        if snap.ram_total_gb >= 0.5:
            ram_pct_col = "#93C5FD" if snap.ram_percent < 75 else ("#FBBF24" if snap.ram_percent < 90 else "#F87171")
            self.ram_card.top_lbl.setText(
                f"<span style='color:#F1F5F9; font-weight:700;'>RAM {snap.ram_total_gb:.0f}GB</span>"
            )
            self.ram_card.bottom_lbl.setText(
                f"<span style='color:#CBD5E1;'>{snap.ram_used_gb:.1f} / {snap.ram_total_gb:.0f} GB</span> "
                f"<span style='color:{ram_pct_col}; font-weight:700;'>({snap.ram_percent}%)</span>"
            )
            self.ram_card.setToolTip(
                f"Bộ nhớ RAM hệ thống (Windows Task Manager)\n"
                f"Đang dùng: {snap.ram_used_gb:.2f} GB / {snap.ram_total_gb:.2f} GB ({snap.ram_percent}%)\n"
                f"CPU: {snap.cpu_threads} luồng"
            )
