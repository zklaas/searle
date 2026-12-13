"""Draw icons/searle.png: a closed room with a slot; a hanzi card goes in,
an English card comes out.  Also icons/searle.ico (Windows Start menu) and
icons/searle.icns (macOS app), with Pillow, from a 1024-pixel drawing."""
import os
import sys

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPen

app = QGuiApplication(sys.argv[:1] + ["-platform", "offscreen"])
S = 256
BIG = 1024
img = QImage(BIG, BIG, QImage.Format.Format_ARGB32)
img.fill(Qt.GlobalColor.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
p.scale(BIG / S, BIG / S)                     # drawn in 256-unit coordinates
# the room
p.setPen(Qt.PenStyle.NoPen)
p.setBrush(QColor("#264653"))
p.drawRoundedRect(QRectF(40, 40, 176, 176), 22, 22)
p.setBrush(QColor("#1b333c"))
p.drawRect(QRectF(40, 112, 176, 12))          # the slot
# card going in (hanzi)
p.save()
p.translate(70, 118)
p.rotate(-8)
p.setBrush(QColor("#fdf6e3"))
p.setPen(QPen(QColor("#d1495b"), 4))
p.drawRoundedRect(QRectF(-62, -46, 74, 64), 8, 8)
p.setPen(QColor("#d1495b"))
p.setFont(QFont("Noto Sans CJK SC", 34, QFont.Weight.Bold))
p.drawText(QRectF(-62, -50, 74, 70), Qt.AlignmentFlag.AlignCenter, "文")
p.restore()
# card coming out (English)
p.save()
p.translate(190, 128)
p.rotate(6)
p.setBrush(QColor("#fdf6e3"))
p.setPen(QPen(QColor("#2a9d8f"), 4))
p.drawRoundedRect(QRectF(-6, -14, 70, 60), 8, 8)
p.setPen(QColor("#2a9d8f"))
p.setFont(QFont("Noto Serif", 30, QFont.Weight.Bold))
p.drawText(QRectF(-6, -16, 70, 62), Qt.AlignmentFlag.AlignCenter, "Aa")
p.restore()
# the rulebook glow under the slot
p.setPen(Qt.PenStyle.NoPen)
p.setBrush(QColor("#edae49"))
p.drawRoundedRect(QRectF(98, 160, 60, 38), 5, 5)
p.setPen(QPen(QColor("#264653"), 3))
p.drawLine(128, 162, 128, 196)
p.end()
os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons"), exist_ok=True)
icons = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
out = os.path.join(icons, "searle.png")
img.scaled(S, S, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation).save(out)
print(out)
try:
    from PIL import Image
except ImportError:
    print("Pillow not installed: searle.ico and searle.icns not made")
else:
    big_png = os.path.join(icons, "searle-1024.png")
    img.save(big_png)
    big = Image.open(big_png).convert("RGBA")
    big.save(os.path.join(icons, "searle.ico"),
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(os.path.join(icons, "searle.icns"))
    os.remove(big_png)
    print(os.path.join(icons, "searle.ico"), os.path.join(icons, "searle.icns"))
