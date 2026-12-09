"""Draws the app icon (1024x1024 PNG). Usage: python scripts/make_icon.py out.png"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

app = QGuiApplication(sys.argv)
S = 1024
img = QImage(S, S, QImage.Format_ARGB32)
img.fill(Qt.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.Antialiasing)

# macOS-style rounded square with a blue -> teal gradient
margin = 100
rect = QRectF(margin, margin, S - 2 * margin, S - 2 * margin)
grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
grad.setColorAt(0, QColor("#1a3a8f"))
grad.setColorAt(1, QColor("#0f9b8e"))
path = QPainterPath()
path.addRoundedRect(rect, 185, 185)
p.fillPath(path, QBrush(grad))

# speech bubble
white = QColor("#ffffff")
bubble = QPainterPath()
bubble.addRoundedRect(QRectF(240, 250, 544, 380), 90, 90)
tail = QPainterPath()
tail.moveTo(330, 600)
tail.lineTo(300, 760)
tail.lineTo(470, 620)
tail.closeSubpath()
p.fillPath(bubble.united(tail), white)

# score bars inside the bubble
colors = ["#c62828", "#ef6c00", "#2e7d32"]
for i, h in enumerate((110, 170, 240)):
    x = 360 + i * 110
    bar = QPainterPath()
    bar.addRoundedRect(QRectF(x, 560 - h, 70, h), 18, 18)
    p.fillPath(bar, QColor(colors[i]))

# check mark badge
p.setBrush(QColor("#2e7d32"))
p.setPen(QPen(white, 22))
p.drawEllipse(QPointF(735, 700), 115, 115)
pen = QPen(white, 34, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
p.setPen(pen)
check = QPainterPath()
check.moveTo(680, 702)
check.lineTo(722, 744)
check.lineTo(795, 665)
p.drawPath(check)
p.end()

img.save(sys.argv[1] if len(sys.argv) > 1 else "icon.png")
