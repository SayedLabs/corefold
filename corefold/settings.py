"""User settings (saved as JSON), start-with-Windows, and uninstall helpers.

Nothing here imports Qt, so the tiny helper process started by the right-click menu stays light.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .core import APP_NAME, KEEP_ID, LEGACY_NAME, OLD_APP_NAMES, Options
from .i18n import LANGUAGES
from .sounds import DONE_SOUNDS, OLD_NAMES

CONFIG_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
LOG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME
# where versions under the app's earlier names kept the same things (newest first)
OLD_CONFIG_DIRS = [Path(os.environ.get("APPDATA", str(Path.home()))) / name for name in OLD_APP_NAMES]
OLD_LOG_DIRS = [Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / name for name in OLD_APP_NAMES]
OLD_OUTPUT_FOLDERS = [str(Path.home() / "Downloads" / name) for name in OLD_APP_NAMES]
log = logging.getLogger("corefold")
ACTIVE = None  # the running app's settings (for helpers that aren't handed them, like Capture's folders)


def migrate_old_name() -> bool:
    """Earlier versions had other names. Brings their settings, history and uninstall backups over to the
    new folders, once (the newest name first; what the new folder already has is kept). Never deletes
    anything that couldn't be moved. Returns True if something was brought over."""
    moved = False
    pairs = [(old, CONFIG_DIR) for old in OLD_CONFIG_DIRS] + [(old, LOG_DIR) for old in OLD_LOG_DIRS]
    for old, new in pairs:
        try:
            if not old.is_dir():
                continue
            if not new.exists():
                try:
                    os.rename(old, new)  # same drive: instant, nothing copied
                    moved = True
                    continue
                except OSError:
                    new.mkdir(parents=True, exist_ok=True)
            for item in list(old.iterdir()):
                target = new / item.name
                if target.exists():
                    continue  # the new folder already has its own; keep that one
                try:
                    shutil.move(str(item), str(target))
                    moved = True
                except OSError:
                    log.warning("couldn't bring %s over from the old folder", item)
            try:
                old.rmdir()  # only if it's empty now
            except OSError:
                pass
        except OSError:
            log.exception("couldn't bring old settings over from %s", old)
    # (the log kept the name it had under the earlier name: it goes on under the new one)
    for p in list(LOG_DIR.glob("corefold.log*")) if LOG_DIR.is_dir() else []:  # keep-name
        target = LOG_DIR / ("rakizacore.log" + p.name[len("corefold.log"):])  # keep-name
        try:
            if not target.exists():
                p.rename(target)
        except OSError:
            pass
    return moved


def move_old_output_folder(folder: str) -> str:
    """The files made so far went into a folder under an earlier name (Downloads\\<old name>): it's renamed to
    the new name in place, so they're all in one folder under the new name. Nothing is copied or deleted, and
    when that can't be done (the new folder is there already, or the old one is open somewhere) the old folder
    is left as it is and kept in use. Returns the folder to use."""
    norm_ = os.path.normcase(os.path.normpath(folder))
    for old in OLD_OUTPUT_FOLDERS:
        if norm_ != os.path.normcase(os.path.normpath(old)):
            continue
        new = Path(old).with_name(APP_NAME)
        if new.exists():
            return str(new) if not Path(old).exists() else folder
        try:
            if Path(old).is_dir() and not Path(old).is_symlink():
                os.rename(old, new)
                log.info("renamed the output folder %s to %s", old, new)
            return str(new)
        except OSError:
            log.info("kept the output folder %s (couldn't rename it)", old)
            return folder
    return folder

# key: English label (shown through tr())
SHORTCUT_LABELS = {"shift": "Shift", "ctrl+shift": "Ctrl + Shift", "alt": "Alt"}
ACCENTS = {  # key: (name, colour on light, colour on dark) — from the Rakiza Core design system
    "ink": ("Ink", "#151a2d", "#eef0f8"),   # the default: calm black/white, so the teal logo is the one colour that stands out
    "core": ("Teal", "#0f7a6c", "#3fb6a2"),
    "ocean": ("Ocean", "#2b5fd4", "#82a8ff"),
    "grape": ("Grape", "#6b4bd6", "#ac97ff"),
    "berry": ("Berry", "#c22f5c", "#ff7fa3"),
    "amber": ("Amber", "#8c5a00", "#f2b44a"),
    "lime": ("Lime", "#3f7a12", "#9ad66b"),
    "graphite": ("Graphite", "#53625f", "#9bb0ac"),
}
DEFAULT_ACCENT = "ink"
OLD_ACCENTS = {"tangerine": "core"}  # accent names from before 1.7.0
WHEEL_SIZES = {"small": 148, "medium": 172, "large": 205, "huge": 245}  # outer radius in px
WHEEL_SIZE_NAMES = {"small": "Small", "medium": "Medium", "large": "Large", "huge": "Huge"}
WHEEL_STYLES = {"ring": "Classic", "petals": "Petals", "slim": "Slim ring", "bubbles": "Bubbles", "neon": "Neon",
                "glass": "Glass"}
