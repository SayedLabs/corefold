"""Rakiza Core Changes: a short diary of what changed on this PC, in the places that matter.

It answers "what changed on my PC?", never "is my PC safe?": it can't know that, and it never says it.

Two kinds of things are read, all with a normal user's permissions and without the internet:
- how things stand now (state): something set to run instead of a part of Windows, the hosts file sending a
  well-known site elsewhere, a proxy, Microsoft Defender switched off by a policy, Remote Desktop switched on,
  a remote-control program running, a browser add-on installed by force. These need nothing to compare with,
  so they show from the very first look;
- what's new since the last look (first seen): a program that starts with Windows, a scheduled task, a service,
  a program using the internet, a port other devices can reach. The first look only learns what's there.

A look is taken by a small copy of Rakiza Core that starts, reads, writes what it found and quits
(RakizaCore.exe --changes-look), so nothing it needs stays in the memory of the copy waiting in the tray. What's
new goes into a diary kept on this PC for 30 days (journal.jsonl), next to what has been seen before
(baseline.json). The Startup and Network pages hand what they read to the same record (learn()), so the three
never tell different stories.

What it can't see is said on its page: a program that ran once and left nothing behind, anything between two
looks, what an administrator's or deeper program hides, other accounts, and which program changed a file.

No Qt here."""
from __future__ import annotations

import json
import logging
import ntpath
import os
import struct
import sys
import time
import uuid
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .core import APP_NAME

log = logging.getLogger("corefold")

ARG = "--changes-look"
FOLDER = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / APP_NAME / "Changes"
KEEP_DAYS = 30                   # the diary goes back this far
MAX_EVENTS = 3000
MAX_SEEN = 5000                  # programs remembered as seen online (the oldest are forgotten first)
MAX_SIGNATURES = 4000
FILE_DAYS = 7                    # "new this week", "deleted lately"
MAX_FILES = 60
LOCK_WAIT_S = 3.0
LOCK_STALE_S = 60.0

LOOK, NOTE = "look", "note"      # worth a look / good to know
NEW, CHANGED, STATE = "new", "changed", "state"

# what's new since the last look
STARTUP, TASK, SERVICE, ONLINE, PORT = "startup", "task", "service", "online", "port"
FIRST_SEEN = (STARTUP, TASK, SERVICE, ONLINE, PORT)
WHOLE_LISTS = (STARTUP, TASK, SERVICE)   # read whole every look: what's gone is forgotten, so it's new if it's back
# how things stand now
WINLOGON, DEBUGGER, START, HOSTS, PROXY, DEFENDER, REMOTE, REMOTE_TOOL, BROWSER = (
    "winlogon", "debugger", "start", "hosts", "proxy", "defender", "remote", "remote_tool", "browser")
# a change in these is said with a notice too (at most one a day): everything else waits on the page
TOP = (WINLOGON, DEBUGGER, HOSTS, DEFENDER, REMOTE)

# programs that let someone else use this PC from far away (their files' names, lower case): fine when it's
# yours, and the first thing a fake "support" caller asks to install
REMOTE_TOOLS = {"anydesk.exe": "AnyDesk", "teamviewer.exe": "TeamViewer", "teamviewer_service.exe": "TeamViewer",
                "rustdesk.exe": "RustDesk", "screenconnect.clientservice.exe": "ScreenConnect",
                "screenconnect.windowsclient.exe": "ScreenConnect", "srserver.exe": "Splashtop",
                "strwinclt.exe": "Splashtop", "ultraviewer_desktop.exe": "UltraViewer",
                "ultraviewer_service.exe": "UltraViewer", "logmein.exe": "LogMeIn", "supremo.exe": "Supremo",
                "supremoservice.exe": "Supremo", "aa_v3.exe": "Ammyy Admin", "remoting_host.exe": "Chrome Remote Desktop",
                "quickassist.exe": "Quick Assist", "winvnc.exe": "VNC", "tvnserver.exe": "TightVNC",
                "vncserver.exe": "VNC", "hoptoddesk.exe": "HopToDesk", "getscreen.exe": "Getscreen"}
