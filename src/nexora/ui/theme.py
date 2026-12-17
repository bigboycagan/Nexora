"""Colors and fonts for the Nexora interface."""

from __future__ import annotations

import sys

from PySide6.QtGui import QColor, QFont, QFontDatabase

BG = QColor(9, 11, 20, 228)  # deep space glass
BG_SOFT = QColor(18, 22, 38, 235)
TEXT = QColor(232, 238, 255)
MUTED = QColor(130, 142, 176)
CYAN = QColor(0, 229, 255)
VIOLET = QColor(138, 92, 255)
MAGENTA = QColor(255, 61, 201)
AMBER = QColor(255, 184, 0)
RED = QColor(255, 72, 105)
GREEN = QColor(0, 255, 163)

# Orb / border colors per agent state.
STATE_COLORS = {
    "idle": (CYAN, VIOLET),
    "listening": (RED, MAGENTA),
    "thinking": (VIOLET, MAGENTA),
    "acting": (CYAN, GREEN),
    "confirm": (AMBER, RED),
    "done": (GREEN, CYAN),
    "error": (RED, AMBER),
}


def ui_font(size: int = 11, bold: bool = False) -> QFont:
    families = set(QFontDatabase.families())
    for name in ("Bahnschrift", "Segoe UI Variable Display", "Segoe UI", "Inter", "DejaVu Sans"):
        if name in families:
            break
    else:
        name = QFont().family()
    f = QFont(name, size)
    f.setBold(bold)
    if name == "Bahnschrift":
        f.setLetterSpacing(QFont.PercentageSpacing, 102)
    return f


def mono_font(size: int = 9) -> QFont:
    families = set(QFontDatabase.families())
    for name in ("Cascadia Code", "Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono"):
        if name in families:
            return QFont(name, size)
    f = QFont("monospace", size)
    f.setStyleHint(QFont.Monospace)
    return f


def css(c: QColor, alpha: int | None = None) -> str:
    return f"rgba({c.red()},{c.green()},{c.blue()},{(c.alpha() if alpha is None else alpha) / 255:.3f})"


IS_WINDOWS = sys.platform == "win32"
