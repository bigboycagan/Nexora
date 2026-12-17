"""Full-screen, click-through edge glow shown while the agent is in control."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

from ..screen import exclude_window_from_capture
from . import theme
from .widgets import Animator


class EdgeGlow(QWidget):
    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.colors = theme.STATE_COLORS["thinking"]
        self.thickness = 26
        Animator.get().add(self)

    def show_on(self, screen=None) -> None:
        screen = screen or QGuiApplication.primaryScreen()
        self.setGeometry(screen.geometry())
        self.show()
        exclude_window_from_capture(int(self.winId()))

    def paintEvent(self, _):
        t = Animator.get().t
        p = QPainter(self)
        w, h, th = self.width(), self.height(), self.thickness
        pulse = 0.65 + 0.35 * math.sin(t * 2.4)
        c1, c2 = self.colors

        def edge(rect: QRectF, start: QPointF, end: QPointF, shift: float):
            g = QLinearGradient(start, end)
            k = 0.5 + 0.5 * math.sin(t * 1.3 + shift)
            col = QColor(
                int(c1.red() * k + c2.red() * (1 - k)),
                int(c1.green() * k + c2.green() * (1 - k)),
                int(c1.blue() * k + c2.blue() * (1 - k)),
                int(150 * pulse),
            )
            g.setColorAt(0.0, col)
            g.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
            p.fillRect(rect, g)

        edge(QRectF(0, 0, w, th), QPointF(0, 0), QPointF(0, th), 0.0)
        edge(QRectF(0, h - th, w, th), QPointF(0, h), QPointF(0, h - th), 1.6)
        edge(QRectF(0, 0, th, h), QPointF(0, 0), QPointF(th, 0), 3.1)
        edge(QRectF(w - th, 0, th, h), QPointF(w, 0), QPointF(w - th, 0), 4.7)
