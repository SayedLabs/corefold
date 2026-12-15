"""Rakiza Core Space's page: a map of what's filling a drive, cleaning up junk, and finding duplicates."""
from __future__ import annotations

import gc
import html
import logging
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont, QFontMetrics, QIcon, QKeySequence, QLinearGradient, \
    QPainter, QPainterPath, QPen, QPixmap, QShortcut, QTransform
from PySide6.QtWidgets import QApplication, QButtonGroup, QCheckBox, QFileDialog, QFrame, QGridLayout, \
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy, \
    QSplitter, QStackedWidget, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from . import icons, mftscan, sheet, space, spacehelp, work
from .atomic import tokens
from .atomic.tokens import alpha, on_color
from .atomic.widgets import Dropdown, FlowLayout, GlowPanel, Group
from .core import human_size, short_name
from .i18n import ltr, tr
from .theme import mix, round_menu
from .timefmt import date_text, latin_digits, locale, time_ago
from .winutil import properties, reveal_in_explorer

log = logging.getLogger("corefold")

if TYPE_CHECKING:
    from .app import Controller

KIND_COLORS = {"video": "#e5484d", "picture": "#30a46c", "music": "#8e4ec6", "document": "#0090ff",
               "archive": "#f5a524", "program": "#12a594", "other": "#8b8d98"}
# each folder at the top of the map gets a hue of its own (what's inside it is a shade of it)
FOLDER_HUES = ("#4f8cff", "#b06cf0", "#f08a4b", "#2fb8a6", "#e8619b", "#d9b03a", "#7a7ff5", "#5cba5c")
SECTIONS = [("map", "Disk map"), ("clean", "Clean up"), ("dupes", "Duplicates")]
SECTION_ICONS = {"map": "data_pie", "clean": "broom", "dupes": "copy"}
JUNK_ICONS = {"temp": "timer", "bin": "delete", "browser": "globe", "thumbs": "image_multiple", "gpu": "top_speed",
              "dumps": "stethoscope", "installers": "box", "winupdate": "arrow_download", "winold": "history",
              "delivery": "arrow_sync", "hibernate": "timer", "restorepoints": "history", "compactos": "arrow_minimize",
              "app": "apps"}
DUPE_FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")
KEEP_MAPS = 2             # drives (or folders) whose map is kept, so opening one again is instant
FORGET_AFTER = 20 * 60    # seconds: maps not looked at for this long are let go (a big drive's map is big)
FORGET_HIDDEN_AFTER = 5 * 60  # seconds: with Space left for another page, every map goes after this long
COLUMNS = ("name", "size", "share", "files", "changed")
SORT = Qt.UserRole + 4    # what a list row is put in order by, in each column
HOLDER = Qt.UserRole + 5  # the folder a file row's file is in (the map rings it there)
SHARE = Qt.UserRole + 1   # a list row's share of the biggest row (its little bar)
TINT = Qt.UserRole + 2    # …and the bar's colour
TYPE = Qt.UserRole + 3    # a "File types" row's type (".mp4", "" for files with none)
LIVE_EVERY = 2000         # ms between two looks at what Windows said changed on the disk (while the map shows)
LIVE_BATCH = 400          # folders read again at most per look (the rest wait for the next one)
QUIET_AGAIN_AFTER = 5 * 60  # seconds: a map made again in the background (Windows lost count) at most this often
FRESH_ENOUGH = 15 * 60    # seconds: a map kept from last time this new isn't looked through again on opening
FRESH_ENOUGH_SLOW = 6 * 3600  # …on a spinning disk or on battery (a whole look costs minutes, noise and battery)


def again_on_open(made: float, watching: bool, spinning: bool, on_battery: bool, now: float | None = None) -> bool:
    """Whether the map from last time is looked through again as it opens. Not when it's new enough and Windows
    tells Space what changes from here on (a look of the whole drive on every visit is minutes of a spinning disk's
    noise, or of a laptop's battery); Look again always makes a fresh one."""
    age = (time.time() if now is None else now) - (made or 0)
    if not watching or age < 0:
        return True
    return age >= (FRESH_ENOUGH_SLOW if spinning or on_battery else FRESH_ENOUGH)
FIND_WAIT = 220           # ms after the last key before a search runs


_work = work.run


def _plain_error(e: Exception) -> str:
    """What went wrong, in Rakiza Core's words (never Windows' "[WinError 5] …")."""
    from .converters import friendly_error
    return friendly_error(e)


def changed_text(ts: float) -> str:
    """When something was last changed: "3 h ago" this week, then a date ("12 Mar 2024")."""
    if time.time() - ts < 7 * 86400:
        return time_ago(ts)
    from PySide6.QtCore import QDateTime
    return latin_digits(locale().toString(QDateTime.fromSecsSinceEpoch(int(ts)).date(), "d MMM yyyy"))


def _fill_color(theme, fill: float) -> QColor:
    """How full a drive is: the accent, then amber, then red as it fills."""
    if fill < 0.8:
        return QColor(theme.accent)
    return QColor(theme.tokens.warning) if fill < 0.9 else QColor(theme.danger or "#e5484d")


def _ring(p: QPainter, r: QRectF, fill: float | None, color: QColor, track: QColor, width: float):
    """A round gauge: a soft track and an arc for how much of it is used (from the top, clockwise)."""
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(track, width, Qt.SolidLine, Qt.RoundCap))
    p.drawEllipse(r)
    if fill:
        p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(r, 90 * 16, -int(360 * 16 * max(0.02, min(1.0, fill))))


# ----------------------------------------------------------------------------- the map

class ElidedLabel(QLabel):
    """A long path that shortens itself in the middle to fit (the whole of it in its tooltip)."""

    def __init__(self):
        super().__init__()
        self.full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def set_full(self, text: str):
        self.full = text
        self.setToolTip(text)
        self._fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def _fit(self):
        self.setText(ltr(self.fontMetrics().elidedText(self.full, Qt.ElideMiddle, max(40, self.width() - 4))))


class Crumbs(QWidget):
    """Where you are in the map, as a path you can click: C:  ›  Users  ›  Sara. Folders in the middle
    fold into "…" when it doesn't fit."""
    picked = Signal(object)  # a Folder

    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.chain: list[space.Folder] = []
        self.root_title = ""   # "Windows (C:)" for a drive
        self.parts: list[tuple[QRectF, str, space.Folder | None, bool]] = []  # (where, text, folder, last)
        self.hover = -1
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(34)

    def set_folder(self, folder: space.Folder | None):
        self.chain = []
        f = folder
        while f is not None:
            self.chain.insert(0, f)
            f = f.parent
        if folder is not None:
            self.setToolTip(str(folder.path))
            self.setAccessibleName(str(folder.path))
        self.hover = -1
        self._lay_out()
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._lay_out()

    def _fonts(self) -> tuple[QFont, QFont]:
        plain = QFont(self.font())
        last = QFont(self.font())
        last.setPointSizeF(self.font().pointSizeF() + 2.5)
        last.setWeight(QFont.Weight.DemiBold)
        return plain, last

    def _name(self, f: space.Folder) -> str:
        if f.parent is None:  # (marks that keep a Latin name in order come back when it's drawn)
            return (self.root_title or f.name.rstrip("\\/") or f.name).strip("\u202a\u202c")
        return f.name

    def _lay_out(self):
        self.parts = []
        if not self.chain:
            return
        plain, last = self._fonts()
        fm, lfm = QFontMetrics(plain), QFontMetrics(last)
        gap = 22  # (room for the › between two names)
        items = [(self._name(f), f) for f in self.chain]
        shown = list(range(len(items)))

        def width_of(idx):
            w = 0
            for n, i in enumerate(idx):
                text = items[i][0] if i >= 0 else "…"
                w += (lfm if i == len(items) - 1 else fm).horizontalAdvance(text) + 12 + (gap if n else 0)
            return w
        while width_of(shown) > self.width():  # fold the middle into "…"
            if len(shown) > 2 and shown[1] != -1:
                shown[1] = -1
            elif len(shown) > 3:
                shown.pop(2)
            else:
                break
        rtl = self.layoutDirection() == Qt.RightToLeft
        x = 0.0
        avail = float(self.width())
        for n, i in enumerate(shown):
            is_last = i == len(items) - 1
            m = lfm if is_last else fm
            text = items[i][0] if i >= 0 else "…"
            folder = items[i][1] if i >= 0 else items[shown[n + 1] - 1][1] if n + 1 < len(shown) else None
            if n:
                x += gap
            full = m.horizontalAdvance(text) + 12
            w = min(full, max(30.0, avail - x))
            if w < full:
                text = m.elidedText(text, Qt.ElideMiddle, int(w - 12))
            r = QRectF(avail - x - w if rtl else x, 0, w, self.height())
            self.parts.append((r, text, None if is_last else folder, is_last))
            x += w

    def paintEvent(self, e):
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        plain, last = self._fonts()
        rtl = self.layoutDirection() == Qt.RightToLeft
        for n, (r, text, folder, is_last) in enumerate(self.parts):
            if n:  # the › before it
                prev = self.parts[n - 1][0]
                mid = (prev.left() + r.right()) / 2 if rtl else (prev.right() + r.left()) / 2
                icons.paint(p, QRectF(mid - 6, r.center().y() - 6, 12, 12), "chevron_left" if rtl else "chevron_right",
                            t.muted)
            if n == self.hover and folder is not None:
                p.setPen(Qt.NoPen)
                p.setBrush(t.hover)
                p.drawRoundedRect(r.adjusted(0, 3, 0, -3), 7, 7)
            p.setFont(last if is_last else plain)
            p.setPen(t.text if is_last or n == self.hover else t.muted)
            p.drawText(r, Qt.AlignCenter, ltr(text))
        p.end()

    def _at(self, pos) -> int:
        for n, (r, _t, folder, _l) in enumerate(self.parts):
            if folder is not None and r.contains(pos):
                return n
        return -1

    def mouseMoveEvent(self, e):
        n = self._at(e.position())
        if n != self.hover:
            self.hover = n
            self.setCursor(Qt.PointingHandCursor if n >= 0 else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mouseReleaseEvent(self, e):
        n = self._at(e.position())
        if n >= 0 and e.button() == Qt.LeftButton:
            self.picked.emit(self.parts[n][2])


class Box:
    __slots__ = ("rect", "name", "size", "kind", "level", "folder", "parent", "hue", "kids", "head")

    def __init__(self, rect, name, size, kind, level, folder, parent, hue=None):
        self.rect, self.name, self.size, self.kind = rect, name, size, kind   # kind: folder, file or rest
        self.level, self.folder, self.parent = level, folder, parent           # folder: the Folder (folders)
        self.hue = hue                                                          # the hue of its top folder
        self.kids: list[Box] = []                                               # what's drawn inside it
        self.head = False                                                       # its name strip shows


def _lerp_rect(a: QRectF, b: QRectF, t: float) -> QRectF:
    return QRectF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t,
                  a.width() + (b.width() - a.width()) * t, a.height() + (b.height() - a.height()) * t)


def _mapping(src: QRectF, dst: QRectF) -> QTransform:
    """The transform that puts src exactly on dst."""
    sx = dst.width() / max(1e-6, src.width())
    sy = dst.height() / max(1e-6, src.height())
    return QTransform(sx, 0, 0, sy, dst.x() - src.x() * sx, dst.y() - src.y() * sy)


