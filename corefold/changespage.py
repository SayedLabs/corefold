"""Rakiza Core Changes in the window: how things stand, what changed lately, and the files that came and went.

The page reads what the small copy that looks wrote down (changes.py), and asks for a new look when it's opened.
It says what it looked at and what it can't see; it never says a PC is safe, and never that it isn't."""
from __future__ import annotations

import logging
import ntpath
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from . import changes, i18n, icons, sheet, work
from . import tools as all_tools
from .atomic.widgets import Group, IconButton, SettingRow
from .changes import (BROWSER, CHANGED, DEBUGGER, DEFENDER, HOSTS, LOOK, ONLINE, PORT, PROXY, REMOTE, REMOTE_TOOL,
                      SERVICE, START, STARTUP, STATE, TASK, WINLOGON, Item)
from .core import human_size, short_name
from .i18n import ltr, tr
from .theme import round_menu
from .timefmt import date_text, time_ago
from .winutil import reveal_in_explorer

if TYPE_CHECKING:
    from .app import Controller

log = logging.getLogger("corefold")

MAX_ROWS = 120       # lines of the diary shown (the newest)
BURST = 5            # more lines than this from one look are folded under "… more from the same moment"
FILES_SHOWN = 8
LOOK_AGAIN_AFTER_S = 60    # opening the page again sooner than this shows the last look as it is
POLL_MS = 400
LOOK_LIMIT_S = 180

ICONS = {STARTUP: "rocket", TASK: "timer", SERVICE: "settings", ONLINE: "globe", PORT: "link",
         WINLOGON: "warning", DEBUGGER: "warning", START: "rocket", HOSTS: "navigation", PROXY: "arrow_swap",
         DEFENDER: "shield_dismiss", REMOTE: "desktop", REMOTE_TOOL: "desktop", BROWSER: "puzzle_piece"}


def _para(text: str) -> str:
    """In Arabic, a line that starts with a Latin name still reads (and lines up) right to left."""
    return "\u200f" + text if text and i18n.is_rtl() else text


