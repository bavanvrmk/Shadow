"""Non-activating, button-free answer overlay painted by the Qt event loop."""
import time

from PyQt5.QtCore import Qt, QRectF, QTimer
from PyQt5.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient,
                         QPainter, QPainterPath, QPen, QRadialGradient)
from PyQt5.QtWidgets import QWidget, QApplication


class AnswerPanel(QWidget):
    def __init__(self, text, dismiss, *, motion=True):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.text = text
        self.setAccessibleName(text)
        self.dismiss = dismiss
        screen = QApplication.primaryScreen().availableGeometry()
        font = QFont("Segoe UI")
        font.setPixelSize(16)
        self.setFont(font)
        self.flags = Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap
        metrics = QFontMetrics(font)
        width = min(screen.width()-96, 532, max(230, metrics.horizontalAdvance(text)+2))
        rect = metrics.boundingRect(0, 0, width, 10000, self.flags, text)
        self.resize(width+72, rect.height()+62)
        self.move(screen.x()+(screen.width()-self.width())//2, screen.y()+78)
        self.frame = QRectF(self.rect()).adjusted(14,14,-14,-14)
        self.path = QPainterPath()
        self.path.addRoundedRect(self.frame, 23, 23)
        self.started = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.update)
        if motion:
            self.timer.start(16)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.dismiss()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        # Travel by distance so the light maintains its speed around corners.
        phase = ((time.monotonic()-self.started)/4.6 + .10) % 1
        point = self.path.pointAtPercent(self.path.percentAtLength(self.path.length()*phase))
        glow = QRadialGradient(point, min(160, self.width()*.38))
        glow.setColorAt(0, QColor("#E2F8FF"))
        glow.setColorAt(.20, QColor("#94E2FF"))
        glow.setColorAt(.62, QColor(74,184,237,135))
        glow.setColorAt(1, QColor(74,184,237,0))
        for width, alpha in ((24,.035),(16,.065),(10,.12),(6,.21)):
            p.setOpacity(alpha)
            p.strokePath(self.path, QPen(QBrush(glow),width))
        p.setOpacity(1)
        fill = QLinearGradient(self.frame.topLeft(), self.frame.bottomLeft())
        fill.setColorAt(0, QColor(21,21,25,248))
        fill.setColorAt(1, QColor(10,10,13,246))
        p.fillPath(self.path, fill)
        p.strokePath(self.path, QPen(QColor(65,106,132,185),1.3))
        p.strokePath(self.path, QPen(QBrush(glow),2.4))
        p.setPen(QColor("#F6F6F9"))
        p.setFont(self.font())
        p.drawText(self.frame.adjusted(22,12,-22,-12), self.flags, self.text)
        p.end()
