"""Hệ thống thiết kế macOS Tahoe (macOS 26) Liquid Glass UI (San Francisco Pro Typography) cho 2T Rainsound."""
from pathlib import Path
from typing import List, Optional
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from core.runtime_paths import get_app_base_dir, get_bundle_dir


def _resolve_icons_dir() -> str:
    for root in (get_app_base_dir(), get_bundle_dir(), Path(__file__).resolve().parent.parent):
        cand = root / "assets" / "icons"
        if (cand / "ui_arrow_down.png").is_file():
            return cand.as_posix()
    return (get_app_base_dir() / "assets" / "icons").as_posix()


_ICONS_DIR = _resolve_icons_dir()
_ARROW_UP_URL = f"{_ICONS_DIR}/ui_arrow_up.png"
_ARROW_DOWN_URL = f"{_ICONS_DIR}/ui_arrow_down.png"

_SF_FONT_FILES = (
    "SF-Pro-Text-Regular.otf",
    "SF-Pro-Text-Medium.otf",
    "SF-Pro-Text-Semibold.otf",
    "SF-Pro-Text-Bold.otf",
    "SF-Pro-Display-Regular.otf",
    "SF-Pro-Display-Semibold.otf",
    "SF-Pro-Display-Bold.otf",
)

_LOADED_SF_FAMILIES: List[str] = []


def load_san_francisco_fonts(base_dir: Path, app: Optional[QApplication] = None) -> str:
    """
    Nạp toàn bộ bộ font Apple San Francisco (SF Pro Text & SF Pro Display) từ assets/fonts
    và áp dụng làm font hệ thống mặc định cho toàn bộ QApplication.
    """
    global _LOADED_SF_FAMILIES
    fonts_dir = base_dir / "assets" / "fonts"
    if not _LOADED_SF_FAMILIES:
        loaded: List[str] = []
        for fname in _SF_FONT_FILES:
            fp = fonts_dir / fname
            if fp.is_file():
                fid = QFontDatabase.addApplicationFont(str(fp))
                if fid >= 0:
                    for fam in QFontDatabase.applicationFontFamilies(fid):
                        if fam not in loaded:
                            loaded.append(fam)
        _LOADED_SF_FAMILIES = loaded

    primary_family = (
        "SF Pro Text"
        if "SF Pro Text" in _LOADED_SF_FAMILIES
        else (_LOADED_SF_FAMILIES[0] if _LOADED_SF_FAMILIES else "SF Pro Text")
    )

    target_app = app or QApplication.instance()
    if target_app is not None:
        font = QFont(primary_family, 10)
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        target_app.setFont(font)

    return primary_family