def _label(text: str, name: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    lab.setTextFormat(Qt.PlainText)   # (names and addresses read from the PC: never as rich text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    if wrap:
        lab.setMinimumWidth(1)
    return lab


# ----------------------------------------------------------------------------- the words

def title_of(i: Item) -> str:
    """What happened, or how the thing stands, in one plain line."""
    name = ltr(short_name(i.name, 60))
    changed = i.what == CHANGED
    if i.kind == STARTUP:
        return (tr("{name} starts with Windows, and its file is a different one now", name=name) if changed
                else tr("{name} now starts with Windows", name=name))
    if i.kind == TASK:
        return (tr("The scheduled task {name} runs a different file now", name=name) if changed
                else tr("New scheduled task: {name}", name=name))
    if i.kind == SERVICE and i.detail == "driver":
        return (tr("The driver {name} is a different file now", name=name) if changed
                else tr("New driver: {name}", name=name))
    if i.kind == SERVICE:
        return (tr("The service {name} runs a different file now", name=name) if changed
                else tr("New service: {name}", name=name))
    if i.kind == ONLINE:
        return tr("{name} used the internet for the first time", name=name)
    if i.kind == PORT:
        return tr("Other devices can now reach {name} (port {port})", name=name, port=ltr(i.detail))
    if i.kind == WINLOGON:
        return tr("Something runs in place of a part of Windows at sign-in ({name})", name=name)
    if i.kind == DEBUGGER:
        return tr("Something runs in place of {name}", name=name)
    if i.kind == START:
        return tr("Starts with Windows from a less common place ({name})", name=name)
    if i.kind == HOSTS:
        return tr("{name} is sent to another address on this PC", name=name)
    if i.kind == PROXY:
        return (tr("Your internet settings come from a script") if i.name == "pac"
                else tr("Your internet goes through a proxy"))
    if i.kind == DEFENDER:
        return tr("A setting switches part of Microsoft Defender off")
    if i.kind == REMOTE:
        return tr("Remote Desktop is switched on")
    if i.kind == REMOTE_TOOL:
        return tr("{name} is running: it lets someone use this PC from far away", name=name)
    if i.kind == BROWSER:
        return (tr("{name} has an add-on installed by a policy", name=name) if i.place == "extension"
                else tr("{name} has a setting fixed by a policy", name=name))
    return name


def place_words(place: str) -> str:
    return {"temp": tr("In a temporary folder"), "downloads": tr("In Downloads"), "desktop": tr("On the Desktop"),
            "public": tr("In the Public folder"), "appdata": tr("In AppData"), "programdata": tr("In ProgramData"),
            "recycle": tr("In the Recycle Bin")}.get(place, "")


def signed_words(signed: str, signer: str) -> str:
    if signed == changes.SIGNED and signer:
        return tr("Signed by {name}", name=ltr(short_name(signer, 50)))
    if signed and signed != changes.SIGNED:
        return tr("Not signed")
    return ""


def line_of(i: Item, when: bool = True) -> str:
    """The line under it: who signed its file, where the file is, and what it runs or points to."""
    bits = [signed_words(i.signed, i.signer)]
    if i.kind not in (START, BROWSER):   # (theirs says which start place or which setting: not a folder)
        bits.append(place_words(i.place))
    if i.kind in (HOSTS, PROXY, BROWSER, WINLOGON, DEBUGGER, START) and i.detail:
        bits.append(ltr(short_name(i.detail, 70)))
    elif i.path:
        bits.append(ltr(short_name(i.path, 70)))
    if when and i.t:
        bits.append(time_ago(i.t))
    return _para("  ·  ".join(b for b in bits if b))


def explain(i: Item) -> str:
    """What this kind of thing is, when it's ordinary, and what can be done about it."""
    return {
        STARTUP: tr("It starts by itself every time you sign in. Installing a program often adds one. If you "
                    "don't know it, switch it off: nothing is deleted, and you can switch it back on in Startup."),
        TASK: tr("Windows runs it by itself at set times. Programs add these to update themselves. If you don't "
                 "know it, switch it off: nothing is deleted, and you can switch it back on in Startup."),
        SERVICE: tr("A service runs in the background with no window. Installing a program or a driver adds "
                    "them. Rakiza Core doesn't switch services off."),
        ONLINE: tr("This is the first time Rakiza Core saw it use the internet. That's ordinary for a program "
                   "you installed or opened for the first time."),
        PORT: tr("Other devices on your network can connect to it. That's ordinary for sharing, games and "
                 "printers. Windows' firewall decides who gets through."),
        WINLOGON: tr("Windows starts this in place of, or next to, its own part when you sign in. Very few "
                     "programs do this on purpose. If you didn't set it up, ask someone you trust to look."),
        DEBUGGER: tr("Windows starts this whenever that program is opened, in its place. A few tools do it on "
                     "purpose (a replacement for Task Manager, for example). If you didn't set it up, ask "
                     "someone you trust to look."),
        START: tr("A less common way of starting with Windows. Organisations and a few programs use it."),
        HOSTS: tr("A file on this PC decides where this site's name leads, before the internet is asked. Work "
                  "set-ups and ad blockers use it; so does anything that wants to show you a copy of a site."),
        PROXY: tr("What your browsers send goes through this address first. That's ordinary at work or school, "
                  "and with some VPN and filter programs."),
        DEFENDER: tr("A setting, and not the switch in Windows Security, turns part of Defender off. Another "
                     "antivirus or an organisation does that. If neither is true here, open Windows Security "
                     "and look."),
        REMOTE: tr("Someone who knows a password of this PC can sign in to it from another computer. Fine if you "
                   "use it. If you don't, switch it off in Windows' settings, under System, Remote Desktop."),
        REMOTE_TOOL: tr("It lets someone see and use this PC from far away. Fine when you or someone helping you "
                        "started it. Nobody honest phones you to ask you to install one."),
        BROWSER: tr("It's set by a policy, so the browser's own settings can't change it. That's ordinary on a "
                    "PC from work or school."),
    }.get(i.kind, "")


def facts(i: Item) -> str:
    """Everything known about it, a line each (for the details sheet, and for copying)."""
    lines = []
    if i.path:
        lines.append(tr("File: {text}", text=ltr(i.path)))
    if i.detail and i.detail != i.path:
        lines.append(tr("Details: {text}", text=ltr(short_name(i.detail, 300))))
    for words in (signed_words(i.signed, i.signer), place_words(i.place) if i.kind not in (START, BROWSER) else ""):
        if words:
            lines.append(words)
    if i.t:
        lines.append(tr("Noticed: {date}", date=f"{date_text(i.t, long=True)}, {time.strftime('%H:%M', time.localtime(i.t))}"))
    return "\n".join(_para(x) for x in lines)


def day_title(t: float, now: float | None = None) -> str:
    now = time.time() if now is None else now
    day, today = time.localtime(t)[:3], time.localtime(now)[:3]
    if day == today:
        return tr("Today")
    if day == time.localtime(now - 86400)[:3]:
        return tr("Yesterday")
    return date_text(t, long=True)


def cant_see() -> str:
    """Always on the page: where this stops."""
    return tr("What this page can't see: a program that ran once and left nothing behind, what happened between "
              "two looks, anything a program with administrator rights hides, the other accounts on this PC, and "
              "which program changed a file.")


def headline(last: dict, since: float, worth: int) -> str:
    """The top line: what was looked at and what was found. Never "safe", never "at risk"."""
    if not last:
        return tr("Taking the first look…")
    if worth == 1:
        return tr("1 thing worth a look")
    if worth > 1:
        return tr("Worth a look: {count}", count=worth)
    if last.get("first"):
        return tr("First look done. Rakiza Core noted what's here now; what's new from here on shows below.")
    return tr("Nothing new in what starts with Windows, the network or Windows' protection settings since "
              "{date}", date=date_text(since, long=True))


# ----------------------------------------------------------------------------- rows

class ItemRow(QWidget):
    """One change, or one thing as it stands: its icon, what it is, a line about it, "Details" and a "…" menu."""

    def __init__(self, page: "ChangesPage", item: Item, standing: bool = False, mine: bool = False):
        super().__init__()
        self.page, self.item, self.standing, self.mine = page, item, standing, mine
        theme = page.c.theme
        tile = QLabel()
        tile.setFixedSize(28, 28)
        tile.setAlignment(Qt.AlignCenter)
        tile.setPixmap(icons.pixmap(ICONS.get(item.kind, "info"), 20, theme.muted, self.devicePixelRatioF()))
        details = QPushButton(tr("Details"))
        details.setObjectName("chipButton")
        details.setCursor(Qt.PointingHandCursor)
        details.setAccessibleName(tr("Details") + ": " + title_of(item))
        details.clicked.connect(lambda: page.show_details(self))
        self.more = more = IconButton(tr("More"), 30)
        more.setIcon(icons.icon("more_horizontal", theme.muted))
        more.clicked.connect(lambda: self._menu(more))
        controls = QWidget()
        h = QHBoxLayout(controls)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(details)
        h.addWidget(more)
        self.row = SettingRow(_para(title_of(item)), line_of(item, when=not standing), controls, tile)
        self.row.title.setTextFormat(Qt.PlainText)
        self.row.title.setMinimumWidth(1)
        self.row.description.setTextFormat(Qt.PlainText)
        self.row.description.setMinimumWidth(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.row)
        pills = QHBoxLayout()
        pills.setContentsMargins(0, 4, 0, 0)
        pills.setSpacing(6)
        for shown, text, name in ((item.level == LOOK and not mine, tr("Worth a look"), "chip"),
                                  (item.level != LOOK and not standing, tr("Good to know"), "badge"),
                                  (mine, tr("You said this was you"), "badge")):
            if shown:
                pills.addWidget(_label(text, name))
        if pills.count():
            pills.addStretch()
            self.row.layout().itemAt(1).layout().addLayout(pills)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self._menu(None, self.mapToGlobal(pos)))

    def _menu(self, button: QPushButton | None, pos=None):
        i, page = self.item, self.page
        muted = page.c.theme.muted
        m = QMenu(self)
        round_menu(m)
        if not self.standing:
            if self.mine:
                m.addAction(icons.icon("arrow_undo", muted), tr("This wasn't me after all"),
                            lambda: page.set_mine(i, False))
            else:
                m.addAction(icons.icon("checkmark", muted), tr("This was me"), lambda: page.set_mine(i, True))
        if page.can_switch_off(i):
            m.addAction(icons.icon("power", muted), tr("Switch it off"), lambda: page.switch_off(i))
        if i.kind in (STARTUP, TASK) and all_tools.is_on(page.c.settings, "startup"):
            m.addAction(icons.icon("rocket", muted), tr("Show in Startup"), lambda: page.open_tool("Startup"))
        if i.kind in (ONLINE, PORT) and all_tools.is_on(page.c.settings, "network"):
            m.addAction(icons.icon("globe", muted), tr("Show in Network"), lambda: page.open_tool("Network"))
        go = m.addAction(icons.icon("folder_open", muted), tr("Show in folder"))
        go.setEnabled(bool(i.path) and os.path.exists(i.path))
        go.triggered.connect(lambda: reveal_in_explorer(Path(i.path)))
        m.addAction(icons.icon("copy", muted), tr("Copy the details"),
                    lambda: QGuiApplication.clipboard().setText(title_of(i) + "\n" + facts(i)))
        m.addAction(icons.icon("search", muted), tr("Search the web for “{text}”", text=short_name(i.name, 40)),
                    lambda: page.search(i))
        m.addSeparator()
        m.addAction(icons.icon("speaker_mute", muted), tr("Don't mention this again"), lambda: page.set_quiet(i))
        if pos is None and button is not None:
            pos = button.mapToGlobal(button.rect().bottomLeft())
        sheet.menu(m, pos)
        sheet.forget(m)


