"""Colours and the app-wide stylesheet. Light/dark follows Windows unless the user picks one.

The colours, sizes and Qt's own widgets come from the Atomic design system (atomic/); this file adds
the wheel's colours and the look of Rakiza Core's own parts."""
from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from string import Template

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap

from . import winutil
from .atomic import qss, tokens
from .atomic.tokens import mix  # noqa: F401 (other modules take it from here)
from .settings import ACCENTS, DEFAULT_ACCENT


@dataclass
class Theme:
    dark: bool
    accent: QColor
    on_accent: QColor    # text on top of the accent colour
    bg: QColor           # the page area (and dialogs)
    panel: QColor        # cards and popups
    field: QColor        # inputs and buttons
    border: QColor       # the thin lines between things
    text: QColor
    muted: QColor
    wheel_bg: QColor
    wheel_stripe: QColor
    wheel_center: QColor
    wheel_line: QColor
    danger: QColor = None        # type: ignore[assignment]  # "Delete", "Uninstall"…
    sidebar: QColor = None       # type: ignore[assignment]  # behind everything (the sidebar sits on it)
    line_strong: QColor = None   # type: ignore[assignment]  # borders of things you can click
    hover: QColor = None         # type: ignore[assignment]  # behind something under the mouse
    tokens: tokens.Palette = None  # type: ignore[assignment]  # the design system's full set of colours


def system_is_dark() -> bool:
    try:
        scheme = QGuiApplication.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    except Exception:
        pass
    return winutil.registry_prefers_dark()


def build_theme(appearance: str, accent_key: str, custom_color: str = "#3fb6a2", opacity: int = 94) -> Theme:
    """Colours from the Atomic design system (atomic/tokens.py), plus the wheel's own."""
    dark = appearance == "dark" or (appearance == "system" and system_is_dark())
    if accent_key == "custom" and QColor(custom_color).isValid():
        accent = QColor(custom_color)
    else:
        accent = QColor(ACCENTS.get(accent_key, ACCENTS[DEFAULT_ACCENT])[2 if dark else 1])
    p = tokens.palette(dark, accent)
    a = round(255 * opacity / 100)
    if dark:
        wheel = dict(wheel_bg=QColor(17, 18, 22, a), wheel_stripe=QColor(255, 255, 255, 10),
                     wheel_center=QColor(10, 11, 13, 250), wheel_line=QColor(255, 255, 255, 15))
    else:
        wheel = dict(wheel_bg=QColor(255, 255, 255, a), wheel_stripe=QColor(17, 17, 19, 10),
                     wheel_center=QColor(255, 255, 255, 252), wheel_line=QColor(17, 17, 19, 26))
    return Theme(dark, p.accent, p.on_accent, bg=p.canvas, panel=p.surface, field=p.field, border=p.border,
                 text=p.text, muted=p.muted, danger=p.danger, sidebar=p.backdrop, line_strong=p.line_strong,
                 hover=p.hover, tokens=p, **wheel)