LABEL_STYLES = {"both": "Icon + text", "text": "Text only", "icon": "Icons only"}
HOVER_STYLES = {"fill": "Fill", "outline": "Outline", "grow": "Grow only"}
SLICE_COLORS = {"plain": "One colour", "group": "By kind of action", "rainbow": "Rainbow"}
TEXT_SIZES = {"small": 0.88, "normal": 1.0, "large": 1.15}
TEXT_SIZE_NAMES = {"small": "Small", "normal": "Normal", "large": "Large"}
WHEEL_POSITIONS = {"cursor": "Under the cursor", "center": "Middle of the screen"}
APPEARANCES = {"system": "Match Windows", "dark": "Dark", "light": "Light"}
MENU_STYLES = {"windows": "Windows menu", "wheel": "Rakiza Core wheel"}
TOAST_CORNERS = {"auto": "Bottom corner (automatic)", "bottom-right": "Bottom right", "bottom-left": "Bottom left",
                 "top-right": "Top right", "top-left": "Top left"}
TOAST_TIMES = {"short": "Short", "normal": "Normal", "long": "Long"}
TOAST_TIME_SCALE = {"short": 0.6, "normal": 1.0, "long": 2.0}
WINDOW_TEXT = {"small": "Small", "normal": "Normal", "large": "Large", "huge": "Extra large"}
WINDOW_TEXT_PT = {"small": 9, "normal": 10, "large": 11.5, "huge": 13}
SOUNDS = DONE_SOUNDS
UNUSED_MONTHS = {3: "3 months", 6: "6 months", 12: "a year"}
BACKUP_DAYS = {7: "a week", 30: "a month", 90: "3 months", 365: "a year"}
UNINSTALL_DEPTHS = {"safe": "Safe", "normal": "Normal", "deep": "Deep"}  # the same as uninstall.DEPTHS
VIEWER_WHEEL = {"zoom": "Zooms in and out", "browse": "Goes to the next or previous picture"}
SLIDESHOW_SECONDS = {2: "2 seconds", 4: "4 seconds", 8: "8 seconds"}
EXTRACT_MODES = {"smart": "Smart: no folder inside a folder", "folder": "Always into a new folder"}
# videos the Converter makes: how good (x264's CRF) and how big at most (the shorter side, never made bigger)
VIDEO_QUALITIES = {"high": "High (bigger file)", "balanced": "Balanced", "smaller": "Smaller file",
                   "smallest": "Smallest file"}
VIDEO_CRF = {"high": 18, "balanced": 20, "smaller": 24, "smallest": 28}
# what the videos are made with (converters.with_codec): H.264 plays everywhere, H.265 is about half the size,
# AV1 smaller still (newer devices)
VIDEO_CODECS = {"h264": "H.264 (plays everywhere)", "h265": "H.265 (about half the size)",
                "av1": "AV1 (smallest, newer devices)"}
AUDIO_QUALITIES = {"high": "High (bigger file)", "balanced": "Balanced", "smaller": "Smaller file",
                   "smallest": "Smallest file"}
VIDEO_SIZES = {"original": "Same as the video", "2160": "Up to 4K (2160p)", "1080": "Up to Full HD (1080p)",
               "720": "Up to HD (720p)", "480": "Up to 480p"}
CLIP_SHORTCUTS = {"win+alt+v": "Win + Alt + V", "ctrl+shift+v": "Ctrl + Shift + V", "ctrl+alt+v": "Ctrl + Alt + V",
                  "ctrl+`": "Ctrl + `", "off": "No shortcut"}
CLIP_PLAIN_SHORTCUTS = {"ctrl+alt+win+v": "Ctrl + Alt + Win + V", "ctrl+alt+shift+v": "Ctrl + Alt + Shift + V",
                        "off": "No shortcut"}
CLIP_MAX = {100: "100", 500: "500", 1000: "1000", 5000: "5000"}
CLIP_DAYS = {1: "a day", 7: "a week", 30: "a month", 365: "a year", 0: "Never"}
CAP_SHORTCUTS = {"ctrl+printscreen": "Ctrl + Print Screen", "printscreen": "Print Screen",
                 "win+shift+a": "Win + Shift + A", "off": "No shortcut"}
CAP_TEXT_SHORTCUTS = {"win+shift+t": "Win + Shift + T", "ctrl+shift+printscreen": "Ctrl + Shift + Print Screen",
                      "off": "No shortcut"}
CAP_AFTER = {"edit": "Open it to mark it up", "copy": "Only copy it"}
CAP_DELAY = {3: "3 seconds", 5: "5 seconds", 10: "10 seconds"}
VIEWER_SORTS = {"name": "Name", "newest": "Newest first", "oldest": "Oldest first", "biggest": "Biggest first"}
COLORS_SHORTCUTS = {"win+shift+c": "Win + Shift + C", "win+alt+c": "Win + Alt + C", "off": "No shortcut"}
COLORS_FORMATS = {"hex": "HEX", "rgb": "RGB", "hsl": "HSL", "hsv": "HSV", "cmyk": "CMYK", "oklch": "OKLCH",
                  "vec4": "VEC4"}
