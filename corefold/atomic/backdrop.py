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
_STARS = 64      # dots on a big window (fewer on a small one)
ORB = 0.7        # where the light is along the top edge, as a fraction of the width (mirrored in Arabic)


def _stars() -> list[tuple[float, float, float, int]]:
    """Where the stars are, as fractions of the window (the same every time), how big and how bright."""
    rnd = random.Random(7)
    out = []
    for _ in range(_STARS):
        y = rnd.random() ** 1.6  # (more of them near the top, as in a real night sky)
        out.append((rnd.random(), y, 0.45 + rnd.random() ** 3 * 0.9, 26 + int(rnd.random() ** 2 * 100)))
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
            down.setColorAt(0, QColor("#0a0e22"))
            down.setColorAt(0.55, QColor("#080b19"))
            down.setColorAt(1, QColor("#06080f"))
        else:  # (a clear morning: periwinkle above, lighter lower down, so the frosted cards stand out from it)
            down.setColorAt(0, QColor("#d9e0f5"))
            down.setColorAt(0.6, QColor("#e6eaf7"))
            down.setColorAt(1, QColor("#eef0f8"))
        p.fillRect(QRect(0, 0, w, h), down)
        # the light: a small bright orb at the top edge (over the empty part of the top strip, on the side away from
        # the sidebar) with a halo and a wide haze around it; a cool glow down the far edge and a faint warm one at
        # the bottom (the gold of the Rakiza mark). Sizes are in window heights, so the orb stays round and small.
        orb = 1 - ORB if rtl else ORB
        far = 1.02 if rtl else -0.02
        if t.dark:
            lights = [((orb, -0.02), 1.15, QColor(74, 86, 190, 78)),
                      ((orb, 0.0), 0.42, QColor(120, 134, 240, 84)),
                      ((orb, 0.0), 0.15, QColor(196, 206, 255, 150)),
                      ((orb, 0.0), 0.055, QColor(255, 255, 255, 215)),
                      ((far, 0.62), 0.6, QColor(70, 78, 200, 50)),
                      ((1 - orb, 1.08), 0.55, QColor(217, 179, 106, 20))]
        else:
            lights = [((orb, -0.05), 1.2, QColor(118, 138, 240, 120)),
                      ((orb, 0.0), 0.4, QColor(255, 255, 255, 150)),
                      ((orb, 0.0), 0.12, QColor(255, 255, 255, 230)),
                      ((far, 0.35), 0.9, QColor(176, 150, 236, 70)),
                      ((far, 1.05), 1.1, QColor(240, 200, 140, 95))]
        for (fx, fy), radius, colour in lights:
            r = radius * h
            g = QRadialGradient(QPointF(fx * w, fy * h), r)
            g.setColorAt(0, colour)
            # (falls away fast and then slowly, like light in haze, rather than as a flat-edged disc)
            g.setColorAt(0.35, QColor(colour.red(), colour.green(), colour.blue(), round(colour.alpha() * 0.42)))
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


__all__ = ["ORB", "Sky"]