# programs that run other things: one of these starting with Windows says nothing about what it runs
RUNNERS = {"rundll32.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "wscript.exe", "cscript.exe", "mshta.exe",
           "regsvr32.exe", "conhost.exe", "msiexec.exe"}
SIGNED, UNSIGNED = "signed", "unsigned"   # (trust.py's words)
USER_SERVICE_COPY = 0x80         # a service's Type: one person's copy of a per-user service (a new name each sign-in)
DRIVER_TYPES = 0x1 | 0x2 | 0x8   # kernel, file system, recognizer


@dataclass
class Item:
    """One thing a look found: something new, something changed, or how a thing stands."""
    kind: str
    key: str               # the same every time for the same thing ("HKCU-Run|Discord")
    name: str              # as shown
    path: str = ""         # its program's file
    detail: str = ""       # its command, address, port...
    signer: str = ""
    signed: str = ""       # trust.py's state ("" = not checked: no file to check)
    place: str = ""        # scan.where_it_is(): "temp", "downloads", "appdata"... ("" = an installed place)
    ref: str = ""          # its row on the Startup or Network page
    level: str = NOTE
    what: str = NEW
    t: float = 0.0
    id: str = ""           # (in the diary)
    seen: str = ""         # the name it's remembered under (its publisher and file when signed, so an update
    #                        into a new folder isn't a new program)

    def as_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in ("", 0.0)}

    @classmethod
    def from_dict(cls, d: dict) -> "Item | None":
        if not isinstance(d, dict) or not isinstance(d.get("kind"), str) or not isinstance(d.get("key"), str):
            return None
        names = {f.name: f.type for f in fields(cls)}
        clean = {}
        for k, v in d.items():
            if k not in names:
                continue
            if k == "t":
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    clean[k] = float(v)
            elif isinstance(v, str):
                clean[k] = v[:2000]
        clean.setdefault("name", clean["key"])
        return cls(**clean)

    @property
    def mark(self) -> str:
        """What "this is mine" and "don't mention again" remember it by."""
        return f"{self.kind}|{self.seen or self.key}"


# ----------------------------------------------------------------------------- small files, written whole