PEEK_KEYS = {"ctrl+space": "Ctrl + Space", "ctrl+shift+space": "Ctrl + Shift + Space", "off": "No shortcut"}
QUICK_SEARCH_ENGINES = {"duckduckgo": "DuckDuckGo", "google": "Google", "bing": "Bing"}  # (names, not translated)
CHOICES = {"wheel_style": WHEEL_STYLES, "label_style": LABEL_STYLES, "hover_style": HOVER_STYLES,
           "slice_colors": SLICE_COLORS, "text_size": TEXT_SIZES, "wheel_position": WHEEL_POSITIONS,
           "wheel_size": WHEEL_SIZES, "sound": SOUNDS, "language": LANGUAGES, "menu_style": MENU_STYLES,
           "appearance": APPEARANCES, "shortcut": SHORTCUT_LABELS, "toast_corner": TOAST_CORNERS,
           "toast_time": TOAST_TIMES, "window_text": WINDOW_TEXT, "unused_months": UNUSED_MONTHS,
           "backup_days": BACKUP_DAYS, "uninstall_depth": UNINSTALL_DEPTHS, "extract_mode": EXTRACT_MODES,
           "viewer_wheel": VIEWER_WHEEL, "viewer_sort": VIEWER_SORTS,
           "slideshow_seconds": SLIDESHOW_SECONDS, "clip_shortcut": CLIP_SHORTCUTS, "clip_max": CLIP_MAX,
           "clip_plain_key": CLIP_PLAIN_SHORTCUTS, "clip_days": CLIP_DAYS, "cap_shortcut": CAP_SHORTCUTS,
           "cap_text_shortcut": CAP_TEXT_SHORTCUTS,
           "cap_after": CAP_AFTER, "cap_delay": CAP_DELAY,
           "quick_search_engine": QUICK_SEARCH_ENGINES,
           "colors_shortcut": COLORS_SHORTCUTS, "colors_format": COLORS_FORMATS,
           "peek_key": PEEK_KEYS}


# Settings kept on disk while the window has changes that weren't saved yet (see window.py): the
# window shows them straight away, but they only stay if "Save" is pressed.
HELD: dict | None = None
# settings.json was there but couldn't be read at start: what's in use is a copy or the defaults, which must
# never be written over the person's own settings (they're read again at the next start)
UNREADABLE = False
RECENT_ARCHIVES = 8
# not settings a person edits: what the app remembers by itself
NOT_EDITED = {"enabled", "first_run", "last_version", "update_told", "notes_shown", "update_to", "menu_signature", "window_geometry", "last_page",
              "last_action", "tour_done", "watermark", "fit_mb", "open_archives", "recent_archives",
              "tools_off", "known_tools", "back_on", "open_images", "open_emails", "viewer_info", "viewer_strip", "recent_views",
              "open_pdfs", "pdf_places", "pdf_dark_pages", "pdf_read_side", "pdf_initials", "pdf_stamp_words",
              "pdf_cover_kinds",
              "archive_preview",
              "clip_paused", "nav_order", "section_order", "nav_width", "nav_compact",
              "home_widgets",
              "quick_button_pos", "quick_told", "remember_password",
              "unlock_menu_signature",
              "awake_mode", "awake_minutes", "awake_until", "awake_screen", "awake_apps", "awake_low_battery",
              "startup_later", "shutdown_at", "shutdown_planned",
              "colors_shortcut", "colors_format", "colors_history",  # (Colors: chosen on its page, kept right away)
              "rename_rules",  # (Rename: its page's rules, kept as they're changed)
              "drive_backups",  # (Backup: the folders, the drive and how the last backup went)
              "network_test_ok", "network_tests",
              "changes_told",  # (Changes: the day of its last notice)
              "files_pinned", "files_ops_open",  # (Files: its pinned tools and its operations shown or folded)
              }
# the settings of each tab of the Settings page (each one has its own "Reset to defaults")
GENERAL_KEYS = ("language", "sound", "volume", "sound_problems", "show_progress", "low_priority", "one_at_a_time")
LOOK_KEYS = ("appearance", "accent", "custom_color", "animations", "toast_corner", "toast_time", "window_text",
             "sidebar_icons")
CONVERTER_KEYS = ("shortcut", "save_mode", "output_folder", "jpg_quality", "show_unavailable", "context_menu",
                  "menu_style", "ask_names", "reveal_after", "keep_dates", "convert_recycle", "sound_tick",
                  "watch_downloads", "pack_on_every_wheel", "video_gpu", "video_quality", "video_size", "video_codec",
                  "audio_quality")  # (not the presets: "Reset to defaults" never deletes what the person made)
WHEEL_KEYS = ("wheel_size", "wheel_style", "wheel_opacity", "label_style", "hover_style", "slice_colors", "text_size",
              "wheel_position", "per_page", "wheel_numbers")
FORMAT_KEYS = ("hidden_tools", "favorites", "tool_order")
UNINSTALLER_KEYS = ("unused_months", "backup_days", "restore_point", "uninstall_depth")
ARCHIVE_KEYS = ("extract_mode", "extract_nested", "remember_archives", "extract_reveal", "extract_recycle")
VIEWER_KEYS = ("viewer_wheel", "viewer_confirm_delete", "slideshow_seconds", "viewer_sort", "peek_key", "viewer_loop")
CLIPBOARD_KEYS = ("clip_shortcut", "clip_plain_key", "clip_paste", "clip_max", "clip_days", "clip_images",
                  "clip_ignore")
