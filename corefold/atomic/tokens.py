"""Design tokens: the few numbers and colours every screen is built from.

Surfaces stack from the back of the window to the front:
    backdrop (the sidebar) → canvas (the page area, flat beside it) → surface (cards and groups, filled,
    no edge) → raised (popups, menus, the command palette).
Lines are hairlines (`border`) or, around things you can click, a little stronger (`line_strong`).

The look is quiet: greys do the work and the accent colour is kept for what it means. It goes on the main
button of a screen (`primary`), switches and ticks that are on, progress, the focus ring and a drop target.
Everything else that's "picked" (the page you're on, a chosen option, a selected row) is a grey `select`
fill, and decorative icons are `glyph` (ink), never the accent.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor

# ---- spacing (a 4 px grid) and corners

SPACE = {"xxs": 2, "xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 20, "xxl": 24, "x3": 32, "x4": 40}
RADIUS = {"xs": 4, "sm": 6, "md": 8, "lg": 12, "xl": 16, "canvas": 14, "pill": 999}

# ---- type: Segoe UI Variable on Windows 11 (Segoe UI on 10), sizes in points at 100 % text size

def _has_variable_segoe() -> bool:
    import os
    return os.path.exists(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "SegUIVar.ttf"))


# One family each, never a list: with a list ("Segoe UI Variable Text", "Segoe UI") Qt looks through every font
# on the PC the first time text is measured, which froze the window for seconds when it first opened.
_VARIABLE = _has_variable_segoe()
FONT_TEXT = '"Segoe UI Variable Text"' if _VARIABLE else '"Segoe UI"'
FONT_DISPLAY = '"Segoe UI Variable Display"' if _VARIABLE else '"Segoe UI"'
TEXT_FAMILY = FONT_TEXT.strip('"')  # (for QFont)
TYPE = {
    "caption": 8.0,     # small print, pills, keyboard hints
    "body": 10.0,       # everything by default
    "strong": 10.5,     # row titles
    "subtitle": 11.5,   # card titles
    "title": 14.0,      # group headings on big pages
    "h1": 19.0,         # a page's name
    "display": 23.0,    # the greeting on the start page
}

# ---- motion (milliseconds). Small things move fast; nothing waits on an animation.

MOTION = {"instant": 90, "fast": 140, "normal": 200, "slow": 280}


@dataclass
class Palette:
    dark: bool
    accent: QColor
    on_accent: QColor     # text and icons on top of the accent
    accent_soft: QColor   # a wash of the accent: selected rows, chips
    accent_hover: QColor
    backdrop: QColor      # behind everything (the sidebar)
    canvas: QColor        # the page area
    surface: QColor       # cards and groups
    raised: QColor        # popups and menus
    field: QColor         # text boxes and buttons
    hover: QColor         # behind something under the mouse
    pressed: QColor
    border: QColor        # hairlines
    line_strong: QColor   # edges of things you can click
    text: QColor
    muted: QColor         # second line of text
    subtle: QColor        # third line, placeholders (still easy to read: 4.5 to 1 on cards and the page)
    danger: QColor
    success: QColor
    warning: QColor
    scrim: QColor         # dims the window behind a palette or dialog
    select: QColor = None       # type: ignore[assignment]  # behind what's picked: the page you're on, a row
    faint: QColor = None        # type: ignore[assignment]  # what can't be used now, and edges under the mouse
    glyph: QColor = None        # type: ignore[assignment]  # decorative icons (feature tiles, list marks)
    primary: QColor = None      # type: ignore[assignment]  # the main button of a screen
    on_primary: QColor = None   # type: ignore[assignment]
    primary_hover: QColor = None  # type: ignore[assignment]
    gold: QColor = None         # type: ignore[assignment]  # the gold of the Rakiza mark: where you are, what's new
    # glass (see-through cards over the window's night or dawn sky, drawn by atomic/backdrop.py): the fill from top
    # to bottom, the edge, and the brighter top edge where the light catches it
    glass_top: QColor = None    # type: ignore[assignment]
    glass_bottom: QColor = None  # type: ignore[assignment]
    glass_edge: QColor = None   # type: ignore[assignment]
    glass_rim: QColor = None    # type: ignore[assignment]


def mix(a: QColor, b: QColor, t: float) -> QColor:
    """a, moved t of the way towards b."""
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def alpha(c: QColor, a: int) -> QColor:
    out = QColor(c)
    out.setAlpha(a)
    return out


def rgba(c: QColor) -> str:
    """c for a stylesheet, see-through part and all (QColor.name() drops it)."""
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {c.alpha()})"


def on_color(c: QColor) -> QColor:
    """Readable text on top of c."""
    lum = 0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()
    return QColor("#0b0f1f") if lum > 150 else QColor("#ffffff")


INK = ("#151a2d", "#eef0f8")  # (the default accent, Ink, in light and dark: settings.ACCENTS["ink"])


def palette(dark: bool, accent: QColor) -> Palette:
    """The colours for one appearance and accent: soft neutral greys (close to Apple's), so any accent sits well
    and shows only where it means something."""
    a = QColor(accent)
    if dark:
        # night glass: a deep blue night behind see-through cards (the solid colours here are what a glass card
        # looks like over the night, for the parts that paint themselves or open in a window of their own)
        surface = QColor("#161b2e")
        p = Palette(
            dark=True, accent=a, on_accent=on_color(a), accent_soft=mix(surface, a, 0.16),
            accent_hover=a.lighter(110), backdrop=QColor("#0c1020"), canvas=QColor("#0a0d1a"),
            surface=surface, raised=QColor("#1b2136"), field=QColor("#1a2034"), hover=QColor("#21283f"),
            pressed=QColor("#29304b"), border=QColor("#252c44"), line_strong=QColor("#333b57"),
            text=QColor("#eef0f8"), muted=QColor("#a3aac0"), subtle=QColor("#8e95ac"),
            danger=QColor("#ff6b73"), success=QColor("#3ddc84"), warning=QColor("#ffb84d"),
            scrim=QColor(2, 4, 12, 160), select=QColor("#262e4a"), faint=QColor("#5f6682"))
        p.gold = QColor("#d9b36a")
        # (tinted and mostly solid, like frosted glass: the sky's light comes through but its stars don't)
        p.glass_top, p.glass_bottom = QColor(40, 48, 84, 150), QColor(17, 21, 40, 190)
        p.glass_edge, p.glass_rim = QColor(255, 255, 255, 20), QColor(255, 255, 255, 58)
    else:
        # frost: a clear morning sky behind milky glass cards
        surface = QColor("#f5f7fd")
        p = Palette(
            dark=False, accent=a, on_accent=on_color(a), accent_soft=mix(QColor("#ffffff"), a, 0.10),
            accent_hover=a.darker(110), backdrop=QColor("#e9edf6"), canvas=QColor("#eef1f8"),
            surface=surface, raised=QColor("#ffffff"), field=QColor("#ffffff"), hover=QColor("#e7ebf5"),
            pressed=QColor("#dce1ee"), border=QColor("#dde2ee"), line_strong=QColor("#cbd2e2"),
            text=QColor("#151a2d"), muted=QColor("#50586f"), subtle=QColor("#5d657d"),
            danger=QColor("#d1001f"), success=QColor("#1b7a3a"), warning=QColor("#a84f00"),
            scrim=QColor(14, 18, 36, 90), select=QColor("#dfe4f1"), faint=QColor("#9aa1b6"))
        p.gold = QColor("#8a5f17")
        # (milky and see-through enough that the morning's colour shows in them, with a white rim)
        p.glass_top, p.glass_bottom = QColor(255, 255, 255, 190), QColor(255, 255, 255, 120)
        p.glass_edge, p.glass_rim = QColor(255, 255, 255, 200), QColor(255, 255, 255, 255)
    p.glyph = p.text
    p.primary, p.on_primary, p.primary_hover = p.accent, p.on_accent, p.accent_hover
    if a.name() in INK:
        # colours kept 60 / 30 / 10: the sky (60), the glass and its words (30), and the gold of the Rakiza mark for
        # the 10 that matters, so with the default Ink the main button of a screen is gold too, like Home's
        p.primary, p.on_primary, p.primary_hover = QColor("#d9b36a"), QColor("#151a2d"), QColor("#e4c587")
    return p


# ---- the palette in use (widgets that paint themselves read it; the app sets it when the theme changes)

_current: Palette | None = None
animations = True   # the app turns this off when the person asks for no animations


def use(p: Palette, animate: bool = True) -> None:
    global _current, animations
    _current = p
    animations = animate


def current() -> Palette:
    global _current
    if _current is None:
        _current = palette(True, QColor("#3fb6a2"))
    return _current