def _image(name: str, color: QColor, draw) -> str:
    """A small picture for the stylesheet (ticks, arrows), drawn once and kept in the temp folder."""
    path = Path(tempfile.gettempdir()) / f"corefold-{name}-{color.name()[1:]}.png"
    if not path.exists():
        pm = QPixmap(36, 36)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(color, 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        draw(p)
        p.end()
        pm.save(str(path), "PNG")
    return path.as_posix()


def _check_image(color: QColor) -> str:
    def draw(p):
        tick = QPainterPath(QPointF(9, 19))
        tick.lineTo(15.5, 25.5)
        tick.lineTo(27, 11)
        p.drawPath(tick)
    return _image("check", color, draw)


def _partial_image(color: QColor) -> str:
    """A dash: some of what's under it is ticked, some isn't."""
    return _image("partial", color, lambda p: p.drawLine(QPointF(11, 18), QPointF(25, 18)))


def _chevron_image(color: QColor, up: bool) -> str:
    def draw(p):
        path = QPainterPath(QPointF(10, 22 if up else 14))
        path.lineTo(18, 14 if up else 22)
        path.lineTo(26, 22 if up else 14)
        p.drawPath(path)
    return _image("up" if up else "down", color, draw)


# Rakiza Core's own parts (Qt's widgets and the shared names come from atomic/qss.py)
QSS = Template("""
QWidget#sidebar { background: transparent; }
QLabel#brand { font-family: $font_display; font-size: 12.5pt; font-weight: 700; }
QLabel#family { font-family: $font_display; font-size: 7pt; font-weight: 700; color: $subtle; }
QListWidget#nav { background: transparent; border: none; outline: none; }
QPushButton#navToggle { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 0;
                        min-width: 0; }
QPushButton#navToggle:hover { background: $nav_hover; }
QPushButton#navToggle:pressed { background: $nav_press; }
QFrame#palettePanel { background: transparent; border: none; }
QLineEdit#paletteSearch { background: transparent; border: none; font-size: 12.5pt; padding: 8px 10px; min-height: 26px; }
QLineEdit#paletteSearch:focus { border: none; background: transparent; }
QListWidget#paletteList { background: transparent; border: none; padding: 0; }
QListWidget#settingsNav { background: transparent; border: none; outline: none; }
QLabel#soonPill { background: transparent; border: 1px solid $line_strong; border-radius: 9px; color: $muted;
                  font-size: 7pt; font-weight: 600; padding: 0 7px; }
QLabel#newPill { background: $select; color: $text; border-radius: 9px; font-size: 7pt; font-weight: 700;
                 padding: 0 7px; }
QFrame#toolCard { background: $panel; border: 1px solid $panel; border-radius: 14px; }
QFrame#toolCard:hover { border-color: $edge_hover; background: $card_hover; }
QFrame#toolCard:focus { border-color: $muted; }
QFrame#toolCard[off="true"] { background: transparent; border-style: dashed; }
QFrame#toolCard[featured="true"] { border-color: $edge_hover; background: $card_hover; }
QFrame#toolCard[featured="true"]:hover { border-color: $line_strong; }
QFrame#toolCard[down="true"] { background: $select; border-color: $select; }
QLabel#bigCardTitle { font-family: $font_display; font-size: 13pt; font-weight: 700; }
QPushButton#crumb, QPushButton#crumbHere { background: transparent; border: 1px solid transparent; border-radius: 7px;
  padding: 3px 7px; min-width: 0; font-size: 12pt; }
QPushButton#crumb { color: $muted; }
QPushButton#crumb:hover { background: $hover; color: $text; }
QPushButton#crumbHere { color: $text; font-weight: 600; }
QPushButton#capTool { background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 0 10px;
                      min-width: 0; color: $text; font-weight: 600; }
QPushButton#capTool:hover { background: $hover; }
QPushButton#capTool:checked { background: $select; border-color: $select; color: $text; }
QPushButton#capSwatch { border: 2px solid $line_strong; border-radius: 13px; padding: 0; min-width: 0; }
QPushButton#capSwatch:hover { border-color: $muted; }
QPushButton#capSwatch:checked { border: 3px solid $text; }
QFrame#capBarLine { background: $line_strong; }
QLabel#pdfGroup { color: $muted; font-size: 9pt; font-weight: 700; }
/* (the PDF editor's own: Qt turns text-align and padding around by itself in a right-to-left window) */
QFrame#pdfToolbar { background: $panel; border: 1px solid $border; border-radius: 12px; }
QFrame#pdfToolSep { background: $border; margin: 6px 3px; }
QToolButton#pdfTool { background: transparent; border: 1px solid transparent; border-radius: 9px; color: $text;
                      padding: 4px 7px; font-size: 8.5pt; min-width: 44px; }
QToolButton#pdfTool:hover { background: $hover; }
QToolButton#pdfTool:checked { background: $select; border-color: $select; font-weight: 600; }
QScrollArea#pdfInspector { background: $panel; border: 1px solid $border; border-radius: 12px; }
QWidget#pdfInspectorInside { background: transparent; }
QPushButton#pdfChoice { background: transparent; border: 1px solid $border; border-radius: 8px; padding: 5px 8px;
                        min-width: 0; text-align: left; }
QPushButton#pdfChoice:hover { background: $hover; }
QPushButton#pdfChoice:checked { background: $select; border-color: $line_strong; font-weight: 600; }
QPushButton#pdfAction { text-align: left; padding: 6px 10px; }
QPushButton#pdfFont { background: $field; border: 1px solid $line_strong; border-radius: 8px; padding: 6px 28px 6px 10px;
                      text-align: left; min-height: 20px; }
QPushButton#pdfFont:hover { border-color: $muted; }
QFrame#pdfFontPanel { background: $raised; border: 1px solid $line_strong; border-radius: 12px; }
QListWidget#pdfFontList { background: transparent; border: none; outline: none; }
QListWidget#pdfFontList::item { padding: 5px 8px; border-radius: 6px; }
QListWidget#pdfFontList::item:hover { background: $hover; }
QListWidget#pdfFontList::item:selected { background: $select; color: $text; }
/* (the PDF reader's own) */
QTabBar#pdfReaderTabs { background: transparent; }
QTabBar#pdfReaderTabs::tab { background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 6px 12px;
                             margin: 0 2px; color: $muted; max-width: 240px; }
QTabBar#pdfReaderTabs::tab:hover { background: $hover; color: $text; }
QTabBar#pdfReaderTabs::tab:selected { background: $panel; border-color: $border; color: $text; font-weight: 600; }
QToolButton#pdfTabClose { background: transparent; border: none; border-radius: 10px; padding: 0; }
QToolButton#pdfTabClose:hover { background: $hover; }
QFrame#pdfPagesSide { background: $panel; border: 1px solid $border; border-radius: 12px; }
QToolButton#pdfSideTab { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 4px 6px;
                         color: $muted; font-size: 8.5pt; }
QToolButton#pdfSideTab:hover { background: $hover; color: $text; }
QToolButton#pdfSideTab:checked { background: $select; color: $text; font-weight: 600; }
QToolButton#pdfSideTab:disabled { color: $faint; }
QListWidget#pdfReaderPages, QTreeWidget#pdfReaderMarks, QListWidget#pdfReaderComments { background: transparent; border: none; }
QListWidget#pdfReaderComments::item { padding: 6px 4px; border-radius: 8px; border-bottom: 1px solid $border; }
QListWidget#pdfReaderComments::item:hover { background: $hover; }
QListWidget#pdfReaderComments::item:selected { background: $select; color: $text; }
QListWidget#pdfReaderPages::item { border-radius: 8px; padding: 2px; color: $muted; }
QListWidget#pdfReaderPages::item:selected { background: $select; color: $text; }
QTreeWidget#pdfReaderMarks::item { padding: 4px 2px; border-radius: 6px; }
QFrame#pdfFindBar { background: $panel; border: 1px solid $border; border-radius: 10px; }
QLineEdit#pdfPageBox { padding: 3px 4px; }
QListWidget#pdfThumbs { background: $panel; border: 1px solid $border; border-radius: 12px; outline: none; padding: 4px; }
QListWidget#pdfThumbs::item { border-radius: 8px; padding: 4px; color: $muted; }
QListWidget#pdfThumbs::item:hover { background: $hover; }
QListWidget#pdfThumbs::item:selected { background: $select; color: $text; }
QFrame#toolCard[off="true"]:hover { border-color: $line_strong; background: transparent; }
QPushButton#chipButton { background: $raised; border: 1px solid $border; border-radius: 10px; padding: 3px 11px;
                         min-width: 0; font-weight: 600; }
QPushButton#chipButton:hover { border-color: $edge_hover; background: $card_hover; }
QPushButton#stripTab { background: transparent; border: 1px solid transparent; border-radius: 12px; color: $muted;
                       padding: 5px 13px; min-width: 0; font-weight: 600; }
QPushButton#stripTab:hover { color: $text; background: $hover; }
QPushButton#stripTab:checked { color: $text; background: $raised; border-color: $line_strong; }
QLabel#cardTitle { font-family: $font_display; font-size: 11pt; font-weight: 600; }
QFrame#useBar { background: $stage; border: 1px solid $stage; border-radius: 14px; }
QPushButton#useTab { background: transparent; border: 1px solid transparent; border-radius: 10px; color: $muted;
                     padding: 5px 10px; min-width: 0; font-weight: 600; }
QPushButton#useTab:hover { color: $text; background: $hover; }
QPushButton#useTab:checked { color: $text; background: $select; border-color: $select; }
QLabel#cardStat { color: $muted; font-size: 8.5pt; font-weight: 600; }
QLabel#heroStat { font-family: $font_display; font-size: 17pt; font-weight: 700; }
QFrame#homeWidget { background: $panel; border: 1px solid $panel; border-radius: 14px; }
QFrame#homeWidget[hot="true"] { border: 1px solid $accent; background: $accent_soft; }
QPushButton#widgetAction { background: $raised; border: 1px solid $border; border-radius: 9px; padding: 6px 10px;
                           min-width: 0; font-weight: 600; text-align: $lead_side; }
QPushButton#widgetAction:hover { border-color: $edge_hover; background: $card_hover; }
QPushButton#widgetRow { background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 3px 6px;
                        min-width: 0; text-align: $lead_side; }
QPushButton#widgetRow:hover { background: $hover; }
QPushButton#widgetFolder, QPushButton#widgetShortcut { background: $raised; border: 1px solid $border;
                        border-radius: 10px; padding: 0; min-width: 0; text-align: $lead_side; }
QPushButton#widgetShortcut { background: transparent; border-color: transparent; }
QPushButton#widgetFolder:hover, QPushButton#widgetShortcut:hover { border-color: $edge_hover; background: $card_hover; }
QPushButton#addWidget { background: transparent; border: 1px dashed $line_strong; border-radius: 14px;
                        color: $muted; font-weight: 600; }
QPushButton#addWidget:hover { border-color: $line_strong; background: $hover; color: $text; }
QFrame#editBar { background: $raised; border: 1px solid $line_strong; border-radius: 10px; }
QPushButton#sizeChip { padding: 0; min-width: 0; border-radius: 7px; background: transparent;
                       border: 1px solid transparent; }
QPushButton#sizeChip:hover { background: $hover; }
QPushButton#sizeChip:checked { background: $accent_soft; border-color: $accent; }
/* a choice of a few (Light / Dark, a size): the chosen one in the accent's wash, which shows in dark as well
   as light (the plain checked grey was hardly lighter than a dark button) */
QPushButton#choice:checked { background: $accent_soft; border-color: $accent; color: $text; }
QPushButton#choice:checked:hover { background: $accent_soft; }
/* a ready-made thing to add (a preset): quieter than a button (no fill, a fainter edge, grey words), so it reads
   as a suggestion; the same height as the buttons beside it */
QPushButton#suggestChip { background: transparent; border: 1px solid $line_strong; color: $muted; }
QPushButton#suggestChip:hover { background: $hover; color: $text; }
QPushButton#suggestChip:disabled { color: $faint; border-color: $border; }
QFrame#galleryStage { background: $stage; border: 1px solid $border; border-radius: 14px; }
QLabel#strong { font-weight: 600; }
QFrame#dropzone { border: 1px dashed $line_strong; border-radius: 14px; background: $stage; }
QFrame#dropzone:hover { border-color: $faint; }
QFrame#dropzone[hot="true"] { border: 1px solid $accent; background: $accent_soft; }
QPushButton#action { padding: 7px 13px; border-radius: 8px; }
QPushButton#action:hover { background: $hover; border-color: $line_strong; }
QPushButton#action:disabled { color: $muted; background: transparent; border: 1px dashed $border; }
QPushButton#suggested { padding: 11px 18px; border-radius: 10px; font-weight: 600; background: $accent_soft;
                        border: 1px solid $accent_soft; }
QPushButton#suggested:hover { border-color: $accent; }
QPushButton#quick { background: $panel; border: 1px solid $border; border-radius: 12px; padding: 10px 14px;
                    text-align: $lead_side; font-weight: 600; }
QPushButton#quick:hover { background: $card_hover; border-color: $edge_hover; }
QTreeWidget#history, QTreeWidget#apps, QListWidget#history { background: $panel; border: 1px solid $border;
        border-radius: 12px; outline: none; padding: 4px; }
QTreeWidget#history::item, QTreeWidget#apps::item { padding: 6px 2px; }
QTreeView::indicator:indeterminate { background: $accent; border-color: $accent; image: url($partial); }
QListWidget#history::item { padding: 8px 10px; border-radius: 8px; }
QTreeWidget#history::item:selected, QTreeWidget#apps::item:selected, QListWidget#history::item:selected {
        background: $select; color: $text; }
QPushButton#star { background: transparent; border: none; font-size: 13pt; padding: 0 4px; color: $muted; }
QPushButton#star:checked { color: $warning; background: transparent; }
QPushButton#power { padding: 8px 18px; font-weight: 600; border-radius: 17px; }
QPushButton#power:checked { background: $select; border-color: $line_strong; color: $text; }
QPushButton#driveCard { background: $panel; border: 1px solid $border; border-radius: 14px; padding: 0; text-align: left; }
QPushButton#driveCard:hover { border-color: $edge_hover; background: $card_hover; }
QProgressBar#low::chunk { background: $danger; }
QListWidget#viewerStrip { background: $panel; border: none; border-top: 1px solid $border; outline: none;
        padding: 4px 8px; }
QListWidget#viewerStrip::item { border-radius: 8px; padding: 2px; border: 2px solid transparent; }
QListWidget#viewerStrip::item:hover { background: $hover; }
QListWidget#viewerStrip::item:selected { background: transparent; border: 2px solid $text; }
QFrame#clipPopup { background: $raised; border: 1px solid $line_strong; border-radius: 16px; }
QListWidget#clips { background: transparent; border: none; outline: none; }
QListWidget#clipsPage { background: $panel; border: 1px solid $border; border-radius: 12px; outline: none; padding: 4px; }
QLabel#toastTitle { font-weight: 600; }
QPushButton#close { background: transparent; border: none; color: $muted; padding: 0 4px; font-size: 11pt; }
QPushButton#close:hover { color: $text; }
""")


def stylesheet(t: Theme, scale: float = 1.0) -> str:
    rtl = QGuiApplication.layoutDirection() == Qt.RightToLeft
    p = t.tokens
    lead = "right" if rtl else "left"
    base = qss.base(p, rtl, check=_check_image(p.on_accent), up=_chevron_image(p.muted, True),
                    down=_chevron_image(p.muted, False))
    own = QSS.substitute(
        text=p.text.name(), panel=p.surface.name(), field=p.field.name(), raised=p.raised.name(),
        border=p.border.name(), muted=p.muted.name(), subtle=p.subtle.name(), faint=p.faint.name(), accent=p.accent.name(),
        on_accent=p.on_accent.name(), accent_soft=p.accent_soft.name(), danger=p.danger.name(),
        line_strong=p.line_strong.name(), hover=p.hover.name(),
        edge_hover=p.line_strong.name(), accent_text=(p.accent if p.dark else p.accent.darker(108)).name(),
        card_hover=p.hover.name(), select=p.select.name(), warning=p.warning.name(),
        nav_hover=mix(p.backdrop, p.text, 0.06).name(), nav_press=mix(p.backdrop, p.text, 0.1).name(),
        lead_side=lead, font_display=tokens.FONT_DISPLAY, stage=p.canvas.name(), partial=_partial_image(p.on_accent),
    )
    # (a main button with a menu, like "Add a cloud": its arrow in the button's own text colour, not grey)
    own += ("QPushButton#primary::menu-indicator { image: url(%s); }\n"
            % _chevron_image(p.on_primary, False).replace("\\", "/"))
    # Home's welcome card (atomic.widgets.InkPanel): a pane of the night sky with light words in light mode, and in
    # both modes its first quick action is the page's one main button, in the gold of the Rakiza mark
    gold, gold_top, ink = "#d9b36a", "#e8c886", "#151a2d"
    if not p.dark:
        own += ("QWidget#inkPanel QLabel { color: #eef0f8; }\n"
                "QWidget#inkPanel QLabel#muted, QWidget#inkPanel QLabel#subtle { color: #b4bbd0; }\n"
                "QWidget#inkPanel QPushButton#flat { color: #eef0f8; }\n"
                "QWidget#inkPanel QPushButton#flat:hover { color: %s; }\n"
                "QWidget#inkPanel QPushButton#quick { background: rgba(255, 255, 255, 14); color: #eef0f8; "
                "border: 1px solid rgba(255, 255, 255, 30); border-top-color: rgba(255, 255, 255, 52); }\n"
                "QWidget#inkPanel QPushButton#quick:hover { background: rgba(255, 255, 255, 26); "
                "border-color: rgba(255, 255, 255, 60); }\n" % gold)
    own += qss.glass(p, rtl)
    own += ("QWidget#inkPanel QPushButton#quick[lead=\"true\"] { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, "
            "stop:0 %s, stop:1 %s); color: %s; border: 1px solid %s; border-top-color: #f3dca8; }\n"
            "QWidget#inkPanel QPushButton#quick[lead=\"true\"]:hover { background: %s; border-color: %s; }\n"
            % (gold_top, gold, ink, gold, gold_top, gold_top))
    return qss.scaled(base + own, scale)


def round_menu(menu) -> None:
    """Rounded corners for a menu (Windows draws menus square unless the window is see-through)."""
    menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WA_TranslucentBackground)
    menu.setProperty("round", True)
