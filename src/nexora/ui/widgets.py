"""Custom-painted widgets: the animated core orb, icon buttons and the neon glass panel."""

from __future__ import annotations

import math

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QAbstractButton, QWidget

from . import theme


def _mix(a: QColor, b: QColor, k: float) -> QColor:
    k = max(0.0, min(1.0, k))
    return QColor(
        int(a.red() + (b.red() - a.red()) * k),
        int(a.green() + (b.green() - a.green()) * k),
        int(a.blue() + (b.blue() - a.blue()) * k),
        int(a.alpha() + (b.alpha() - a.alpha()) * k),
    )


class Animator:
    """Shared 60 fps clock so every widget animates in sync."""

    _instance: Animator | None = None

    def __init__(self):
        self.timer = QTimer()
        self.timer.setInterval(16)
        self.clock = QElapsedTimer()
        self.clock.start()
        self.widgets: list[QWidget] = []
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    @classmethod
    def get(cls) -> Animator:
        if cls._instance is None:
            cls._instance = Animator()
        return cls._instance

    @property
    def t(self) -> float:
        return self.clock.elapsed() / 1000.0

    def add(self, w: QWidget) -> None:
        self.widgets.append(w)

    def _tick(self) -> None:
        for w in self.widgets:
            if w.isVisible():
                w.update()


class Orb(QWidget):
    """Nexora's 'core': breathing in idle, spinning arcs while thinking, ripples while listening,
    and a countdown ring while waiting for approval."""

    def __init__(self, size: int = 46, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.state = "idle"
        self.progress = 0.0  # 0..1 for the confirm countdown ring
        self._from = theme.STATE_COLORS["idle"]
        self._to = theme.STATE_COLORS["idle"]
        self._blend_start = 0.0
        Animator.get().add(self)

    def set_state(self, state: str) -> None:
        if state == self.state:
            return
        self._from = self.colors()
        self._to = theme.STATE_COLORS.get(state, theme.STATE_COLORS["idle"])
        self._blend_start = Animator.get().t
        self.state = state

    def colors(self) -> tuple[QColor, QColor]:
        k = min(1.0, (Animator.get().t - self._blend_start) / 0.35)
        return _mix(self._from[0], self._to[0], k), _mix(self._from[1], self._to[1], k)

    def paintEvent(self, _):
        t = Animator.get().t
        c1, c2 = self.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        center = QPointF(w / 2, w / 2)
        r = w / 2 - 4

        speed = {"thinking": 3.0, "acting": 4.0, "listening": 2.5, "confirm": 1.5}.get(self.state, 1.0)
        pulse = 0.5 + 0.5 * math.sin(t * speed * 2)

        # outer halo
        halo = QRadialGradient(center, w / 2)
        hc = QColor(c1)
        hc.setAlpha(int(70 + 60 * pulse))
        halo.setColorAt(0.45, hc)
        halo.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(center, w / 2, w / 2)

        # core sphere
        core_r = r * (0.52 + 0.06 * pulse)
        g = QRadialGradient(center + QPointF(-core_r * 0.3, -core_r * 0.35), core_r * 1.4)
        g.setColorAt(0.0, QColor(255, 255, 255, 235))
        g.setColorAt(0.25, c1)
        g.setColorAt(1.0, c2)
        p.setBrush(QBrush(g))
        p.drawEllipse(center, core_r, core_r)

        p.setBrush(Qt.NoBrush)
        if self.state in ("thinking", "acting"):
            for i, (frac, span, width) in enumerate(((1.0, 100, 2.2), (0.82, 70, 1.6))):
                pen = QPen(c1 if i == 0 else c2, width)
                pen.setCapStyle(Qt.RoundCap)
                p.setPen(pen)
                rr = r * frac
                rect = QRectF(center.x() - rr, center.y() - rr, rr * 2, rr * 2)
                angle = (t * 360 * (0.9 if i == 0 else -1.4)) % 360
                p.drawArc(rect, int(angle * 16), int(span * 16))
                p.drawArc(rect, int((angle + 180) * 16), int(span * 16))
        elif self.state == "listening":
            for i in range(3):
                phase = ((t * 1.2) + i / 3) % 1.0
                col = QColor(c1)
                col.setAlpha(int(200 * (1 - phase)))
                p.setPen(QPen(col, 1.6))
                rr = core_r + (r - core_r + 3) * phase
                p.drawEllipse(center, rr, rr)
        elif self.state == "confirm":
            track = QColor(c1)
            track.setAlpha(60)
            p.setPen(QPen(track, 3))
            p.drawEllipse(center, r, r)
            pen = QPen(c1, 3)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            rect = QRectF(center.x() - r, center.y() - r, r * 2, r * 2)
            p.drawArc(rect, 90 * 16, int(-360 * 16 * (1 - self.progress)))
        else:
            ring = QColor(c1)
            ring.setAlpha(int(90 + 80 * pulse))
            p.setPen(QPen(ring, 1.2))
            p.drawEllipse(center, r, r)


class IconButton(QAbstractButton):
    """Round ghost button with a vector icon and a neon glow on hover/press."""

    pressed_long = Signal()

    def __init__(self, icon: str, color: QColor = theme.CYAN, size: int = 38, tooltip: str = "", parent=None):
        super().__init__(parent)
        self.icon = icon
        self.color = color
        self.active = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tooltip)
        self._hover = 0.0
        self._target = 0.0
        Animator.get().add(self)

    def sizeHint(self) -> QSize:
        return self.size()

    def enterEvent(self, e):
        self._target = 1.0
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._target = 0.0
        super().leaveEvent(e)

    def paintEvent(self, _):
        self._hover += (self._target - self._hover) * 0.2
        on = 1.0 if (self.isDown() or self.active) else self._hover
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        c = QPointF(w / 2, w / 2)
        r = w / 2 - 2

        fill = QColor(self.color)
        fill.setAlpha(int(18 + 60 * on))
        border = QColor(self.color)
        border.setAlpha(int(70 + 150 * on))
        if on > 0.05:
            glow = QRadialGradient(c, r + 2)
            gc = QColor(self.color)
            gc.setAlpha(int(90 * on))
            glow.setColorAt(0.6, gc)
            glow.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(c, r + 2, r + 2)
        p.setBrush(fill)
        p.setPen(QPen(border, 1.2))
        p.drawEllipse(c, r - 2, r - 2)

        ink = QColor(theme.TEXT) if on < 0.5 else QColor(255, 255, 255)
        pen = QPen(ink, 1.8)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        s = w / 38.0
        p.translate(c)
        p.scale(s, s)
        getattr(self, f"_draw_{self.icon}")(p, ink)

    # icons are drawn in a 38x38 box centred on (0,0)
    def _draw_mic(self, p: QPainter, ink: QColor):
        p.drawRoundedRect(QRectF(-4, -10, 8, 13), 4, 4)
        path = QPainterPath()
        path.moveTo(-7.5, -1)
        path.cubicTo(-7.5, 7, 7.5, 7, 7.5, -1)
        p.drawPath(path)
        p.drawLine(QPointF(0, 6), QPointF(0, 10))
        p.drawLine(QPointF(-4, 10), QPointF(4, 10))

    def _draw_stop(self, p: QPainter, ink: QColor):
        p.setBrush(ink)
        p.drawRoundedRect(QRectF(-5.5, -5.5, 11, 11), 2.5, 2.5)

    def _draw_send(self, p: QPainter, ink: QColor):
        path = QPainterPath()
        path.moveTo(-8, -7)
        path.lineTo(9, 0)
        path.lineTo(-8, 7)
        path.lineTo(-4.5, 0)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(-4.5, 0), QPointF(3, 0))

    def _draw_gear(self, p: QPainter, ink: QColor):
        for i in range(8):
            a = math.radians(i * 45)
            p.drawLine(QPointF(6.5 * math.cos(a), 6.5 * math.sin(a)), QPointF(9 * math.cos(a), 9 * math.sin(a)))
        p.drawEllipse(QPointF(0, 0), 6, 6)
        p.drawEllipse(QPointF(0, 0), 2.4, 2.4)

    def _draw_close(self, p: QPainter, ink: QColor):
        p.drawLine(QPointF(-5, -5), QPointF(5, 5))
        p.drawLine(QPointF(5, -5), QPointF(-5, 5))

    def _draw_check(self, p: QPainter, ink: QColor):
        path = QPainterPath()
        path.moveTo(-6, 0.5)
        path.lineTo(-1.5, 5)
        path.lineTo(6.5, -4.5)
        p.drawPath(path)

    def _draw_min(self, p: QPainter, ink: QColor):
        p.drawLine(QPointF(-5, 0), QPointF(5, 0))


