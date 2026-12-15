"""Building blocks shared by all of Rakiza Core's tools (no GUI code here)."""
from __future__ import annotations

import logging
import os
import re
import stat
import subprocess
import sys
import threading
import time
import weakref
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable

from . import i18n

log = logging.getLogger("corefold")

APP_NAME = "Rakiza Core"
EXE_NAME = "RakizaCore.exe"
PUBLISHER = "Rakiza Labs"
# The app's earlier names (written only here in the app's code, never shown): used only to move over what those
# versions left (settings, folders, the start-up entry) and to tidy up after them. Keep them: releases carry an
# installer under each old name for that version's updater (build.ps1 -OldUpdaterCopy), so those copies still
# land here.
PREV_NAME = "Corefold"   # keep-name (1.7.0 to 1.19)
LEGACY_NAME = "Satsuma"  # keep-name (before 1.7.0)
OLD_APP_NAMES = (PREV_NAME, LEGACY_NAME)  # newest first
# The id Windows knows this app by (its taskbar button and pins, "Open with", the right-click entries, the
# start-up entry, the pipe and the one-copy lock). It stays what earlier versions wrote, so nothing a person set
# up (a pinned taskbar button, a default app, start with Windows switched off in Task Manager) is lost. Never
# shown.
KEEP_ID = "Corefold"  # keep-name
# A file being copied is called "<name>.rakiza-part" until it's whole; the old name is still recognised (and
# skipped) in folders where a copy was cut short by an earlier version.
PART_SUFFIX = ".rakiza-part"
PART_SUFFIXES = (PART_SUFFIX, ".corefold-part")  # keep-name
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BELOW_NORMAL = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
_background = True  # run long jobs at "below normal" priority so the PC stays quick


def set_background_priority(on: bool):
    global _background
    _background = on


def job_flags() -> int:
    """Process flags for programs Rakiza Core runs to do a job (FFmpeg, 7-Zip, LibreOffice)."""
    return NO_WINDOW | (BELOW_NORMAL if _background else 0)


def lower_this_thread():
    """Called at the start of each job, so conversions never make the PC feel slow.
    (Pool threads are reused, so the priority is set every time, both ways.)"""
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.SetThreadPriority(k32.GetCurrentThread(), -1 if _background else 0)  # BELOW_NORMAL / NORMAL
        except Exception:
            pass


class Cancelled(Exception):
    pass


@dataclass
class Options:
    output_folder: Path | None = None  # None = save next to the original
    jpg_quality: int = 90
    rename_base: str = ""              # "" = keep original names
    rename_start: int = 1
    gpu: bool = False                  # videos made with the graphics card when it can (much faster)
    keep_dates: bool = False           # a converted file gets the original's "Date modified"
    video_crf: int = 20                # how good the Converter's videos are (x264's scale: lower = better)
    video_max: int = 0                 # their shorter side at most (0 = as it is); never made bigger
    video_codec: str = "h264"          # "h264", "h265" or "av1" (settings.VIDEO_CODECS)
    audio_quality: str = "balanced"    # sound files: presets.QUALITIES


@dataclass
class Result:
    outputs: list[Path] = field(default_factory=list)
    clipboard: str | None = None
    note: str = ""
    locked: list = field(default_factory=list)  # items that need a (different) password
    undo: list = field(default_factory=list)    # (new, old) names, for "Undo" after renaming
    sources: list = field(default_factory=list)  # the files that were made into something (run_job fills it)
    scans: list = field(default_factory=list)    # PDFs found to be scans, with no text (offered Make searchable)


@dataclass
class Tool:
    key: str          # stable id used by settings, e.g. "image:jpg"
    label: str        # short text on the wheel
    description: str  # shown in the middle of the wheel and in the progress popup
    run: Callable | None  # run(item, ctx) -> Result   (None for tools that open a window)
    batch: bool = False                          # gets all files at once instead of one at a time
    check: Callable[[list[Path]], str | None] | None = None  # reason it can't be used, or None
    ask: str | None = None                       # dialog to show first ("resize", "trim", "fit", ...)
    renames: bool = True                         # honours "ask for new names"
    opens: str | None = None                     # opens a window instead of running ("browse")
    password: bool = False                       # asks for the password if the archive has one
    target: str | None = None                    # the format it makes (".jpg"); left out of that format's menu
    slow_check: bool = False                     # check needs to read the file (done in the background)
    static_check: bool = False                   # check doesn't depend on the files (e.g. "needs Office")