class Treemap(QWidget):
    """Boxes as big as what they hold, all the way down to the files while there's room (the way WizTree and
    WinDirStat draw a drive), each file a soft cushion. Click a folder to go in: the map zooms into it. Each
    folder at the top has a colour of its own; files are coloured by kind (videos red, pictures green…).

    The boxes are drawn once into a picture and only the rings (under the mouse, picked, found) on top of it
    as the mouse moves, so even a map of thousands of boxes follows the mouse smoothly."""
    opened = Signal(object)            # a Folder
    menu = Signal(object, object)      # (path, Folder or None), global position
    picked = Signal(object, object)    # (path, Folder or None): a box clicked (the list beside picks it too)
    HEAD = 18                          # a folder's name strip
    MAX_BOXES = 9000                   # (beyond this many, folders are drawn without what's inside them)
    ZOOM_MS = 280

    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.folder: space.Folder | None = None
        self.boxes: list[Box] = []     # every box, outer ones before what's inside them
        self.tops: list[Box] = []      # the boxes of what's directly in the folder shown
        self.hover = -1
        self.focus_kind = ""           # one kind picked below the map: the other files step back
        self.mark: tuple = (None, "")  # (folder, file name): a search result, ringed
        self.selected: tuple = (None, None)  # (folder, None) or (its folder, file name): picked in the list
        self._pix: QPixmap | None = None
        self._zoom: tuple | None = None  # (started, old picture, new picture, from, to, "in" or "out")
        self._zoom_timer = QTimer(self)
        self._zoom_timer.setInterval(15)
        self._zoom_timer.timeout.connect(self._zoom_step)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(90)
        self._resize_timer.timeout.connect(self._resized)
        self.setMouseTracking(True)
        self.setMinimumSize(240, 160)  # (small screens with big text: nothing below it gets covered)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(tr("Disk map"))

    # ---- what it shows

    def show_folder(self, folder: space.Folder | None, animate: bool = True):
        old_folder, old_pix, old_boxes = self.folder, self._pix, self.boxes
        self.folder = folder
        self.hover = -1
        self.mark = (None, "")
        self.selected = (None, None)
        self._arrange()
        zoom = None
        if animate and old_pix is not None and folder is not None and old_folder is not None and \
                folder is not old_folder and tokens.animations and self.isVisible() and self.boxes:
            full = QRectF(self.rect())
            inside = next((b for b in old_boxes if b.folder is folder), None)
            if inside is not None and inside.rect.width() > 2:   # going into a folder drawn on the map
                zoom = (inside.rect, full, "in")
            else:                                                # going up: where the folder left is
                f = old_folder
                while f is not None and f.parent is not folder and f is not folder:
                    f = f.parent
                came = next((b for b in self.boxes if f is not None and b.folder is f and b.level == 0), None)
                if came is not None and came.rect.width() > 2:
                    zoom = (full, came.rect, "out")
        if zoom is not None:
            self._zoom = (time.monotonic(), old_pix, self._picture(), *zoom)
            self._zoom_timer.start()
        else:
            self._zoom = None
            self._zoom_timer.stop()
        self.update()

    def set_mark(self, folder: space.Folder | None, name: str):
        """Rings a file (a search result): its own box, or its folder's "smaller files" when it has none."""
        self.mark = (folder, name)
        self.update()

    def set_selected(self, folder: space.Folder | None, name: str | None):
        """Rings what's picked in the list beside: a folder (name None), or a file of folder."""
        if self.selected != (folder, name):
            self.selected = (folder, name)
            self.update()

    def set_focus_kind(self, kind: str):
        if kind != self.focus_kind:
            self.focus_kind = kind
            self.redraw()

    def redraw(self):
        """The colours changed (the theme, a kind picked): the picture is drawn again."""
        self._pix = None
        self.update()

    def resizeEvent(self, e):
        self._zoom = None
        if self._pix is not None and self.boxes:
            # (while the window is being dragged bigger, the picture there is stretched; the boxes are laid
            # out again once it stops for a moment: thousands of them, every few pixels, made dragging stutter)
            self._resize_timer.start()
        else:
            self._arrange()
        super().resizeEvent(e)

    def _resized(self):
        self._arrange()
        self.update()

    @staticmethod
    def _entries(folder: space.Folder, limit: int) -> list[tuple[int, str, object]]:
        everything = [e for e in folder.entries() if e[0] > 0]
        out, left = everything[:limit], everything[limit:]
        rest, count = folder.rest + sum(e[0] for e in left), folder.rest_count + len(left)
        if rest > 0:  # (what doesn't get a box of its own still takes its share of the map)
            name = tr("{count} smaller items", count=count) if left else tr("{count} smaller files", count=count)
            out.append((rest, name, "rest"))
            out.sort(key=lambda e: e[0], reverse=True)
        return out

    def _arrange(self):
        """Lays the boxes out, a level at a time (so when there are too many to draw, it's the deepest that
        go without what's inside them, not one corner of the map)."""
        self.boxes, self.tops = [], []
        self._pix = None
        f = self.folder
        if f is None or f.size <= 0:
            return
        level_jobs = [(f, QRectF(self.rect()), None, None)]
        level = 0
        while level_jobs:
            next_jobs = []
            for folder, r, hue, holder in level_jobs:
                entries = self._entries(folder, 120 if level == 0 else space.TOP_FILES)
                rects = space.squarify([e[0] for e in entries], r.x(), r.y(), r.width(), r.height())
                hues = 0
                for (size, name, what), (x, y, w, h) in zip(entries, rects):
                    if w < 1.5 or h < 1.5:
                        continue
                    sub = what if isinstance(what, space.Folder) else None
                    kind = "folder" if sub is not None else "rest" if what == "rest" else "file"
                    own = hue
                    if own is None and sub is not None:
                        own = FOLDER_HUES[hues % len(FOLDER_HUES)]
                        hues += 1
                    b = Box(QRectF(x, y, w, h), name, size, kind, level, sub, folder, own)
                    self.boxes.append(b)
                    (holder.kids if holder is not None else self.tops).append(b)
                    if sub is not None and sub.size > 0 and w >= 26 and h >= 22:
                        b.head = w > 70 and h > 46
                        pad = 4 if level == 0 else 3
                        inner = QRectF(x, y, w, h).adjusted(pad, self.HEAD if b.head else pad, -pad, -pad)
                        next_jobs.append((sub, inner, own, b))
            level += 1
            if len(self.boxes) > self.MAX_BOXES:
                for _sub, _inner, _hue, b in next_jobs:
                    b.head = False
                break
            level_jobs = next_jobs

    # ---- drawing

    def _color(self, b: Box) -> QColor:
        t = self.theme
        base = t.tokens.surface
        if b.kind == "folder":
            return mix(base, QColor(b.hue), (0.2 if t.dark else 0.17) + 0.07 * min(b.level, 4))
        if b.kind == "rest":
            return mix(base, t.muted, 0.14)
        kind = space.kind_of(b.name)
        color = mix(QColor(KIND_COLORS[kind]), base, 0.12 if t.dark else 0.0)
        if self.focus_kind and kind != self.focus_kind:
            color = mix(color, base, 0.78)
        return color

    def _picture(self) -> QPixmap:
        """Every box, drawn once (into a picture kept until the folder, the size or the colours change)."""
        if self._pix is not None:
            return self._pix
        ratio = self.devicePixelRatioF()
        pix = QPixmap(max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio)))
        pix.setDevicePixelRatio(ratio)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        self._draw_boxes(p)
        p.end()
        self._pix = pix
        return pix

    def _draw_boxes(self, p: QPainter):
        t = self.theme
        small = QFont(self.font())
        small.setPointSizeF(max(7.0, self.font().pointSizeF() - 1.5))
        head = QFont(small)
        head.setWeight(QFont.Weight.DemiBold)
        name_font = QFont(self.font())
        name_font.setWeight(QFont.Weight.DemiBold)
        fm, sfm, hfm = QFontMetrics(name_font), QFontMetrics(small), QFontMetrics(head)
        rtl = self.layoutDirection() == Qt.RightToLeft
        lead = (Qt.AlignRight if rtl else Qt.AlignLeft) | Qt.AlignTop | Qt.AlignAbsolute
        trail = (Qt.AlignLeft if rtl else Qt.AlignRight) | Qt.AlignTop | Qt.AlignAbsolute
        light, dark = (112, 126) if t.dark else (118, 114)
        for b in self.boxes:
            color = self._color(b)
            gap = 1.0 if b.level < 2 else 0.5   # (a hairline of the page between boxes)
            box = b.rect.adjusted(gap, gap, -gap, -gap)
            if box.width() < 1 or box.height() < 1:
                continue
            radius = min(6.0 if b.level == 0 else 4.0, box.width() / 3, box.height() / 3)
            p.setPen(Qt.NoPen)
            if b.kind == "file":   # a cushion: lit from the top left, as if it stood out of the page
                g = QLinearGradient(box.topLeft(), box.bottomRight())
                g.setColorAt(0.0, color.lighter(light))
                g.setColorAt(1.0, color.darker(dark))
                p.setBrush(QBrush(g))
            else:
                p.setBrush(color)
            if radius >= 1.5:
                p.drawRoundedRect(box, radius, radius)
            else:
                p.drawRect(box)
            if b.kind == "rest":  # many small files: a quiet hatch, so the eye goes to the big ones first
                p.setBrush(QBrush(alpha(t.muted, 38), Qt.BDiagPattern))
                p.drawRoundedRect(box, radius, radius)
            ink = on_color(color)
            soft = alpha(ink, 170)
            if b.kind == "folder" and b.kids:
                if not b.head:
                    continue
                # a folder showing what's inside it: its name (and size) in the strip at the top
                strip = QRectF(box.left() + 6, box.top() + 1, box.width() - 12, self.HEAD - 3)
                size_text = human_size(b.size)
                size_w = sfm.horizontalAdvance(size_text) + 8
                p.setFont(head)
                p.setPen(ink)
                room = strip.width() - (size_w if strip.width() > size_w + 50 else 0)
                p.drawText(QRectF(strip.left() + (strip.width() - room if rtl else 0), strip.top(), room, strip.height()),
                           lead | Qt.AlignVCenter, hfm.elidedText(b.name, Qt.ElideMiddle, int(room)))
                if strip.width() > size_w + 50:
                    p.setFont(small)
                    p.setPen(soft)
                    p.drawText(strip, trail | Qt.AlignVCenter, size_text)
                continue
            font, metrics = (name_font, fm) if b.level == 0 else (head, hfm)
            inner = box.adjusted(7, 4, -7, -2)
            if box.width() <= 44 or box.height() <= metrics.height() + 4:
                continue
            name = metrics.elidedText(b.name, Qt.ElideRight if b.kind == "rest" else Qt.ElideMiddle,
                                      int(inner.width()))
            if name == b.name or len(name) >= 6:
                p.setPen(ink)
                p.setFont(font)
                p.drawText(inner, lead, name)
                if box.height() > metrics.height() + sfm.height() + 8:
                    p.setFont(small)
                    p.setPen(soft)
                    p.drawText(inner.adjusted(0, metrics.height() + 1, 0, 0), lead,
                               sfm.elidedText(human_size(b.size), Qt.ElideRight, int(inner.width())))

    def _ring(self, p: QPainter, b: Box, pen: QPen, fill=Qt.NoBrush, inset: float = 1.5):
        r = min(6.0 if b.level == 0 else 4.0, b.rect.width() / 3, b.rect.height() / 3)
        p.setBrush(fill)
        p.setPen(pen)
        p.drawRoundedRect(b.rect.adjusted(inset, inset, -inset, -inset), r, r)

    def _box_of(self, folder, name) -> Box | None:
        if folder is None:
            return None
        if name is None:
            return next((b for b in self.boxes if b.folder is folder), None)
        return next((b for b in self.boxes if b.kind == "file" and b.parent is folder and b.name == name), None) \
            or next((b for b in self.boxes if b.kind == "rest" and b.parent is folder), None)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = self.theme
        if not self.boxes:
            p.setPen(t.muted)
            p.drawText(self.rect(), Qt.AlignCenter, tr("Nothing here takes up space."))
            return
        if self._zoom is not None:
            self._paint_zoom(p)
            return
        pix = self._picture()
        if self._resize_timer.isActive():   # (being made bigger or smaller: stretched until it stops)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(self.rect()), pix, QRectF(pix.rect()))
            return
        p.drawPixmap(0, 0, pix)
        marked = self._box_of(*self.mark) if self.mark[0] is not None else None
        if marked is not None:  # a search result: a thick ring of the accent
            self._ring(p, marked, QPen(t.accent, 3), alpha(t.accent, 46), 2)
        picked = self._box_of(*self.selected) if self.selected[0] is not None else None
        if picked is not None and picked is not marked:  # picked in the list: a ring, and the rest a little back
            p.setPen(Qt.NoPen)
            p.setBrush(alpha(t.tokens.canvas, 70))
            outside = QPainterPath()
            outside.addRect(QRectF(self.rect()))
            hole = QPainterPath()
            hole.addRoundedRect(picked.rect, 4, 4)
            p.drawPath(outside.subtracted(hole))
            self._ring(p, picked, QPen(t.text, 2.5), Qt.NoBrush, 1.5)
        if 0 <= self.hover < len(self.boxes):  # what's under the mouse: a ring of the accent
            b = self.boxes[self.hover]
            self._ring(p, b, QPen(t.accent, 2), alpha(QColor("#ffffff"), 26))
        if self.hasFocus() and picked is None and self.hover < 0:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(alpha(t.accent, 120), 1.5))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        p.end()

    def _paint_zoom(self, p: QPainter):
        started, old, new, a, b, way = self._zoom
        k = min(1.0, (time.monotonic() - started) * 1000 / self.ZOOM_MS)
        k = 1 - (1 - k) ** 3   # (fast, then settling)
        full = QRectF(self.rect())
        r = _lerp_rect(a, b, k)
        p.setClipRect(full)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if way == "in":   # the folder's box grows to fill the map, the map around it going past the edges
            p.save()
            p.setTransform(_mapping(a, r), True)
            p.setOpacity(1.0 - 0.5 * k)
            p.drawPixmap(full, old, QRectF(old.rect()))
            p.restore()
            p.setOpacity(min(1.0, 0.15 + k))
            p.drawPixmap(r, new, QRectF(new.rect()))
        else:             # the map shrinks back into its box, the folder around it coming back in
            p.save()
            p.setTransform(_mapping(b, r), True)
            p.setOpacity(min(1.0, 0.35 + k))
            p.drawPixmap(full, new, QRectF(new.rect()))
            p.restore()
            p.setOpacity(1.0 - k)
            p.drawPixmap(r, old, QRectF(old.rect()))
        p.end()

    def _zoom_step(self):
        if self._zoom is None or (time.monotonic() - self._zoom[0]) * 1000 >= self.ZOOM_MS:
            self._zoom = None
            self._zoom_timer.stop()
        self.update()

    # ---- the mouse

    def _at(self, pos) -> int:
        """The innermost box under pos (looked for from the top down: quick even with thousands)."""
        found = None
        level = self.tops
        while level:
            b = next((b for b in level if b.rect.contains(pos)), None)
            if b is None:
                break
            found = b
            level = b.kids
        return self._index.get(id(found), -1) if found is not None else -1

    @property
    def _index(self) -> dict:
        if getattr(self, "_index_of", (None,))[0] is not self.boxes:
            self._index_of = (self.boxes, {id(b): i for i, b in enumerate(self.boxes)})
        return self._index_of[1]

    def tip_text(self, b: Box) -> str:
        where = ""
        if b.parent is not None and b.parent is not self.folder:
            where = f"{b.parent.name}  ›  "
        lines = [f"{where}{b.name}"]
        whole = self.folder.size if self.folder is not None else 0
        share = f"  ·  {b.size * 100 / whole:.1f}%" if whole else ""
        lines.append(f"{human_size(b.size)}{share}")
        if b.folder is not None:
            lines.append(tr("1 file") if b.folder.files == 1 else tr("{count} files", count=f"{b.folder.files:,}"))
            if b.folder.newest:
                lines.append(tr("Changed {when}", when=changed_text(b.folder.newest)))
        elif b.kind == "file":
            when = b.parent.own_times().get(b.name) if b.parent is not None else None
            if when:
                lines.append(tr("Changed {when}", when=changed_text(when)))
        return "\n".join(lines)

    def mouseMoveEvent(self, e):
        i = self._at(e.position())
        if i != self.hover:
            self.hover = i
            self.update()
        if i >= 0:
            sheet.tip_at(e.globalPosition().toPoint(), self.tip_text(self.boxes[i]), self)

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def _target(self, i: int):
        """(path, Folder or None, folder to open) for a box."""
        b = self.boxes[i]
        if b.kind == "folder":
            return b.folder.path, b.folder, b.folder
        if b.kind == "rest":
            return None, None, b.parent if b.parent is not self.folder else None
        return b.parent.path / b.name, None, b.parent if b.parent is not self.folder else None

    def mouseReleaseEvent(self, e):
        i = self._at(e.position())
        if i < 0:
            return
        path, folder, to_open = self._target(i)
        b = self.boxes[i]
        if e.button() == Qt.LeftButton:
            if b.kind == "folder" or (b.level > 0 and to_open is not None):
                self.opened.emit(to_open)
            elif path is not None:   # a file of the folder shown: picked (the list beside picks it too)
                self.picked.emit(path, folder)
        elif e.button() == Qt.RightButton and path is not None:
            self.menu.emit((path, folder), e.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, e):
        i = self._at(e.position())
        if i >= 0 and e.button() == Qt.LeftButton:
            path, folder, _ = self._target(i)
            if folder is None and path is not None and self.boxes[i].level == 0:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class KindsBar(QWidget):
    """One bar split by kind of file (videos, pictures, …). Click a part to see that kind's biggest files."""
    picked = Signal(str)

    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.kinds: dict = {}
        self.focus = ""
        self.hover = ""
        self.parts: list[tuple[QRectF, str]] = []
        self.setFixedHeight(12)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_kinds(self, kinds: dict):
        self.kinds = {k: v for k, v in kinds.items() if v > 0}
        self._lay_out()
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._lay_out()

    def _lay_out(self):
        self.parts = []
        total = sum(self.kinds.values())
        if not total:
            return
        rtl = self.layoutDirection() == Qt.RightToLeft
        gap = 3.0
        shown = [(k, v) for k, v in sorted(self.kinds.items(), key=lambda kv: kv[1], reverse=True)]
        room = self.width() - gap * (len(shown) - 1)
        x = 0.0
        for kind, size in shown:
            w = max(2.0, room * size / total)
            self.parts.append((QRectF(self.width() - x - w if rtl else x, 1, w, self.height() - 2), kind))
            x += w + gap

    def paintEvent(self, e):
        if not self.parts:
            return
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for r, kind in self.parts:
            color = QColor(KIND_COLORS[kind])
            if self.focus and kind != self.focus:
                color = mix(color, t.tokens.canvas, 0.7)
            elif kind == self.hover:
                color = color.lighter(115)
            p.setBrush(color)
            p.drawRoundedRect(r, min(5.0, r.width() / 2), 5)
        p.end()

    def _at(self, pos) -> str:
        return next((k for r, k in self.parts if r.left() - 2 <= pos.x() <= r.right() + 2), "")

    def mouseMoveEvent(self, e):
        kind = self._at(e.position())
        if kind != self.hover:
            self.hover = kind
            self.update()
        if kind:
            sheet.tip_at(e.globalPosition().toPoint(), f"{tr(space.KINDS[kind])}  ·  {human_size(self.kinds[kind])}",
                         self)

    def leaveEvent(self, e):
        self.hover = ""
        self.update()

    def mouseReleaseEvent(self, e):
        kind = self._at(e.position())
        if kind and e.button() == Qt.LeftButton:
            self.picked.emit(kind)


class KindChip(QPushButton):
    """A kind of file under the map: its colour, its name and how much of it there is. Click it to see
    its biggest files."""

    def __init__(self, theme, kind: str, size: int):
        super().__init__()
        self.theme, self.kind, self.size = theme, kind, size
        self.name = tr(space.KINDS[kind])
        self.amount = human_size(size)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setAccessibleName(f"{self.name} {self.amount}")
        self.setToolTip(tr("Click a kind to see its biggest files"))

    def sizeHint(self):
        bold = QFont(self.font())
        bold.setWeight(QFont.Weight.DemiBold)
        w = QFontMetrics(bold).horizontalAdvance(self.name) + self.fontMetrics().horizontalAdvance(self.amount)
        return QSize(w + 44, max(28, self.fontMetrics().height() + 12))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, e):
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.isChecked():
            p.setPen(QPen(QColor(KIND_COLORS[self.kind]), 1))
            p.setBrush(mix(t.tokens.surface, QColor(KIND_COLORS[self.kind]), 0.16 if t.dark else 0.1))
        else:
            p.setPen(QPen(t.line_strong if self.underMouse() else t.border, 1))
            p.setBrush(t.hover if self.underMouse() else t.tokens.surface)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        rtl = self.layoutDirection() == Qt.RightToLeft
        dot = QRectF(r.right() - 20 if rtl else r.left() + 12, r.center().y() - 4, 8, 8)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(KIND_COLORS[self.kind]))
        p.drawEllipse(dot)
        bold = QFont(self.font())
        bold.setWeight(QFont.Weight.DemiBold)
        name_w = QFontMetrics(bold).horizontalAdvance(self.name)
        x = dot.left() - 7 - name_w if rtl else dot.right() + 7
        p.setFont(bold)
        p.setPen(t.text)
        p.drawText(QRectF(x, r.top(), name_w + 1, r.height()), Qt.AlignVCenter | Qt.AlignLeft | Qt.AlignAbsolute, self.name)
        amount_w = self.fontMetrics().horizontalAdvance(self.amount)
        x = x - 6 - amount_w if rtl else x + name_w + 6
        p.setFont(self.font())
        p.setPen(t.muted)
        p.drawText(QRectF(x, r.top(), amount_w + 1, r.height()), Qt.AlignVCenter | Qt.AlignLeft | Qt.AlignAbsolute,
                   self.amount)
        p.end()


class Row(QTreeWidgetItem):
    """A list row that's put in order by what it holds (sizes as numbers, dates as dates), not its text."""

    def __lt__(self, other):
        tree = self.treeWidget()
        col = tree.sortColumn() if tree is not None else 1
        a, b = self.data(col, SORT), other.data(col, SORT)
        if a is None or b is None or type(a) is not type(b):
            return super().__lt__(other)
        return a < b