class FileRow(QWidget):
    """A file that appeared, a file that was deleted, or a program running from an odd place."""

    def __init__(self, page: "ChangesPage", d: dict, kind: str):
        super().__init__()
        theme = page.c.theme
        name, path = str(d.get("name", "")), str(d.get("path", ""))
        bits = []
        if kind == "new":
            icon = "folder" if d.get("folder") else ("apps" if d.get("runs") else "document")
            bits.append(place_words(_place_of(path)))
            if d.get("from"):
                bits.append(tr("Downloaded from {place}", place=ltr(short_name(str(d["from"]), 40))))
            bits.append(signed_words(str(d.get("signed", "")), str(d.get("signer", ""))))
            if not d.get("folder"):
                bits.append(human_size(d.get("size", 0)))
        elif kind == "deleted":
            icon = "delete"
            bits += [tr("Was in {folder}", folder=ltr(short_name(ntpath.dirname(path), 60))),
                     human_size(d.get("size", 0))]
        else:
            icon = "apps"
            bits += [signed_words(str(d.get("signed", "")), str(d.get("signer", ""))),
                     place_words(str(d.get("place", ""))), ltr(short_name(path, 70))]
        if d.get("t"):
            bits.append(time_ago(float(d["t"])))
        tile = QLabel()
        tile.setFixedSize(28, 28)
        tile.setAlignment(Qt.AlignCenter)
        tile.setPixmap(icons.pixmap(icon, 20, theme.muted, self.devicePixelRatioF()))
        go = None
        if kind != "deleted":
            go = IconButton(tr("Show in folder"), 30)
            go.setIcon(icons.icon("folder_open", theme.muted))
            go.clicked.connect(lambda: reveal_in_explorer(Path(path)) if os.path.exists(path) else None)
        self.row = SettingRow(_para(ltr(short_name(name, 70))), _para("  ·  ".join(b for b in bits if b)), go, tile)
        for lab in (self.row.title, self.row.description):
            lab.setTextFormat(Qt.PlainText)
            lab.setMinimumWidth(1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.row)
        if kind == "new" and (d.get("looks_like") or d.get("flipped")):
            pills = QHBoxLayout()
            pills.setContentsMargins(0, 4, 0, 0)
            pills.addWidget(_label(tr("A program whose name looks like another kind of file"), "chip"))
            pills.addStretch()
            self.row.layout().itemAt(1).layout().addLayout(pills)
        self.setToolTip(ltr(path))