_downloads = Path.home() / "Downloads"


def set_downloads_folder(folder: Path):
    """The app tells us where Downloads really is (it may have been moved to another drive or OneDrive)."""
    global _downloads
    _downloads = folder


def fallback_folder() -> Path:
    """Where new files go when the original's folder can't be written to (a CD, a protected folder)."""
    return _downloads / "Rakiza Core"


_writable_cache: dict[str, tuple[float, bool]] = {}


def writable(folder: Path) -> bool:
    """Can Rakiza Core save in this folder? (Remembered for a minute, so converting 500 files doesn't
    create and delete 500 test files in the folder.)"""
    import time
    key = str(folder)
    hit = _writable_cache.get(key)
    if hit and time.monotonic() - hit[0] < 60:
        return hit[1]
    try:
        folder.mkdir(parents=True, exist_ok=True)
        os.rmdir(new_folder(folder, ".rakizacore-try-"))
        ok = True
    except OSError:
        ok = False
    _writable_cache[key] = (time.monotonic(), ok)
    return ok


LONG_FROM = 240  # (Windows' old limit is 260 characters for a file and 248 for a folder: a little room is left)


def long_path(p, nt: bool | None = None, always: bool = False) -> str:
    """p as a path Windows takes at any length. Windows stops at 260 characters unless the path starts with \\\\?\\
    (or the "long paths" policy is on, and it's off on most PCs): a backup or an unpacking puts a few folders in
    front of every name, and a file deep inside a folder got lost. Short paths and other systems are left as they
    are (always: a folder whose insides may go deeper, like one an archive was unpacked into); the result is for
    opening, copying and listing, not for showing."""
    import ntpath
    s = os.fspath(p)
    if not (os.name == "nt" if nt is None else nt) or (len(s) < LONG_FROM and not always) or s.startswith(("\\\\?\\", "\\\\.\\")):
        return s
    if not ntpath.isabs(s):
        s = os.path.abspath(s)
    s = ntpath.normpath(s)  # (after \\?\ Windows reads every character as it is: no "/", "." or "..")
    if s.startswith("\\\\"):
        return "\\\\?\\UNC\\" + s[2:]
    return "\\\\?\\" + s


def short_path(s: str) -> str:
    """long_path() taken off again (for showing a path, or comparing it with another)."""
    if s.startswith("\\\\?\\UNC\\"):
        return "\\\\" + s[8:]
    if s.startswith("\\\\?\\"):
        return s[4:]
    return s


def new_folder(base: Path, prefix: str) -> Path:
    """A new folder with a name nothing has (like tempfile.mkdtemp(dir=base)). Not mkdtemp itself: on
    Windows it takes "access denied" for a name that's taken and tries again, two billion times, so a
    folder that can't be written to (Program Files, another user's) made the job go on for ever."""
    import secrets
    for _ in range(100):
        p = base / f"{prefix}{secrets.token_hex(5)}"
        try:
            p.mkdir()
            return p
        except FileExistsError:
            continue
    raise FileExistsError(f"no free name in {base}")


# names handed out but maybe not written yet (two jobs at once) -> until when they stay taken. Never for good:
# a file deleted since (or a job that was cancelled) must not push the next one to "name (2)" for days
_reserved: dict[str, float] = {}
_reserve_lock = threading.Lock()
HOLD_S = 120  # (a name handed out outside a job, like a Save box's suggestion)
_IN_JOB = float("inf")  # (a job's names: until its Ctx is gone, see Ctx.out_path)


def unique_path(p: Path) -> Path:
    """p, or "name (2).ext", "name (3).ext"… when that's taken. A folder in the way gets the number at the
    end of its whole name ("Photos v2.0 (2)", not "Photos v2 (2).0")."""
    with _reserve_lock:
        now = time.monotonic()
        cand, n = p, 2
        whole = p.is_dir()
        while cand.exists() or _reserved.get(os.path.normcase(str(cand)), 0.0) > now:
            cand = p.with_name(f"{p.name} ({n})" if whole else f"{p.stem} ({n}){p.suffix}")
            n += 1
        if len(_reserved) > 5000:
            for key in [k for k, until in _reserved.items() if until <= now]:
                del _reserved[key]
        _reserved[os.path.normcase(str(cand))] = now + HOLD_S
        return cand