class SideList(QTreeWidget):
    """The list beside the map. Says when it's been made wider or narrower (the columns that fit change).

    Folders opened inside folders step in less and less as they go deeper, so the names keep room to be
    read; and nothing of a row (its arrow, icon or bar) is ever drawn over the size next to it. Deeper than
    that, the folder is opened by itself (too_deep): the list starts from it, and the path above goes back."""
    widened = Signal()
    too_deep = Signal(object)   # a folder opened so deep its rows' names would have no room left
    STEP = 20       # how far a folder's rows step in, while there's room
    LEAST = 8       # …and the least they step in, however deep (the arrow still fits)
    NAME_ROOM = 112  # what a name keeps after stepping in: its icon and a few letters

    def __init__(self, *args):
        super().__init__(*args)
        self.setIndentation(self.STEP)
        self.itemExpanded.connect(self._opened)
        self.itemCollapsed.connect(self.fit_steps)
        self.header().sectionResized.connect(lambda col, *_: col == 0 and self.fit_steps())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if e.oldSize().width() != e.size().width():
            self.widened.emit()
            self.fit_steps()

    def deepest_open(self) -> int:
        """How many folders deep the deepest row that can be seen is (0: only the top rows)."""
        deepest = 0
        todo = [(self.topLevelItem(i), 0) for i in range(self.topLevelItemCount())]
        while todo:
            it, depth = todo.pop()
            if it.isExpanded():   # (its rows may not be in yet: they're added as it opens)
                deepest = max(deepest, depth + 1)
                todo.extend((it.child(i), depth + 1) for i in range(it.childCount()))
        return deepest

    def fit_steps(self, *_) -> bool:
        """Each level steps in by what leaves the deepest open name its room (between LEAST and STEP).
        False when even LEAST leaves it too little."""
        depth = self.deepest_open()
        width = self.header().sectionSize(0)
        step = self.STEP if depth == 0 else int((width - self.NAME_ROOM) / depth)
        fits = step >= self.LEAST
        step = max(self.LEAST, min(self.STEP, step))
        if step != self.indentation():
            self.setIndentation(step)
        return fits

    def _opened(self, item):
        if not self.fit_steps():
            self.too_deep.emit(item)

    def name_column(self, top: int, height: int) -> QRect:
        """Where the name column is on a row, in the list's own coordinates (what may be drawn on)."""
        head = self.header()
        return QRect(head.sectionViewportPosition(0), top, head.sectionSize(0), height)

    def drawBranches(self, p, rect, index):
        p.save()
        p.setClipRect(rect.intersected(self.name_column(rect.top(), rect.height())))
        super().drawBranches(p, rect, index)
        p.restore()


class ShareDelegate(QStyledItemDelegate):
    """A list row with a thin bar under its name: its size next to the biggest row's."""

    def __init__(self, theme, parent=None):
        super().__init__(parent)
        self.theme = theme

    def paint(self, p, option, index):
        view = self.parent()
        column = view.name_column(option.rect.top(), option.rect.height()) if isinstance(view, SideList) \
            else option.rect
        if option.rect.width() <= 0 or not column.intersects(option.rect):
            return   # (stepped in past the name column: nothing to draw, and nothing over the size)
        p.save()
        p.setClipRect(column, Qt.IntersectClip)
        self._paint(p, option, index)
        p.restore()

    def _paint(self, p, option, index):
        super().paint(p, option, index)
        share = index.data(SHARE)
        if not share:
            return
        r = QRectF(option.rect)
        rtl = option.direction == Qt.RightToLeft
        room = max(0.0, r.width() - 16)
        w = max(3.0, room * min(1.0, share))
        bar = QRectF(r.right() - 8 - w if rtl else r.left() + 8, r.bottom() - 3.5, w, 2.5)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(alpha(QColor(index.data(TINT) or self.theme.accent), 150))
        p.drawRoundedRect(bar, 1.5, 1.5)
        p.restore()


class Spinner(QWidget):
    """A ring that goes round while Space looks through a drive, with how much it found so far inside."""

    def __init__(self, theme):
        super().__init__()
        self.theme = theme
        self.angle = 0
        self.text = ""
        self.sub = ""
        self.fraction: float | None = None   # how far it is, when that's known (a whole drive: its used space)
        self.shown = 0.0                     # (the arc drawn, catching up with fraction smoothly)
        self.setFixedSize(150, 150)
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._turn)

    def set_text(self, text: str, sub: str = ""):
        self.text, self.sub = text, sub
        self.update()

    def set_fraction(self, fraction: float | None):
        if fraction is None or self.fraction is None or fraction < self.fraction:
            self.shown = fraction or 0.0
        self.fraction = fraction
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()  # (nothing goes round while no one sees it)

    def _turn(self):
        self.angle = (self.angle + 5) % 360
        if self.fraction is not None:
            self.shown += (self.fraction - self.shown) * 0.12
        self.update()

    def paintEvent(self, e):
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        p.setPen(Qt.NoPen)
        p.setBrush(mix(t.tokens.surface, t.accent, 0.07 if t.dark else 0.05))
        p.drawEllipse(r)
        _ring(p, r, None, t.accent, mix(t.tokens.surface, t.text, 0.08), 7)
        if self.fraction is not None and self.shown > 0.005:   # how far: an arc from the top that fills up
            _ring(p, r, self.shown, t.accent, mix(t.tokens.surface, t.text, 0.08), 7)
        else:
            p.setPen(QPen(t.accent, 7, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(r, -self.angle * 16, 100 * 16)
        big = QFont(self.font())
        big.setPointSizeF(self.font().pointSizeF() + 5)
        big.setWeight(QFont.Weight.DemiBold)
        p.setFont(big)
        p.setPen(t.text)
        fm = QFontMetrics(big)
        p.drawText(QRectF(r.left(), r.center().y() - fm.height() + 4, r.width(), fm.height()), Qt.AlignCenter,
                   fm.elidedText(self.text, Qt.ElideRight, int(r.width() - 24)))
        p.setFont(self.font())
        p.setPen(t.muted)
        p.drawText(QRectF(r.left() + 14, r.center().y() + 6, r.width() - 28, self.fontMetrics().height()), Qt.AlignCenter,
                   self.fontMetrics().elidedText(self.sub, Qt.ElideRight, int(r.width() - 28)))
        p.end()


# ----------------------------------------------------------------------------- the drives

class DriveCard(QPushButton):
    """A drive to pick: a ring for how full it is (amber, then red, as it fills), its name and what's
    free. With no drive, it's the "Look at a folder" card."""

    def __init__(self, theme, drive: space.Drive | None = None, title: str = "", line: str = "",
                 seen: float | None = None):
        super().__init__()
        self.theme, self.drive = theme, drive
        self.seen = ""
        if drive is not None:
            self.title = _drive_title(drive)
            self.line = tr("{free} free of {total}", free=human_size(drive.free), total=human_size(drive.total))
            if seen is not None:  # its map is kept: opening it again is instant
                self.seen = tr("mapped {when}", when=time_ago(seen))
            self.fill = drive.used / drive.total if drive.total else 0.0
        else:
            self.title, self.line, self.fill = title, line, None
        self.setAccessibleName(self.title)
        self.setToolTip("\n".join(x for x in (self.title, self.line, self.seen) if x))
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(98)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_Hover)
        self.setFocusPolicy(Qt.StrongFocus)

    def sizeHint(self):
        return QSize(280, self.minimumHeight())

    def paintEvent(self, e):
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rtl = self.layoutDirection() == Qt.RightToLeft
        hover = self.underMouse()
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.drive is None:  # "Look at a folder": a quieter, dashed card
            p.setPen(QPen(t.accent if hover else t.line_strong or t.border, 1, Qt.DashLine))
            p.setBrush(t.hover if hover else Qt.NoBrush)
        else:
            p.setPen(QPen(t.accent if self.hasFocus() else (t.line_strong if hover else t.border) or t.border, 1))
            p.setBrush(t.hover if hover else t.panel)
            if self.isDown():
                p.setBrush(mix(t.panel, t.text, 0.08))
        p.drawRoundedRect(r, 14, 14)
        pad = 18
        size = 58.0
        ring = QRectF(r.right() - pad - size if rtl else r.left() + pad, r.center().y() - size / 2, size, size)
        track = mix(t.panel, t.text, 0.1 if t.dark else 0.08)
        if self.fill is None:
            p.setPen(Qt.NoPen)
            p.setBrush(mix(t.panel, t.text, 0.08))
            p.drawEllipse(ring.adjusted(3, 3, -3, -3))
            icons.paint(p, ring.adjusted(17, 17, -17, -17), "folder_search", t.text)
        else:
            color = _fill_color(t, self.fill)
            _ring(p, ring.adjusted(3, 3, -3, -3), self.fill, color, track, 6)
            pct = QFont(self.font())
            pct.setWeight(QFont.Weight.DemiBold)
            pct.setPointSizeF(self.font().pointSizeF() + 0.5)
            p.setFont(pct)
            p.setPen(t.text)
            p.drawText(ring, Qt.AlignCenter, ltr(f"{round(self.fill * 100)}%"))
        chevron = 16.0
        x0 = ring.right() + 16 if not rtl else r.left() + pad + chevron + 8
        x1 = r.right() - pad - chevron - 8 if not rtl else ring.left() - 16
        side = (Qt.AlignRight if rtl else Qt.AlignLeft) | Qt.AlignAbsolute
        title_font = QFont(self.font())
        title_font.setPointSizeF(self.font().pointSizeF() + 1.5)
        title_font.setWeight(QFont.Weight.DemiBold)
        fm, rfm = QFontMetrics(title_font), QFontMetrics(self.font())
        lines = 2 + (1 if self.seen else 0) + (1 if self.fill is not None and self.fill >= 0.9 and not self.seen else 0)
        block = fm.height() + (lines - 1) * (rfm.height() + 2)
        y = r.center().y() - block / 2
        p.setFont(title_font)
        p.setPen(t.text)
        p.drawText(QRectF(x0, y, x1 - x0, fm.height()), side | Qt.AlignVCenter,
                   fm.elidedText(self.title, Qt.ElideRight, int(x1 - x0)))
        y += fm.height() + 2
        p.setFont(self.font())
        p.setPen(t.muted)
        p.drawText(QRectF(x0, y, x1 - x0, rfm.height()), side | Qt.AlignVCenter,
                   rfm.elidedText(self.line, Qt.ElideRight, int(x1 - x0)))
        y += rfm.height() + 2
        if self.fill is not None and self.fill >= 0.9 and not self.seen:
            p.setPen(_fill_color(t, self.fill))
            p.drawText(QRectF(x0, y, x1 - x0, rfm.height()), side | Qt.AlignVCenter,
                       rfm.elidedText(tr("Almost full"), Qt.ElideRight, int(x1 - x0)))
        elif self.seen:
            p.setPen(t.tokens.subtle)
            p.drawText(QRectF(x0, y, x1 - x0, rfm.height()), side | Qt.AlignVCenter,
                       rfm.elidedText(self.seen, Qt.ElideRight, int(x1 - x0)))
        arrow = QRectF(r.left() + pad if rtl else r.right() - pad - chevron, r.center().y() - chevron / 2, chevron, chevron)
        icons.paint(p, arrow, "chevron_left" if rtl else "chevron_right", t.accent if hover else t.tokens.faint)
        p.end()


def _drive_title(drive: space.Drive) -> str:
    """"Windows (C:)", "USB drive (E:)"."""
    label = drive.label or (tr("USB drive") if drive.removable else tr("Local disk"))
    return ltr(f"{label} ({drive.path.rstrip(chr(92))})")


def _confirm(parent, title: str, text: str, yes: str) -> bool:
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Question)
    box.setWindowTitle(title)
    box.setText(text)
    ok = box.addButton(yes, QMessageBox.DestructiveRole)
    box.addButton(tr("Cancel"), QMessageBox.RejectRole)
    sheet.run(box)
    return box.clickedButton() is ok


# ----------------------------------------------------------------------------- the page