CAPTURE_KEYS = ("cap_shortcut", "cap_text_shortcut", "cap_after", "cap_delay", "cap_save", "cap_folder")
UPDATE_KEYS = ("check_updates", "auto_update")
QUICK_KEYS = ("quick_menu", "quick_menu_key", "quick_menu_items", "quick_wheel", "quick_wheel_key",
              "quick_wheel_items", "quick_button", "quick_links", "quick_search_engine", "ontop_key",
              "quick_find")
# what's on the quick menu and the wheel to begin with (see quick.py)
QUICK_MENU_ITEMS = ["screenshot", "screenshot_later", "clipboard", "paste", "again", "archive", "explorer", "taskmgr"]
QUICK_WHEEL_ITEMS = ["screenshot", "clipboard", "paste", "again", "tool:space", "explorer", "settings", "quickmenu"]


def _home_default() -> list:
    from .homelist import default
    return default()


def _files_pins() -> list:
    from .filetools import DEFAULT_PINS
    return list(DEFAULT_PINS)


def hotkey_ok(combo: str) -> bool:
    from .hotkey import normalize
    return normalize(combo) == combo


def editable_keys() -> list[str]:
    return [f.name for f in fields(Settings) if f.name not in NOT_EDITED]


def general_keys() -> list[str]:
    return list(GENERAL_KEYS)


