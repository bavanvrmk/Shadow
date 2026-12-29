"""A small click-through Shadow pointer, rendered only during automation."""
import time

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QCursor, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QWidget

from core.event_bus import EVENT_POINTER_MOTION, event_bus
from ui.theme import motion_enabled


class ShadowPointer(QWidget):
    motion = pyqtSignal(float)

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(49, 52)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.follow)
        self.motion.connect(self.begin, Qt.QueuedConnection)
        event_bus.subscribe(EVENT_POINTER_MOTION, self.motion.emit)

    def begin(self, duration):
        self.fade = .14 if motion_enabled() else 0
        self.until = time.monotonic() + duration + .32
        self.setWindowOpacity(1)
        self.follow()
        self.show()
        self.timer.start(12)

    def follow(self):
        remaining = self.until - time.monotonic()
        if remaining <= -self.fade:
            self.hide()
            self.timer.stop()
            return
        if remaining < 0:
            self.setWindowOpacity(1 + remaining / self.fade)
        point = QCursor.pos()
        self.move(point.x()-5, point.y()-5)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        arrow = QPainterPath()
        arrow.moveTo(5, 5)
        arrow.lineTo(36, 20)
        arrow.quadTo(39, 22, 35, 23)
        arrow.lineTo(23, 26)
        arrow.lineTo(17, 38)
        arrow.quadTo(15, 41, 14, 37)
        arrow.closeSubpath()
        gradient = QLinearGradient(6, 6, 26, 36)
        gradient.setColorAt(0, QColor("#D4FFF8"))
        gradient.setColorAt(.43, QColor("#94E2FF"))
        gradient.setColorAt(1, QColor("#459FD2"))
        painter.setPen(QPen(QColor(10, 14, 39, 110), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(arrow.translated(0, 2))
        painter.setBrush(gradient)
        painter.setPen(QPen(QColor("#151A31"), 3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(arrow)
        painter.setPen(QPen(QColor("#FFFFFF"), 1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(arrow)
        star = QPainterPath()
        star.moveTo(33, 27)
        for x, y in [(35,33),(41,35),(35,37),(33,43),(31,37),(25,35),(31,33)]:
            star.lineTo(x,y)
        star.closeSubpath()
        painter.setBrush(QColor("#D9E9F7"))
        painter.setPen(QPen(QColor("#2A234C"), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(star)
        painter.end()