def _hold_for(owner, p: Path):
    """Keeps p's name taken while owner (a job's Ctx) is alive, then lets it go."""
    key = os.path.normcase(str(p))
    with _reserve_lock:
        _reserved[key] = _IN_JOB
    weakref.finalize(owner, _let_go, key)


def _let_go(key: str):
    with _reserve_lock:
        if _reserved.get(key) == _IN_JOB:
            del _reserved[key]


def disk_full(e: BaseException) -> bool:
    """Did this fail because the disk (or the user's share of it) is full?"""
    return isinstance(e, OSError) and (e.errno == 28 or getattr(e, "winerror", None) in (39, 112))


def remove_file(p: Path):
    """Deletes a half-made file. Right after a program is stopped Windows (or the virus scanner looking at the
    new file) can still hold it for a moment: then it's tried again in the background for a while, so stopping
    a job never waits for it. Never raises."""
    import time

    def attempt() -> bool:
        try:
            p.unlink(missing_ok=True)
            return True
        except PermissionError:
            return False
        except OSError:
            return True
    for _ in range(3):
        if attempt():
            return
        time.sleep(0.1)

    def later():
        for _ in range(120):
            time.sleep(0.5)
            if attempt():
                return
        logging.getLogger("corefold").info("couldn't remove %s (still in use)", p)
    threading.Thread(target=later, daemon=True, name="corefold-remove").start()


WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(text: str) -> str:
    bad = '<>:"/\\|?*'
    out = "".join("_" if c in bad or ord(c) < 32 else c for c in text).strip(" .")
    out = out[:120].rstrip(" .")
    if out.split(".")[0].upper() in WINDOWS_RESERVED:  # Windows can't make a file called "CON" or "NUL"
        out = "_" + out
    return out


def quick_size(path: Path, budget_s: float = 0.25) -> tuple[int, bool]:
    """Size of a file or folder, giving up after a moment so huge folders never freeze the window.
    Returns (bytes, complete)."""
    import time
    try:
        if not path.is_dir():
            return path.stat().st_size, True
    except OSError:
        return 0, True
    total, deadline = 0, time.monotonic() + budget_s
    for root, _dirs, files in os.walk(path):
        for i, f in enumerate(files):
            try:
                total += os.stat(os.path.join(root, f)).st_size
            except OSError:
                pass
            # also checked inside a folder: one huge folder on a slow network drive could freeze it
            if i % 200 == 199 and time.monotonic() > deadline:
                return total, False
        if time.monotonic() > deadline:
            return total, False
    return total, True