@dataclass
class Settings:
    # behaviour
    language: str = "system"       # "system", "en", "ar", "fr", "es" or "tr"
    shortcut: str = "shift"
    save_mode: str = "beside"      # "beside" or "folder"
    output_folder: str = str(Path.home() / "Downloads" / "Rakiza Core")
    jpg_quality: int = 90
    video_gpu: bool = True         # videos are made with the graphics card when there is one (falls back by itself)
    video_quality: str = "balanced"  # VIDEO_QUALITIES
    video_size: str = "original"     # VIDEO_SIZES: made smaller if bigger than this, never bigger
    video_codec: str = "h264"        # VIDEO_CODECS: what the Converter's MP4, MOV and MKV videos are made with
    audio_quality: str = "balanced"  # AUDIO_QUALITIES (MP3, M4A, OGG, Opus)
    converter_presets: list = field(default_factory=list)  # the person's own conversions (presets.py)
    reveal_after: bool = False
    keep_dates: bool = False       # a converted file gets the original's "Date modified"
    convert_recycle: bool = False  # the original goes to the Recycle Bin once it's converted
    show_progress: bool = True
    enabled: bool = True
    first_run: bool = True
    check_updates: bool = True
    auto_update: bool = False
    last_version: str = ""
    update_told: str = ""          # the new version last told about, and the day ("1.9.0 2026-10-24")
    notes_shown: str = ""          # the version whose "What's new" was shown (so it's shown once)
    update_to: str = ""            # the version an update was started to (checked at the next start)
    ask_names: bool = False        # ask for a new name when converting several files
    sound: str = "corefold"
    volume: int = 45
    sound_problems: bool = True    # a soft low sound when something fails
    sound_tick: bool = False       # a tiny tick when the wheel opens
    watch_downloads: bool = True   # offer "Convert to JPG?" for HEIC/WebP/AVIF downloads
    pack_on_every_wheel: bool = True
    fit_mb: float = 10.0
    watermark: dict = field(default_factory=lambda: {"text": "", "logo": "", "position": "br", "size": "medium",
                                                      "opacity": 60})
    context_menu: bool = True      # Rakiza Core in the right-click menu
    menu_style: str = "windows"    # "windows" (a normal submenu) or "wheel"
    menu_signature: str = ""       # what was last written to the right-click menu
    unlock_menu_signature: str = ""  # Rakiza Core Unlock's "What's using this?" entry, the same way
    # tools switched off by this person, and the tools they've been offered (others are "New")
    tools_off: list = field(default_factory=list)
    known_tools: list = field(default_factory=list)
    back_on: list = field(default_factory=list)  # tools already switched on once when they came back (tools.BACK_ON)
    open_archives: bool = True     # archives open in Rakiza Core with a double-click ("Open with")
    recent_archives: list = field(default_factory=list)  # archives opened lately (newest first)
    extract_mode: str = "smart"    # "Extract here": "smart" (no folder inside a folder) or "folder"
    extract_nested: bool = False   # also unpack archives found inside
    remember_archives: bool = True  # list the archives opened lately on the Archive page
    extract_reveal: bool = False   # open the folder once an archive is extracted
    extract_recycle: bool = False  # then send the archive (and its parts) to the Recycle Bin
    # the Viewer
    open_images: bool = True       # pictures and email files open in Rakiza Core ("Open with")
    open_emails: bool = True
    viewer_wheel: str = "zoom"     # the mouse wheel zooms, or goes to the next picture
    viewer_confirm_delete: bool = True
    viewer_sort: str = "name"      # the order of a folder's pictures: name, newest, oldest, biggest
    viewer_loop: bool = False      # after the last picture comes the first one again (and back)
    slideshow_seconds: int = 4
    peek_key: str = "ctrl+space"   # Quick look at the file selected in File Explorer (only taken while it's in front)
    viewer_info: bool = False      # the details panel is open
    viewer_strip: bool = True      # the small pictures along the bottom are shown
    archive_preview: bool = True   # the archive window shows the picked file beside the list
    recent_views: list = field(default_factory=list)  # pictures and emails opened lately (newest first)
    # Rakiza Core PDF's reader
    open_pdfs: bool = True         # PDFs open in Rakiza Core's reader ("Open with")
    pdf_places: dict = field(default_factory=dict)  # each PDF read: [page, zoom, fit, two pages] (newest last)
    pdf_dark_pages: bool = False   # the pages are shown dark, for reading at night
    pdf_read_side: bool = True     # the small pictures of the pages are at the side
    pdf_initials: str = ""         # the editor's Fill in: your initials, put on forms with a click
    pdf_stamp_words: str = ""      # the editor's stamp with your own words, last used
    pdf_cover_kinds: str = "phone,email,id,iban"  # Find and cover: the kinds ticked last time
    # the Clipboard
    clip_shortcut: str = "win+alt+v"  # opens the clipboard from any app
    clip_plain_key: str = "ctrl+alt+win+v"  # pastes what's copied as plain text, in any app
    clip_paste: bool = True        # picking something pastes it where you were typing (not only copies it)
    clip_max: int = 500            # copies kept (pinned ones don't count)
    clip_days: int = 30            # copies older than this are forgotten (0: never)
    clip_images: bool = True       # keep pictures that are copied
    remember_password: bool = False  # "Remember it" is ticked in the archive password box
    clip_paused: bool = False      # new copies aren't kept for now
    clip_ignore: str = ""          # programs whose copies are never kept ("mybank.exe, notes.exe")
    # Capture
    cap_shortcut: str = "ctrl+printscreen"          # a screenshot
    cap_text_shortcut: str = "win+shift+t"          # copy the text in a part of the screen
    cap_after: str = "edit"        # after a screenshot: open the editor, or only copy it
    cap_save: bool = True          # also save every screenshot (in cap_folder)
    cap_folder: str = ""           # where screenshots are saved ("" = Pictures\Screenshots)
    cap_delay: int = 5             # seconds "Screenshot with a timer" waits
    # Colors
    colors_shortcut: str = "win+shift+c"  # pick a colour from any app
    colors_format: str = "hex"     # copied as "hex", "rgb", "hsl", "hsv", "cmyk", "oklch" or "vec4"
    colors_history: list = field(default_factory=list)  # colours picked lately ("#RRGGBB", newest first)
    rename_rules: str = ""         # Rename's rules as they were last set (JSON)
    drive_backups: str = ""        # Backup: what's kept safe, where, and how the last backup went (JSON, backup.py)
    # Quick access: a menu and a wheel that open from any app
    quick_menu: bool = True
    quick_menu_key: str = "ctrl+alt+space"
    quick_menu_items: list = field(default_factory=lambda: list(QUICK_MENU_ITEMS))
    quick_wheel: bool = True
    quick_wheel_key: str = "alt+`"  # hold it, point, let go (or tap it and click)
    quick_wheel_items: list = field(default_factory=lambda: list(QUICK_WHEEL_ITEMS))
    quick_button: bool = False     # a small round button on the screen that opens the wheel
    quick_button_pos: list = field(default_factory=list)  # [x, y] where it was dragged to
    quick_links: list = field(default_factory=list)  # {"id", "name", "target"}: their own apps, folders, sites
    quick_told: bool = False       # the "press … for the quick menu" tip was shown
    quick_search_engine: str = "duckduckgo"  # the quick menu's last row: "Search the web for …"
    quick_find: bool = True        # typing in the quick menu finds apps and files too (quicksearch.py)
    ontop_key: str = "ctrl+win+t"  # keeps the window in front on top of the others ("off": no shortcut)
    # Rakiza Core Awake (chosen on its page, not in Settings)
    awake_mode: str = "on"         # what "Keep awake" does: "on" (until switched off), "for" a while, "until" a time
    awake_minutes: int = 60        # "for a while": how long, last chosen
    awake_until: str = ""          # "until a time": "HH:MM", last chosen
    awake_screen: bool = False     # keep the screen on too
    awake_apps: list = field(default_factory=list)  # stay awake by itself while one of these programs is open
    startup_later: list = field(default_factory=list)  # programs Rakiza Core starts a minute after sign-in
    #                                                    ({"id", "name", "command", "file"}; off in Windows)
    awake_low_battery: bool = True  # on battery, let the PC sleep again once it runs low
    shutdown_at: str = ""          # when Windows will turn the PC off (planned on the Awake page), ISO time
    shutdown_planned: str = ""     # when that was planned (a restart since has cleared it)
    # Rakiza Core Network (on its page)
    network_test_ok: bool = False  # told once what the speed test sends where, and said go
    network_tests: list = field(default_factory=list)  # the last speed tests' results (network.SpeedResult.as_dict)
    # Rakiza Core Changes
    changes_told: str = ""         # the day of its last notice ("2026-12-16"): one a day at most
    # the Uninstaller
    organize_auto_folder: str = ""  # a folder File Organizer keeps tidy by itself, once a day ("" = none)
    organize_auto_last: float = 0.0  # when it last did (seconds since 1970)
    space_auto_clean: str = "off"    # Space cleans up by itself: "off", "week" or "month" (space.AUTO_EVERY)
    space_auto_last: float = 0.0     # when it last did (seconds since 1970)
    space_fast_look: bool = False    # Space reads a whole NTFS drive's own table of files (mftscan; Windows asks)
    space_keep_maps: bool = True     # Space keeps each map on the disk, so opening the drive again is instant
    unused_months: int = 3         # "not used for …" filter
    backup_days: int = 30          # backups of removed leftovers are kept this long
    restore_point: bool = False    # tick "Make a System Restore point first" to begin with
    uninstall_depth: str = "normal"  # how deep leftovers are cleaned up to begin with (UNINSTALL_DEPTHS)
    show_unavailable: bool = True  # dim slices that can't be used (False = hide them)
    # keeping the PC fast
    low_priority: bool = True      # conversions run "in the background" (below normal priority)
    one_at_a_time: bool = True     # queue conversions instead of running several at once
    # look
    appearance: str = "system"
    accent: str = DEFAULT_ACCENT
    custom_color: str = "#0f7a6c"  # used when accent == "custom"
    accent_moved: bool = True  # (saved settings without it are from before 2.0.1, when teal was everyone's default)
    wheel_size: str = "medium"
    wheel_style: str = "ring"
    wheel_opacity: int = 94
    label_style: str = "both"
    hover_style: str = "fill"
    slice_colors: str = "plain"
    text_size: str = "normal"
    wheel_position: str = "cursor"
    per_page: int = 10             # slices per page; the rest go on "More" pages
    animations: bool = True
    hidden_tools: list = field(default_factory=list)
    favorites: list = field(default_factory=list)
    tool_order: dict = field(default_factory=dict)  # kind -> [tool keys] in the user's order
    wheel_numbers: bool = True     # click mode: press 1–9 to pick a slice
    # popups
    toast_corner: str = "auto"
    toast_time: str = "normal"
    # the window
    window_geometry: str = ""      # where it was and how big (Qt's saveGeometry, base64)
    last_page: str = "Home"
    window_text: str = "normal"
    sidebar_icons: bool = True
    nav_order: list = field(default_factory=list)   # the tools inside their section, in the order they were put in
    section_order: list = field(default_factory=list)   # the sections in the sidebar, in the order they were dragged
    home_widgets: list = field(default_factory=lambda: _home_default())  # the Home page's widgets (homelist.py)
    nav_width: int = 232
    nav_compact: bool = False      # the sidebar shows icons only
    files_pinned: list = field(default_factory=lambda: _files_pins())  # Files' pinned tools (filetools ids)
    files_ops_open: bool = True    # Files' operations shown (or folded away)
    # "Do it again": the last thing you did (tool key, its choices; never a password)
    last_action: dict = field(default_factory=dict)
    tour_done: bool = False

    @classmethod
    def load(cls) -> "Settings":
        global UNREADABLE
        path = CONFIG_DIR / "settings.json"
        broken = unreadable = False
        data = None
        for attempt in range(5):  # (a virus scanner or a backup program may hold the file for a moment)
            try:
                data = json.loads(path.read_text("utf-8"))
            except FileNotFoundError:
                pass
            except OSError:
                if attempt < 4:
                    time.sleep(0.2)
                    continue
                log.exception("couldn't read the settings")
                unreadable = True
            except ValueError:
                broken = True
            break
        UNREADABLE = unreadable
        if not isinstance(data, dict):
            # missing or damaged: the newest copy made before an update, if there is one
            from .settings_backup import recover
            data = recover(path, broken or data is not None)
            if data is None:
                s = cls()
                if unreadable:  # (it's there, just not readable now: not a first start, keep the tools as they are)
                    from .tools import ready
                    s.first_run = False
                    s.known_tools = [t.id for t in ready()]
                return s
        return cls.from_data(data)

    @classmethod
    def from_data(cls, data: dict) -> "Settings":
        """Settings from what was saved, keeping only values of the right kind (the rest stay as default)."""
        s = cls()
        defaults = cls()
        for key, default in asdict(defaults).items():
            if key not in data:
                continue
            value = data[key]
            if isinstance(default, float) and type(value) is int:
                value = float(value)
            if type(value) is type(default):
                setattr(s, key, value)
        s.accent = OLD_ACCENTS.get(s.accent, s.accent)
        if "accent_moved" not in data and s.accent == "core":
            s.accent = DEFAULT_ACCENT  # teal was the default until 2.0.1 (it stays one tap away in Settings)
        if s.accent not in ACCENTS and s.accent != "custom":
            s.accent = DEFAULT_ACCENT
        if not (len(s.custom_color) == 7 and s.custom_color.startswith("#")):
            s.custom_color = defaults.custom_color
        s.sound = OLD_NAMES.get(s.sound, s.sound)
        s.output_folder = move_old_output_folder(s.output_folder)  # the default folder under an earlier name
        for key, options in CHOICES.items():
            if getattr(s, key) not in options:
                setattr(s, key, getattr(defaults, key))
        s.wheel_opacity = min(100, max(60, s.wheel_opacity))
        s.volume = min(100, max(0, s.volume))
        s.per_page = min(16, max(6, s.per_page))
        s.jpg_quality = min(100, max(50, s.jpg_quality))
        if s.video_quality not in VIDEO_QUALITIES:
            s.video_quality = defaults.video_quality
        if s.video_size not in VIDEO_SIZES:
            s.video_size = defaults.video_size
        if s.space_auto_clean not in ("off", "week", "month"):
            s.space_auto_clean = defaults.space_auto_clean
        if s.video_codec not in VIDEO_CODECS:
            s.video_codec = defaults.video_codec
        if s.audio_quality not in AUDIO_QUALITIES:
            s.audio_quality = defaults.audio_quality
        from . import presets
        s.converter_presets = presets.clean(s.converter_presets)
        presets.use(s.converter_presets)
        s.fit_mb = min(4000.0, max(0.1, s.fit_mb))
        wm = dict(defaults.watermark)
        wm.update({k: v for k, v in s.watermark.items() if k in wm and type(v) is type(wm[k])})
        s.watermark = wm
        s.tool_order = {k: [t for t in v if isinstance(t, str)] for k, v in s.tool_order.items()
                        if isinstance(k, str) and isinstance(v, list)}
        s.hidden_tools = [t for t in s.hidden_tools if isinstance(t, str)]
        s.favorites = [t for t in s.favorites if isinstance(t, str)]
        s.recent_archives = [t for t in s.recent_archives if isinstance(t, str)][:RECENT_ARCHIVES]
        s.tools_off = [t for t in s.tools_off if isinstance(t, str)]
        s.recent_views = [t for t in s.recent_views if isinstance(t, str)][:RECENT_ARCHIVES]
        s.known_tools = [t for t in s.known_tools if isinstance(t, str)]
        s.back_on = [t for t in s.back_on if isinstance(t, str)]
        s.nav_order = [t for t in s.nav_order if isinstance(t, str)]
        s.section_order = [t for t in s.section_order if isinstance(t, str)]
        s.files_pinned = [t for t in s.files_pinned if isinstance(t, str)][:40]
        from .homelist import clean
        s.home_widgets = clean(s.home_widgets)
        s.nav_width = min(340, max(190, s.nav_width))
        gone = ("record", "record_gif")  # (recording the screen was taken out of Capture in 1.8.1)
        s.quick_menu_items = [t for t in s.quick_menu_items if isinstance(t, str) and t not in gone][:40]
        s.quick_wheel_items = [t for t in s.quick_wheel_items if isinstance(t, str) and t not in gone][:12]
        s.quick_links = [{"id": str(x.get("id", "")), "name": str(x.get("name", "")), "target": str(x["target"])}
                         for x in s.quick_links if isinstance(x, dict) and isinstance(x.get("target"), str)
                         and x.get("id")][:24]
        s.quick_button_pos = [int(v) for v in s.quick_button_pos if type(v) is int][:2]
        s.awake_apps = [a for a in s.awake_apps if isinstance(a, str) and a.strip()][:30]
        s.startup_later = [{k: str(d.get(k) or "") for k in ("id", "name", "command", "file")}
                           for d in s.startup_later if isinstance(d, dict) and d.get("id")][:50]
        if s.network_tests:  # (only read in when there's something: Rakiza Core Network isn't loaded otherwise)
            from .network import MAX_TESTS, SpeedResult
            s.network_tests = [r.as_dict() for r in (SpeedResult.from_dict(d) for d in s.network_tests
                                                     if isinstance(d, dict)) if r is not None][-MAX_TESTS:]
        s.colors_history = [h.upper() for h in s.colors_history if isinstance(h, str) and len(h) == 7
                            and h[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in h[1:])][:24]
        if s.quick_menu_key == s.quick_wheel_key and s.quick_menu_key != "off":
            s.quick_wheel_key = defaults.quick_wheel_key if s.quick_menu_key != defaults.quick_wheel_key else "off"
        if s.ontop_key != "off" and (not hotkey_ok(s.ontop_key)
                                     or s.ontop_key in (s.quick_menu_key, s.quick_wheel_key)):
            s.ontop_key = "off"
        if not s.known_tools and not s.first_run:  # from before tools could be switched off: the tools they had
            from .tools import ORIGINAL
            s.known_tools = list(ORIGINAL)
        if not isinstance(s.last_action.get("key"), str) or not isinstance(s.last_action.get("params", {}), dict):
            s.last_action = {}
        return s

    def save(self):
        if UNREADABLE:
            log.warning("settings not saved: settings.json couldn't be read at start")
            return
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            target = CONFIG_DIR / "settings.json"
            tmp = target.with_suffix(".tmp")
            data = asdict(self)
            if HELD:
                data.update(HELD)  # unsaved changes in the window don't reach the disk
            tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
            os.replace(tmp, target)  # never leaves a half-written settings file
        except OSError:
            log.exception("could not save settings")

    def options(self, rename_base: str = "", rename_start: int = 1) -> Options:
        folder = Path(self.output_folder) if self.save_mode == "folder" else None
        return Options(output_folder=folder, jpg_quality=self.jpg_quality,
                       rename_base=rename_base, rename_start=rename_start, gpu=bool(self.video_gpu),
                       keep_dates=bool(self.keep_dates), video_crf=VIDEO_CRF.get(self.video_quality, 20),
                       video_max=int(self.video_size) if self.video_size.isdigit() else 0,
                       video_codec=self.video_codec,
                       audio_quality=self.audio_quality)

    @property
    def shortcut_label(self) -> str:
        from .i18n import tr
        return tr(SHORTCUT_LABELS.get(self.shortcut, "Shift"))