DARK_STYLESHEET = (
"""
/* === 2T RAINSOUND STUDIO v3.3 — DEEP-OCEAN LIQUID GLASS • SAN FRANCISCO PRO TYPOGRAPHY === */
QMainWindow, QDialog, QMessageBox {
    background-color: #050914;
    color: rgba(244, 248, 255, 248);
    font-family: "SF Pro Text", "SF Pro Display", "San Francisco", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 13px;
}

QWidget {
    background-color: transparent;
    color: rgba(240, 246, 255, 244);
    font-family: "SF Pro Text", "SF Pro Display", "San Francisco", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    font-size: 13px;
}

/* === STUDIO DEEP-OCEAN GLASS SURFACES === */
QFrame#studioCard {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(36, 56, 94, 152),
        stop:0.06 rgba(16, 25, 44, 186),
        stop:0.50 rgba(12, 19, 35, 196),
        stop:1 rgba(9, 14, 27, 212)
    );
    border: 1px solid rgba(96, 165, 250, 56);
    border-top: 1px solid rgba(186, 230, 253, 118);
    border-bottom: 1px solid rgba(56, 189, 248, 38);
    border-radius: 14px;
}

QFrame#previewDeckCard {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(38, 60, 102, 162),
        stop:0.07 rgba(15, 24, 43, 194),
        stop:0.50 rgba(11, 18, 34, 204),
        stop:1 rgba(8, 13, 25, 218)
    );
    border: 1px solid rgba(96, 165, 250, 68);
    border-top: 1px solid rgba(186, 230, 253, 132);
    border-bottom: 1px solid rgba(56, 189, 248, 46);
    border-radius: 14px;
}

QFrame#editorSectionBox {
    background-color: rgba(10, 17, 32, 148);
    border: 1px solid rgba(96, 165, 250, 40);
    border-top: 1px solid rgba(147, 197, 253, 66);
    border-radius: 11px;
}

QFrame#studioTopNavBar {
    background-color: qlineargradient(
        x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(16, 28, 52, 224),
        stop:0.50 rgba(13, 22, 42, 216),
        stop:1 rgba(16, 28, 54, 224)
    );
    border: 1px solid rgba(96, 165, 250, 62);
    border-top: 1px solid rgba(186, 230, 253, 128);
    border-bottom: 1px solid rgba(56, 189, 248, 48);
    border-radius: 13px;
}

QFrame#projectSubBar {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(22, 35, 62, 188),
        stop:1 rgba(11, 18, 34, 204)
    );
    border: 1px solid rgba(96, 165, 250, 48);
    border-top: 1px solid rgba(147, 197, 253, 88);
    border-radius: 12px;
}

QFrame#studioSideRail {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(18, 30, 56, 212),
        stop:0.50 rgba(12, 20, 38, 214),
        stop:1 rgba(9, 15, 29, 222)
    );
    border: 1px solid rgba(96, 165, 250, 52);
    border-top: 1px solid rgba(186, 230, 253, 108);
    border-radius: 14px;
}

QFrame#hwGpuCard, QFrame#hwRamCard, QFrame#hwTelemetryCard {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(20, 34, 62, 224),
        stop:1 rgba(10, 18, 34, 234)
    );
    border: 1px solid rgba(96, 165, 250, 62);
    border-top: 1px solid rgba(186, 230, 253, 112);
    border-radius: 10px;
}
QFrame#hwGpuCard {
    border: 1px solid rgba(118, 185, 0, 88);
    border-top: 1px solid rgba(163, 230, 53, 128);
}
QFrame#hwRamCard {
    border: 1px solid rgba(34, 197, 94, 78);
    border-top: 1px solid rgba(134, 239, 172, 118);
}
QLabel#hwTelemetryTop {
    background: transparent;
    color: #F1F5F9;
    font-size: 11px;
    font-weight: 700;
}
QLabel#hwTelemetrySub {
    background: transparent;
    color: #CBD5E1;
    font-size: 10.5px;
    font-weight: 600;
}

QFrame#exportConfirmBar {
    background-color: qlineargradient(
        x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(14, 42, 78, 232),
        stop:0.55 rgba(13, 32, 62, 228),
        stop:1 rgba(10, 46, 56, 232)
    );
    border: 1px solid rgba(56, 189, 248, 125);
    border-top: 1px solid rgba(186, 230, 253, 175);
    border-radius: 12px;
}

QPushButton#resetDetailBtn {
    background-color: rgba(14, 34, 64, 175);
    border: 1px solid rgba(56, 189, 248, 92);
    border-radius: 8px;
    color: #7DD3FC;
    font-weight: 700;
    font-size: 11.5px;
    padding: 3px 10px;
}
QPushButton#resetDetailBtn:hover {
    background-color: rgba(37, 99, 235, 115);
    border: 1px solid rgba(125, 211, 252, 185);
    color: #FFFFFF;
}
QPushButton#resetDetailBtn:pressed {
    background-color: rgba(29, 78, 216, 175);
}

QToolButton#sideRailBtn, QPushButton#sideRailBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    color: rgba(186, 204, 228, 224);
    font-size: 10px;
    font-weight: 600;
    padding: 5px 2px;
    min-height: 46px;
}
QToolButton#sideRailBtn:hover, QPushButton#sideRailBtn:hover {
    background-color: rgba(56, 139, 253, 46);
    border: 1px solid rgba(96, 165, 250, 105);
    color: #FFFFFF;
}
QToolButton#sideRailBtn:checked, QPushButton#sideRailBtn:checked {
    background-color: qlineargradient(
        x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(37, 128, 255, 236),
        stop:1 rgba(14, 92, 224, 244)
    );
    border: 1px solid rgba(147, 215, 255, 210);
    border-top: 1px solid rgba(255, 255, 255, 198);
    color: #FFFFFF;
    font-weight: 700;
}

QPushButton#topNavPillBtn {
    background-color: rgba(255, 255, 255, 10);
    border: 1px solid transparent;
    border-radius: 10px;
    color: rgba(203, 219, 240, 228);
    font-size: 12px;
    font-weight: 600;
    padding: 5px 12px;
    min-height: 22px;
}
QPushButton#topNavPillBtn:hover {
    background-color: rgba(56, 139, 253, 42);
    border: 1px solid rgba(96, 165, 250, 110);
    color: #FFFFFF;
}
QPushButton#topNavPillBtn:checked {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(56, 152, 255, 238),
        stop:1 rgba(18, 102, 232, 244)
    );
    border: 1px solid rgba(147, 215, 255, 210);
    border-top: 1px solid rgba(255, 255, 255, 210);
    color: #FFFFFF;
    font-weight: 700;
}

QLabel#telemetryPill {
    background-color: rgba(12, 22, 42, 198);
    color: #CBD5E1;
    border: 1px solid rgba(96, 165, 250, 72);
    border-top: 1px solid rgba(186, 230, 253, 102);
    border-radius: 9px;
    padding: 3px 10px;
    font-family: "SF Pro Text", "Consolas", monospace;
    font-size: 11px;
    font-weight: 600;
}

QLabel#brandLogoBadge {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #38BDF8, stop:0.5 #2563EB, stop:1 #1D4ED8);
    border: 1px solid rgba(186, 230, 253, 195);
    border-radius: 9px;
    padding: 4px;
}

QLabel#brandVersionPill {
    background-color: rgba(37, 99, 235, 72);
    color: #93C5FD;
    border: 1px solid rgba(96, 165, 250, 115);
    border-radius: 7px;
    padding: 1px 7px;
    font-size: 10px;
    font-weight: 700;
}

QFrame#previewToolbarStrip {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 36),
        stop:0.15 rgba(20, 30, 48, 142),
        stop:1 rgba(10, 16, 30, 168)
    );
    border: 1px solid rgba(255, 255, 255, 52);
    border-top: 1px solid rgba(255, 255, 255, 114);
    border-radius: 13px;
}
QFrame#previewToolbarStrip QComboBox,
QFrame#previewToolbarStrip QSpinBox {
    min-height: 16px;
    padding: 2px 5px;
    font-size: 11px;
    border-radius: 8px;
}
QFrame#previewToolbarStrip QSpinBox {
    padding-right: 16px;
}
QFrame#previewToolbarStrip QPushButton {
    min-height: 16px;
    padding: 2px 8px;
    font-size: 11px;
    border-radius: 8px;
}
QFrame#previewToolbarStrip QPushButton#miniToolBtn {
    padding: 0px 3px;
}

QFrame#topHeaderBar {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 50),
        stop:0.14 rgba(24, 36, 62, 146),
        stop:1 rgba(11, 18, 34, 172)
    );
    border: 1px solid rgba(255, 255, 255, 62);
    border-top: 1px solid rgba(255, 255, 255, 150);
    border-bottom: 1px solid rgba(125, 211, 252, 38);
    border-radius: 16px;
}

QFrame#bottomBar {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 40),
        stop:0.14 rgba(20, 30, 52, 144),
        stop:1 rgba(10, 16, 30, 172)
    );
    border: 1px solid rgba(255, 255, 255, 54);
    border-top: 1px solid rgba(255, 255, 255, 126);
    border-radius: 15px;
}

QFrame#glassMultitaskBar {
    background-color: qlineargradient(
        x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(36, 62, 106, 178),
        stop:0.5 rgba(20, 34, 62, 168),
        stop:1 rgba(42, 56, 98, 176)
    );
    border: 1px solid rgba(255, 255, 255, 64);
    border-top: 1px solid rgba(255, 255, 255, 152);
    border-bottom: 1px solid rgba(125, 211, 252, 42);
    border-radius: 14px;
}

QFrame#dividerLine {
    background-color: rgba(255, 255, 255, 26);
    max-height: 1px;
    min-height: 1px;
}

/* === SAN FRANCISCO DISPLAY / TEXT TYPOGRAPHY & APPLE PILL BADGES === */
QLabel#brandTitle {
    font-family: "SF Pro Display", "SF Pro Text", "San Francisco", sans-serif;
    font-size: 15px;
    font-weight: 700;
    color: #FFFFFF;
    letter-spacing: 0.3px;
}

QLabel#badgeGreen {
    background-color: rgba(48, 209, 88, 42);
    color: #5CE67E;
    border: 1px solid rgba(48, 209, 88, 125);
    border-top: 1px solid rgba(167, 243, 208, 150);
    border-radius: 9px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}

QLabel#badgeAmber {
    background-color: rgba(255, 214, 10, 34);
    color: #FFE169;
    border: 1px solid rgba(255, 214, 10, 105);
    border-top: 1px solid rgba(255, 243, 176, 130);
    border-radius: 9px;
    padding: 4px 12px;
    font-size: 12px;
    font-weight: 600;
}

QLabel#glassPillBadge {
    background-color: rgba(10, 132, 255, 50);
    color: #A6D8FF;
    border: 1px solid rgba(125, 211, 252, 115);
    border-top: 1px solid rgba(255, 255, 255, 145);
    border-radius: 9px;
    padding: 2px 10px;
    font-family: "SF Pro Display", "SF Pro Text", sans-serif;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.6px;
}

QLabel#cardHeaderTitle {
    font-family: "SF Pro Display", "SF Pro Text", "San Francisco", sans-serif;
    font-size: 12px;
    font-weight: 700;
    color: rgba(235, 245, 255, 235);
    letter-spacing: 0.5px;
}

QLabel#sectionKicker {
    font-family: "SF Pro Display", "SF Pro Text", "San Francisco", sans-serif;
    color: #64D2FF;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.8px;
    padding-top: 2px;
}

QLabel#fieldLabel {
    color: rgba(203, 213, 225, 215);
    font-size: 12px;
    font-weight: 500;
}

QLabel#timecodeLabel {
    font-family: "SF Pro Text", "SF Pro Display", "Consolas", monospace;
    font-size: 12px;
    font-weight: 700;
    color: #7DD3FC;
    background-color: rgba(8, 13, 24, 175);
    border: 1px solid rgba(255, 255, 255, 42);
    border-top: 1px solid rgba(255, 255, 255, 85);
    border-radius: 9px;
    padding: 4px 11px;
}

/* === MACOS TAHOE LIQUID GLASS CAPSULE & SQUIRCLE BUTTONS === */
QPushButton {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 46),
        stop:0.20 rgba(44, 62, 96, 150),
        stop:1 rgba(20, 32, 54, 172)
    );
    color: #F4F8FF;
    border: 1px solid rgba(255, 255, 255, 54);
    border-top: 1px solid rgba(255, 255, 255, 124);
    border-radius: 11px;
    padding: 5px 12px;
    font-weight: 600;
    font-size: 12px;
    min-height: 20px;
}
QPushButton:hover {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 70),
        stop:0.22 rgba(58, 86, 134, 188),
        stop:1 rgba(30, 48, 82, 200)
    );
    border: 1px solid rgba(125, 211, 252, 185);
    border-top: 1px solid rgba(255, 255, 255, 215);
    color: #FFFFFF;
}
QPushButton:pressed {
    background-color: rgba(16, 24, 42, 220);
    border-color: rgba(100, 210, 255, 120);
}
QPushButton:disabled {
    background-color: rgba(18, 25, 40, 105);
    color: rgba(148, 163, 184, 110);
    border: 1px solid rgba(255, 255, 255, 18);
}

QPushButton#primaryBtn {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(94, 180, 255, 245),
        stop:0.18 rgba(10, 132, 255, 238),
        stop:1 rgba(0, 102, 224, 245)
    );
    border: 1px solid rgba(147, 215, 255, 185);
    border-top: 1px solid rgba(255, 255, 255, 215);
    color: #FFFFFF;
    font-family: "SF Pro Display", "SF Pro Text", sans-serif;
    font-size: 12px;
    font-weight: 700;
    padding: 7px 17px;
    border-radius: 12px;
}
QPushButton#primaryBtn:hover {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(120, 195, 255, 252),
        stop:0.2 rgba(30, 148, 255, 248),
        stop:1 rgba(10, 120, 240, 250)
    );
    border-color: #E0F2FE;
}

QPushButton#successBtn {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(92, 230, 130, 225),
        stop:0.2 rgba(40, 188, 92, 228),
        stop:1 rgba(22, 148, 76, 238)
    );
    border: 1px solid rgba(134, 239, 172, 165);
    border-top: 1px solid rgba(255, 255, 255, 195);
    color: #FFFFFF;
    font-weight: 600;
    border-radius: 11px;
    padding: 6px 14px;
}
QPushButton#successBtn:hover {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(110, 240, 150, 242),
        stop:1 rgba(28, 170, 88, 245)
    );
    border-color: #BBF7D0;
}

QPushButton#dangerBtn {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 105, 97, 232),
        stop:0.22 rgba(255, 69, 58, 228),
        stop:1 rgba(208, 38, 32, 238)
    );
    border: 1px solid rgba(255, 155, 148, 160);
    border-top: 1px solid rgba(255, 255, 255, 185);
    color: #FFFFFF;
    font-weight: 600;
    border-radius: 11px;
    padding: 6px 14px;
}
QPushButton#dangerBtn:hover {
    background-color: rgba(255, 82, 72, 248);
}

QPushButton#ghostBtn {
    background-color: rgba(255, 255, 255, 14);
    border: 1px solid rgba(255, 255, 255, 34);
    border-top: 1px solid rgba(255, 255, 255, 62);
    color: #E2E8F0;
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 12px;
    min-height: 20px;
}
QPushButton#ghostBtn:hover {
    background-color: rgba(255, 255, 255, 32);
    color: #FFFFFF;
    border-color: rgba(100, 210, 255, 165);
}

QPushButton#layoutBtn {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(100, 210, 255, 54),
        stop:0.22 rgba(24, 52, 92, 188),
        stop:1 rgba(16, 36, 66, 202)
    );
    border: 1px solid rgba(100, 210, 255, 118);
    border-top: 1px solid rgba(255, 255, 255, 155);
    color: #E0F2FE;
    border-radius: 11px;
    padding: 5px 13px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#layoutBtn::menu-indicator {
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: 7px;
}
QPushButton#layoutBtn:hover {
    background-color: rgba(34, 74, 128, 222);
    border-color: #7DD3FC;
    color: #FFFFFF;
}

QPushButton#accentToolBtn {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 38),
        stop:0.2 rgba(28, 52, 88, 178),
        stop:1 rgba(16, 32, 58, 195)
    );
    border: 1px solid rgba(100, 210, 255, 88);
    border-top: 1px solid rgba(255, 255, 255, 138);
    color: #E0F2FE;
    border-radius: 11px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}
QPushButton#accentToolBtn:hover {
    background-color: rgba(38, 72, 122, 218);
    border-color: #64D2FF;
    color: #FFFFFF;
}
QPushButton#accentToolBtn:checked {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(94, 180, 255, 235),
        stop:0.2 rgba(10, 132, 255, 232),
        stop:1 rgba(0, 102, 220, 240)
    );
    border: 1px solid rgba(186, 230, 253, 215);
    border-top: 1px solid rgba(255, 255, 255, 235);
    color: #FFFFFF;
}

QPushButton#miniToolBtn {
    background-color: rgba(255, 255, 255, 22);
    border: 1px solid rgba(255, 255, 255, 48);
    border-top: 1px solid rgba(255, 255, 255, 88);
    color: #F1F5F9;
    border-radius: 7px;
    padding: 0px 4px;
    font-size: 11px;
    font-weight: 700;
    min-height: 18px;
}
QPushButton#miniToolBtn:hover {
    background-color: rgba(10, 132, 255, 165);
    border-color: #7DD3FC;
    color: #FFFFFF;
}
QPushButton#miniToolBtn:pressed {
    background-color: rgba(10, 132, 255, 220);
}

QPushButton#playTransportBtn {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(94, 184, 255, 242),
        stop:0.22 rgba(10, 132, 255, 238),
        stop:1 rgba(0, 105, 224, 245)
    );
    border: 1px solid rgba(147, 215, 255, 195);
    border-top: 1px solid rgba(255, 255, 255, 220);
    color: #FFFFFF;
    border-radius: 11px;
    padding: 5px 14px;
    font-weight: 700;
}
QPushButton#playTransportBtn:hover {
    background-color: rgba(30, 148, 255, 250);
}

/* === LIQUID GLASS INPUTS === */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {
    background-color: rgba(8, 13, 24, 168);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 38);
    border-top: 1px solid rgba(255, 255, 255, 62);
    border-radius: 10px;
    padding: 4px 10px;
    min-height: 22px;
    selection-background-color: #0A84FF;
}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {
    border: 1px solid rgba(125, 211, 252, 155);
    border-top: 1px solid rgba(255, 255, 255, 145);
    background-color: rgba(18, 28, 48, 192);
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #38BDF8;
    border-top: 1px solid rgba(255, 255, 255, 205);
    background-color: rgba(20, 34, 58, 218);
}

QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    border-left: 1px solid rgba(255, 255, 255, 28);
    width: 22px;
    border-top-right-radius: 9px;
    border-bottom-right-radius: 9px;
    background-color: rgba(255, 255, 255, 16);
}
QComboBox::down-arrow {
    image: url("__ARROW_DOWN__");
    width: 10px;
    height: 10px;
}
QComboBox QAbstractItemView {
    background-color: rgba(15, 23, 39, 244);
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 72);
    selection-background-color: #0A84FF;
    selection-color: #FFFFFF;
    outline: none;
    padding: 4px;
    border-radius: 10px;
}

QSpinBox, QDoubleSpinBox {
    padding-right: 22px;
}
QSpinBox::up-button, QDoubleSpinBox::up-button {
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 19px;
    border-left: 1px solid rgba(255, 255, 255, 32);
    border-bottom: 1px solid rgba(255, 255, 255, 22);
    border-top-right-radius: 9px;
    background: rgba(255, 255, 255, 18);
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 19px;
    border-left: 1px solid rgba(255, 255, 255, 32);
    border-bottom-right-radius: 9px;
    background: rgba(255, 255, 255, 18);
}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {
    background: rgba(10, 132, 255, 215);
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: url("__ARROW_UP__");
    width: 9px;
    height: 9px;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: url("__ARROW_DOWN__");
    width: 9px;
    height: 9px;
}

/* === APPLE CHECKBOXES === */
QCheckBox {
    spacing: 8px;
    color: #F1F5F9;
    font-weight: 500;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 6px;
    border: 1px solid rgba(255, 255, 255, 82);
    background-color: rgba(10, 16, 28, 185);
}
QCheckBox::indicator:hover {
    border-color: #64D2FF;
}
QCheckBox::indicator:checked {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #40A9FF, stop:1 #0A84FF);
    border-color: #BAE6FD;
}

/* === LIQUID GLASS TABLES & CARD LISTS === */
QTableWidget {
    background-color: rgba(8, 13, 26, 198);
    alternate-background-color: rgba(255, 255, 255, 7);
    gridline-color: rgba(96, 165, 250, 14);
    border: 1px solid rgba(96, 165, 250, 38);
    border-top: 1px solid rgba(147, 197, 253, 62);
    border-radius: 11px;
    selection-background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(29, 114, 255, 225), stop:1 rgba(14, 88, 228, 215));
    selection-color: #FFFFFF;
    outline: none;
}
QTableWidget::item {
    padding: 4px 6px;
    border-bottom: 1px solid rgba(96, 165, 250, 16);
}
QTableWidget::item:hover {
    background-color: rgba(56, 162, 255, 36);
}
QTableWidget::item:selected {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(29, 114, 255, 225), stop:1 rgba(14, 88, 228, 215));
    color: #FFFFFF;
}
QHeaderView::section {
    background-color: rgba(16, 26, 48, 228);
    color: rgba(186, 220, 255, 232);
    padding: 8px 6px;
    border: none;
    border-bottom: 1px solid rgba(96, 165, 250, 52);
    border-right: 1px solid rgba(96, 165, 250, 16);
    font-family: "SF Pro Display", "SF Pro Text", sans-serif;
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 0.3px;
}

QListWidget#batchCardList {
    background-color: rgba(9, 14, 25, 158);
    border: 1px solid rgba(255, 255, 255, 34);
    border-radius: 12px;
    padding: 5px;
    outline: none;
}
QListWidget#batchCardList::item {
    background-color: transparent;
    border: none;
    padding: 3px 2px;
}
QListWidget#batchCardList::item:selected {
    background-color: transparent;
}
QFrame#videoRowCard {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 28),
        stop:0.18 rgba(22, 34, 56, 162),
        stop:1 rgba(12, 19, 34, 176)
    );
    border: 1px solid rgba(255, 255, 255, 42);
    border-top: 1px solid rgba(255, 255, 255, 92);
    border-radius: 12px;
}
QFrame#videoRowCard:hover {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(255, 255, 255, 44),
        stop:0.20 rgba(30, 48, 82, 184),
        stop:1 rgba(16, 28, 52, 196)
    );
    border: 1px solid rgba(125, 211, 252, 145);
    border-top: 1px solid rgba(255, 255, 255, 168);
}
QFrame#videoRowCard[activeRow="true"] {
    background-color: qlineargradient(
        x1:0, y1:0, x2:0, y2:1,
        stop:0 rgba(100, 210, 255, 58),
        stop:0.22 rgba(18, 52, 98, 208),
        stop:1 rgba(12, 38, 76, 216)
    );
    border: 1px solid #64D2FF;
    border-top: 1px solid rgba(255, 255, 255, 180);
}
QFrame#videoRowCard[checkedRow="false"] {
    background-color: rgba(12, 18, 30, 138);
    border: 1px solid rgba(255, 255, 255, 18);
}

QPushButton#rowDelIconBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 2px;
}
QPushButton#rowDelIconBtn:hover {
    background-color: rgba(255, 69, 58, 145);
    border-color: #FF6961;
}

QPushButton#viewToggleBtn {
    background-color: rgba(255, 255, 255, 16);
    border: 1px solid rgba(255, 255, 255, 38);
    border-top: 1px solid rgba(255, 255, 255, 68);
    color: #CBD5E1;
    border-radius: 10px;
    padding: 5px 11px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#viewToggleBtn:hover {
    border-color: rgba(100, 210, 255, 150);
    color: #FFFFFF;
}
QPushButton#viewToggleBtn:checked {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #40A9FF, stop:0.25 #0A84FF, stop:1 #0066D6);
    border: 1px solid rgba(186, 230, 253, 200);
    border-top: 1px solid rgba(255, 255, 255, 225);
    color: #FFFFFF;
}

/* === LIQUID GLASS PROGRESS BAR & SLIDERS === */
QProgressBar {
    background-color: rgba(8, 13, 24, 178);
    border: 1px solid rgba(255, 255, 255, 38);
    border-top: 1px solid rgba(255, 255, 255, 68);
    border-radius: 10px;
    text-align: center;
    color: #FFFFFF;
    font-weight: 700;
    font-size: 11px;
    min-height: 22px;
}
QProgressBar::chunk {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0A84FF, stop:0.55 #38BDF8, stop:1 #64D2FF);
    border-radius: 9px;
}

QSlider::groove:horizontal {
    height: 6px;
    background: rgba(255, 255, 255, 28);
    border: 1px solid rgba(255, 255, 255, 24);
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0A84FF, stop:1 #64D2FF);
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #FFFFFF;
    border: 2px solid #0A84FF;
    width: 15px;
    height: 15px;
    margin: -6px 0;
    border-radius: 8px;
}
QSlider::handle:horizontal:hover {
    background: #F0F9FF;
    border-color: #64D2FF;
}

/* === SPLITTERS === */
QSplitter {
    background-color: transparent;
}
QSplitter::handle {
    background-color: rgba(255, 255, 255, 22);
    border-radius: 3px;
}
QSplitter::handle:horizontal {
    width: 6px;
}
QSplitter::handle:vertical {
    height: 6px;
}
QSplitter::handle:hover, QSplitter::handle:pressed {
    background-color: rgba(100, 210, 255, 200);
}

/* === SCROLLBARS (MACOS OVERLAY STYLE) === */
QScrollArea#editorScrollArea {
    background-color: transparent;
    border: none;
}
QScrollArea#editorScrollArea > QWidget > QWidget {
    background-color: transparent;
}

QScrollBar:vertical {
    background: rgba(255, 255, 255, 8);
    width: 8px;
    margin: 3px 0px;
    border-radius: 4px;
}
QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 68);
    min-height: 28px;
    border-radius: 4px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(100, 210, 255, 195);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}

QScrollBar:horizontal {
    background: rgba(255, 255, 255, 8);
    height: 8px;
    margin: 0px 3px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal {
    background: rgba(255, 255, 255, 68);
    min-width: 28px;
    border-radius: 4px;
}
QScrollBar::handle:horizontal:hover {
    background: rgba(100, 210, 255, 195);
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
}

/* === APPLE LIQUID GLASS MENUS & TOOLTIPS === */
QMenu {
    background-color: rgba(18, 26, 44, 236);
    color: #F8FAFC;
    border: 1px solid rgba(255, 255, 255, 64);
    border-top: 1px solid rgba(255, 255, 255, 138);
    border-radius: 12px;
    padding: 6px;
}
QMenu::item {
    padding: 6px 22px 6px 12px;
    border-radius: 8px;
}
QMenu::item:selected {
    background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(56, 162, 255, 232), stop:1 rgba(10, 132, 255, 235));
    color: #FFFFFF;
}
QMenu::separator {
    height: 1px;
    background-color: rgba(255, 255, 255, 32);
    margin: 5px 8px;
}
QToolTip {
    background-color: rgba(16, 24, 42, 242);
    color: #FFFFFF;
    border: 1px solid rgba(255, 255, 255, 85);
    border-top: 1px solid rgba(255, 255, 255, 145);
    border-radius: 9px;
    padding: 6px 10px;
    font-size: 12px;
}

/* === AUTO-UPDATE NOTIFICATION PILL === */
QPushButton#updateNotifyBtn {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(14, 165, 233, 228), stop:1 rgba(16, 185, 129, 236));
    color: #FFFFFF;
    border: 1px solid rgba(110, 231, 183, 210);
    border-radius: 10px;
    padding: 4px 12px;
    font-weight: 700;
    font-size: 12px;
}
QPushButton#updateNotifyBtn:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(56, 189, 248, 245), stop:1 rgba(52, 211, 153, 245));
    border-color: #FFFFFF;
}
"""
.replace("__ARROW_UP__", _ARROW_UP_URL)
.replace("__ARROW_DOWN__", _ARROW_DOWN_URL)
)