def short_name(name: str, limit: int = 46) -> str:
    """A very long file name shortened in the middle ("my holiday vide…final.mp4"), so it can't
    stretch a window or popup off the screen."""
    if len(name) <= limit:
        return name
    keep = limit - 1
    return name[: keep - keep // 3] + "…" + name[-(keep // 3):]


def is_cloud_only(path: Path) -> bool:
    """A OneDrive (or other cloud) file that isn't downloaded to this PC yet. Opening it would
    download all of it, so previews and quick checks leave it alone."""
    try:
        attrs = getattr(os.stat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & (0x400000 | 0x40000))  # RECALL_ON_DATA_ACCESS / RECALL_ON_OPEN


RENDER_MAX_PIXELS = 100_000_000  # a PDF page turned into a picture is never bigger than this (about 400 MB)


def render_scale(width: float, height: float, scale: float) -> float:
    """The scale a PDF page of width x height points is drawn at: as asked, unless the picture would be bigger
    than RENDER_MAX_PIXELS. A PDF can say its page is 200 inches (or more) wide; drawn at 150 dpi, one such page
    would need several GB of memory."""
    area = max(1.0, width) * max(1.0, height) * scale * scale
    return scale if area <= RENDER_MAX_PIXELS else scale * (RENDER_MAX_PIXELS / area) ** 0.5


def human_size(n: float) -> str:
    """"9.8 MB". In Arabic the number and its unit stay in this order (marked as left-to-right),
    instead of coming out as "MB 9.8"."""
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            break
        n /= 1024
    if unit == "bytes":
        return i18n.tr("{count} bytes", count=f"{n:.0f}")
    text = f"{n:.1f} {unit}"
    return f"\u202a{text}\u202c" if i18n.is_rtl() else text


class Ctx:
    def __init__(self, options: Options, progress: Callable[[float], None] | None = None,
                 cancel: threading.Event | None = None, params: dict | None = None,
                 index: int | None = None, total: int = 1):
        self.options = options
        self.params = params or {}
        self.index, self.total = index, total
        self._progress = progress or (lambda f: None)
        self.cancel_event = cancel or threading.Event()
        self.made: list[Path] = []  # new files/folders handed out (removed again if the job fails)

    def progress(self, frac: float):
        self._progress(max(0.0, min(1.0, frac)))

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check(self):
        if self.cancelled:
            raise Cancelled()

    def stem(self, src: Path) -> str:
        """Base name for a new file: the original name, or the user's new name (+ number)."""
        base = safe_name(self.options.rename_base)
        if not base:
            return src.name if src.is_dir() else src.stem  # a folder called "v1.2" keeps its whole name
        if self.index is None or self.total <= 1:
            return base
        return f"{base}-{self.options.rename_start + self.index}"

    def folder_for(self, src: Path) -> Path:
        folder = self.options.output_folder or src.parent
        return folder if writable(folder) else fallback_folder()

    def out_path(self, src: Path, name: str) -> Path:
        folder = self.folder_for(src)
        folder.mkdir(parents=True, exist_ok=True)
        p = unique_path(folder / name)
        _hold_for(self, p)  # (until this job is over: then a file deleted since is free to be made again)
        self.made.append(p)
        return p

    def out_dir(self, src: Path, name: str) -> Path:
        p = self.out_path(src, name)
        p.mkdir()
        return p

    def discard(self):
        """Removes what this job started writing: a failed or cancelled conversion must never
        leave a broken, half-written file behind. (Names are always new, so nothing else is touched.)"""
        import shutil
        for p in self.made:
            try:
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                elif p.exists():
                    remove_file(p)
            except OSError:
                pass
        self.made.clear()


def legacy_text(raw: bytes) -> str:
    """Text saved in an old Windows code page (subtitles often are): Arabic (Windows-1256), Turkish
    (Windows-1254) or Western (Windows-1252). Every byte means something in each of them, so trying them
    in turn always "works" with the first: the letters themselves decide. Arabic text is nearly all
    high bytes; Spanish or French only has an accented letter here and there between plain ones (and
    Turkish is taken to be what a PC set to Turkish saves)."""
    high = sum(1 for b in raw if b >= 0x80)
    letters = sum(1 for b in raw if 0x41 <= b <= 0x5A or 0x61 <= b <= 0x7A)
    if high and high > 0.3 * (high + letters):
        return raw.decode("cp1256", "replace")
    return raw.decode("cp1254" if i18n.language() == "tr" else "cp1252", "replace")


# ----------------------------------------------------------------------------- file types

ALIASES = {".jpeg": ".jpg", ".jfif": ".jpg", ".tif": ".tiff", ".aif": ".aiff", ".heif": ".heic"}
# (and drawings and cameras' RAW files, read through their built-in full-size picture: pictureformats.py)
IMAGE_EXT = {".png", ".jpg", ".webp", ".bmp", ".gif", ".tiff", ".heic", ".avif", ".ico", ".svg", ".cr2", ".cr3", ".nef",
             ".nrw", ".arw", ".srf", ".sr2", ".dng", ".orf", ".rw2", ".raf", ".srw", ".pef", ".3fr", ".erf", ".kdc",
             ".mrw", ".x3f"}
# (and old phones' voice messages (AMR), audiobooks (M4B), camcorders' videos (MTS, M2TS) and DVDs (VOB))
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".flac", ".ogg", ".opus", ".aiff", ".wma", ".aac", ".amr", ".m4b"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".wmv", ".m4v", ".flv", ".mpg", ".mpeg", ".3gp", ".ts", ".mts",
             ".m2ts", ".vob"}
WORD_EXT = {".doc", ".docx", ".rtf", ".odt"}
EXCEL_EXT = {".xls", ".xlsx", ".ods"}
SLIDES_EXT = {".ppt", ".pptx", ".odp"}
DOCUMENT_EXT = WORD_EXT | EXCEL_EXT | SLIDES_EXT
TEXT_EXT = {".txt", ".md", ".markdown", ".html", ".htm", ".csv"}  # (documents too, made into PDFs without Office)
TAR_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tbz", ".tar.xz", ".txz", ".tar.zst", ".tzst")
ARCHIVE_EXT = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".tbz2", ".tbz", ".xz", ".txz", ".iso",
               ".cab", ".wim", ".lzh", ".lha", ".arj", ".z", ".lzma", ".zipx", ".001", ".cpio", ".rpm", ".deb", ".zst",
               ".tzst"}