def _read_json(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def _write_json(path: Path, data) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        log.debug("couldn't write %s", path, exc_info=True)
        return False


class _Lock:
    """One writer at a time (the look in its own small copy, and the window's pages handing over what they
    read). A lock left behind by a copy that was stopped is taken over after a minute."""

    def __init__(self, folder: Path):
        self.path = folder / "lock"
        self.held = False

    def __enter__(self):
        end = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                os.close(os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                self.held = True
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > LOCK_STALE_S:
                        os.unlink(self.path)
                        continue
                except OSError:
                    pass
            except OSError:
                return self   # (can't lock here: go on without, a diary line is worth more than none)
            if time.monotonic() > end:
                return self
            time.sleep(0.05)

    def __exit__(self, *_):
        if self.held:
            try:
                os.unlink(self.path)
            except OSError:
                pass
        return False


# ----------------------------------------------------------------------------- signatures, kept between looks

class Signatures:
    """Each program file's signature, kept on the disk under the file's size and time: checking one means
    reading the whole file, and a look in a fresh copy would do that again for every program every time."""

    def __init__(self, folder: Path | None = None, check=None):
        self.path = (folder or FOLDER) / "signatures.json"
        self.check = check       # (path) -> (state, signer); trust.signature when None
        self.kept: dict = _read_json(self.path, {})
        self.used: set[str] = set()
        self.changed = False

    @staticmethod
    def stamp(path: str) -> str:
        """A file's size and time ("" if it can't be read): the same until the file is changed or replaced."""
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            return ""
        return f"{st.st_size}:{st.st_mtime_ns}"

    def get(self, path: str) -> tuple[str, str]:
        """(state, signer) of a program file; ("", "") when there's no file to check."""
        if not path or not os.path.isabs(path):
            return "", ""
        stamp = self.stamp(path)
        if not stamp:
            return "", ""
        key = os.path.normcase(path)
        self.used.add(key)
        had = self.kept.get(key)
        if isinstance(had, list) and len(had) == 3 and had[0] == stamp:
            return str(had[1]), str(had[2])
        if self.check is not None:
            state, signer = self.check(path)
        else:
            from . import trust
            sig = trust.signature(path)
            state, signer = sig.state, sig.signer
        self.kept[key] = [stamp, state, signer]
        self.changed = True
        return state, signer

    def save(self):
        if not self.changed:
            return
        if len(self.kept) > MAX_SIGNATURES:   # (the ones this look didn't ask about go first)
            extra = [k for k in self.kept if k not in self.used][:len(self.kept) - MAX_SIGNATURES]
            for k in extra:
                del self.kept[k]
        _write_json(self.path, self.kept)
        self.changed = False


# ----------------------------------------------------------------------------- how much each thing matters

def fill(item: Item, sigs: Signatures, place_of=None) -> Item:
    """The item's signature and the kind of place its program is in, read once."""
    if item.path and not item.signed:
        item.signed, signer = sigs.get(item.path)
        item.signer = item.signer or signer
    if item.path and not item.place:
        if place_of is None:
            from .scan import where_it_is as place_of
        try:
            item.place = place_of(item.path)
        except Exception:
            item.place = ""
    return item


def remembered_as(item: Item) -> str:
    """The name a thing is remembered under. A list entry (startup, task, service) is its own name. A program
    seen online is its publisher and file when it's signed, so an update into a new folder (Discord, Teams)
    isn't a new program, and its file's place when it isn't."""
    if item.kind in (ONLINE, PORT):
        exe = ntpath.basename(item.path).lower() if item.path else ""
        who = f"signed|{item.signer.lower()}|{exe}" if item.signed == SIGNED and item.signer and exe else item.key
        return f"{who}|{item.detail}" if item.kind == PORT else who
    return item.key


def rate(item: Item, risky_ports=frozenset()) -> str:
    """LOOK or NOTE. Not being signed is never enough on its own: it takes an odd place, or being set to run
    by itself, as well. Programs signed by their maker in the places programs are installed stay "good to know"."""
    if item.what == STATE:
        if item.kind == PROXY:
            host = item.detail.split("=")[-1].split("//")[-1].lower()
            return NOTE if host.startswith(("127.", "localhost", "[::1]")) else LOOK
        return LOOK
    exe = ntpath.basename(item.path).lower() if item.path else ""
    unsigned = bool(item.path) and item.signed not in (SIGNED, "")
    if item.kind in (STARTUP, TASK):
        return LOOK if unsigned or exe in RUNNERS else NOTE   # (starting by itself is the second reason)
    if item.kind == SERVICE:
        return LOOK if unsigned else NOTE
    if item.kind == PORT:
        try:
            port = int(item.detail)
        except ValueError:
            port = 0
        return LOOK if port in risky_ports or (unsigned and bool(item.place)) else NOTE
    if item.kind == ONLINE:
        return LOOK if unsigned and bool(item.place) else NOTE
    return NOTE


# ----------------------------------------------------------------------------- the record: seen before, the diary

class Record:
    """What has been seen before (baseline.json), the diary of what was new (journal.jsonl) and what this
    person said about it (marks.json: "this is mine", "don't mention again")."""

    def __init__(self, folder: Path | None = None):
        self.folder = folder or FOLDER

    # --- seen before
    def baseline(self) -> dict:
        data = _read_json(self.folder / "baseline.json", {})
        seen = data.get("seen")
        data["seen"] = {k: v for k, v in seen.items() if isinstance(v, dict)} if isinstance(seen, dict) else {}
        state = data.get("state")
        data["state"] = [s for s in state if isinstance(s, str)] if isinstance(state, list) else None
        return data

    def learn(self, kind: str, items: list[Item], whole: bool = False, now: float | None = None,
              base: dict | None = None, sigs: "Signatures | None" = None, risky=frozenset()) -> list[Item]:
        """Takes in what was just read of one kind, and returns what's new or changed (rated, and written in the
        diary). The first time a kind is read nothing is new: there's nothing to compare with. whole: the list
        was read whole, so what's no longer in it is forgotten (it's new again if it comes back). Signatures are
        only read for what's new or changed, and for programs seen online (their publisher is their name here)."""
        now = time.time() if now is None else now
        own = base is None
        sigs = sigs or Signatures(self.folder)
        with (_Lock(self.folder) if own else _NoLock()):
            base = self.baseline() if own else base
            first = kind not in base["seen"]
            seen: dict = base["seen"].setdefault(kind, {})
            before = dict(seen)
            quiet = self.marks()["quiet"]
            fresh: list[Item] = []
            now_there = {}
            for item in items:
                if kind in (ONLINE, PORT):
                    fill(item, sigs)
                item.seen = remembered_as(item)
                stamp = Signatures.stamp(item.path) if item.path else ""
                had = seen.get(item.seen)
                now_there[item.seen] = stamp
                if had is None:
                    what = NEW
                elif stamp and had and stamp != had:
                    if fill(item, sigs).signed == SIGNED:
                        continue   # (its maker's update)
                    what = CHANGED   # (a file without a signature was replaced by another)
                else:
                    continue
                if first or item.mark in quiet:
                    continue
                fill(item, sigs)
                item.what, item.t, item.id = what, now, uuid.uuid4().hex[:12]
                item.level = rate(item, risky)
                fresh.append(item)
            if whole and now_there:
                seen.clear()
            seen.update(now_there)
            if len(seen) > MAX_SEEN:
                for k in list(seen)[:len(seen) - MAX_SEEN]:
                    del seen[k]
            if own:
                if seen != before or first:
                    base.setdefault("first", now)
                    _write_json(self.folder / "baseline.json", base)
                self.add(fresh)
                sigs.save()
        return fresh

    def learn_state(self, items: list[Item], now: float, base: dict) -> list[Item]:
        """How things stand: what stands now that didn't at the last look goes in the diary (nothing does the
        first time: it's all shown on the page as it stands anyway)."""
        before = base["state"]
        base["state"] = sorted({i.mark for i in items})
        if before is None:
            return []
        quiet = self.marks()["quiet"]
        fresh = []
        for i in items:
            if i.mark not in before and i.mark not in quiet:
                i.t, i.id = now, uuid.uuid4().hex[:12]
                fresh.append(i)
        return fresh

    # --- the diary
    def add(self, items: list[Item]):
        if not items:
            return
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.folder / "journal.jsonl", "a", encoding="utf-8") as f:
                for i in items:
                    f.write(json.dumps(i.as_dict(), ensure_ascii=False, separators=(",", ":")) + "\n")
        except OSError:
            log.debug("couldn't write the diary of changes", exc_info=True)

    def events(self, now: float | None = None) -> list[Item]:
        """The diary, newest first (lines too old or that can't be read are left out)."""
        now = time.time() if now is None else now
        try:
            lines = (self.folder / "journal.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out = []
        for line in lines[-MAX_EVENTS * 2:]:
            try:
                item = Item.from_dict(json.loads(line))
            except ValueError:
                continue
            if item is not None and item.id and now - item.t <= KEEP_DAYS * 86400:
                out.append(item)
        out.sort(key=lambda i: -i.t)
        return out[:MAX_EVENTS]

    def tidy(self, now: float | None = None):
        """Drops what's older than 30 days from the diary (written again whole, only when something goes)."""
        path = self.folder / "journal.jsonl"
        try:
            count = sum(1 for _ in open(path, encoding="utf-8"))
        except OSError:
            return
        kept = self.events(now)
        if len(kept) == count:
            return
        try:
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                for i in reversed(kept):
                    f.write(json.dumps(i.as_dict(), ensure_ascii=False, separators=(",", ":")) + "\n")
            os.replace(tmp, path)
        except OSError:
            log.debug("couldn't tidy the diary of changes", exc_info=True)

    def clear(self):
        """ "Clear the diary": the diary and the last look go. What's been seen before is kept (or everything
        there is would count as new at the next look), and so is what this person said not to mention."""
        for name in ("journal.jsonl", "last.json"):
            try:
                os.unlink(self.folder / name)
            except OSError:
                pass
        marks = self.marks()
        marks["mine"] = {}
        _write_json(self.folder / "marks.json", marks)

    # --- what this person said
    def marks(self) -> dict:
        data = _read_json(self.folder / "marks.json", {})
        return {k: (data.get(k) if isinstance(data.get(k), dict) else {}) for k in ("mine", "quiet")}

    def set_mine(self, event_id: str, mine: bool = True):
        """ "This was me": the line is folded away (it stays in the diary)."""
        marks = self.marks()
        if mine:
            marks["mine"][event_id] = round(time.time())
        else:
            marks["mine"].pop(event_id, None)
        _write_json(self.folder / "marks.json", marks)

    def set_quiet(self, mark: str, quiet: bool = True, name: str = ""):
        """ "Don't mention this again", and taking that back (its name is kept, to show what's kept quiet)."""
        marks = self.marks()
        if quiet:
            marks["quiet"][mark] = {"t": round(time.time()), "name": name[:200]}
        else:
            marks["quiet"].pop(mark, None)
        _write_json(self.folder / "marks.json", marks)

    # --- the last look, for the page to show at once
    def last(self) -> dict:
        return _read_json(self.folder / "last.json", {})


class _NoLock:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


# ----------------------------------------------------------------------------- reading this PC

class Readers:
    """What a look reads from Windows. Each returns plain Items; a test hands look() its own."""

    def startup(self) -> list[Item] | None:
        """Everything that starts with Windows: the Run keys, the Startup folders, Store apps, and scheduled tasks
        that run at sign-in or start-up (None: couldn't be read, so nothing is concluded)."""
        from . import startup
        return [startup_item(e) for e in startup.list_entries() if not e.own]

    def services(self) -> list[Item] | None:
        from . import scan
        try:
            import winreg
        except ImportError:
            return None
        base = r"SYSTEM\CurrentControlSet\Services"
        programs = dict(scan.service_programs())
        out = []
        for name, image in programs.items():
            values = scan._reg_values(winreg.HKEY_LOCAL_MACHINE, base + "\\" + name)
            kind = values.get("Type")
            if isinstance(kind, int) and kind & USER_SERVICE_COPY:
                continue   # (one person's copy of a per-user service: Windows gives it a new name each sign-in)
            exe = scan.split_command(image)[0]
            shown = values.get("DisplayName")
            shown = shown if isinstance(shown, str) and shown and not shown.startswith("@") else name
            what = "driver" if isinstance(kind, int) and kind & DRIVER_TYPES else "service"
            out.append(Item(SERVICE, name.lower(), shown, path=exe if os.path.isabs(exe) else "",
                            detail=what))
        return out or None

    def online(self) -> tuple[list[Item], list[Item]] | None:
        """(programs using the internet now, ports other devices can reach)."""
        from . import network
        if sys.platform != "win32":
            return None
        return online_items(network.programs())

    def state(self, running: list[str]) -> list[Item]:
        return state_items(running)

    def running(self) -> list[str]:
        from . import scan
        return scan.running_programs()

    def risky_ports(self) -> frozenset:
        from .network import RISKY_PORTS
        return frozenset(RISKY_PORTS)


def startup_item(e) -> Item:
    """A startup.Entry as an Item (the same id as on the Startup page, so a change opens on its row)."""
    kind = TASK if e.where == "Task" else STARTUP
    return Item(kind, e.id, e.name, path=e.exe if e.exe and os.path.isabs(e.exe) else "", detail=e.command,
                signer=e.publisher, ref=e.id)


def online_items(programs) -> tuple[list[Item], list[Item]]:
    """network.Program list -> (programs using the internet, ports other devices can reach)."""
    online, ports = [], []
    for p in programs:
        if p.system and not p.path:
            continue   # (parts of Windows that don't say where they are)
        if p.internet:
            online.append(Item(ONLINE, p.key, p.name, path=p.path, signer=p.publisher, ref=p.key))
        for port in sorted({c.local_port for c in p.open_ports}):
            ports.append(Item(PORT, f"{p.key}|{port}", p.name, path=p.path, detail=str(port),
                              signer=p.publisher, ref=p.key))
    return online, ports


def remote_desktop_on() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Terminal Server") as k:
            return winreg.QueryValueEx(k, "fDenyTSConnections")[0] == 0
    except (OSError, ImportError):
        return False


def state_items(running: list[str]) -> list[Item]:
    """How things stand right now (see the top of this file). Each reader is tried on its own: one that fails
    leaves the others' answers standing."""
    from . import scan
    out: list[Item] = []

    def each(read, make):
        try:
            for found in read():
                out.append(make(*found))
        except Exception:
            log.warning("a check of how things stand couldn't be read", exc_info=True)

    def program(command: str) -> str:
        exe = scan.split_command(command)[0]
        return exe if os.path.isabs(exe) else ""

    each(scan.replaced_starts, lambda where, name, command, what: Item(
        WINLOGON if what == "winlogon" else DEBUGGER, f"{where}|{name}".lower(), name, path=program(command),
        detail=command, what=STATE))
    each(scan.other_start_places, lambda where, name, command: Item(
        START, f"{where}|{name}".lower(), name, path=program(command), detail=command, place=where, what=STATE))
    each(lambda: [r for r in scan.hosts_redirects(scan.hosts_path()) if not scan.blocks(r[1])],
         lambda host, address: Item(HOSTS, host, host, detail=address, what=STATE))
    each(scan.proxy_settings, lambda what, value: Item(PROXY, f"{what}|{value}".lower(), what, detail=value,
                                                       what=STATE))
    each(scan.defender_switched_off, lambda name: Item(DEFENDER, name.lower(), name, what=STATE))
    each(scan.browser_policies, lambda browser, what, value: Item(
        BROWSER, f"{browser}|{what}|{value}".lower(), browser, detail=value, place=what, what=STATE))
    if remote_desktop_on():
        out.append(Item(REMOTE, "rdp", "Remote Desktop", what=STATE))
    tools: dict[str, str] = {}
    for path in running:
        name = REMOTE_TOOLS.get(ntpath.basename(path).lower())
        if name:
            tools.setdefault(name, path)
    out += [Item(REMOTE_TOOL, name.lower(), name, path=path, what=STATE) for name, path in sorted(tools.items())]
    seen, unique = set(), []
    for i in out:
        if (i.kind, i.key) not in seen:
            seen.add((i.kind, i.key))
            unique.append(i)
    return unique


# ----------------------------------------------------------------------------- files (read when the page opens)

def new_files(folders: list[Path] | None = None, sigs: Signatures | None = None, now: float | None = None,
              days: int = FILE_DAYS) -> list[dict]:
    """What appeared at the top of Downloads and the Desktop in the last week, newest first. Programs say who
    signed them, where they were downloaded from, and whether their name pretends to be another kind of file."""
    from . import scan, trust
    now = time.time() if now is None else now
    folders = [scan.downloads(), scan.desktop()] if folders is None else folders
    out = []
    for folder in folders:
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if e.name.lower() == "desktop.ini" or now - st.st_ctime > days * 86400 or st.st_ctime > now + 86400:
                continue
            ext = os.path.splitext(e.name)[1].lower()
            d = {"name": e.name, "path": e.path, "t": st.st_ctime, "folder": e.is_dir(follow_symlinks=False),
                 "size": st.st_size}
            if not d["folder"] and ext in scan.RUNNABLE:
                d["runs"] = True
                if scan.disguised(e.name):
                    d["looks_like"] = scan.disguised(e.name)
                if scan.flipped(e.name):
                    d["flipped"] = True
                origin = trust.downloaded_from(e.path)
                if origin is not None and origin.from_internet:
                    d["from"] = origin.host or origin.referrer or "internet"
                if ext in scan.PROGRAMS and sigs is not None:
                    d["signed"], d["signer"] = sigs.get(e.path)
            out.append(d)
    out.sort(key=lambda d: -d["t"])
    return out[:MAX_FILES]


FILETIME_1970 = 116444736000000000


def deleted_note(data: bytes) -> tuple[str, float, int] | None:
    """What a Recycle Bin note ($I...) says: (the file's place before, when it was deleted, its size)."""
    if len(data) < 28:
        return None
    version, size, when = struct.unpack_from("<qqq", data, 0)
    if version == 2:
        count = struct.unpack_from("<i", data, 24)[0]
        raw = data[28:28 + max(0, count) * 2]
    elif version == 1:
        raw = data[24:24 + 520]
    else:
        return None
    path = raw.decode("utf-16-le", "replace").split("\0", 1)[0]
    if not path:
        return None
    return path, (when - FILETIME_1970) / 1e7, max(0, size)


def deleted_files(bins: list[Path] | None = None, now: float | None = None, days: int = FILE_DAYS) -> list[dict]:
    """What this person sent to the Recycle Bin in the last week, newest first (only their own bin can be read)."""
    now = time.time() if now is None else now
    if bins is None:
        bins = []
        if os.name == "nt":
            import string
            for letter in string.ascii_uppercase:
                root = Path(f"{letter}:\\$Recycle.Bin")
                try:
                    bins += [p for p in root.iterdir() if p.is_dir()]
                except OSError:
                    continue
    out = []
    for folder in bins:
        try:
            notes = [e for e in os.scandir(folder) if e.name.upper().startswith("$I")]
        except OSError:
            continue   # (another person's bin)
        for e in notes:
            try:
                if e.stat().st_size > 4096:
                    continue
                with open(e.path, "rb") as f:
                    found = deleted_note(f.read(4096))
            except OSError:
                continue
            if found is None:
                continue
            path, when, size = found
            if 0 <= now - when <= days * 86400:
                out.append({"name": ntpath.basename(path.rstrip("\\/")) or path, "path": path, "t": when,
                            "size": size})
    out.sort(key=lambda d: -d["t"])
    return out[:MAX_FILES]


def running_now(paths: list[str], sigs: Signatures, place_of=None) -> dict:
    """The programs running right now that aren't in a place programs are installed: {"count": all of them,
    "odd": [those, the unsigned first]}. A snapshot: a program that ran and stopped a moment ago isn't in it."""
    if place_of is None:
        from .scan import where_it_is as place_of
    odd = []
    for path in paths:
        try:
            place = place_of(path)
        except Exception:
            place = ""
        if not place:
            continue
        state, signer = sigs.get(path)
        odd.append({"name": ntpath.basename(path), "path": path, "place": place, "signed": state,
                    "signer": signer})
    odd.sort(key=lambda d: (d["signed"] == SIGNED, d["name"].lower()))
    return {"count": len(paths), "odd": odd[:MAX_FILES]}


# ----------------------------------------------------------------------------- a look

def look(record: Record | None = None, readers: Readers | None = None, sigs: Signatures | None = None,
         now: float | None = None, files: bool = False) -> dict:
    """One look at this PC. What's new goes in the diary, and the answer (also kept as last.json for the page)
    says: "first" (this look only learned what's there), "fresh" (what went in the diary now), "state" (how
    things stand), and with files=True "running", "files_new" and "files_deleted" (asked for by the page only)."""
    record = record or Record()
    readers = readers or Readers()
    sigs = sigs or Signatures(record.folder)
    now = time.time() if now is None else now
    problems: list[str] = []

    def read(name, fn, default=None):
        try:
            return fn()
        except Exception:
            log.warning("changes: couldn't read %s", name, exc_info=True)
            problems.append(name)
            return default

    risky = read("ports", readers.risky_ports, frozenset())
    running = read("running", readers.running, []) or []
    started = read("startup", readers.startup)
    services = read("services", readers.services)
    net = read("online", readers.online)
    state = read("state", lambda: readers.state(running), []) or []
    for i in state:
        fill(i, sigs)
        i.seen = remembered_as(i)
        i.level = rate(i, risky)

    fresh: list[Item] = []
    with _Lock(record.folder):
        base = record.baseline()
        first = "first" not in base
        base.setdefault("first", now)
        lists = []
        if started is not None:
            lists += [(STARTUP, [i for i in started if i.kind == STARTUP], True),
                      (TASK, [i for i in started if i.kind == TASK], True)]
        if services is not None:
            lists.append((SERVICE, services, True))
        if net is not None:
            lists += [(ONLINE, net[0], False), (PORT, net[1], False)]
        for kind, items, whole in lists:
            fresh += record.learn(kind, items, whole=whole, now=now, base=base, sigs=sigs, risky=risky)
        fresh += record.learn_state(state, now, base)
        base["last"] = now
        _write_json(record.folder / "baseline.json", base)
        record.add(fresh)
    quiet = record.marks()["quiet"]
    result = {"t": now, "first": first, "problems": problems,
              "fresh": [i.as_dict() for i in fresh],
              "state": [i.as_dict() for i in state if i.mark not in quiet],
              "quiet_state": sum(1 for i in state if i.mark in quiet)}
    if files:
        result["running"] = read("running now", lambda: running_now(running, sigs), {"count": 0, "odd": []})
        result["files_new"] = read("new files", lambda: new_files(sigs=sigs, now=now), [])
        result["files_deleted"] = read("deleted files", lambda: deleted_files(now=now), [])
    else:   # (kept from the last time the page asked)
        had = record.last()
        for k in ("running", "files_new", "files_deleted", "files_t"):
            if k in had:
                result[k] = had[k]
    if files:
        result["files_t"] = now
    sigs.save()
    record.tidy(now)
    _write_json(record.folder / "last.json", result)
    return result


def hand_over(items: list[Item], whole: bool = False, record: Record | None = None) -> list[Item]:
    """What the Startup or Network page just read, taken into the same record (so what a page shows as new is in
    the diary too). Returns what was new. Called off the window's thread: a new program's signature is read."""
    record = record or Record()
    try:
        from .network import RISKY_PORTS
        risky = frozenset(RISKY_PORTS)
    except Exception:
        risky = frozenset()
    sigs = Signatures(record.folder)
    fresh: list[Item] = []
    for kind in FIRST_SEEN:
        some = [i for i in items if i.kind == kind]
        if some:
            fresh += record.learn(kind, some, whole=whole, sigs=sigs, risky=risky)
    return fresh


def top_news(result: dict) -> list[Item]:
    """What a look just found that's worth a notice (see TOP)."""
    items = [Item.from_dict(d) for d in result.get("fresh", [])]
    return [i for i in items if i is not None and i.what == STATE and i.kind in TOP]


# ----------------------------------------------------------------------------- the small copy that looks

def command(files: bool = False) -> tuple[list[str], dict]:
    """The command line of the copy that takes a look, and what its environment needs added."""
    more = ["--files"] if files else []
    if getattr(sys, "frozen", False):
        return [sys.executable, ARG, *more], {}
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return [sys.executable, str(main_py), ARG, *more], {}


def start_look(files: bool = False):
    """Starts the small copy that takes a look, quietly and below everything else's priority. Returns its
    process (its answer is in last.json once it has quit), or None when it couldn't start."""
    import subprocess
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    line, more = command(files)
    try:
        return subprocess.Popen(line, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=flags, env=dict(os.environ, **more),
                                close_fds=True)
    except OSError:
        log.warning("changes: the look couldn't start", exc_info=True)
        return None


def helper_main(argv: list[str]) -> int:
    """RakizaCore.exe --changes-look [--files]: takes one look, prints its answer as one line of JSON, quits."""
    logging.basicConfig(level=logging.WARNING)
    if os.name == "nt":
        from . import startup
        from .uninstall import lnk_target

        def target(path):   # (Startup's own reader asks Qt, which this small copy never loads)
            try:
                return lnk_target(Path(path)) or "", ""
            except Exception:
                return "", ""
        startup.shortcut_target = target
    try:
        result = look(files="--files" in argv)
    except Exception:
        log.exception("changes: the look failed")
        return 1
    out = json.dumps(result, ensure_ascii=True, separators=(",", ":"))
    try:
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
    except (OSError, ValueError, AttributeError):
        pass   # (started without anywhere to write: the answer is in last.json)
    return 0
