"""The sky behind the window: a deep blue night with a few stars in dark mode, a clear morning sky in light mode, each with
a soft light in the top corner. The glass cards (tokens.Palette.glass_*) let it show through.

Light on purpose: the glows are drawn once into a small picture (a sixteenth of the window's pixels, soft enough
to be stretched) and the stars are a short fixed list of dots, so a repaint costs a stretched picture and a few
dozen dots, and nothing is kept at the window's full size. Nothing moves, so it never repaints on its own.

    sky = Sky()
    def paintEvent(self, e):           # (in the window)
        p = QPainter(self); sky.paint(p, self.rect(), tokens.current(), self.isRightToLeft())
"""
from __future__ import annotations

import random

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QRadialGradient

from .tokens import Palette

_SHRINK = 4      # the glow picture is a quarter of the window's width and height
_STARS = 90      # dots on a big window (fewer on a small one)


def _stars() -> list[tuple[float, float, float, int]]:
    """Where the stars are, as fractions of the window (the same every time), how big and how bright."""
    rnd = random.Random(7)
    out = []
    for _ in range(_STARS):
        y = rnd.random() ** 1.35  # (more of them near the top, as in a real night sky)
        out.append((rnd.random(), y, 0.5 + rnd.random() ** 3 * 1.1, 30 + int(rnd.random() ** 2 * 120)))
    return out


class Sky:
    def __init__(self):
        self._glow: QPixmap | None = None
        self._key = None
        self._stars = _stars()

    def _make_glow(self, size: QSize, t: Palette, rtl: bool) -> QPixmap:
        w, h = max(8, size.width() // _SHRINK), max(8, size.height() // _SHRINK)
        pm = QPixmap(w, h)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        down = QLinearGradient(0, 0, 0, h)
        if t.dark:
            down.setColorAt(0, QColor("#0d1226"))
            down.setColorAt(0.55, QColor("#0a0d1c"))
            down.setColorAt(1, QColor("#070912"))
        else:  # (a clear morning: periwinkle above, lighter lower down, so the frosted cards stand out from it)
            down.setColorAt(0, QColor("#d9e0f5"))
            down.setColorAt(0.6, QColor("#e6eaf7"))
            down.setColorAt(1, QColor("#eef0f8"))
        p.fillRect(QRect(0, 0, w, h), down)
        # the light in the top corner (on the side away from the sidebar), a wider haze around it, and a faint warm
        # glow low on the other side (the gold of the Rakiza mark)
        corner = 0.2 if rtl else 0.8
        far = 0.85 if rtl else 0.15
        if t.dark:
            lights = [((corner, -0.05), 0.75, QColor(96, 108, 214, 95)),
                      ((corner, 0.0), 0.22, QColor(170, 182, 255, 60)),
                      ((far, 1.05), 0.7, QColor(122, 86, 196, 45)),
                      ((0.5, 1.1), 0.5, QColor(217, 179, 106, 14))]
        else:
            lights = [((corner, -0.05), 0.8, QColor(118, 138, 240, 120)),
                      ((corner, 0.0), 0.25, QColor(255, 255, 255, 150)),
                      ((far, 0.35), 0.6, QColor(176, 150, 236, 70)),
                      ((far, 1.05), 0.75, QColor(240, 200, 140, 95))]
        for (fx, fy), radius, colour in lights:
            r = radius * max(w, h)
            g = QRadialGradient(QPointF(fx * w, fy * h), r)
            g.setColorAt(0, colour)
            g.setColorAt(1, QColor(colour.red(), colour.green(), colour.blue(), 0))
            p.fillRect(QRect(0, 0, w, h), g)
        p.end()
        return pm

    def paint(self, p: QPainter, rect: QRect, t: Palette, rtl: bool = False) -> None:
        # (the window's size in steps of 64 px: a picture that's a little off is stretched to fit, so a window
        # being resized makes a new one only now and then)
        key = (rect.width() // 64, rect.height() // 64, t.dark, rtl)
        if self._glow is None or key != self._key:
            self._glow = self._make_glow(QSize((key[0] + 1) * 64, (key[1] + 1) * 64), t, rtl)
            self._key = key
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(QRectF(rect), self._glow, QRectF(self._glow.rect()))
        if t.dark:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            w, h = rect.width(), rect.height()
            count = min(len(self._stars), max(24, w * h // 9000))
            clip = p.clipBoundingRect() if p.hasClipping() else QRectF(rect)
            for fx, fy, size, bright in self._stars[:count]:
                c = QPointF(rect.left() + fx * w, rect.top() + fy * h)
                if not clip.adjusted(-2, -2, 2, 2).contains(c):
                    continue
                p.setBrush(QColor(220, 228, 255, bright))
                p.drawEllipse(c, size, size)
        p.restore()

    def drop(self) -> None:
        """Let go of the glow picture (the window is hidden and its pages freed)."""
        self._glow = None
        self._key = None


__all__ = ["Sky"]