ALL_EXT = IMAGE_EXT | AUDIO_EXT | VIDEO_EXT | DOCUMENT_EXT | TEXT_EXT | ARCHIVE_EXT | {".pdf"} | set(ALIASES)


def norm(ext: str) -> str:
    ext = ext.lower()
    return ALIASES.get(ext, ext)


def category(p: Path) -> str:
    if p.is_dir():
        return "folder"
    e = norm(p.suffix)
    if e in IMAGE_EXT:
        return "image"
    if e in AUDIO_EXT:
        return "audio"
    if e in VIDEO_EXT:
        return "video"
    if e == ".pdf":
        return "pdf"
    if e in DOCUMENT_EXT or e in TEXT_EXT:
        return "document"
    if e in ARCHIVE_EXT or re.search(r"\.part0*1\.rar$", p.name, re.I):
        return "archive"
    return "other"


# ----------------------------------------------------------------------------- helpers

@lru_cache(maxsize=1)
def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def windows_folder() -> Path:
    """Where Windows is, asked of Windows itself. Not from %SystemRoot%: a program running as the person can
    change that for their account (HKCU\\Environment), and the copy Rakiza Core starts as administrator gets it
    too, so it would start that program's "reg.exe" as administrator."""
    if os.name == "nt":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if 0 < ctypes.windll.kernel32.GetSystemWindowsDirectoryW(buf, 260) < 260:
                return Path(buf.value)
        except (AttributeError, OSError):
            pass
    return Path(os.environ.get("SystemRoot") or r"C:\Windows")


def system_tool(name: str) -> str:
    """The full path of one of Windows' own programs (reg.exe, sc.exe, powershell.exe...). Never just the
    name: Windows would look in Rakiza Core's own folder and the current folder first, and the helper that
    runs as administrator must only ever start Windows' real ones."""
    if os.name != "nt":
        return name
    windows = windows_folder()
    system32 = windows / "System32"
    if name.lower() == "explorer.exe":  # (the one program of Windows' own that isn't in System32)
        return str(windows / name)
    if name.lower() == "powershell.exe":
        return str(system32 / "WindowsPowerShell" / "v1.0" / name)
    return str(system32 / name)


def find_program(name: str) -> str | None:
    """A program installed on the PC (7-Zip, FFmpeg...), looked for only in the folders on PATH. Unlike
    shutil.which, never in the current folder: when Rakiza Core is started from a downloads folder, a
    "7z.exe" lying there must not be the one that runs."""
    exts = [""] if os.name != "nt" or os.path.splitext(name)[1] else [".exe", ".com"]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        folder = folder.strip().strip('"')
        if not folder or not os.path.isabs(folder):
            continue
        for ext in exts:
            p = os.path.join(folder, name + ext)
            if os.path.isfile(p) and (os.name == "nt" or os.access(p, os.X_OK)):
                return p
    return None


def bundled(*parts: str) -> Path | None:
    """A file shipped with the app (or in vendor/ when running from source)."""
    roots = [Path(getattr(sys, "_MEIPASS", app_dir())), app_dir(), app_dir() / "vendor"]
    for root in roots:
        p = root.joinpath(*parts)
        if p.exists():
            return p
    return None


_cache: dict = {}


_MISSING = object()


def is_cached(kind: str, path: Path) -> bool:
    try:
        st = path.stat()
    except OSError:
        return True  # nothing to read anyway
    return (kind, str(path), st.st_mtime_ns, st.st_size) in _cache


def clear_cache():
    _cache.clear()