# ----------------------------------------------------------------------------- start with Windows

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


def app_command(*args: str) -> str:
    """Command line that starts this copy of Rakiza Core with the given arguments."""
    if getattr(sys, "frozen", False):
        base = f'"{sys.executable}"'
    else:
        pyw = Path(sys.executable).with_name("pythonw.exe")
        main_py = Path(__file__).resolve().parent.parent / "main.py"
        base = f'"{pyw if pyw.exists() else sys.executable}" "{main_py}"'
    return " ".join([base, *args])


def app_icon() -> str:
    return sys.executable if getattr(sys, "frozen", False) else ""


def launch_command() -> str:
    return app_command("--background")


def startup_enabled() -> bool:
    """Rakiza Core starts with Windows: its entry is there, and it isn't switched off (in Task Manager or
    Rakiza Core Startup)."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, KEEP_ID)
    except OSError:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVED) as k:
            note = winreg.QueryValueEx(k, KEEP_ID)[0]
        return not (isinstance(note, bytes) and note[:1] and note[0] & 1)
    except OSError:
        return True


def _clear_off_note():
    """Switched off in Task Manager (or Rakiza Core Startup) earlier: switching it on here means on."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVED, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
            note = winreg.QueryValueEx(k, KEEP_ID)[0]
            if isinstance(note, bytes) and note[:1] and note[0] & 1:
                winreg.SetValueEx(k, KEEP_ID, 0, winreg.REG_BINARY, bytes([2]) + bytes(11))
    except OSError:
        pass