class SpacePage(QWidget):
    def __init__(self, controller: "Controller", header):
        super().__init__()
        self.c = controller
        self.scan: space.Scan | None = None
        self.here: space.Folder | None = None
        self.cancel = threading.Event()
        # the running job's stop, set when the page goes (tool switched off, window made again): a whole
        # drive's look or the duplicates' reading would otherwise go on to the end for nothing
        self._live = [self.cancel]
        self.destroyed.connect(lambda *_a, live=self._live: live[0].set())
        # Windows telling each kept map what changes on its disk: stopped with the map, or with the page
        self._watches: list = []
        self.destroyed.connect(lambda *_a, w=self._watches: [x.stop() for x in w])
        self._live_job = None     # (reading changed folders again, or making the map again quietly)
        self._quiet_at: dict[str, float] = {}
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(LIVE_EVERY)
        self._live_timer.timeout.connect(self._live_tick)
        self.found = None         # (the search, its results biggest first, how many matched in all)
        self._find_job = None
        self._find_again = False
        self._mode_before_find = "here"
        self._recycling = None    # (the Recycle Bin job of the map, kept while it runs)
        self._saving = None       # (the job writing the map to a spreadsheet, kept while it runs)
        self.job = None
        self.junk: list[space.Junk] = []
        self.dupes: list = []
        # the maps already made, newest last: key -> [scan, the folder open in it, when it was made]
        self.kept: OrderedDict[str, list] = OrderedDict()
        self._forget_timer = QTimer(self)
        self._forget_timer.setSingleShot(True)
        self._forget_timer.timeout.connect(self._forget_old_maps)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(12)
        lay.addLayout(header)
        # the tool's banner steps aside while a map is open (the map needs the room)
        self.banner = header.itemAt(0).widget() if header.count() else None
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        strip = QFrame()
        strip.setObjectName("useBar")  # (the same bar as Rakiza Core Files' uses)
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(4, 4, 4, 4)
        sl.setSpacing(2)
        self.section_buttons = QButtonGroup(self)
        for key, text in SECTIONS:
            b = QPushButton(" " + tr(text))  # (a little room after the icon)
            b.setObjectName("useTab")
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(key == "map")
            b.setIconSize(QSize(16, 16))
            b.clicked.connect(lambda _=False, k=key: self.show_section(k))
            self.section_buttons.addButton(b)
            sl.addWidget(b)
        tabs.addWidget(strip, 1)
        lay.addLayout(tabs)
        self.sections = QStackedWidget()
        self.sections.addWidget(self._map_section())
        self.sections.addWidget(self._clean_section())
        self.sections.addWidget(self._dupes_section())
        lay.addWidget(self.sections, 1)
        self.section = "map"
        self._paint_backs()

    def _new_cancel(self) -> threading.Event:
        self.cancel = self._live[0] = threading.Event()
        return self.cancel

    def _junk_if_waiting(self):
        """Clean up was opened while another job ran: what can go is looked for now."""
        if self.section == "clean" and not self.junk and self.job is None:
            self.find_junk()

    def show_section(self, key: str):
        self.section = key
        self.sections.setCurrentIndex([k for k, _ in SECTIONS].index(key))
        for b, (k, _t) in zip(self.section_buttons.buttons(), SECTIONS):
            b.setChecked(k == key)
        self._show_banner()
        if key == "clean" and not self.junk and self.job is None:
            self.find_junk()

    def _show_banner(self):
        if self.banner is not None:
            self.banner.setVisible(self.section != "map" or self.drives_box.isVisible())

    def refresh(self):
        if self.scan is None and self.job is None:
            self._fill_drives()

    def showEvent(self, e):
        super().showEvent(e)
        if self.scan is not None:
            self._forget_timer.stop()
        elif self.kept:  # (the drives are showing: the maps go as they did before it was left)
            self._forget_timer.start(FORGET_AFTER * 1000)

    def hideEvent(self, e):
        super().hideEvent(e)
        if self.kept:  # (another page, or the window closed: the maps aren't kept for long)
            self._forget_timer.start(FORGET_HIDDEN_AFTER * 1000)

    # ---- the disk map

    def _map_section(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        # the drives (to begin with)
        self.drives_box = QWidget()
        dl = QVBoxLayout(self.drives_box)
        dl.setContentsMargins(0, 2, 0, 0)
        dl.setSpacing(10)
        dl.addWidget(_label(tr("Pick a drive to see what's filling it."), "muted"))
        cards = QWidget()  # (scrolls when there are more drives than fit, or the window is small)
        cards.setObjectName("scrollContent")
        cl = QVBoxLayout(cards)
        cl.setContentsMargins(0, 0, 0, 0)
        self.drive_rows = QGridLayout()
        self.drive_rows.setHorizontalSpacing(12)
        self.drive_rows.setVerticalSpacing(12)
        self.drive_rows.setColumnStretch(0, 1)
        self.drive_rows.setColumnStretch(1, 1)
        cl.addLayout(self.drive_rows)
        cl.addStretch()
        dl.addWidget(_scroller(cards), 1)
        # the fast look: the drive's own table of files, read by an administrator copy (Windows asks each time)
        self.fast_look = QCheckBox(tr("Fast look at whole drives (Windows asks for permission)"))
        self.fast_look.setToolTip(tr("Reads the drive's own list of every file at once, many times faster on a big "
                                     "drive. Only reads: nothing on the drive is changed. If you say no, Rakiza Core "
                                     "looks the usual way."))
        self.fast_look.setChecked(bool(self.c.settings.space_fast_look))
        self.fast_look.toggled.connect(self._fast_look_changed)
        dl.addWidget(self.fast_look)
        # each map kept on the disk: opening the drive again shows it at once, then it's brought up to date
        self.keep_maps = QCheckBox(tr("Open drives at once with the map from last time"))
        self.keep_maps.setToolTip(tr("Rakiza Core keeps each map on this PC (only the names and sizes of files, in "
                                     "your own user folder). Opening the drive again shows it at once, and it's "
                                     "brought up to date while you look."))
        self.keep_maps.setChecked(bool(self.c.settings.space_keep_maps))
        self.keep_maps.toggled.connect(self._keep_maps_changed)
        dl.addWidget(self.keep_maps)
        lay.addWidget(self.drives_box, 1)
        # looking (with Stop): a ring that goes round, with what it found so far
        self.busy_box = QWidget()
        bl = QVBoxLayout(self.busy_box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(self._back_button())
        top.addStretch()
        bl.addLayout(top)
        bl.addStretch(2)
        self.spinner = Spinner(self.c.theme)
        bl.addWidget(self.spinner, 0, Qt.AlignHCenter)
        bl.addSpacing(6)
        self.busy_title = _label("", "h2")
        self.busy_title.setAlignment(Qt.AlignCenter)
        bl.addWidget(self.busy_title)
        self.busy_eta = _label("", None)
        self.busy_eta.setAlignment(Qt.AlignCenter)
        bl.addWidget(self.busy_eta)
        self.busy_line = ElidedLabel()
        self.busy_line.setObjectName("muted")
        self.busy_line.setAlignment(Qt.AlignCenter)
        bl.addWidget(self.busy_line)
        bl.addSpacing(6)
        stop = _button(tr("Stop"), None, self._stop)
        stop.setMinimumWidth(120)
        bl.addWidget(stop, 0, Qt.AlignHCenter)
        bl.addStretch(3)
        lay.addWidget(self.busy_box, 1)
        self.busy_box.hide()
        # the map
        self.map_box = QWidget()
        ml = QVBoxLayout(self.map_box)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(8)
        nav = QHBoxLayout()
        nav.setSpacing(6)
        self.back_btn = self._back_button()
        self.where = Crumbs(self.c.theme)
        self.where.picked.connect(self.open_folder)
        # (icons only, with their names on the mouse: the path beside them needs the room)
        self.again_btn = _button("", "ghost", self._rescan)
        self.again_btn.setToolTip(tr("Look again") + "\n" + tr("Look through it again, to see what changed since"))
        self.again_btn.setAccessibleName(tr("Look again"))
        self.drives_btn = _button("", "ghost", self._back_to_drives)
        self.drives_btn.setToolTip(tr("Other drives"))
        self.drives_btn.setAccessibleName(tr("Other drives"))
        self.save_btn = _button("", "ghost", self._save_list)
        self.save_btn.setToolTip(tr("Save the map as a spreadsheet: every folder of 1 MB or more, and its biggest files"))
        self.save_btn.setAccessibleName(tr("Save the list…"))
        self._icon_buttons = [(self.again_btn, "arrow_clockwise"), (self.drives_btn, "hard_drive"),
                              (self.save_btn, "arrow_download")]
        self.find_box = QLineEdit()
        self.find_box.setPlaceholderText(tr("Find a file by name"))
        self.find_box.setAccessibleName(tr("Find a file by name"))
        self.find_box.setToolTip(tr("Every file of the map, not only the biggest. Use * and ? for any letters: *.iso"))
        self.find_box.setClearButtonEnabled(True)
        self.find_box.setFixedWidth(210)  # (the path beside it gets the rest: it was squeezed down to "… › …")
        self._find_timer = QTimer(self)
        self._find_timer.setSingleShot(True)
        self._find_timer.setInterval(FIND_WAIT)
        self._find_timer.timeout.connect(self._find)
        self.find_box.textChanged.connect(lambda _t: self._find_timer.start())
        self.find_box.returnPressed.connect(self._find)
        QShortcut(QKeySequence.StandardKey.Find, w, self._focus_find, context=Qt.WidgetWithChildrenShortcut)
        nav.addWidget(self.back_btn)
        nav.addWidget(self.where, 1)
        nav.addWidget(self.find_box)
        nav.addWidget(self.save_btn)
        nav.addWidget(self.again_btn)
        nav.addWidget(self.drives_btn)
        ml.addLayout(nav)
        self.summary = _label("", "muted", wrap=True)
        self.summary.setTextFormat(Qt.RichText)
        self.summary.linkActivated.connect(self._summary_link)
        line = QHBoxLayout()
        line.setSpacing(10)
        line.addWidget(self.summary, 1)
        self.live_badge = _label("", "muted")
        self.live_badge.setTextFormat(Qt.RichText)
        self._live_tip = tr("Windows tells Rakiza Core what changes on the disk, and the map follows it as it "
                            "happens: no need to look again")
        self.live_badge.setToolTip(self._live_tip)
        self.live_badge.hide()
        line.addWidget(self.live_badge, 0, Qt.AlignRight | Qt.AlignTop)
        ml.addLayout(line)
        body = QSplitter(Qt.Horizontal)  # (drag the line between them to give the list more room)
        body.setChildrenCollapsible(False)
        body.setHandleWidth(12)
        self.body = body
        self.treemap = Treemap(self.c.theme)
        self.treemap.opened.connect(self.open_folder)
        self.treemap.menu.connect(lambda what, pos: self._menu(what[0], what[1], pos))
        self.treemap.picked.connect(self._map_picked)
        body.addWidget(self.treemap)
        side = QVBoxLayout()
        side.setSpacing(8)
        self.list_mode = "here"
        self.big_kind = ""             # the biggest files of one kind only ("video"…), from the kinds below
        self.big_type: str | None = None  # …or of one file type only (".iso"), from "File types"
        self.modes = ["here", "big", "types", "old", "grew"]
        self.mode_box = Dropdown()
        self.mode_box.setAccessibleName(tr("Show"))
        self.mode_box.currentIndexChanged.connect(self._mode_picked)
        side.addWidget(self.mode_box)
        self.items = SideList()
        self.items.setObjectName("history")
        self.items.setHeaderLabels([tr("Name"), tr("Size"), "%", tr("Files"), tr("Changed")])
        for col in range(1, len(COLUMNS)):
            self.items.headerItem().setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
        self.items.headerItem().setToolTip(2, tr("Share of the folder it's in"))
        self.items.setRootIsDecorated(False)
        self.items.setUniformRowHeights(True)
        self.items.setExpandsOnDoubleClick(False)  # (a double-click opens it on the map; the arrow opens it here)
        self.items.setItemDelegateForColumn(0, ShareDelegate(self.c.theme, self.items))
        self.items.setStyleSheet("QTreeView::item { padding: 6px 2px 9px 2px; }")  # (room for the bars)
        head = self.items.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, len(COLUMNS)):
            head.setSectionResizeMode(col, QHeaderView.Fixed)   # (_fit_columns sizes them: content and sort mark)
        head.setSortIndicatorShown(False)  # (the mark is an arrow in the column's name: right-aligned names hid it)
        head.setSortIndicator(1, Qt.DescendingOrder)
        head.sortIndicatorChanged.connect(lambda *_: (self._mark_sort(), self._fit_columns()))
        self.items.setContextMenuPolicy(Qt.CustomContextMenu)
        self.items.customContextMenuRequested.connect(self._list_menu)
        self.items.itemActivated.connect(self._list_open)          # (a double-click, or Enter)
        self.items.itemExpanded.connect(self._list_expanded)
        self.items.currentItemChanged.connect(self._list_picked)
        self.items.widened.connect(self._fit_columns)
        self.items.too_deep.connect(self._list_too_deep)
        self.items.setMinimumWidth(240)  # (names stay readable next to the map)
        side.addWidget(self.items, 1)
        holder = QWidget()
        holder.setLayout(side)
        side.setContentsMargins(0, 0, 0, 0)
        body.addWidget(holder)
        body.setStretchFactor(0, 3)
        body.setStretchFactor(1, 2)
        ml.addWidget(body, 1)
        # keys on the map: Backspace goes up, Delete sends what's picked to the Recycle Bin (asking first)
        QShortcut(QKeySequence(Qt.Key_Backspace), self.map_box, self._up, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence(Qt.Key_Delete), self.map_box, self._remove_picked,
                  context=Qt.WidgetWithChildrenShortcut)
        ml.addSpacing(2)
        self.kinds_bar = KindsBar(self.c.theme)
        self.kinds_bar.picked.connect(self._show_kind)
        ml.addWidget(self.kinds_bar)
        self.kinds_holder = QWidget()
        self.kinds_row = FlowLayout(self.kinds_holder, 6)
        self.kind_chips: list[KindChip] = []
        ml.addWidget(self.kinds_holder)
        lay.addWidget(self.map_box, 1)
        self.map_box.hide()
        self._fill_modes()
        self._fill_drives()
        return w

    def _fill_drives(self):
        _clear_layout(self.drive_rows)
        cards = []
        self.drives = space.drives()
        for d in self.drives:
            kept = self.kept.get(_key(Path(d.path)))
            seen = kept[2] if kept else None
            if seen is None and self.c.settings.space_keep_maps:  # (its map is on the disk: it opens at once too)
                try:
                    seen = space.map_file(Path(d.path)).stat().st_mtime
                except OSError:
                    pass
            card = DriveCard(self.c.theme, d, seen=seen)
            card.setObjectName("driveCard")
            card.clicked.connect(lambda _=False, p=d.path: self.start_scan(Path(p)))
            cards.append(card)
        folder = DriveCard(self.c.theme, None, tr("Look at a folder…"), tr("Any folder, on any drive"))
        folder.clicked.connect(self._pick_folder)
        for i, card in enumerate(cards + [folder]):
            self.drive_rows.addWidget(card, i // 2, i % 2)
        self.drive_cards = cards + [folder]

    def _back_button(self) -> QPushButton:
        """← : back to the drives (or up a folder), like Esc."""
        b = QPushButton()
        b.setObjectName("iconButton")
        b.setCursor(Qt.PointingHandCursor)
        b.setFixedSize(34, 34)
        b.setToolTip(tr("Back (Esc)"))
        b.setAccessibleName(tr("Back"))
        b.clicked.connect(self.go_back)
        self._backs = getattr(self, "_backs", [])
        self._backs.append(b)
        return b

    def _paint_backs(self):
        t = self.c.theme
        rtl = self.layoutDirection() == Qt.RightToLeft or QApplication.layoutDirection() == Qt.RightToLeft
        for b in getattr(self, "_backs", []):
            b.setIcon(icons.icon("arrow_right" if rtl else "arrow_left", t.text))
        for b, name in getattr(self, "_icon_buttons", []):
            b.setIcon(icons.icon(name, t.text, disabled=t.muted))
        for b, (key, _t) in zip(self.section_buttons.buttons() if hasattr(self, "section_buttons") else [], SECTIONS):
            b.setIcon(icons.icon(SECTION_ICONS[key], t.muted))

    def _fast_look_changed(self, on: bool):
        self.c.settings.space_fast_look = bool(on)
        self.c.settings.save()

    def _keep_maps_changed(self, on: bool):
        self.c.settings.space_keep_maps = bool(on)
        self.c.settings.save()
        if not on:  # (the maps kept on the disk go too)
            threading.Thread(target=space.forget_saved_maps, daemon=True, name="corefold-space-forget").start()

    def _keep_on_disk(self, frozen):
        """Writes a map to the disk for next time, on a thread of its own (frozen: what space.freeze took)."""
        if frozen is None or not self.c.settings.space_keep_maps:
            return

        def write():
            try:
                space.save_map(None, frozen=frozen)
            except Exception:
                log.warning("couldn't keep the map for next time", exc_info=True)
        threading.Thread(target=write, daemon=True, name="corefold-space-keep").start()

    def _pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Look at a folder"), str(Path.home()))
        if folder:
            self.start_scan(Path(folder))

    def start_scan(self, root: Path, again: bool = False):
        if self.job is not None:
            return
        kept = None if again else self.kept.get(_key(root))
        if kept is not None:  # already looked through: its map, right away
            self.kept.move_to_end(_key(root))
            self.root = root
            self._show_map(kept[0], kept[1])
            return
        if not again and self.c.settings.space_keep_maps:
            saved = space.map_file(root)
            if saved.is_file():  # looked through before: that map at once, brought up to date in the background
                self._open_saved(root, saved)
                return
        self._new_cancel()
        self.root = root
        self.drives_box.hide()
        self.map_box.hide()
        self.busy_box.show()
        self._show_banner()
        self.busy_title.setText(tr("Looking through {name}…", name=ltr(str(root))))
        self.busy_line.set_full(tr("This takes a moment on a big drive."))
        self.spinner.set_text("", "")
        self.spinner.set_fraction(None)
        self.busy_eta.setText("")
        self._expect = space.expected_size(root)   # (how far along it is: a ring that fills, and the time left)
        self._scan_started = time.monotonic()
        cancel = self.cancel
        # (Windows starts telling what changes right away: what changes while it looks is caught up after)
        self._new_watch = space.Watch(root)
        if not self._new_watch.start():
            self._new_watch = None
        else:
            self._watches.append(self._new_watch)
        fast = bool(self.c.settings.space_fast_look) and mftscan.is_ntfs(root)
        if fast:
            self.busy_line.set_full(tr("Reading the drive's list of files. Windows asks for permission first."))

        keep = bool(self.c.settings.space_keep_maps)

        def work(progress):
            # (numpy, which the look uses, is read in first: its hundreds of objects made while the map's folders
            # are, in between them, would keep Python's memory in pieces after the map is let go)
            import numpy  # noqa: F401
            made = time.time()
            result = mftscan.fast_scan(root, cancel) if fast else None
            if result is None and not cancel.is_set():  # (said no, or it didn't work: the usual way)
                result = spacehelp.scan(root, cancel, lambda *a: progress(a))
            elif result is None:
                result = space.Scan(space.Folder(str(root)), cancelled=True)
            result.made = made
            space.remember(result)
            if keep and not result.cancelled:  # (kept on the disk once it shows: see _scanned)
                result.to_keep = space.freeze(result)
            return result
        self.job = _work(work, self._scan_progress, self._scanned)

    def _open_saved(self, root: Path, file: Path):
        """The map kept from the last look at root, read back (well under a second for millions of files) and
        shown; then the drive is looked through again quietly, by helper processes, and the fresh map takes its
        place, at the same folder. Windows tells what changes from now on, as for any map."""
        self._new_cancel()
        self.root = root
        self.drives_box.hide()
        self.map_box.hide()
        self.busy_box.show()
        self._show_banner()
        self.busy_title.setText(tr("Opening {name}…", name=ltr(str(root))))
        self.busy_line.set_full(tr("The map from last time, brought up to date while you look."))
        self.spinner.set_text("", "")
        self.spinner.set_fraction(None)
        self.busy_eta.setText("")
        self._new_watch = space.Watch(root)
        if not self._new_watch.start():
            self._new_watch = None
        else:
            self._watches.append(self._new_watch)

        def work(_progress):
            import numpy  # noqa: F401  (as for a look: see start_scan)
            result = space.load_map(file)
            if result is None or os.path.normcase(str(result.root.path)) != os.path.normcase(str(space.Folder(
                    str(root)).path)):
                return None
            result.slow_disk = spacehelp.spins(root) or spacehelp.running_on_battery()
            return result

        def done(result):
            if not _alive(self):
                return
            if isinstance(result, space.Scan):
                result.stale = True
                self._scanned(result)
                if self.kept.get(_key(root), [None])[0] is result:
                    watching = result.watch is not None and result.watch.alive
                    slow = bool(getattr(result, "slow_disk", False))
                    if again_on_open(getattr(result, "made", 0), watching, slow, slow):
                        self._make_again_quietly(result, now=True)
                    else:  # (new enough, and followed from here on: no look of the whole drive this time)
                        log.info("space: the map from last time is new enough, not looked through again")
                        result.stale = False
                        result.kept_from = getattr(result, "made", 0) or time.time()
                        self._show_live()
                return
            if isinstance(result, Exception):
                log.warning("couldn't open the map kept from last time", exc_info=result)
            self.job = None  # (it can't be read: looked through the usual way)
            watch, self._new_watch = getattr(self, "_new_watch", None), None
            self._unwatch(watch)
            self.busy_box.hide()
            self.start_scan(root, again=True)
        self.job = _work(work, lambda _p: None, done)

    def look_at(self, root: Path):
        """From Explorer's right-click ("See what fills this"): the map of that folder or drive, whatever Space
        was showing (a look already running carries on: this one waits for nothing and isn't started)."""
        if self.job is not None:
            self.c.tell(tr("Space is already looking through a drive"), tr("Try again when it's done."))
            return
        self.show_section("map")
        self.start_scan(root)

    def _scan_progress(self, args):
        if not _alive(self):
            return
        files, size, folder = args if isinstance(args, tuple) else (0, 0, "")
        expect = getattr(self, "_expect", 0)
        if expect > 0:
            done = min(0.99, size / expect)
            self.spinner.set_fraction(done)
            self.spinner.set_text(ltr(f"{done * 100:.0f}%"), human_size(size))
            spent = time.monotonic() - getattr(self, "_scan_started", time.monotonic())
            line = tr("{count} files", count=f"{files:,}")
            if done >= 0.05 and spent >= 3:
                left = spent * (1 - done) / done
                line += "  ·  " + (tr("Less than a minute left") if left < 60 else
                                   tr("About {count} min left", count=round(left / 60)))
            self.busy_eta.setText(line)
        else:
            self.spinner.set_text(human_size(size), tr("{count} files", count=f"{files:,}"))
        self.busy_line.set_full(str(folder))

    def _stop(self):
        self.cancel.set()

    def _scanned(self, result):
        if not _alive(self):
            return
        self.job = None
        watch, self._new_watch = getattr(self, "_new_watch", None), None
        if watch is not None:
            if isinstance(result, space.Scan) and not result.cancelled:
                result.watch = watch
            else:  # (a look stopped before the end can't be kept up to date: it's missing folders)
                self._unwatch(watch)
        self._junk_if_waiting()
        self.busy_box.hide()
        if getattr(self, "_leaving", False):
            self._leaving = False
            self._back_to_drives()
            return
        if isinstance(result, Exception) or result is None:
            log.error("looking through %s failed", self.root, exc_info=result if isinstance(result, Exception) else None)
            self.c.tell(tr("Couldn't look through it"), ltr(str(self.root)))
            self._back_to_drives()
            return
        if result.cancelled and result.root.size == 0:
            self._back_to_drives()
            return
        log.info("space map made: %s files, %s folders", f"{result.files:,}", f"{result.folders:,}")
        self._drop_map(_key(self.root))
        self.kept[_key(self.root)] = [result, result.root, result.made if result.stale and result.made else time.time()]
        self.kept.move_to_end(_key(self.root))
        while len(self.kept) > KEEP_MAPS:
            self._drop_map(next(iter(self.kept)))
        self._show_map(result, result.root)
        frozen, result.to_keep = result.to_keep, None
        self._keep_on_disk(frozen)

    def _unwatch(self, watch):
        if watch is None:
            return
        watch.stop()
        if watch in self._watches:
            self._watches.remove(watch)

    def _drop_map(self, key: str):
        """Lets go of a kept map (and stops following its disk)."""
        kept = self.kept.pop(key, None)
        if kept is not None:
            self._unwatch(kept[0].watch)
            kept[0].watch = None

    def _show_map(self, result: space.Scan, folder: space.Folder):
        self.scan = result
        self.drives_box.hide()
        self.busy_box.hide()
        self.map_box.show()
        self._show_banner()
        self._forget_timer.stop()
        if self.list_mode == "grew" and not result.since:
            self.list_mode = "here"
        self.found = None
        if self.list_mode == "found":
            self.list_mode = self._mode_before_find
        self.find_box.blockSignals(True)
        self.find_box.clear()
        self.find_box.blockSignals(False)
        self._fill_modes()
        self._show_live()
        self._live_timer.start()
        if not getattr(self, "_split_done", False):   # (the map three fifths, the list two, to begin with)
            QTimer.singleShot(0, self._first_split)
        QTimer.singleShot(0, self._live_tick)  # (what changed while it wasn't showing, right away)
        root = _key(result.root.path)
        self.where.root_title = next((_drive_title(d) for d in self.drives if _key(Path(d.path)) == root), "")
        self.open_folder(folder)
        self.kinds_bar.set_kinds(result.kinds)
        self._fill_kinds()

    def _first_split(self):
        total = sum(self.body.sizes())
        if total > 400 and not getattr(self, "_split_done", False):
            self._split_done = True
            self.body.setSizes([round(total * 0.6), total - round(total * 0.6)])

    # ---- following the disk as it changes

    def _show_live(self):
        s = self.scan
        stale = s is not None and s.stale
        on = s is not None and s.watch is not None and s.watch.alive
        if stale:  # (the map from last time, while the drive is looked through again)
            dot = self.c.theme.muted.name()
            self.live_badge.setText(f"<span style='color:{dot}'>●</span>&nbsp;{html.escape(tr('Updating…'))}")
            self.live_badge.setToolTip(tr("This is the map from last time ({when}). Rakiza Core is looking through "
                                          "the drive again and the map follows when it's done: you can use it "
                                          "meanwhile.", when=time_ago(getattr(s, "made", 0) or time.time())))
        elif on:
            dot = self.c.theme.accent.name()
            self.live_badge.setText(f"<span style='color:{dot}'>●</span>&nbsp;{html.escape(tr('Live'))}")
            tip = self._live_tip
            if getattr(s, "kept_from", 0):
                tip += "\n\n" + tr("This map is from {when}. What changed while Rakiza Core was closed isn't in it: "
                                    "Look again makes a fresh one.", when=time_ago(s.kept_from))
            self.live_badge.setToolTip(tip)
        else:
            self.live_badge.clear()
        self.live_badge.setVisible(on or stale)

    def _live_tick(self):
        """Reads again the folders Windows said changed (a few hundred at most each time), on a helper
        thread, and brings the map up to date. Waits while the map isn't showing (Windows keeps noting)."""
        s = self.scan
        if s is None or s.watch is None or self._live_job is not None or self.job is not None:
            return
        if not self.map_box.isVisible() or self.window().isMinimized():
            return
        if not s.watch.alive:
            self._show_live()
            return
        changed, lost = s.watch.take()
        if lost:
            self._make_again_quietly(s)
            return
        if not changed:
            return
        folders: dict[str, space.Folder] = {}
        jobs = []
        later = []
        for inside in sorted(changed, key=len):  # (the folders nearer the top first)
            if len(jobs) >= LIVE_BATCH:
                later.append(inside)
                continue
            f = space.folder_at(s, inside)
            p = str(f.path)
            if p not in folders:
                folders[p] = f
                jobs.append((p, {c.name for c in f.children}))
        if later:
            s.watch.note(later)
        cancel = self.cancel

        def done(read):
            self._live_job = None
            if not _alive(self) or isinstance(read, Exception) or not read:
                if isinstance(read, Exception):
                    log.warning("couldn't read changed folders again", exc_info=read)
                return
            if space.apply_changes(s, read, folders) and self.scan is s:
                self._map_changed()
        self._live_job = _work(lambda _p: space.read_again(jobs, cancel), lambda _: None, done,
                               name="corefold-space-live")

    def _make_again_quietly(self, s: space.Scan, now: bool = False):
        """The map is made again in the background, by helper processes below normal priority, while this one
        stays; then it takes its place, at the same folder. When Windows lost count of what changed (a great
        many files at once), and (now) for the map from last time, read back from the disk."""
        key = _key(s.root.path)
        if not now and time.time() - self._quiet_at.get(key, 0) < QUIET_AGAIN_AFTER:
            QTimer.singleShot(QUIET_AGAIN_AFTER * 1000, lambda: s.watch is not None and s.watch.note((), lost=True))
            return
        if self._live_job is not None:  # (folders being read again: after that)
            QTimer.singleShot(500, lambda: self._make_again_quietly(s, now))
            return
        self._quiet_at[key] = time.time()
        cancel = self.cancel
        keep = bool(self.c.settings.space_keep_maps)
        if s.watch is not None:
            s.watch.take()  # (what changed until now is in the fresh map: from here on, it's caught up after)

        stale = bool(s.stale)

        def again(_p):
            made = time.time()
            fresh = spacehelp.scan(s.root.path, cancel, low=True)
            fresh.made = made
            if stale and not fresh.cancelled:  # (what grew since the last look, as a look says)
                space.remember(fresh)
            if keep and not fresh.cancelled:
                fresh.to_keep = space.freeze(fresh)
            return fresh

        def done(fresh):
            self._live_job = None
            if not _alive(self) or not isinstance(fresh, space.Scan) or fresh.cancelled:
                if isinstance(fresh, Exception):
                    log.warning("couldn't make the map again", exc_info=fresh)
                if _alive(self) and s.stale and self.scan is s:
                    s.stale = False  # (it stays the map from last time: Look again makes a fresh one)
                    self._show_live()
                return
            frozen, fresh.to_keep = fresh.to_keep, None
            kept = self.kept.get(key)
            if kept is None or kept[0] is not s:  # (let go of meanwhile)
                return
            fresh.watch, s.watch = s.watch, None
            if not stale:
                fresh.grew, fresh.since = s.grew, s.since
            here = kept[1]
            try:
                inside = os.path.relpath(str(here.path), str(s.root.path)) if here is not s.root else ""
            except ValueError:
                inside = ""
            kept[0], kept[1], kept[2] = fresh, space.folder_at(fresh, "" if inside == "." else inside), time.time()
            if self.scan is s:
                self.scan = fresh
                self.here = kept[1]
                self._map_changed()
                self._show_live()
                self._summary()
            self._keep_on_disk(frozen)
        self._live_job = _work(again, lambda _: None, done, name="corefold-space-again")
        self._show_live()

    def _visible(self) -> tuple:
        """What the map and the list show, roughly (sizes as written): nothing to redraw when it's the same."""
        f = self.here
        if f is None or self.scan is None:
            return ()
        out = [self.list_mode, human_size(f.size), f.files]
        for size, name, sub in f.entries()[:120]:
            out.append((name, human_size(size)))
            if sub is not None and size * 50 >= f.size:
                out.extend((n, human_size(sz)) for sz, n, _ in sub.entries()[:24])
        s = self.scan
        if self.list_mode == "big":
            out.append(tuple(s.biggest[:60]) + tuple(s.biggest_kind.get(self.big_kind, [])[:60]))
        elif self.list_mode == "types":
            out.append(tuple(s.types.items())[:60])
        elif self.list_mode == "old":
            out.append(tuple(s.old[:60]))
        out.append(tuple(sorted((k, human_size(v)) for k, v in s.kinds.items())))
        return tuple(out)

    def _map_changed(self):
        """The disk changed under the map: what shows follows, without starting over (the folder open,
        the list's place and what's picked in it stay)."""
        s = self.scan
        if s is None:
            return
        here = self.here
        while here is not None and here is not s.root and not space.attached(s, here):
            here = here.parent  # (the folder open is gone: the nearest one still there)
        here = here or s.root
        if self.found is not None:
            self._find(rerun=True)
        seen = self._visible() if here is self.here else None
        self.here = here
        if seen is not None and seen == getattr(self, "_shown", None):
            return
        self.open_folder(here)
        self.kinds_bar.set_kinds(s.kinds)
        self._fill_kinds()

    # ---- finding files by name

    def _focus_find(self):
        if self.map_box.isVisible():
            self.find_box.setFocus(Qt.ShortcutFocusReason)
            self.find_box.selectAll()

    def _find(self, rerun: bool = False):
        """Looks for the name typed through every file of the map (on a helper thread: a drive has
        millions of names)."""
        self._find_timer.stop()
        s = self.scan
        query = " ".join(self.find_box.text().split())
        if s is None:
            return
        if not query:
            if self.found is not None:
                self.found = None
                self.treemap.set_mark(None, "")
                if self.list_mode == "found":
                    self.list_mode = self._mode_before_find
                self._fill_modes()
                self._fill_list()
            return
        if not rerun and self.found is not None and self.found[0] == query and self.found[3] is s:
            return
        if self._find_job is not None:
            self._find_again = True  # (one at a time: the last thing typed runs next)
            return
        cancel = self.cancel

        def done(answer):
            self._find_job = None
            if not _alive(self):
                return
            if self._find_again:
                self._find_again = False
                self._find(rerun=True)
                return
            if isinstance(answer, Exception) or self.scan is not s:
                return
            if " ".join(self.find_box.text().split()) != query:
                return
            rows, total = answer
            self.found = (query, rows, total, s)
            if self.list_mode != "found":
                self._mode_before_find = self.list_mode
                self.list_mode = "found"
            self._fill_modes()
            self._fill_list()
        self._find_job = _work(lambda _p: space.find(s, query, cancel=cancel), lambda _: None, done,
                               name="corefold-space-find")

    def _show_found(self, path: Path, folder):
        """A search result on the map: its folder opens, with the file ringed."""
        if folder is not None:
            self.open_folder(folder)
            return
        s = self.scan
        if s is None:
            return
        try:
            inside = os.path.relpath(str(path.parent), str(s.root.path))
        except ValueError:
            return
        holder = space.folder_at(s, "" if inside == "." else inside)
        if os.path.normcase(str(holder.path)) != os.path.normcase(str(path.parent)):
            return
        self.open_folder(holder)
        self.treemap.set_mark(holder, path.name)

    def _fill_kinds(self):
        """The kinds of file under the map, biggest first (the very small ones left out)."""
        for chip in self.kind_chips:
            self.kinds_row.removeWidget(chip)
            chip.hide()
            chip.deleteLater()
        self.kind_chips = []
        result = self.scan
        if result is None:
            return
        total = sum(result.kinds.values()) or 1
        for k, v in sorted(result.kinds.items(), key=lambda kv: -kv[1]):
            if v <= total * 0.005:
                continue
            chip = KindChip(self.c.theme, k, v)
            chip.clicked.connect(lambda _=False, kind=k: self._show_kind(kind))
            self.kinds_row.addWidget(chip)
            self.kind_chips.append(chip)
        self._mark_kind()

    def _mark_kind(self):
        """The kind picked (if any): its chip stands out, and on the map the other files step back."""
        kind = self.big_kind if self.list_mode == "big" else ""
        for chip in self.kind_chips:
            chip.setChecked(chip.kind == kind)
        self.kinds_bar.focus = kind
        self.treemap.set_focus_kind(kind)
        self.kinds_bar.update()

    def _all_biggest(self):
        self.big_kind = ""
        self._list_mode("big")

    def _show_kind(self, kind: str):
        """The biggest videos (or pictures, music…) of the whole scan; clicked again, all kinds."""
        same = self.list_mode == "big" and self.big_kind == kind and self.big_type is None
        self.big_kind = "" if same else kind
        self.big_type = None
        self._list_mode("big")

    def _show_type(self, ext: str):
        """The biggest files of one file type (".iso") of the whole scan."""
        self.big_kind, self.big_type = "", ext
        self._list_mode("big")

    @staticmethod
    def _type_name(ext: str) -> str:
        return ltr(ext) if ext else tr("No extension")

    def _summary(self):
        s, f = self.scan, self.here
        if s is None or f is None:
            return
        size = f"<b style='color:{self.c.theme.text.name()}'>{html.escape(human_size(f.size))}</b>"
        bits = [tr("{size} in {count} files", size=size, count=f"{f.files:,}")]
        if s.cancelled:
            bits.append(html.escape(tr("stopped before the end")))
        if f is s.root and s.denied:
            bits.append(html.escape(tr("{count} folders Windows keeps private were skipped", count=s.denied)))
        if f is s.root and s.cloud:
            bits.append(html.escape(tr("{count} files only in the cloud take no space here", count=f"{s.cloud:,}")))
        if f is s.root and s.linked >= 1 << 20:
            bits.append(html.escape(tr("{size} of Windows files with two names counted once",
                                       size=human_size(s.linked))))
        if f is s.root and not s.fast and s.seconds >= 30 and not self.c.settings.space_fast_look and \
                mftscan.is_ntfs(s.root.path):
            link = self.c.theme.accent.name()
            bits.append(f"<a href='fast' style='color:{link}; text-decoration:none'>"
                        f"{html.escape(tr('Turn on the fast look: seconds instead of minutes'))}</a>")
        kept = self.kept.get(_key(s.root.path))
        if kept is not None and kept[0] is s and time.time() - kept[2] >= 60:
            bits.append(html.escape(tr("mapped {when}", when=time_ago(kept[2]))))
        self.summary.setText("&nbsp;&nbsp;·&nbsp;&nbsp;".join(bits))

    def _summary_link(self, what: str):
        if what == "fast":
            self.fast_look.setChecked(True)
            self.c.tell(tr("Fast look is on"), tr("The next look at a whole drive reads its own list of files. "
                                                  "Windows asks for permission first."))
            self._summary()

    def open_folder(self, folder: space.Folder):
        self.here = folder
        if self.scan is not None:
            kept = self.kept.get(_key(self.scan.root.path))
            if kept is not None and kept[0] is self.scan:
                kept[1] = folder  # (opening it again comes back here)
        self.where.set_folder(folder)
        self.treemap.show_folder(folder)
        self._summary()
        self._fill_list()
        self._shown = self._visible()

    def _up(self):
        if self.here is not None and self.here.parent is not None:
            self.open_folder(self.here.parent)

    def _rescan(self):
        if self.job is not None:  # (another job runs: the map stays as it is, rather than go blank)
            return
        root = self.scan.root.path if self.scan else None
        self.scan = self.here = None
        self.treemap.show_folder(None)
        self.where.set_folder(None)  # (else the old map stays whole while the new one is made: twice the memory,
        self.items.clear()           # and the list beside it holds its folders too)
        self.found = None
        self._live_timer.stop()
        if root is not None:
            self._drop_map(_key(root))
            self.start_scan(root, again=True)

    def go_back(self) -> bool:
        """Back (Alt + Left, the mouse's back button): up a folder, then back to the drives."""
        if self.section != "map":
            return False
        if self.job is not None and self.busy_box.isVisible():
            self._leaving = True  # (back to the drives, not to what was found so far)
            self._stop()
            return True
        if self.here is not None and self.here.parent is not None:
            self._up()
            return True
        if self.scan is not None:
            self._back_to_drives()
            return True
        return False

    def _back_to_drives(self):
        self._live_timer.stop()
        self.scan = self.here = None
        self.found = None
        self.treemap.show_folder(None)
        self.where.set_folder(None)  # (the path above the map held the whole map up to its root)
        self.items.clear()
        self.map_box.hide()
        self.busy_box.hide()
        self.drives_box.show()
        self._show_banner()
        self._fill_drives()
        if self.kept:
            self._forget_timer.start(FORGET_AFTER * 1000)

    def _forget_old_maps(self):
        """Lets go of the maps no one has looked at for a while (a whole drive's map takes room): every one,
        the map shown too, when Space isn't in sight (it shows the drives again)."""
        if not self.isVisible() and self.scan is not None and self.job is None:
            self._back_to_drives()
            self._forget_timer.stop()
        showing = self.scan
        dropped = [k for k, v in self.kept.items() if v[0] is not showing]
        for key in dropped:
            self._drop_map(key)
        gc.collect()  # (a map is a tree of folders pointing at each other)
        if dropped:  # (and the memory it took goes back to Windows soon after, not at the next tidy-up)
            log.info("space let go of %d map(s)", len(dropped))
            tidy = getattr(self.c, "light_tidy_timer", None)  # (as soon as nobody's typing or moving the mouse)
            if tidy is not None and (not tidy.isActive() or tidy.remainingTime() > 5000):
                tidy.start(5000)
        if showing is None:
            self._fill_drives()

    def forget_maps(self):
        """Files were deleted here: the maps kept are out of date (the next look starts afresh), except the
        ones Windows keeps telling the changes of (they follow by themselves)."""
        for key in [k for k, v in self.kept.items() if v[0].watch is None or not v[0].watch.alive]:
            self._drop_map(key)

    def _fill_modes(self):
        """What the list beside the map shows: this folder, the biggest files (of one kind), the ones
        unused for a year, what grew since the last look."""
        names = {"here": tr("In this folder"),
                 "big": tr("Biggest files") if not self.big_kind and self.big_type is None else
                 tr("Biggest: {kind}", kind=tr(space.KINDS[self.big_kind]) if self.big_kind else
                    self._type_name(self.big_type)),
                 "types": tr("File types"),
                 "old": tr("Unused for a year")}
        since = self.scan.since if self.scan is not None else 0
        if since:
            names["grew"] = tr("Grew since {date}", date=time.strftime("%Y-%m-%d", time.localtime(since)))
        if self.found is not None:
            names["found"] = tr("Found: {count}", count=f"{self.found[2]:,}")
        self.modes = [m for m in ("found", "here", "big", "types", "old", "grew") if m in names]
        self.mode_box.blockSignals(True)
        self.mode_box.clear()
        for m in self.modes:
            self.mode_box.addItem(names[m])
        self.mode_box.setItemData(self.modes.index("types"), tr("What takes the room, by file type (.mp4, .iso…). "
                                                                "Double-click a type to see its biggest files."),
                                  Qt.ToolTipRole)
        self.mode_box.setItemData(self.modes.index("old"), tr("Big files nobody has opened or changed for over a year"),
                                  Qt.ToolTipRole)
        self.mode_box.setCurrentIndex(self.modes.index(self.list_mode) if self.list_mode in self.modes else 0)
        self.mode_box.blockSignals(False)

    def _mode_picked(self, i: int):
        if 0 <= i < len(self.modes):
            mode = self.modes[i]
            if mode == "big":
                self.big_kind, self.big_type = "", None
            self._list_mode(mode)

    def _list_mode(self, mode: str):
        if mode != "big":
            self.big_kind, self.big_type = "", None
        if mode != "found":
            self._mode_before_find = mode
        self.list_mode = mode
        self._fill_modes()
        self._fill_list()
        self._mark_kind()

    def _fill_list(self):
        # (filled again as the disk changes: the list keeps its place, what's picked and what's opened in it)
        bar = self.items.verticalScrollBar()
        place = bar.value()
        cur = self.items.currentItem()
        picked = cur.data(0, Qt.UserRole) if cur is not None else None
        picked = str(picked[0]) if picked and picked[0] is not None else None
        opened = {str(it.data(0, Qt.UserRole)[1].path) for it in self._all_rows()
                  if it.isExpanded() and it.data(0, Qt.UserRole) and it.data(0, Qt.UserRole)[1] is not None}
        self.items.clear()
        here_mode = self.list_mode == "here"
        self.items.setRootIsDecorated(here_mode)  # (folders open in place, with their arrow: like WizTree)
        self.items.setSortingEnabled(False)
        self.items.header().setSectionsClickable(here_mode)
        self._mark_sort()
        if self.here is None or self.scan is None:
            return
        rows = []
        whole = self.scan.root.size
        if self.list_mode == "found" and self.found is not None:
            _query, found, total, _s = self.found
            for size, path, folder in found:
                p = Path(path)
                where = p.parent.name or str(p.parent)
                rows.append((f"{ltr(short_name(p.name, 60))}   ·   {ltr(short_name(where, 30))}", size, p,
                             folder, path))
            if not found:
                it = Row([tr("Nothing on this map has that in its name."), ""])
                it.setFlags(Qt.NoItemFlags)
                self.items.addTopLevelItem(it)
            elif total > len(found):
                rows.append((tr("The {count} biggest of {total} are shown: type more to narrow it down.",
                                count=len(found), total=f"{total:,}"), 0, None, None, None))
        elif self.list_mode == "big":
            if self.big_type is not None:
                biggest = self.scan.biggest_type.get(self.big_type, [])
            else:
                biggest = self.scan.biggest_kind.get(self.big_kind, []) if self.big_kind else self.scan.biggest
            for size, path in biggest:
                rows.append((_with_place(Path(path)), size, Path(path), None, path))
        elif self.list_mode == "types":
            self._fill_types()
            self._fit_columns()
            bar.setValue(place)
            return
        elif self.list_mode == "old":
            for size, path, used in self.scan.old:
                when = time.strftime("%Y-%m-%d", time.localtime(used))
                rows.append((_with_place(Path(path)), size, Path(path), None,
                             path + "\n" + tr("Last used {date}", date=when)))
        elif self.list_mode == "grew":
            for delta, path in self.scan.grew:
                p = Path(path)
                folder = self._folder_of(p)
                rows.append((ltr(short_name(p.name or str(p), 60)), delta, p, folder, path))
        else:
            self._add_rows(None, self.here)
            whole = 0
        if not rows and self.list_mode in ("old", "grew"):
            empty = tr("Nothing big has gone unused for a year.") if self.list_mode == "old" else \
                tr("Nothing grew much since the last look.")
            it = Row([empty, ""])
            it.setFlags(Qt.NoItemFlags)
            self.items.addTopLevelItem(it)
        top = max((r[1] for r in rows), default=0) or 1
        for text, size, path, folder, tip in rows:
            it = self._row(text, size, path, folder, None, top, whole, "+" if self.list_mode == "grew" else "")
            if tip:
                it.setToolTip(0, tip)
            if path is None and folder is None and self.list_mode == "found":
                it.setFlags(Qt.NoItemFlags)
                it.setText(1, "")
            self.items.addTopLevelItem(it)
        if here_mode:
            self.items.setSortingEnabled(True)
            head = self.items.header()
            head.setSortIndicatorShown(False)   # (turned on again by setSortingEnabled: the arrow is in the name)
            self.items.sortItems(head.sortIndicatorSection(), head.sortIndicatorOrder())
            for it in list(self._all_rows()):
                data = it.data(0, Qt.UserRole)
                if data and data[1] is not None and str(data[1].path) in opened:
                    it.setExpanded(True)
        if picked is not None:
            for it in self._all_rows():
                data = it.data(0, Qt.UserRole)
                if data and data[0] is not None and str(data[0]) == picked:
                    self.items.setCurrentItem(it)
                    break
        self._fit_columns()
        bar.setValue(place)

    def _mark_sort(self):
        """The column the list is in order by gets an arrow after its name (only in "In this folder")."""
        head = self.items.header()
        names = [tr("Name"), tr("Size"), "%", tr("Files"), tr("Changed")]
        col = head.sortIndicatorSection()
        if self.list_mode == "here" and 0 <= col < len(names):
            arrow = "↓" if head.sortIndicatorOrder() == Qt.DescendingOrder else "↑"
            names[col] = f"{arrow} {names[col]}" if col else f"{names[col]} {arrow}"
        for i, text in enumerate(names):
            self.items.headerItem().setText(i, text)

    def _all_rows(self):
        """Every row of the list, the ones inside opened folders too."""
        todo = [self.items.topLevelItem(i) for i in range(self.items.topLevelItemCount())]
        while todo:
            it = todo.pop()
            yield it
            todo.extend(it.child(i) for i in range(it.childCount()))

    def _row(self, text: str, size: int, path, folder, holder, top: int, whole: int, sign: str = "") -> Row:
        """One row: its name (with a bar for its size next to the biggest), size, share, files and when it
        last changed."""
        it = Row([text, sign + human_size(size), "", "", ""])
        if whole > 0:
            share = size * 100 / whole
            it.setText(2, ltr(f"{share:.0f}%" if share >= 10 or share == 0 else f"{share:.1f}%"))
            it.setData(2, SORT, size)
        if folder is not None:
            it.setIcon(0, self._folder_icon())
            it.setText(3, f"{folder.files:,}")
            it.setData(3, SORT, folder.files)
            when = folder.newest
        else:
            it.setData(3, SORT, 1 if path is not None else 0)
            when = self._file_time(path, holder) if path is not None else 0.0
        if when:
            it.setText(4, changed_text(when))
            it.setData(4, SORT, float(when))
        else:
            it.setData(4, SORT, 0.0)
        for col in range(1, len(COLUMNS)):
            it.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
        it.setData(0, Qt.UserRole, (path, folder))
        if path is not None:
            it.setToolTip(0, ltr(str(path)))   # (the whole name, and where it is: deep rows can't show it all)
        it.setData(0, HOLDER, holder)
        it.setData(0, SORT, text.lower())
        it.setData(1, SORT, size)
        it.setData(0, SHARE, size / (top or 1))
        it.setData(0, TINT, mix(self.c.theme.muted, self.c.theme.accent, 0.5) if folder is not None or path is None
                   else QColor(KIND_COLORS[space.kind_of(str(path))]))
        return it

    def _folder_icon(self):
        key = self.c.theme.muted.name()
        if getattr(self, "_folder_icon_for", None) != key:
            self._folder_icon_for, self._folder_icon_cached = key, icons.icon("folder", self.c.theme.muted)
        return self._folder_icon_cached

    def _file_time(self, path, holder) -> float:
        """When a file of the map was last changed (kept for the biggest files of each folder)."""
        if holder is None:
            holder = self._folder_of(Path(path).parent)
        if holder is None:
            return 0.0
        return holder.own_times().get(Path(path).name, 0.0)

    def _add_rows(self, parent: Row | None, folder: space.Folder):
        """What's directly in folder, as rows (under parent, or at the top of the list); folders with
        something in them get an arrow that opens them in place."""
        entries = folder.entries()[:300]
        top = max((e[0] for e in entries), default=0) or 1
        out = []
        for size, name, sub in entries:
            path = sub.path if sub is not None else folder.path / name
            it = self._row(ltr(name), size, path, sub, folder, top, folder.size)
            if sub is not None and (sub.children or sub.sizes):
                it.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
            out.append(it)
        if folder.rest:
            out.append(self._row(tr("{count} smaller files", count=folder.rest_count), folder.rest, None, None, folder,
                                 top, folder.size))
        if parent is None:
            self.items.addTopLevelItems(out)
        else:
            parent.addChildren(out)

    def _list_expanded(self, item):
        data = item.data(0, Qt.UserRole)
        if item.childCount() or not data or data[1] is None:
            return
        self._add_rows(item, data[1])

    def _list_too_deep(self, item):
        """A folder opened in the list too deep for its names to fit: it's opened on the map instead, so the
        list starts from it (the path above the map goes back up)."""
        data = item.data(0, Qt.UserRole)
        if self.list_mode != "here" or not data or data[1] is None:
            return
        folder = data[1]
        QTimer.singleShot(0, lambda: self.scan is not None and self.open_folder(folder))  # (after it opens)

    def _list_picked(self, item, _before=None):
        """A row picked in the list: rung on the map (when it's drawn there)."""
        data = item.data(0, Qt.UserRole) if item is not None else None
        if not data or data[0] is None:
            self.treemap.set_selected(None, None)
            return
        path, folder = data
        if folder is not None:
            self.treemap.set_selected(folder, None)
            return
        holder = item.data(0, HOLDER) or self._folder_of(Path(path).parent)
        self.treemap.set_selected(holder, Path(path).name)

    def _map_picked(self, path, folder):
        """A box clicked on the map: its row is picked in the list."""
        for it in self._all_rows():
            data = it.data(0, Qt.UserRole)
            if data and data[0] is not None and str(data[0]) == str(path):
                self.items.setCurrentItem(it)
                self.items.scrollToItem(it)
                return
        holder = self._folder_of(Path(path).parent) if folder is None else None
        self.treemap.set_selected(folder, None) if folder is not None else \
            self.treemap.set_selected(holder, Path(path).name)

    def _fit_columns(self):
        """The columns that fit, in this order: the size, its share, the files and when it changed (the list
        can be made wider by dragging the line between it and the map). The name gets the rest."""
        head = self.items.header()
        fm = head.fontMetrics()
        room = self.items.viewport().width() - 150   # (the name keeps at least this)
        mode_has = {"types": (1,), "found": (1, 2, 4), "big": (1, 2, 4), "old": (1, 2, 4), "grew": (1, 3, 4)}
        has = mode_has.get(self.list_mode, (1, 2, 3, 4))
        for col in range(1, len(COLUMNS)):
            text = self.items.headerItem().text(col)
            w = max(self.items.sizeHintForColumn(col), fm.horizontalAdvance(text) + 30, 44)
            show = col in has and (w <= room or col == 1)
            self.items.setColumnHidden(col, not show)
            if show:
                head.resizeSection(col, w + 6)
                room -= w + 6
        self.items.fit_steps()

    def _remove_picked(self):
        """Delete: what's picked in the list (or on the map) to the Recycle Bin, after asking."""
        it = self.items.currentItem()
        data = it.data(0, Qt.UserRole) if it is not None else None
        if not data or data[0] is None:
            return
        path, folder = Path(data[0]), data[1]
        if space.protected(path) or self._program_at(path) is not None:  # (as the right-click menu says)
            self.c.tell(tr("Move to the Recycle Bin…"), tr("Windows keeps this folder (what's inside it can go)")
                        if space.own_windows_folder(path) else tr("Windows needs this (remove programs with the Uninstaller)"))
            return
        self._remove(path, folder)

    def _fill_types(self):
        """Every file type of the scan, biggest first: how much room it takes and in how many files."""
        types = self.scan.types
        top = max((size for size, _ in types.values()), default=0) or 1
        for ext, (size, count) in types.items():
            files = tr("1 file") if count == 1 else tr("{count} files", count=f"{count:,}")
            it = Row([f"{self._type_name(ext)}   ·   {files}", human_size(size)])
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            it.setData(0, TYPE, ext)
            it.setData(0, SHARE, size / top)
            it.setData(0, TINT, QColor(KIND_COLORS[space.kind_of("x" + ext)]))
            it.setToolTip(0, tr("Double-click to see its biggest files"))
            self.items.addTopLevelItem(it)

    def _list_open(self, item):
        ext = item.data(0, TYPE)
        if ext is not None:
            self._show_type(ext)
            return
        path, folder = item.data(0, Qt.UserRole) or (None, None)
        if self.list_mode == "found" and path is not None:
            self._show_found(Path(path), folder)  # (a search result: shown where it is on the map)
        elif folder is not None:
            self.open_folder(folder)
        elif path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _list_menu(self, pos):
        item = self.items.itemAt(pos)
        if item is None:
            return
        path, folder = item.data(0, Qt.UserRole) or (None, None)
        if path is not None:
            self._menu(path, folder, self.items.viewport().mapToGlobal(pos))

    def _save_list(self):
        """Saves the map to a file a spreadsheet opens (TreeSize and WizTree do the same): to keep, to
        compare later, or to send to someone helping."""
        result = self.scan
        if result is None or self._saving is not None:
            return
        root = result.root.path
        name = root.name or root.drive.rstrip(":\\") or "drive"
        start = str(Path.home() / "Desktop" / f"{tr('Disk map')} {name}.csv")
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the list…"), start, tr("Spreadsheet (*.csv)"))
        if not path:
            return
        header = [tr("Path"), tr("Type"), tr("Size in bytes"), tr("Size"), tr("Files"), tr("Folders"),
                  tr("Share of the folder above (%)")]
        folder_word, file_word = tr("Folder"), tr("File")
        out = Path(path)

        def go(_progress):
            return space.save_csv(result, out, header, folder_word, file_word,
                                  lambda n: human_size(n).strip("\u202a\u202c"))

        def done(rows):
            self._saving = None
            if isinstance(rows, Exception):
                from .converters import friendly_error
                sheet.warning(self, tr("Save the list…"), tr("Couldn't save the list: {error}",
                                                                  error=friendly_error(rows)))
                return
            self.c.toast.notify(tr("Saved"), short_name(out.name), tr("Show in folder"),
                                lambda: reveal_in_explorer(out))

        self._saving = _work(go, lambda _: None, done)

    def _menu(self, path: Path, folder, pos: QPoint):
        menu = QMenu(self)
        round_menu(menu)
        if folder is not None:
            menu.addAction(tr("Look inside"), lambda: self.open_folder(folder))
        else:
            menu.addAction(tr("Open"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))
        menu.addAction(tr("Show in folder"), lambda: reveal_in_explorer(path))
        menu.addAction(tr("Copy the path"), lambda: QApplication.clipboard().setText(str(path)))
        menu.addAction(tr("Properties"), lambda: properties(path))
        menu.addSeparator()
        program = self._program_at(path)
        if program is not None:
            menu.addAction(tr("Uninstall {name}…", name=ltr(short_name(program.name, 40))),
                           lambda: self._uninstall(program, path, folder))
        act = menu.addAction(tr("Move to the Recycle Bin…"), lambda: self._remove(path, folder))
        if space.protected(path) or program is not None:  # (a program's folder in the bin would break it)
            act.setEnabled(False)
            act.setText(tr("Windows keeps this folder (what's inside it can go)") if space.own_windows_folder(path)
                        else tr("Windows needs this (remove programs with the Uninstaller)"))
        else:  # (and with what goes with it: its subtitles, shortcuts, leftovers… the person picks)
            menu.addAction(tr("Move to the Recycle Bin with related files…"), lambda: self._remove_related(path, folder))
        sheet.menu(menu, pos)

    def _program_at(self, path: Path):
        """The installed program this folder belongs to (only while the Uninstaller is in use)."""
        from . import tools as all_tools
        if os.name != "nt" or not all_tools.is_on(self.c.settings, "uninstaller"):
            return None
        from . import uninstall as un
        if getattr(self, "_apps", None) is None:
            try:
                self._apps = un.list_apps(include_store=False)
            except Exception:
                log.warning("couldn't list the installed programs", exc_info=True)
                self._apps = []
        return un.app_at(path, self._apps)

    def _uninstall(self, program, path: Path, folder):
        """Uninstalls the program right here (the Uninstaller's own steps, leftovers and backup included),
        then takes its folder off the map."""
        from .appspage import UninstallDialog
        dlg = UninstallDialog(self.c, [program], self._apps or [program], False, self.window().windowIcon())
        sheet.run(dlg)
        changed = dlg.changed
        dlg.deleteLater()
        self._apps = None  # (read again next time)
        if changed and not path.exists():
            size = folder.size if folder is not None else 0
            self._forget(path, folder, size)

    def _remove(self, path: Path, folder):
        size = folder.size if folder is not None else _size(path)
        if self._recycling is not None:  # (one at a time)
            return
        if not _confirm(self, tr("Move to the Recycle Bin?"),
                        tr("{name} ({size}) goes to the Recycle Bin, where you can put it back. The space is freed "
                           "when the Recycle Bin is emptied.", name=ltr(path.name), size=human_size(size)),
                        tr("Move to the Recycle Bin")):
            return
        scan = self.scan

        def done(gone):
            if not _alive(self):
                return
            self._recycling = None
            if isinstance(gone, Exception) or not gone:
                self.c.tell(tr("Couldn't move it"), tr("{name} is in use or Windows doesn't allow it.",
                                                        name=ltr(path.name)))
                return
            if self.scan is scan:  # (the same map is still open)
                self._forget(path, folder, size)
        # (a big folder takes a while to go: the window keeps answering meanwhile)
        self._recycling = _work(lambda _p: space.recycle([path]), lambda _: None, done, busy=True)

    def _forget(self, path: Path, folder, size: int = 0):
        """Takes it out of the map without looking through the drive again."""
        if self.scan is None:
            return
        parent = folder.parent if folder is not None else None
        space.forget(self.scan, path, folder)
        here = self.here
        if here is folder or (here is not None and not space.attached(self.scan, here)):
            here = parent if parent is not None and space.attached(self.scan, parent) else self.scan.root
        self.open_folder(here)
        self.kinds_bar.set_kinds(self.scan.kinds)
        self._fill_kinds()
        if self.found is not None:
            self._find(rerun=True)

    def _remove_related(self, path: Path, folder):
        """Sends it to the Recycle Bin with what goes with it, after showing what that is (nothing goes that
        isn't ticked, and only what surely belongs to it is ticked to begin with)."""
        if self._recycling is not None:
            return
        from .relatedview import RelatedDialog
        size = folder.size if folder is not None else _size(path)
        dlg = RelatedDialog(self, path, size)
        ok = sheet.run(dlg) == RelatedDialog.Accepted
        chosen = list(dlg.chosen)
        dlg.deleteLater()
        if not ok:
            return
        scan = self.scan
        everything = [path] + chosen

        def done(gone):
            if not _alive(self):
                return
            self._recycling = None
            if isinstance(gone, Exception) or not gone:
                self.c.tell(tr("Couldn't move it"), tr("{name} is in use or Windows doesn't allow it.",
                                                        name=ltr(path.name)))
                return
            if self.scan is scan and scan is not None:  # (what went, off the map: what's on it)
                for p in everything:
                    if not os.path.lexists(p) and _on_map(scan, p):
                        self._forget(p, folder if p == path else self._folder_of(p))
            left = len(everything) - gone
            text = tr("{count} items went to the Recycle Bin, where you can put them back.", count=gone)
            if left:
                text += " " + tr("{count} are in use or Windows doesn't allow it.", count=left)
            self.c.say(tr("Moved to the Recycle Bin"), text, done=True)
        self._recycling = _work(lambda _p: space.recycle(everything), lambda _: None, done, busy=True)

    def _folder_of(self, path: Path) -> space.Folder | None:
        root = self.scan.root if self.scan else None
        if root is None:
            return None
        try:
            rel = path.relative_to(root.path)
        except ValueError:
            return None
        f = root
        for part in rel.parts:
            f = next((c for c in f.children if c.name == part), None)
            if f is None:
                return None
        return f

    # ---- cleaning up

    def _clean_section(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        # how much can go, and the button that does it
        hero = GlowPanel(rings=False, boxed=True)
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(20, 16, 20, 16)
        hl.setSpacing(16)
        hl.addWidget(IconTile("broom", 48), 0, Qt.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(2)
        self.clean_head = _label(tr("Can be freed"), "subtle")
        words.addWidget(self.clean_head)
        self.clean_total = _label("", "stat")
        words.addWidget(self.clean_total)
        words.addWidget(_label(tr("Things that are safe to remove. Nothing personal is touched without asking."),
                               "muted", wrap=True))
        hl.addLayout(words, 1)
        self.clean_btn = _button(tr("Clean up"), "primary", self._clean)
        self.clean_btn.setMinimumHeight(38)
        hl.addWidget(self.clean_btn, 0, Qt.AlignVCenter)
        lay.addWidget(hero)
        # what was found, one row each
        self.junk_box = Group()
        self.junk_rows = self.junk_box.lay
        inner = QWidget()
        inner.setObjectName("scrollContent")
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 0, 0)
        il.addWidget(self.junk_box)
        il.addStretch()
        lay.addWidget(_scroller(inner), 1)
        row = QHBoxLayout()
        again = _button(tr("Look again"), "ghost", self.find_junk)
        self._icon_buttons.append((again, "arrow_clockwise"))
        row.addWidget(again)
        self.clean_note = _label("", "muted", wrap=True)
        row.addWidget(self.clean_note, 1)
        row.addWidget(_button(tr("More in Windows' Storage settings…"), "flat",
                              lambda: QDesktopServices.openUrl(QUrl("ms-settings:storagesense"))))
        lay.addLayout(row)
        auto = QHBoxLayout()
        auto.addWidget(_label(tr("Clean up by itself"), "subtle"))
        self.auto_clean = Dropdown()
        self.auto_clean.setAccessibleName(tr("Clean up by itself"))
        for key, text in (("off", tr("Never")), ("week", tr("Every week")), ("month", tr("Every month"))):
            self.auto_clean.addItem(text, key)
        self.auto_clean.setCurrentIndex(max(0, self.auto_clean.findData(self.c.settings.space_auto_clean)))
        self.auto_clean.currentIndexChanged.connect(self._auto_clean_changed)
        auto.addWidget(self.auto_clean)
        self.auto_note = _label("", "muted", wrap=True)
        auto.addWidget(self.auto_note, 1)
        lay.addLayout(auto)
        self._show_auto_note()
        self.junk_checks: list[tuple[QCheckBox, space.Junk]] = []
        return w

    def _auto_clean_changed(self, *_):
        self.c.settings.space_auto_clean = self.auto_clean.currentData() or "off"
        self.c.settings.save()
        self.c.keep_clean()
        self._show_auto_note()

    def _show_auto_note(self):
        s = self.c.settings
        if s.space_auto_clean == "off":
            text = tr("Only temporary files, crash reports and the caches of browsers and apps that are closed. Never "
                      "the Recycle Bin, your files or Windows' own files.")
        elif s.space_auto_last:
            text = tr("Last time: {when}. Only temporary files, crash reports and caches.",
                      when=time_ago(s.space_auto_last))
        else:
            text = tr("The first time is a few minutes after Rakiza Core starts. Only temporary files, crash reports and "
                      "caches.")
        self.auto_note.setText(text)

    def _clear_junk_rows(self):
        while self.junk_rows.count():
            item = self.junk_rows.takeAt(0)
            if item.widget():
                item.widget().hide()  # (not drawn again at its old place before it goes)
                item.widget().deleteLater()
            elif item.layout():
                _clear_layout(item.layout())
        self.junk_checks = []

    def find_junk(self):
        if self.job is not None:
            return
        self._clear_junk_rows()
        self.junk_rows.addWidget(_note_row(tr("Looking for things that can go…")))
        self.clean_total.setText("…")
        self.clean_btn.setEnabled(False)
        downloads = None
        try:
            from .app import downloads_folder
            downloads = downloads_folder()
        except Exception:
            pass
        cancel = self._new_cancel()
        self.job = _work(lambda progress: space.find_junk(downloads, cancel), lambda _: None, self._junk_found)

    def _junk_found(self, result):
        if not _alive(self):
            return
        self.job = None
        self._clear_junk_rows()
        if isinstance(result, Exception):
            self.junk_rows.addWidget(_note_row(str(result)))
            self.clean_total.setText(human_size(0))
            return
        self.junk = [j for j in result if j.size > 0 or j.key == "bin" or j.about]
        if not self.junk:
            self.junk_rows.addWidget(_note_row(tr("Nothing to clean up. Nice and tidy.")))
        for j in self.junk:
            row = JunkRow(j)
            row.check.toggled.connect(self._junk_total)
            self.junk_rows.addWidget(row)
            self.junk_checks.append((row.check, j))
        self._junk_total()

    def _junk_total(self, *_):
        total = sum(j.size for cb, j in self.junk_checks if cb.isChecked())
        found = sum(j.size for j in self.junk if not j.busy)
        # (the big number is what the button frees, so the two never disagree)
        self.clean_total.setText(human_size(total))
        self.clean_head.setText(tr("Can be freed") if total >= found else
                                tr("Ticked below (all found: {size})", size=human_size(found)))
        unsized = any(cb.isChecked() and j.about and not j.size for cb, j in self.junk_checks)
        self.clean_btn.setEnabled((total > 0 or unsized) and self.job is None)
        self.clean_btn.setText(tr("Clean up {size}", size=human_size(total)) if total else tr("Clean up"))

    def _clean(self):
        chosen = [j for cb, j in self.junk_checks if cb.isChecked()]
        if not chosen or self.job is not None:
            return
        total = sum(j.size for j in chosen)
        admin = [j.key for j in chosen if j.admin]
        text = tr("{size} of temporary files and caches will be deleted. This can't be undone (old installers go "
                  "to the Recycle Bin).", size=human_size(total))
        if any(j.key == "bin" for j in chosen):
            text += "\n\n" + tr("The Recycle Bin is emptied too: what's in it is deleted for good.")
        if admin:
            text += "\n\n" + tr("Windows asks for an administrator for the Windows files.")
        if any(j.key in space.SETTING_KEYS for j in chosen):
            text += "\n\n" + tr("Windows' settings ticked here are changed too:") + "\n" + \
                "\n".join("•  " + tr(j.title) for j in chosen if j.key in space.SETTING_KEYS)
        if not _confirm(self, tr("Clean up?"), text, tr("Clean up")):
            return
        self.clean_btn.setEnabled(False)
        self.clean_note.setText(tr("Cleaning up…"))
        cancel = self._new_cancel()

        def work(progress):
            freed = sum(space.clean(j, cancel) for j in chosen if not j.admin)
            if admin and not cancel.is_set():
                from . import uninstall as un
                from .appspage import _app_command
                answer = un.run_elevated(_app_command(), "space-clean", {"keys": admin}, cancel)
                if answer is None:  # "No" at Windows' question: the rest was still cleaned
                    log.info("the administrator clean-up was turned down")
                else:
                    freed += int(answer.get("freed") or 0)
            return freed
        self.job = _work(work, lambda _: None, self._cleaned, busy=True)

    def _cleaned(self, freed):
        if not _alive(self):
            return
        self.job = None
        if isinstance(freed, Exception):
            self.clean_note.setText(_plain_error(freed))
            return
        self.clean_note.setText(tr("Freed {size}. Files that were in use were left alone.", size=human_size(freed)))
        self.c.say(tr("Cleaned up"), tr("Freed {size}.", size=human_size(freed)), done=True)
        self.junk = []
        self.forget_maps()
        self.find_junk()

    # ---- duplicates

    def _dupes_section(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        top = QFrame()
        top.setObjectName("card")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(18, 16, 18, 16)
        tl.setSpacing(16)
        tl.addWidget(IconTile("copy", 48), 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(_label(tr("Files that are exactly the same, byte for byte. Pick the copies to remove: they go "
                                  "to the Recycle Bin."), None, wrap=True))
        self.dupe_where = _label(tr("Your folders: {names}", names=", ".join(tr(n) for n in DUPE_FOLDERS)), "muted",
                                 wrap=True)
        words.addWidget(self.dupe_where)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 6, 0, 0)
        self.dupe_btn = _button(tr("Find duplicates in your folders"), "primary", lambda: self.find_dupes(None))
        row.addWidget(self.dupe_btn)
        row.addWidget(_button(tr("In a folder…"), None, self._dupes_in_folder))
        similar = _button(tr("Find similar photos"), None, lambda: self.find_similar(None))
        similar.setToolTip(tr("Photos that look the same without being exact copies: resized or recompressed "
                              "ones, burst shots a moment apart. Nothing is ticked: you pick what goes."))
        row.addWidget(similar)
        self.similar_btn = similar
        row.addStretch()

        def empty_folders():  # (a window of its own: corefold/emptyview.py, loaded only when asked for)
            from .emptyview import EmptyFoldersDialog
            EmptyFoldersDialog.show_for(self)
        row.addWidget(_button(tr("Find empty folders…"), None, empty_folders))
        words.addLayout(row)
        tl.addLayout(words, 1)
        lay.addWidget(top)
        self.dupe_bar = QProgressBar()
        self.dupe_bar.setTextVisible(False)
        self.dupe_bar.hide()
        lay.addWidget(self.dupe_bar)
        self.dupe_tree = QTreeWidget()
        self.dupe_tree.setObjectName("history")
        self.dupe_tree.setHeaderLabels([tr("File"), tr("Changed"), tr("Size")])
        self.dupe_tree.header().setStretchLastSection(False)
        self.dupe_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.dupe_tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.dupe_tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.dupe_tree.itemChanged.connect(lambda *_: self._dupe_total())
        self.dupe_tree.itemDoubleClicked.connect(self._dupe_open)
        self.dupe_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.dupe_tree.customContextMenuRequested.connect(self._dupe_menu)
        lay.addWidget(self.dupe_tree, 1)
        self.dupe_tree.hide()
        row = QHBoxLayout()
        self.dupe_note = _label("", "muted", wrap=True)
        row.addWidget(self.dupe_note, 1)
        self.dupe_pick = _button(tr("Tick…"), None, None)  # (which copy stays, for every file at once)
        pick = QMenu(self.dupe_pick)
        round_menu(pick)
        pick.addAction(tr("Keep the oldest copy of each"), lambda: self._dupe_keep("oldest"))
        pick.addAction(tr("Keep the newest copy of each"), lambda: self._dupe_keep("newest"))
        pick.addAction(tr("Untick everything"), lambda: self._dupe_keep(None))
        self.dupe_pick.setMenu(pick)
        self.dupe_pick.hide()
        row.addWidget(self.dupe_pick)
        self.dupe_remove = _button(tr("Remove the ticked copies"), "primary", self._remove_dupes)
        self.dupe_remove.hide()
        row.addWidget(self.dupe_remove)
        lay.addLayout(row)
        return w

    def _dupe_folders(self, folders):
        if folders is None:
            home = Path.home()
            folders = [home / n for n in DUPE_FOLDERS]
            try:
                from .app import downloads_folder
                folders.append(downloads_folder())
            except Exception:
                pass
            self.dupe_where.setText(tr("Your folders: {names}", names=", ".join(tr(n) for n in DUPE_FOLDERS)))
        else:
            self.dupe_where.setText(ltr(str(folders[0])))
        return folders

    def _dupes_busy(self, text: str):
        self.dupe_tree.clear()
        self.dupe_tree.hide()
        self.dupe_pick.hide()
        self.dupe_remove.hide()
        self.dupe_bar.setRange(0, 0)
        self.dupe_bar.show()
        self.dupe_btn.setEnabled(False)
        self.similar_btn.setEnabled(False)
        self.dupe_note.setText(text)

    def find_similar(self, folders):
        """Photos that look alike in your folders (or one folder), each group shown with small pictures."""
        if self.job is not None:
            return
        folders = self._dupe_folders(folders)
        self.dupe_mode = "similar"
        self._dupes_busy(tr("Looking for photos…"))
        cancel = self._new_cancel()
        self.job = _work(lambda progress: space.find_similar_photos(folders, cancel=cancel,
                                                                    progress=lambda *a: progress(a)),
                         self._similar_progress, self._similar_found)

    def _similar_progress(self, args):
        if not _alive(self):
            return
        stage, done, total = args
        if stage == "look":
            self.dupe_note.setText(tr("Looking for photos… {count}", count=f"{done:,}"))
        else:
            self.dupe_bar.setRange(0, max(1, total))
            self.dupe_bar.setValue(done)
            self.dupe_note.setText(tr("Comparing photos… {done} of {total}", done=f"{done:,}", total=f"{total:,}"))

    def _similar_found(self, groups):
        if not _alive(self):
            return
        self.job = None
        self._junk_if_waiting()
        self.dupe_bar.hide()
        self.dupe_btn.setEnabled(True)
        self.similar_btn.setEnabled(True)
        if isinstance(groups, Exception):
            self.dupe_note.setText(_plain_error(groups))
            return
        thumbs = getattr(self, "_thumbs", {})
        for group in groups:
            for row in group:
                if len(row) > 3:
                    thumbs[row[0]] = (row[3], row[4])
        self._thumbs = thumbs
        self.dupes = [[(r[0], r[1], r[2]) for r in g] for g in groups]
        if not groups:
            self.dupe_note.setText(tr("No photos look alike."))
            return
        self.dupe_tree.blockSignals(True)
        self.dupe_tree.setUpdatesEnabled(False)
        self.dupe_tree.setIconSize(QSize(64, 48))
        heads = []
        for group in self.dupes:
            biggest = max(group, key=lambda r: (thumbs.get(r[0], (0, b""))[0], r[1]))[0]
            head = QTreeWidgetItem([tr("{count} photos look alike", count=len(group)), "",
                                    human_size(sum(r[1] for r in group))])
            f = head.font(0)
            f.setWeight(QFont.Weight.DemiBold)
            head.setFont(0, f)
            heads.append(head)
            for path, size, mtime in group:
                pixels, jpeg = thumbs.get(path, (0, b""))
                text = ltr(path)
                if path == biggest:
                    text += "   ·   " + tr("the biggest picture")
                it = QTreeWidgetItem([text, date_text(mtime, True), human_size(size)])
                it.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
                it.setData(0, Qt.UserRole, (path, size))
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Unchecked)   # (they're not the same file: nothing goes unless picked)
                it.setToolTip(0, path + (f"\n{pixels / 1e6:.1f} MP" if pixels else ""))
                if jpeg:
                    pm = QPixmap()
                    if pm.loadFromData(jpeg, "JPEG"):
                        it.setIcon(0, QIcon(pm))
                head.addChild(it)
        self.dupe_tree.addTopLevelItems(heads)
        self.dupe_tree.expandAll()
        self.dupe_tree.setUpdatesEnabled(True)
        self.dupe_tree.blockSignals(False)
        self.dupe_tree.show()
        self.dupe_pick.show()
        self.dupe_remove.show()
        self._dupe_total()

    def _dupes_in_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Find duplicates in"), str(Path.home()))
        if folder:
            self.find_dupes([Path(folder)])

    def find_dupes(self, folders):
        if self.job is not None:
            return
        folders = self._dupe_folders(folders)
        self.dupe_mode = "same"
        self._dupes_busy(tr("Looking through your files…"))
        self.dupe_tree.setIconSize(QSize(16, 16))
        cancel = self._new_cancel()
        self.job = _work(lambda progress: space.find_duplicates(folders, cancel=cancel,
                                                                progress=lambda *a: progress(a)),
                         self._dupe_progress, self._dupes_found)

    def _dupe_progress(self, args):
        if not _alive(self):
            return
        stage, done, total = args
        if stage == "look":
            self.dupe_note.setText(tr("Looking through your files… {count}", count=f"{done:,}"))
        else:
            self.dupe_bar.setRange(0, max(1, total))
            self.dupe_bar.setValue(done)
            self.dupe_note.setText(tr("Comparing files that are the same size…"))

    def _dupes_found(self, groups):
        if not _alive(self):
            return
        self.job = None
        self._junk_if_waiting()
        self.dupe_bar.hide()
        self.dupe_btn.setEnabled(True)
        self.similar_btn.setEnabled(True)
        if isinstance(groups, Exception):
            self.dupe_note.setText(_plain_error(groups))
            return
        self.dupes = groups
        if not groups:
            self.dupe_note.setText(tr("No duplicates found."))
            return
        self.dupe_tree.blockSignals(True)
        self.dupe_tree.setUpdatesEnabled(False)  # (all the rows go in at once, drawn once)
        heads = []
        for group in groups[:500]:
            size = group[0][1]
            files = sorted(group, key=lambda g: g[2])  # the oldest first: it's kept
            head = QTreeWidgetItem([tr("{count} copies of {name}", count=len(group), name=ltr(Path(files[0][0]).name)),
                                    "", human_size(size)])
            f = head.font(0)
            f.setWeight(QFont.Weight.DemiBold)
            head.setFont(0, f)
            heads.append(head)
            for i, (path, s, mtime) in enumerate(files):
                it = QTreeWidgetItem([ltr(path), date_text(mtime, True), ""])
                it.setData(0, Qt.UserRole, (path, s))
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Unchecked if i == 0 else Qt.Checked)
                it.setToolTip(0, path)
                head.addChild(it)
        self.dupe_tree.addTopLevelItems(heads)
        self.dupe_tree.expandAll()
        self.dupe_tree.setUpdatesEnabled(True)
        self.dupe_tree.blockSignals(False)
        self.dupe_tree.show()
        self.dupe_pick.show()
        self.dupe_remove.show()
        self._dupe_total()

    def _dupe_keep(self, which: str | None, keep=None):
        """Ticks every copy but one in each group: the oldest, the newest (each group's rows go oldest
        first), or this one (keep: a row). which None: nothing is ticked."""
        self.dupe_tree.blockSignals(True)
        heads = [keep.parent()] if keep is not None else \
            [self.dupe_tree.topLevelItem(i) for i in range(self.dupe_tree.topLevelItemCount())]
        for head in heads:
            n = head.childCount()
            for j in range(n):
                it = head.child(j)
                stays = it is keep if keep is not None else (which is None or j == (0 if which == "oldest" else n - 1))
                it.setCheckState(0, Qt.Unchecked if stays else Qt.Checked)
        self.dupe_tree.blockSignals(False)
        self._dupe_total()

    def _dupe_menu(self, pos):
        item = self.dupe_tree.itemAt(pos)
        data = item.data(0, Qt.UserRole) if item is not None else None
        if not data:
            return
        path = Path(data[0])
        menu = QMenu(self)
        round_menu(menu)
        menu.addAction(tr("Keep this one (tick the other copies)"), lambda: self._dupe_keep(None, item))
        menu.addSeparator()
        menu.addAction(tr("Open"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))
        menu.addAction(tr("Show in folder"), lambda: reveal_in_explorer(path))
        menu.addAction(tr("Copy the path"), lambda: QApplication.clipboard().setText(str(path)))
        sheet.menu(menu, self.dupe_tree.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def _ticked(self) -> list[tuple[str, int]]:
        out = []
        for i in range(self.dupe_tree.topLevelItemCount()):
            head = self.dupe_tree.topLevelItem(i)
            for j in range(head.childCount()):
                it = head.child(j)
                if it.checkState(0) == Qt.Checked:
                    out.append(it.data(0, Qt.UserRole))
        return out

    def _all_ticked_groups(self) -> bool:
        """True if every copy of some file is ticked (then nothing of it would be left)."""
        for i in range(self.dupe_tree.topLevelItemCount()):
            head = self.dupe_tree.topLevelItem(i)
            if head.childCount() and all(head.child(j).checkState(0) == Qt.Checked for j in range(head.childCount())):
                return True
        return False

    def _dupe_total(self):
        ticked = self._ticked()
        total = sum(s for _, s in ticked)
        self.dupe_remove.setEnabled(bool(ticked))
        self.dupe_remove.setText(tr("Remove the ticked copies ({size})", size=human_size(total)) if ticked
                                 else tr("Remove the ticked copies"))
        wasted = sum(sum(f[1] for f in g) - max(f[1] for f in g) for g in self.dupes if g)
        if getattr(self, "dupe_mode", "same") == "similar":
            self.dupe_note.setText(tr("{count} groups of photos look alike. Keeping only one of each would free "
                                      "{size}.", count=len(self.dupes), size=human_size(wasted)))
            return
        self.dupe_note.setText(tr("{count} files have copies, taking {size} more than they need.",
                                  count=len(self.dupes), size=human_size(wasted)))

    def _dupe_open(self, item, _col):
        data = item.data(0, Qt.UserRole)
        if data:
            reveal_in_explorer(Path(data[0]))

    def _remove_dupes(self):
        ticked = self._ticked()
        if not ticked or self.job is not None:
            return
        if self._all_ticked_groups():
            sheet.information(self, tr("Keep one copy"), tr("Every copy of a file is ticked. Untick the one "
                                                            "you want to keep."))
            return
        total = sum(s for _, s in ticked)
        if not _confirm(self, tr("Remove these copies?"),
                        tr("{count} copies ({size}) go to the Recycle Bin, where you can put them back.",
                           count=len(ticked), size=human_size(total)), tr("Move to the Recycle Bin")):
            return
        groups = self._ticked_groups()
        dupes = self.dupes
        self.dupe_remove.setEnabled(False)

        def work(_progress):
            # (only copies whose kept copy is still there and unchanged go; checked now, not when found)
            paths = space.copies_to_remove(groups)
            gone = space.recycle([Path(p) for p in paths]) if paths else 0
            # what's still there of each file (copies removed meanwhile in File Explorer go from the list too)
            return gone, [g for g in ([f for f in grp if os.path.lexists(f[0])] for grp in dupes) if len(g) > 1]
        # (many files take a while to go: the window keeps answering meanwhile)
        self.job = _work(work, lambda _: None, self._dupes_removed, busy=True)

    def _ticked_groups(self) -> list[tuple[list, list]]:
        """For each file with a copy ticked: (the ticked copies, the others), each as (path, size, modified)."""
        when = {path: mtime for group in self.dupes for path, _size, mtime in group}
        out = []
        for i in range(self.dupe_tree.topLevelItemCount()):
            head = self.dupe_tree.topLevelItem(i)
            ticked, kept = [], []
            for j in range(head.childCount()):
                it = head.child(j)
                path, size = it.data(0, Qt.UserRole)
                (ticked if it.checkState(0) == Qt.Checked else kept).append((path, size, when.get(path, 0.0)))
            if ticked:
                out.append((ticked, kept))
        return out

    def _dupes_removed(self, result):
        if not _alive(self):
            return
        self.job = None
        if isinstance(result, Exception):
            self.dupe_note.setText(_plain_error(result))
            self.dupe_remove.setEnabled(True)
            return
        gone, self.dupes = result
        self.forget_maps()
        self.c.say(tr("Copies removed"), tr("{count} copies went to the Recycle Bin.", count=gone), done=True)
        self.dupe_tree.clear()
        if getattr(self, "dupe_mode", "same") == "similar":
            self._similar_found(self.dupes)
        else:
            self._dupes_found(self.dupes)

    def stop_work(self):
        self.cancel.set()

    def apply_theme(self, theme):
        for part in (self.treemap, self.kinds_bar, self.where, self.spinner, *self.kind_chips,
                     *getattr(self, "drive_cards", [])):
            part.theme = theme
            part.update()
        self.treemap.redraw()
        self.items.itemDelegateForColumn(0).theme = theme
        self._paint_backs()
        self._summary()
        self._fill_list()


class IconTile(QWidget):
    """A rounded square washed with the accent, with a line icon on it."""

    def __init__(self, icon: str, size: int = 40):
        super().__init__()
        self.icon = icon
        self.setFixedSize(size, size)

    def paintEvent(self, e):
        from .atomic import tokens
        t = tokens.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(mix(t.surface, t.text, 0.08))
        p.drawRoundedRect(r, r.width() * 0.28, r.width() * 0.28)
        pad = r.width() * 0.26
        icons.paint(p, r.adjusted(pad, pad, -pad, -pad), self.icon, t.text)
        p.end()


class JunkRow(QWidget):
    """Something that can go: an icon, a tick, what it is, and how big. Clicking the row ticks it."""

    def __init__(self, j: space.Junk):
        super().__init__()
        self.junk = j
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(14)
        lay.addWidget(IconTile(JUNK_ICONS.get(j.key.split(":")[0], "delete"), 36), 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        title = tr(j.title, name=j.name) if j.name else tr(j.title)
        self.check = QCheckBox(title)
        self.check.setCursor(Qt.PointingHandCursor)
        self.check.setChecked(j.ticked and j.size > 0 and not j.busy)
        self.check.setEnabled((j.size > 0 or bool(j.about)) and not j.busy)
        bold = QFont(self.check.font())
        bold.setWeight(QFont.Weight.DemiBold)
        self.check.setFont(bold)
        words.addWidget(self.check)
        detail = tr(j.detail)
        if j.busy:
            detail = tr("Close {name} first, then look again.", name=j.busy)
        note = _label(detail, "muted", wrap=True)
        note.setContentsMargins(28, 0, 0, 0)
        words.addWidget(note)
        lay.addLayout(words, 1)
        size = _label(human_size(j.size) if j.size else tr(j.about) if j.about else tr("Empty"),
                      "h2" if j.size else "muted")
        lay.addWidget(size, 0, Qt.AlignTop)
        if self.check.isEnabled():
            self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.check.isEnabled() and self.rect().contains(e.position().toPoint()):
            self.check.toggle()


def _with_place(p: Path) -> str:
    """"data.pak   ·   Game2": a file's name and the folder it's in (many files share a name)."""
    where = p.parent.name or str(p.parent)
    return f"{ltr(short_name(p.name, 60))}   ·   {ltr(short_name(where, 30))}"


def _note_row(text: str) -> QWidget:
    """A quiet line inside a box of rows ("Looking…", "Nothing to clean up")."""
    lab = _label(text, "muted", wrap=True)
    lab.setContentsMargins(16, 14, 16, 14)
    return lab


def _on_map(result: space.Scan, path: Path) -> bool:
    """The path is inside what the map shows."""
    root = os.path.normcase(os.path.abspath(str(result.root.path))).rstrip("\\/")
    p = os.path.normcase(os.path.abspath(str(path)))
    return p.startswith(root + os.sep)


def _key(path: Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _size(path: Path) -> int:
    return space._size_of(path)[0]


def _label(text: str, name: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def _scroller(inner: QWidget) -> QScrollArea:
    """inner, scrolling up and down when it doesn't fit (no frame, the page shows through)."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidget(inner)
    scroll.viewport().setAutoFillBackground(False)
    return scroll


def _button(text: str, name: str | None = None, on_click=None) -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    if on_click:
        b.clicked.connect(on_click)
    return b


def _clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        if item.widget():
            item.widget().hide()  # (gone at once, not when Qt gets round to deleting it)
            item.widget().hide()  # (not drawn again at its old place before it goes)
            item.widget().deleteLater()
        elif item.layout():
            _clear_layout(item.layout())



_alive = work.alive