def _cached(kind: str, path: Path, fn):
    """Remember slow facts about a file (duration, has audio, ...) until it changes."""
    try:
        st = path.stat()
        key = (kind, str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return fn()
    value = _cache.get(key, _MISSING)
    if value is _MISSING:
        if len(_cache) > 500:
            _cache.clear()
        value = fn()
        _cache[key] = value  # (returned from here: another thread may clear the cache in between)
    return value


def run_with_progress(cmd: list[str], ctx: Ctx, parse: Callable[[str], float | None],
                      cwd: Path | None = None, env: dict | None = None, typed: bytes | None = None) -> tuple[int, str]:
    """Runs a program, feeding its output to `parse` for progress; stops it on cancel. `typed` is given to
    the program as if typed in (a password it asks for). Returns (exit code, all output)."""
    head, tail, kept = "", [], 0  # the start and the last part of the output (long videos print a lot)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.PIPE if typed else subprocess.DEVNULL,
                            cwd=str(cwd) if cwd else None, env=env, creationflags=job_flags())
    if typed:
        try:  # (a few bytes: they fit in the pipe, so this never waits)
            proc.stdin.write(typed)
            proc.stdin.close()
        except OSError:
            pass
    buf = ""
    try:
        while True:
            if ctx.cancelled:
                proc.kill()
                break
            chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(256)
            if not chunk:
                break
            text = chunk.decode("utf-8", "replace")
            if len(head) < 64_000:
                head += text
            else:
                tail.append(text)
                kept += len(text)
                while kept > 256_000 and len(tail) > 1:
                    kept -= len(tail.pop(0))
            buf = (buf + text)[-400:]
            frac = parse(buf)
            if frac is not None:
                ctx.progress(frac)
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if ctx.cancelled:
        raise Cancelled()
    return proc.returncode, head + "".join(tail)


def is_link(path, st: os.stat_result | None = None) -> bool:
    """A symbolic link or junction: it points somewhere else, so it's never followed or moved as if
    it were a real folder. st: its os.lstat, when that's known already (a folder listing has it for free)."""
    if st is None:
        try:
            st = os.lstat(path)
        except OSError:
            return False
    if getattr(st, "st_file_attributes", 0) & 0x400:  # FILE_ATTRIBUTE_REPARSE_POINT
        # OneDrive and other cloud folders are reparse points too, but they are real folders
        return getattr(st, "st_reparse_tag", 0) in (0xA000000C, 0xA0000003)  # SYMLINK, MOUNT_POINT (junction)
    return stat.S_ISLNK(st.st_mode)


ZONE_STREAM = ":Zone.Identifier"


def zone_mark(path: Path) -> bytes | None:
    """Windows' "this came from the internet" mark on a file (Mark of the Web), if it has one."""
    if os.name != "nt" or not path.is_file():
        return None
    try:
        with open(str(path) + ZONE_STREAM, "rb") as fh:
            data = fh.read(8192)
        return data if b"ZoneId" in data else None
    except OSError:
        return None


def mark_from_internet(path: Path, url: str = ""):
    """Gives a file that came from the internet (a cloud download, an email's attachment) Windows' mark for
    it, like a browser does: Windows then warns before running it, and Office opens it in Protected View."""
    if os.name != "nt":
        return
    text = "[ZoneTransfer]\r\nZoneId=3\r\n"
    if url and all(c.isprintable() for c in url):
        text += f"HostUrl={url}\r\n"
    try:
        with open(str(path) + ZONE_STREAM, "w", encoding="utf-8") as fh:
            fh.write(text)
    except OSError:
        pass


def copy_dates(src: Path, outputs):
    """The new files get the original's "Date modified" (and last opened), so they sort where it did.
    Folders made from it are left as they are."""
    try:
        st = src.stat()
    except OSError:
        return
    for out in outputs:
        try:
            if Path(out).is_file():
                os.utime(out, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass


def pass_on_zone_mark(sources, outputs, limit: int = 20000):
    """New files made from a downloaded file get the same mark, so Windows still warns before they
    run and Office still opens them in Protected View. Folders get it on every file inside."""
    if os.name != "nt":
        return
    mark = None
    for src in list(sources)[:50]:
        mark = zone_mark(Path(src))
        if mark:
            break
    if not mark:
        return
    count = 0
    for out in outputs:
        out = Path(out)
        files = [out] if out.is_file() else (f for f in out.rglob("*") if f.is_file()) if out.is_dir() else []
        for f in files:
            count += 1
            if count > limit:
                return
            try:
                if zone_mark(f) is None:
                    with open(str(f) + ZONE_STREAM, "wb") as fh:
                        fh.write(mark)
            except OSError:
                pass


def os_open(path: Path):
    """Open a file with its default app."""
    if os.name == "nt":
        os.startfile(str(path))  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", str(path)])