def remove_old_startup_entry() -> bool:
    """Removes the start-with-Windows entry made by versions before 1.7.0 (the old name).
    True if there was one, so the new entry can take its place."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
            winreg.QueryValueEx(k, LEGACY_NAME)
            winreg.DeleteValue(k, LEGACY_NAME)
            return True
    except OSError:
        return False


def set_startup(on: bool):
    import winreg
    try:
        if on:  # (an account that never had anything start with Windows may have no Run key yet: it's made)
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, KEEP_ID, 0, winreg.REG_SZ, launch_command())
            _clear_off_note()
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, KEEP_ID)
            except FileNotFoundError:  # (no Run key or no entry: nothing starts with Windows already)
                pass
    except OSError:
        log.exception("could not change startup setting")


# ----------------------------------------------------------------------------- uninstall

def installed_uninstaller() -> Path | None:
    """The installer's uninstall program, or None for the portable / from-source version."""
    if not getattr(sys, "frozen", False):
        return None
    here = Path(sys.executable).resolve().parent
    registered = _registered_uninstaller()  # (the one Windows' list of apps runs)
    if registered is not None and registered.parent == here and registered.is_file():
        return registered
    # (an update cut off half-way can leave an unins000.exe of its own; Setup then writes unins001.exe: the
    # newest one that has its uninstall data is the real one)
    found = [p for p in sorted(here.glob("unins*.exe")) if p.with_suffix(".dat").is_file()]
    return found[-1] if found else None


