"""Compact voice mode: a living, cloud-like orb near the pointer with a small status pill.

The orb reacts to your voice while listening and keeps showing what the agent is doing
(thinking, acting, waiting for approval) until the task ends.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..screen import exclude_window_from_capture
from . import theme
from .widgets import Animator, IconButton

# Layer palettes per state: (deep, mid, light)
BLOB_COLORS = {
    "listening": (QColor(30, 90, 255), QColor(0, 200, 255), QColor(170, 240, 255)),
    "transcribing": (QColor(70, 70, 255), QColor(120, 150, 255), QColor(220, 230, 255)),
    "thinking": (QColor(110, 60, 255), QColor(200, 90, 255), QColor(255, 200, 250)),
    "acting": (QColor(0, 150, 200), QColor(0, 255, 190), QColor(210, 255, 240)),
    "confirm": (QColor(255, 120, 0), QColor(255, 190, 40), QColor(255, 240, 200)),
    "done": (QColor(0, 170, 120), QColor(0, 255, 163), QColor(220, 255, 240)),
    "error": (QColor(200, 30, 70), QColor(255, 90, 110), QColor(255, 220, 220)),
}


def _blend(a: QColor, b: QColor, k: float) -> QColor:
    return QColor(*(int(x + (y - x) * k) for x, y in zip(a.getRgb(), b.getRgb(), strict=True)))


def blob_path(cx: float, cy: float, radius: float, t: float, seed: float, wobble: float, n: int = 72) -> QPainterPath:
    """A smooth closed blob: a circle whose radius is modulated by a few slow sine waves."""
    pts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        r = radius * (
            1
            + wobble * 0.55 * math.sin(2 * a + t * 1.3 + seed)
            + wobble * 0.30 * math.sin(3 * a - t * 1.7 + seed * 2.1)
            + wobble * 0.15 * math.sin(5 * a + t * 2.3 + seed * 0.7)
        )
        pts.append(QPointF(cx + r * math.cos(a), cy + r * math.sin(a)))
    path = QPainterPath()
    mid = lambda p, q: QPointF((p.x() + q.x()) / 2, (p.y() + q.y()) / 2)  # noqa: E731
    path.moveTo(mid(pts[-1], pts[0]))
    for i, p in enumerate(pts):
        path.quadTo(p, mid(p, pts[(i + 1) % n]))
    path.closeSubpath()
    return path


class BlobOrb(QWidget):
    def __init__(self, size: int = 92, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.state = "listening"
        self.level = 0.0  # 0..1 voice level, smoothed
        self._shown_level = 0.0
        self._colors = BLOB_COLORS["listening"]
        self._target = self._colors
        Animator.get().add(self)

    def set_state(self, state: str) -> None:
        self.state = state
        self._target = BLOB_COLORS.get(state, BLOB_COLORS["thinking"])

    def paintEvent(self, _):
        t = Animator.get().t
        self._shown_level += (self.level - self._shown_level) * 0.25
        self._colors = tuple(_blend(a, b, 0.08) for a, b in zip(self._colors, self._target, strict=True))
        deep, mid, light = self._colors

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        cx = cy = w / 2
        speed = {"thinking": 2.2, "acting": 3.0, "confirm": 1.4}.get(self.state, 1.0)
        tt = t * speed
        lvl = self._shown_level
        base = w * (0.31 + 0.05 * lvl + 0.015 * math.sin(t * 2))
        wobble = 0.06 + 0.22 * lvl + (0.05 if self.state in ("thinking", "acting") else 0)

        # halo
        halo = QRadialGradient(QPointF(cx, cy), w / 2)
        hc = QColor(mid)
        hc.setAlpha(int(70 + 90 * lvl))
        halo.setColorAt(0.35, hc)
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(cx, cy), w / 2, w / 2)

        # three translucent lobes drifting around the centre
        p.setCompositionMode(QPainter.CompositionMode_Plus)
        for i, (col, scale, seed) in enumerate(((deep, 1.0, 0.0), (mid, 0.86, 2.0), (light, 0.62, 4.0))):
            ox = math.cos(tt * 0.9 + seed) * base * 0.17
            oy = math.sin(tt * 1.1 + seed) * base * 0.17
            g = QRadialGradient(QPointF(cx + ox - base * 0.2, cy + oy - base * 0.25), base * scale * 1.4)
            c0 = QColor(col)
            c0.setAlpha(230 if i < 2 else 170)
            c1 = QColor(col)
            c1.setAlpha(60)
            g.setColorAt(0.0, c0)
            g.setColorAt(1.0, c1)
            p.setBrush(g)
            p.drawPath(blob_path(cx + ox, cy + oy, base * scale, tt, seed, wobble))
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

        # glossy highlight
        hl = QRadialGradient(QPointF(cx - base * 0.35, cy - base * 0.45), base * 0.55)
        hl.setColorAt(0.0, QColor(255, 255, 255, 170))
        hl.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(hl)
        p.drawEllipse(QPointF(cx - base * 0.35, cy - base * 0.45), base * 0.55, base * 0.55)


class Pill(QWidget):
    """Small glass label under the orb: state text plus stop (and allow) buttons."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 5, 5, 5)
        lay.setSpacing(6)
        self.label = QLabel()
        self.label.setFont(theme.ui_font(10))
        self.label.setStyleSheet(f"color: {theme.css(theme.TEXT)}; background: transparent;")
        lay.addWidget(self.label)
        self.allow_btn = IconButton("check", theme.AMBER, size=26)
        self.allow_btn.hide()
        lay.addWidget(self.allow_btn)
        self.stop_btn = IconButton("close", theme.TEXT, size=26)
        lay.addWidget(self.stop_btn)
        self.accent = theme.CYAN

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = r.height() / 2
        p.setPen(QPen(QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 150), 1.2))
        p.setBrush(QColor(12, 15, 28, 225))
        p.drawRoundedRect(r, rad, rad)


class VoiceOrbWindow(QWidget):
    stop_clicked = Signal()
    allow_clicked = Signal()

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 6)
        lay.setSpacing(0)
        self.orb = BlobOrb(96)
        lay.addWidget(self.orb, 0, Qt.AlignHCenter)
        self.pill = Pill()
        lay.addWidget(self.pill, 0, Qt.AlignHCenter)
        self.pill.stop_btn.clicked.connect(self.stop_clicked)
        self.pill.allow_btn.clicked.connect(self.allow_clicked)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(220)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)

    def set_state(self, state: str, text: str, allow: bool = False) -> None:
        self.orb.set_state(state)
        self.pill.label.setText(text)
        self.pill.accent = BLOB_COLORS.get(state, BLOB_COLORS["thinking"])[1]
        self.pill.allow_btn.setVisible(allow)
        self.adjustSize()

    def set_level(self, level: float) -> None:
        self.orb.level = max(0.0, min(1.0, level))

    def appear_near_cursor(self) -> None:
        self.adjustSize()
        pos = QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = min(max(pos.x() + 28, geo.left() + 8), geo.right() - self.width() - 8)
        y = min(max(pos.y() + 28, geo.top() + 8), geo.bottom() - self.height() - 8)
        self.move(QPoint(x, y))
        self.setWindowOpacity(0.0)
        self.show()
        exclude_window_from_capture(int(self.winId()))
        self._fade.stop()
        try:
            self._fade.finished.disconnect()
        except (RuntimeError, TypeError):
            pass
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()

    def vanish(self) -> None:
        if not self.isVisible():
            return
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.finished.connect(self.hide)
        self._fade.start()