class NeonPanel(QWidget):
    """Rounded glass panel with a slowly rotating neon gradient border."""

    def __init__(self, radius: float = 26, parent=None):
        super().__init__(parent)
        self.radius = radius
        self.colors = theme.STATE_COLORS["idle"]
        self.intensity = 0.55
        self.setAttribute(Qt.WA_TranslucentBackground)
        Animator.get().add(self)

    def paintEvent(self, _):
        t = Animator.get().t
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(6, 6, -6, -6)

        # soft outer glow
        c1, c2 = self.colors
        for i in range(6, 0, -1):
            gc = QColor(c1)
            gc.setAlpha(int(10 * self.intensity * (7 - i) / 6))
            p.setPen(QPen(gc, i * 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, self.radius, self.radius)

        # glass body
        body = QPainterPath()
        body.addRoundedRect(rect, self.radius, self.radius)
        p.fillPath(body, theme.BG)
        sheen = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(rect.height(), 120)))
        sheen.setColorAt(0.0, QColor(255, 255, 255, 16))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(body, sheen)

        # rotating neon border
        grad = QConicalGradient(rect.center(), (t * 40) % 360)
        a, b = QColor(c1), QColor(c2)
        dim = QColor(theme.VIOLET)
        dim.setAlpha(40)
        grad.setColorAt(0.00, a)
        grad.setColorAt(0.18, b)
        grad.setColorAt(0.40, dim)
        grad.setColorAt(0.60, dim)
        grad.setColorAt(0.82, b)
        grad.setColorAt(1.00, a)
        p.setPen(QPen(QBrush(grad), 1.6))
        p.drawRoundedRect(rect, self.radius, self.radius)