def _registered_uninstaller() -> Path | None:
    if os.name != "nt":
        return None
    import winreg
    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{D08578D1-4B3E-404B-B56C-3FDF83BAFAE2}_is1"
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
                value = str(winreg.QueryValueEx(k, "UninstallString")[0]).strip()
        except OSError:
            continue
        path = value[1:].split('"', 1)[0] if value.startswith('"') else value.split(" ", 1)[0]
        if path:
            try:
                return Path(path).resolve()
            except OSError:
                continue
    return None


def remove_user_data():
    """Portable version clean-up: settings, logs, the startup entry and the right-click menu."""
    from . import assoc, shellmenu
    set_startup(False)
    try:
        shellmenu.remove()
    except Exception:
        log.exception("could not remove the right-click menu")
    try:
        assoc.unregister()  # "Open with" for archives
    except Exception:
        log.exception("could not remove opening archives with Rakiza Core")
    logging.shutdown()
    shutil.rmtree(CONFIG_DIR, ignore_errors=True)
    # LOG_DIR also holds the backups of apps removed with Rakiza Core ("Uninstall backups"): those are
    # the person's files, so they stay (they can be deleted from the Apps page, or by hand)
    try:
        items = list(LOG_DIR.iterdir())
    except OSError:
        items = []
    for item in items:
        if item.name == "Uninstall backups" and any(item.iterdir()):
            continue
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            try:
                item.unlink()
            except OSError:
                pass
    try:
        LOG_DIR.rmdir()  # only if nothing is left
    except OSError:
        pass