def _place_of(path: str) -> str:
    try:
        from .scan import where_it_is
        return where_it_is(path)
    except Exception:
        return ""


def _clear(layout):
    while layout.count():
        it = layout.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()


class _Part(QWidget):
    """A heading, a line about it, and what's under it."""

    def __init__(self, title: str, about: str = "", first: bool = False):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 4 if first else 14, 0, 0)
        self.lay.setSpacing(4)
        self.head = QHBoxLayout()
        self.head.setSpacing(8)
        self.title = _label(title, "section")
        self.head.addWidget(self.title, 1)
        self.lay.addLayout(self.head)
        self.about = _label(about, "subtle", wrap=True)
        self.lay.addWidget(self.about)
        self.about.setVisible(bool(about))   # (after it's in the page: shown before, it's a window of its own)
        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        self.lay.addLayout(self.body)


# ----------------------------------------------------------------------------- the page

class ChangesPage(QWidget):
    """Rakiza Core Changes in the window."""

    def __init__(self, controller: "Controller", header, record: changes.Record | None = None, start_look=None):
        super().__init__()
        self.c = controller
        self.record = record or changes.Record()
        self.start_look = start_look or changes.start_look
        self.proc = None
        self.proc_since = 0.0
        self.job = None
        self.switching: list = []
        self.show_only = ""        # "" = everything, "look" = only what's worth a look
        self.data: dict = {}
        self.rows: list[ItemRow] = []
        self.standing_rows: list[ItemRow] = []
        self.poll = QTimer(self, interval=POLL_MS)
        self.poll.timeout.connect(self._poll)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(10)
        lay.addLayout(header)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.headline = _label("", "h2", wrap=True)
        top.addWidget(self.headline, 1)
        self.looking = _label(tr("Looking…"), "muted")
        self.looking.hide()
        top.addWidget(self.looking)
        self.refresh_btn = IconButton(tr("Look again"))
        self.refresh_btn.setIcon(icons.icon("arrow_clockwise", self.c.theme.muted))
        self.refresh_btn.clicked.connect(lambda: self.look_again(force=True))
        top.addWidget(self.refresh_btn)
        lay.addLayout(top)
        self.scope = _label("", "subtle", wrap=True)
        lay.addWidget(self.scope)
        self.problem = _label("", "warning", wrap=True)
        self.problem.hide()
        lay.addWidget(self.problem)
        holder = QWidget()
        holder.setObjectName("scrollContent")
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        self.standing = _Part(tr("How things stand now"),
                              tr("Settings that decide who can reach this PC and where it sends you, as they are "
                                 "right now. Anything already there before Rakiza Core's first look shows here "
                                 "too."), first=True)
        hl.addWidget(self.standing)
        self.diary = _Part(tr("What changed"),
                           tr("What's new since Rakiza Core's first look: programs that start with Windows, "
                              "scheduled tasks, services, programs using the internet, and ports other devices "
                              "can reach."))
        self.filters = QButtonGroup(self)
        self.filters.setExclusive(True)
        self.filter_buttons: dict[str, QPushButton] = {}
        for key, text in (("", tr("All")), ("look", tr("Worth a look"))):
            b = QPushButton(text)
            b.setObjectName("subtab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(key == "")
            b.clicked.connect(lambda _=False, k=key: self._filter(k))
            self.filters.addButton(b)
            self.filter_buttons[key] = b
            self.diary.head.addWidget(b)
        hl.addWidget(self.diary)
        self.files = _Part(tr("Files"),
                           tr("Read when this page opens, and not kept. Windows keeps no list of moved files that "
                              "an ordinary program can read, so moves can't be shown; deleted means sent to your "
                              "Recycle Bin."))
        hl.addWidget(self.files)
        hl.addStretch()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidget(holder)
        self.scroll.viewport().setAutoFillBackground(False)
        lay.addWidget(self.scroll, 1)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.quiet_btn = QPushButton("")
        self.quiet_btn.setObjectName("flat")
        self.quiet_btn.setCursor(Qt.PointingHandCursor)
        self.quiet_btn.clicked.connect(self._quiet_menu)
        self.quiet_btn.hide()
        foot.addWidget(self.quiet_btn)
        foot.addStretch()
        self.kept = _label(tr("Kept on this PC only, for {count} days.", count=changes.KEEP_DAYS), "muted")
        foot.addWidget(self.kept)
        self.clear_btn = QPushButton(tr("Clear the diary"))
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.clicked.connect(self.clear)
        foot.addWidget(self.clear_btn)
        lay.addLayout(foot)
        lay.addWidget(_label(cant_see(), "subtle", wrap=True))
        self.reload()

    # ---- reading what's written down (off the window's thread: the diary is a file)

    def ensure_loaded(self):
        """The page was opened: show what's written down, and take a new look."""
        self.reload()
        self.look_again()

    def looked(self):
        """A look just finished (the one after signing in): show it."""
        if self.proc is None:
            self.reload()

    def reload(self):
        record = self.record

        def read(_progress):
            return {"last": record.last(), "events": record.events(), "marks": record.marks(),
                    "first": record.baseline().get("first", 0)}
        self.job = work.run(read, lambda _: None, self._read, name="corefold-changes-read")

    def _read(self, result):
        if not work.alive(self):
            return
        if isinstance(result, Exception):
            log.warning("couldn't read the diary of changes: %s", result)
            return
        self.data = result
        self.fill()

    # ---- taking a look (a small copy of Rakiza Core that reads and quits)

    def look_again(self, force: bool = False):
        if self.proc is not None:
            return
        last = self.data.get("last") or self.record.last()
        if not force and time.time() - float(last.get("files_t", 0) or 0) < LOOK_AGAIN_AFTER_S:
            return
        self.problem.hide()
        self.proc = self.start_look(True)
        if self.proc is None:
            self._say(tr("Rakiza Core couldn't take a look just now."))
            return
        self.proc_since = time.monotonic()
        self.refresh_btn.setEnabled(False)
        self.looking.show()
        self.poll.start()

    def _poll(self):
        proc = self.proc
        if proc is None:
            self.poll.stop()
            return
        code = proc.poll()
        if code is None:
            if time.monotonic() - self.proc_since < LOOK_LIMIT_S:
                return
            try:
                proc.kill()
            except OSError:
                pass
            code = 1
        self.poll.stop()
        self.proc = None
        self.refresh_btn.setEnabled(True)
        self.looking.hide()
        if code != 0:
            self._say(tr("Rakiza Core couldn't take a look just now."))
        self.reload()

    def hideEvent(self, e):
        super().hideEvent(e)
        if self.proc is None:
            self.poll.stop()

    def _say(self, text: str):
        self.problem.setText(text)
        self.problem.show()

    # ---- showing it

    def _filter(self, key: str):
        self.show_only = key
        self.fill()

    def fill(self):
        last, events, marks = self.data.get("last") or {}, self.data.get("events") or [], self.data.get("marks") or {}
        quiet, mine = marks.get("quiet", {}), marks.get("mine", {})
        # how things stand
        _clear(self.standing.body)
        self.standing_rows = []
        standing = [i for i in (Item.from_dict(d) for d in last.get("state", [])) if i is not None
                    and i.mark not in quiet]
        if standing:
            group = Group()
            for i in sorted(standing, key=lambda i: (i.level != LOOK, i.kind, i.name.lower())):
                self.standing_rows.append(group.add(ItemRow(self, i, standing=True)))
            self.standing.body.addWidget(group)
        elif last:
            self.standing.body.addWidget(_label(tr(
                "Nothing is set in these places right now: nothing runs in place of a part of Windows, no "
                "well-known site is sent elsewhere, no proxy, Microsoft Defender isn't switched off by a "
                "setting, Remote Desktop is off, no remote-control program is running, and no browser add-on "
                "is installed by a policy."), "muted", wrap=True))
        # what changed
        _clear(self.diary.body)
        self.rows = []
        shown = [i for i in events if i.mark not in quiet]
        worth_events = [i for i in shown if i.level == LOOK and i.id not in mine]
        worth = len({i.mark for i in worth_events} | {i.mark for i in standing if i.level == LOOK})
        for b in self.filter_buttons.values():
            b.setVisible(bool(shown))
        if self.show_only == "look":
            shown = worth_events
        total = len(shown)
        shown = shown[:MAX_ROWS]
        if not shown:
            if not last or last.get("first") and not events:
                text = tr("Nothing yet. The first look only notes what's already here, so what's new after it "
                          "can be told apart.")
            elif self.show_only == "look":
                text = tr("Nothing here is waiting for a look.")
            else:
                text = tr("Nothing new in the last {count} days.", count=changes.KEEP_DAYS)
            self.diary.body.addWidget(_label(text, "muted", wrap=True))
        day, group, at = None, None, 0
        while at < len(shown):
            i = shown[at]
            title = day_title(i.t)
            if title != day:
                day = title
                self.diary.body.addWidget(_label(day, "subtle"))
                group = Group()
                self.diary.body.addWidget(group)
            same = [j for j in shown[at:] if j.t == i.t and day_title(j.t) == day]
            same = same if shown[at:at + len(same)] == same else [i]
            folded: list[ItemRow] = []
            for n, j in enumerate(same):
                row = group.add(ItemRow(self, j, mine=j.id in mine))
                self.rows.append(row)
                if len(same) > BURST and n >= BURST - 1:
                    row.hide()
                    folded.append(row)
            if folded:
                more = QPushButton(tr("{count} more from the same moment", count=len(folded)))
                more.setObjectName("flat")
                more.setCursor(Qt.PointingHandCursor)
                more.clicked.connect(lambda _=False, rows=folded, b=more: ([r.show() for r in rows], b.hide()))
                group.add(more)
            at += len(same)
        if total > len(shown):
            self.diary.body.addWidget(_label(tr("Showing the newest {count} of {total}.", count=len(shown),
                                                total=total), "muted"))
        # files
        _clear(self.files.body)
        if "files_t" not in last:
            self.files.body.addWidget(_label(tr("Looking…") if self.proc is not None else
                                             tr("Not read yet."), "muted"))
        else:
            self._file_part(tr("New in Downloads and on the Desktop this week"), last.get("files_new", []), "new",
                            tr("Nothing new there this week."))
            self._file_part(tr("Deleted this week (in your Recycle Bin)"), last.get("files_deleted", []),
                            "deleted", tr("Nothing went to your Recycle Bin this week."))
            running = last.get("running") or {}
            odd = running.get("odd", [])
            words = tr("Programs running right now: {count}.", count=int(running.get("count", 0)))
            words += " " + (tr("All of them run from where programs are normally installed.") if not odd else
                            tr("These run from somewhere else, which is ordinary for portable programs and "
                               "installers:"))
            self._file_part(tr("Running now"), odd, "running", "", words)
        # the top and the bottom
        since = max(float(self.data.get("first") or 0), time.time() - changes.KEEP_DAYS * 86400)
        self.headline.setText(headline(last, since, worth))
        if last.get("t"):
            scope = tr("Last look: {when}.", when=time_ago(float(last["t"])))
            if last.get("problems"):
                scope += " " + tr("Some things couldn't be read this time.")
            self.scope.setText(scope)
        self.scope.setVisible(bool(last.get("t")))
        hidden = len(quiet)
        self.quiet_btn.setText(tr("Not mentioned, as you asked: {count}", count=hidden))
        self.quiet_btn.setVisible(hidden > 0)
        self.clear_btn.setEnabled(bool(events) or bool(last))

    def _file_part(self, title: str, items: list, kind: str, empty: str, about: str = ""):
        self.files.body.addWidget(_label(title, "subtle"))
        if about:
            self.files.body.addWidget(_label(about, "muted", wrap=True))
        items = [d for d in items if isinstance(d, dict)]
        if not items:
            if empty:
                self.files.body.addWidget(_label(empty, "muted", wrap=True))
            return
        group = Group()
        folded = []
        for n, d in enumerate(items):
            row = group.add(FileRow(self, d, kind))
            if n >= FILES_SHOWN:
                row.hide()
                folded.append(row)
        if folded:
            more = QPushButton(tr("Show all {count}", count=len(items)))
            more.setObjectName("flat")
            more.setCursor(Qt.PointingHandCursor)
            more.clicked.connect(lambda _=False, rows=folded, b=more: ([r.show() for r in rows], b.hide()))
            group.add(more)
        self.files.body.addWidget(group)

    # ---- what can be done with a line

    def show_details(self, row: ItemRow):
        i = row.item
        box = QMessageBox(QMessageBox.NoIcon, title_of(i), explain(i), parent=self)
        box.setTextFormat(Qt.PlainText)
        box.setInformativeText(facts(i))
        off = box.addButton(tr("Switch it off"), QMessageBox.ActionRole) if self.can_switch_off(i) else None
        me = None
        if not row.standing and not row.mine:
            me = box.addButton(tr("This was me"), QMessageBox.ActionRole)
        quiet = box.addButton(tr("Don't mention this again"), QMessageBox.ActionRole) if row.standing else None
        close = box.addButton(tr("Close"), QMessageBox.RejectRole)
        box.setEscapeButton(close)
        sheet.run(box)
        chosen = box.clickedButton()
        box.deleteLater()
        if chosen is None or chosen is close:
            return
        if chosen is off:
            self.switch_off(i)
        elif chosen is me:
            self.set_mine(i, True)
        elif chosen is quiet:
            self.set_quiet(i)

    def set_mine(self, i: Item, mine: bool):
        self.record.set_mine(i.id, mine)
        self.reload()

    def set_quiet(self, i: Item, quiet: bool = True):
        self.record.set_quiet(i.mark, quiet, name=title_of(i))
        self.reload()

    def _quiet_menu(self):
        """What's kept quiet, each with the way to hear about it again."""
        quiet = (self.data.get("marks") or {}).get("quiet", {})
        m = QMenu(self)
        round_menu(m)
        for mark, note in sorted(quiet.items(), key=lambda kv: str(kv[0])):
            name = note.get("name", "") if isinstance(note, dict) else ""
            name = short_name(name or mark.split("|", 1)[-1], 60)
            m.addAction(tr("Mention again: {name}", name=name),
                        lambda mark=mark: (self.record.set_quiet(mark, False), self.reload()))
        sheet.menu(m, self.quiet_btn.mapToGlobal(self.quiet_btn.rect().topLeft()), above=True)
        sheet.forget(m)

    def can_switch_off(self, i: Item) -> bool:
        return i.kind in (STARTUP, TASK) and bool(i.ref) and i.what != STATE

    def switch_off(self, i: Item):
        """Switches a startup entry off the way the Startup page does (Task Manager's way: nothing is deleted)."""
        def go(_progress):
            from . import startup
            for e in startup.list_entries():
                if e.id == i.ref:
                    if e.locked:
                        return "locked"
                    if not e.on:
                        return "off"
                    return startup.set_on(e, False)
            return "gone"
        job = work.run(go, lambda _: None, lambda result: self._switched(i, result),
                       name="corefold-changes-switch", busy=True)
        self.switching.append(job)

    def _switched(self, i: Item, result):
        self.switching = [j for j in self.switching if j.is_alive()]
        if not work.alive(self):
            return
        name = ltr(short_name(i.name, 60))
        if result is True:
            text = tr("{name} is switched off. Nothing was deleted: switch it back on in Startup any time.",
                      name=name)
            self.record.set_mine(i.id, True)
            self.reload()
        elif result == "off":
            text = tr("{name} is already switched off.", name=name)
        elif result == "gone":
            text = tr("{name} isn't there any more.", name=name)
        elif result == "locked":
            text = tr("{name} is set by your organisation, so it can't be switched off here.", name=name)
        else:
            if isinstance(result, Exception):
                log.warning("couldn't switch %s off: %s", i.key, result)
            text = tr("Windows didn't allow that change, so {name} is as it was.", name=name)
        self.c.toast.notify(tr("Changes"), text, linger_ms=7000)

    def open_tool(self, page: str):
        self.c.show_window(page)

    def search(self, i: Item):
        from .quickfind import search_url
        what = i.name if not i.path else f"{i.name} {ntpath.basename(i.path)}"
        QDesktopServices.openUrl(QUrl(search_url(self.c.settings.quick_search_engine, what)))

    def clear(self):
        if sheet.question(self, tr("Clear the diary?"),
                          tr("The list of what changed is emptied. What Rakiza Core has already seen is kept, so "
                             "old things don't come back as new."),
                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.record.clear()
        self.reload()
