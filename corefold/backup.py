"""Backup: important folders copied to another drive, and kept up to date by themselves. No Qt.

On the backup drive, everything goes in one plain folder anyone can open in File Explorer, with no special
format and nothing needed to get files back:

    E:\\<PC name> backup\\Documents\\...                   the folders as they are now
    E:\\<PC name> backup\\Older versions\\2026-11-05 14-30\\Documents\\...
                                                       a file as it was before it changed, or was deleted

A run copies only what's new or changed (by size and time). A file that changed or was deleted on the PC isn't
lost from the backup: its last copy moves to Older versions (kept KEEP_DAYS days). Nothing on the PC is ever
changed. Files that are only in the cloud (OneDrive and others) are left alone: reading them would download them.

Every copy is checked (its size, right after) and check_copies() compares every byte when asked. restore() puts
folders or files back, where they were or elsewhere, and never over a file that's there: a different one stays,
and the backup's copy comes next to it as "name (from backup)". Paths longer than Windows' old 260 characters
work (core.long_path), and so do FAT32 drives, which keep local time and seem to change every file when the
clocks go forward or back.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import stat
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .core import long_path, short_path

log = logging.getLogger("corefold")

OLDER = "Older versions"
STAMP = "%Y-%m-%d %H-%M"
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}-\d{2}( \(\d+\))?$")
KEEP_DAYS = 90
EVERY_HOURS = 24            # (a backup by itself: at most this often, whenever the drive is there)
ROOM = 200 << 20            # (left free on the backup drive)
PARTIAL = ".partial-copy"
_CLOUD = 0x1000 | 0x40000 | 0x400000   # offline, recall on open, recall on data access
_HIDDEN_SYSTEM = 0x2 | 0x4
SKIP_NAMES = {"desktop.ini", "thumbs.db", "$recycle.bin", "system volume information"}
FAILED_KEPT = 30            # (the files a run couldn't copy, kept to show on the page)
PIECE = 1 << 20


class Cancelled(Exception):
    pass


@dataclass
class Plan:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    sources: list[str] = field(default_factory=list)
    dest: str = ""
    auto: bool = True
    keep_days: int = KEEP_DAYS
    last: float = 0.0                       # when it last finished
    last_files: int = 0                     # what that run copied
    last_bytes: int = 0
    last_failed: int = 0
    last_failed_paths: list = field(default_factory=list)  # the first FAILED_KEPT of them (in use, locked…)
    last_problem: str = ""                  # (English, for tr(): why the last run stopped, if it did)
    last_check: float = 0.0                 # when every copy was last compared with its file


@dataclass
class Done:
    """What restore() or check_copies() did."""
    files: int = 0          # put back, or compared
    bytes: int = 0
    side_by_side: int = 0   # restore: put next to a different file as "name (from backup)"
    skipped: int = 0        # restore: already there as it is in the backup
    fixed: int = 0          # check: copies that didn't match their file, copied again
    failed: list = field(default_factory=list)  # (path, why)
    problem: str = ""       # "Stopped", or why it couldn't start (English, for tr())


@dataclass
class Summary:
    copied: int = 0
    bytes: int = 0
    kept_old: int = 0                       # files whose last copy moved to Older versions
    failed: list = field(default_factory=list)   # (path, why)
    missing: list = field(default_factory=list)  # sources that weren't there
    problem: str = ""                       # why it stopped early (English, for tr())
    seconds: float = 0.0


def load(text: str) -> list[Plan]:
    try:
        rows = json.loads(text or "[]")
    except ValueError:
        return []
    out = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict):
            known = {k: v for k, v in r.items() if k in Plan.__dataclass_fields__}
            try:
                out.append(Plan(**known))
            except TypeError:
                continue
    return out


def dump(plans: list[Plan]) -> str:
    return json.dumps([asdict(p) for p in plans])


def pc_name() -> str:
    name = os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "PC"
    return re.sub(r'[<>:"/\\|?*]', "", name).strip(" .") or "PC"


def home(plan: Plan) -> Path:
    """The backup's own folder on the backup drive."""
    return Path(plan.dest) / f"{pc_name()} backup"


def folder_names(sources: list[str]) -> dict[str, str]:
    """Each source's folder name in the backup: its own name, and for two with the same name, a short mark
    of where each is."""
    names = {}
    seen: dict[str, int] = {}
    for s in sources:
        base = Path(s).name or Path(s).drive.rstrip(":\\/") or "Drive"
        seen[base.lower()] = seen.get(base.lower(), 0) + 1
    for s in sources:
        base = Path(s).name or Path(s).drive.rstrip(":\\/") or "Drive"
        if seen[base.lower()] > 1 or base.lower() == OLDER.lower():  # (that name is the backup's own)
            base = f"{base} ({hashlib.sha1(os.path.normcase(s).encode()).hexdigest()[:6]})"
        names[s] = base
    return names


def _inside(a: Path, b: Path) -> bool:
    """a is b or inside it."""
    a, b = os.path.normcase(os.path.abspath(a)), os.path.normcase(os.path.abspath(b))
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


def problem(sources: list[str], dest: str) -> str:
    """Why these folders can't be backed up there (English, for tr()), or ""."""
    if not sources:
        return "Add the folders to keep safe"
    if not dest:
        return "Choose where the backup goes"
    d = Path(dest)
    if not d.is_dir():
        return "The backup drive isn't connected"
    backup = d / f"{pc_name()} backup"  # (the backup's own folder: a folder elsewhere on that drive is fine)
    for s in sources:
        if _inside(d, Path(s)):
            return "The backup can't go inside a folder it keeps safe"
        if _inside(Path(s), backup):
            return "A folder to keep safe can't be inside the backup"
    return ""


def same_drive(sources: list[str], dest: str) -> bool:
    """Whether the backup is on the same drive as a folder it keeps (a broken drive would take both)."""
    drive = os.path.splitdrive(os.path.abspath(dest))[0].lower()
    return bool(drive) and any(os.path.splitdrive(os.path.abspath(s))[0].lower() == drive for s in sources)


def due(plan: Plan, now: float | None = None) -> bool:
    """Whether a backup by itself should run now (and its drive is there)."""
    now = time.time() if now is None else now
    if not (plan.auto and now - plan.last >= EVERY_HOURS * 3600) or problem(plan.sources, plan.dest):
        return False
    # once there's a backup, only on the drive that has it: another USB drive that got the same letter (someone
    # else's) isn't filled up with this PC's files by itself
    return not plan.last or home(plan).is_dir()


def _walk(root: Path, cancel, failed: list, unread: set, cloud: set | None = None):
    """(relative path, full path, size, mtime) of every file in root, folders that lead elsewhere and files only
    in the cloud left out (those go in cloud, if given). A folder that can't be read goes in unread (its backup
    is left as it is)."""
    todo = [Path()]
    while todo:
        rel = todo.pop()
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        here = root / rel
        try:
            with os.scandir(long_path(here)) as it:
                entries = list(it)
        except OSError as e:
            unread.add(rel)
            if rel != Path():
                failed.append((str(here), e.strerror or str(e)))
            continue
        for e in entries:
            if e.name.lower() in SKIP_NAMES:
                continue
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            attrs = getattr(st, "st_file_attributes", 0)
            if stat.S_ISLNK(st.st_mode) or attrs & 0x400 and getattr(st, "st_reparse_tag", 0) in (0xA000000C,
                                                                                                    0xA0000003):
                continue  # (a link or junction: what it leads to isn't this folder's)
            if e.is_dir(follow_symlinks=False):
                todo.append(rel / e.name)
            elif stat.S_ISREG(st.st_mode) or os.name == "nt":
                if attrs & _CLOUD:
                    if cloud is not None:
                        cloud.add(os.path.normcase(str(rel / e.name)))
                    continue
                if e.name.endswith(PARTIAL):
                    continue
                yield rel / e.name, here / e.name, st.st_size, st.st_mtime


def keeps_local_time(folder: str) -> bool:
    """Whether the drive is FAT or FAT32, which keeps a file's time in local time: when the clocks go forward or
    back, every file there seems an hour off (exFAT and NTFS keep the real time)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        root = os.path.splitdrive(os.path.abspath(folder))[0] + "\\"  # ("E:\\", or "\\\\server\\share\\")
        name = ctypes.create_unicode_buffer(64)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(root, None, 0, None, None, None, name, 64)
        return bool(ok) and name.value.upper() in ("FAT", "FAT32")
    except Exception:
        return False


def _same(src_size: int, src_mtime: float, dst: Path, local_time: bool = False) -> bool:
    try:
        st = os.stat(long_path(dst))
    except OSError:
        return False
    if st.st_size != src_size:
        return False
    off = abs(st.st_mtime - src_mtime)
    # (FAT and exFAT keep times to 2 s; FAT keeps local time, an hour off once the clocks change)
    return off <= 2 or (local_time and abs(off - 3600) <= 2)


def _copy(src: Path, dst: Path) -> int:
    """src copied to dst, under a passing name until it's whole and checked: a copy cut short, or one that came
    out a different size, never takes dst's place. Returns the size. Raises OSError."""
    partial = dst.with_name(dst.name + PARTIAL)
    try:
        os.makedirs(long_path(dst.parent), exist_ok=True)
        shutil.copy2(long_path(src), long_path(partial))
        got, want = os.stat(long_path(partial)).st_size, os.stat(long_path(src)).st_size
        if got != want:
            raise OSError(0, "The copy came out a different size")
        return got
    except BaseException:
        try:
            os.remove(long_path(partial))
        except OSError:
            pass
        raise


def _same_bytes(a: Path, b: Path, cancel=None) -> bool:
    with open(long_path(a), "rb") as f, open(long_path(b), "rb") as g:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            x, y = f.read(PIECE), g.read(PIECE)
            if x != y:
                return False
            if not x:
                return True


def _keep_old(dst: Path, older: Path, rel: Path) -> bool:
    """The backup's copy of a file that changed or went: moved into this run's Older versions folder."""
    to = older / rel
    try:
        os.makedirs(long_path(to.parent), exist_ok=True)
        os.replace(long_path(dst), long_path(to))
        return True
    except OSError:
        log.info("couldn't keep the older copy of %s", dst, exc_info=True)
        return False


def run(plan: Plan, progress=None, cancel=None, now: float | None = None) -> Summary:
    """One backup of every source of the plan. progress(files done, bytes copied, file name)."""
    started = time.monotonic()
    out = Summary()
    why = problem(plan.sources, plan.dest)
    if why:
        out.problem = why
        return out
    root = home(plan)
    root.mkdir(parents=True, exist_ok=True)
    prune(plan, now)  # (first: on a drive that filled up, the oldest copies make room for today's)
    no_room = False
    stamp = time.strftime(STAMP, time.localtime(now))
    older_root = root / OLDER / stamp
    n = 2
    while older_root.exists():
        older_root = root / OLDER / f"{stamp} ({n})"
        n += 1
    names = folder_names(plan.sources)
    local_time = keeps_local_time(plan.dest)
    seen_files = 0
    try:
        for source in plan.sources:
            src = Path(source)
            if not src.is_dir():
                out.missing.append(source)
                continue
            base = root / names[source]
            older = older_root / names[source]
            unread: set[Path] = set()
            present: set[str] = set()
            for rel, full, size, mtime in _walk(src, cancel, out.failed, unread, present):
                seen_files += 1
                present.add(os.path.normcase(str(rel)))
                dst = base / rel
                if _same(size, mtime, dst, local_time):
                    if progress is not None and seen_files % 200 == 0:
                        progress(seen_files, out.bytes, full.name)
                    continue
                try:
                    free = shutil.disk_usage(plan.dest).free
                except OSError:
                    free = 0
                if free < size + ROOM:  # (this one doesn't fit; smaller ones still may)
                    no_room = True
                    out.failed.append((str(full), "The backup drive is full"))
                    continue
                partial = dst.with_name(dst.name + PARTIAL)
                try:
                    got = _copy(full, dst)
                    if os.path.lexists(long_path(dst)) and _keep_old(dst, older, rel):
                        out.kept_old += 1
                    os.replace(long_path(partial), long_path(dst))
                    out.copied += 1
                    out.bytes += got
                except OSError as e:
                    out.failed.append((str(full), e.strerror or str(e)))
                    try:
                        os.remove(long_path(partial))
                    except OSError:
                        pass
                if progress is not None:
                    progress(seen_files, out.bytes, full.name)
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
            # files deleted on the PC: their last copy goes to Older versions (never where a folder couldn't be read,
            # and never a file only in the cloud now: its copy here stays as it is)
            if base.is_dir():
                for rel, full, _size, _mtime in list(_walk(base, cancel, [], set())):
                    if os.path.normcase(str(rel)) in present:
                        continue
                    if any(rel.is_relative_to(u) for u in unread):
                        continue
                    if _keep_old(full, older, rel):
                        out.kept_old += 1
                _remove_empty(base)
    except Cancelled:
        out.problem = "Stopped"
    finally:
        out.seconds = time.monotonic() - started
    if no_room and not out.problem:
        out.problem = "The backup drive is full"
    prune(plan, now)
    return out


def _remove_empty(base: Path):
    """Empty folders left in the backup are taken out, and so is a half copy left by a run that never finished
    (the PC was switched off, the drive pulled out): it's only ever the backup's own, never a file of the PC's."""
    top = long_path(base)
    for folder, _dirs, files in os.walk(top, topdown=False):
        for name in files:
            if name.endswith(PARTIAL):
                try:
                    os.remove(long_path(os.path.join(folder, name)))
                except OSError:
                    pass
        if folder != top:
            try:
                os.rmdir(long_path(folder))  # (only ever an empty one: one emptied just now, below it, counts too)
            except OSError:
                pass


def versions(plan: Plan) -> list[Path]:
    """The Older versions folders, newest first."""
    folder = home(plan) / OLDER
    try:
        return sorted((p for p in folder.iterdir() if p.is_dir() and STAMP_RE.match(p.name)), reverse=True)
    except OSError:
        return []


def prune(plan: Plan, now: float | None = None) -> int:
    """Older versions kept longer than the plan says are deleted (only the dated folders the backup made)."""
    now = time.time() if now is None else now
    gone = 0
    for v in versions(plan):
        try:
            when = time.mktime(time.strptime(v.name[:16], STAMP))
        except ValueError:
            continue
        if now - when > max(1, plan.keep_days) * 86400:
            shutil.rmtree(long_path(v), ignore_errors=True)
            gone += 1
    return gone


def finished(plan: Plan, summary: Summary, now: float | None = None) -> None:
    """What the plan keeps of a run (shown on the page). A run that stopped before the end doesn't count as the
    last backup: the next chance to back up by itself tries again."""
    plan.last_problem = summary.problem
    if summary.problem:
        return
    plan.last = time.time() if now is None else now
    plan.last_files, plan.last_bytes, plan.last_failed = summary.copied, summary.bytes, len(summary.failed)
    plan.last_failed_paths = [short_path(str(f)) for f, _why in summary.failed[:FAILED_KEPT]]


# ----------------------------------------------------------------------------- checking every copy

def check_copies(plan: Plan, progress=None, cancel=None) -> Done:
    """Every file in the backup compared with its file on the PC, byte by byte (only those that haven't changed
    since: a changed one is the next backup's). A copy that doesn't match (a failing drive, a bad cable) is
    copied again. progress(files done, bytes read, name)."""
    out = Done()
    why = problem(plan.sources, plan.dest)
    if why or not home(plan).is_dir():
        out.problem = why or "Not backed up yet"
        return out
    root = home(plan)
    names = folder_names(plan.sources)
    local_time = keeps_local_time(plan.dest)
    try:
        for source in plan.sources:
            src = Path(source)
            if not src.is_dir():
                continue
            base = root / names[source]
            for _rel, full, size, mtime in _walk(src, cancel, [], set()):
                dst = base / _rel
                if not _same(size, mtime, dst, local_time):
                    continue
                try:
                    if not _same_bytes(full, dst, cancel):
                        _copy(full, dst)
                        os.replace(long_path(dst.with_name(dst.name + PARTIAL)), long_path(dst))
                        out.fixed += 1
                        log.info("backup check: %s didn't match its file, copied again", dst)
                except OSError as e:
                    out.failed.append((str(full), e.strerror or str(e)))
                out.files += 1
                out.bytes += size
                if progress is not None:
                    progress(out.files, out.bytes, full.name)
    except Cancelled:
        out.problem = "Stopped"
    if not out.problem:
        plan.last_check = time.time()
    return out


# ----------------------------------------------------------------------------- putting files back

def original_of(plan: Plan, item: Path) -> Path | None:
    """Where a file or folder in the backup came from: "E:\\PC backup\\Documents\\a.txt" and the same file in any
    Older versions folder → "C:\\Users\\me\\Documents\\a.txt". None if it isn't one of the backup's."""
    root = home(plan)
    try:
        rel = Path(os.path.relpath(os.path.abspath(item), os.path.abspath(root)))
    except ValueError:  # (another drive)
        return None
    parts = rel.parts
    if not parts or parts[0] == os.pardir:
        return None
    if parts[0].lower() == OLDER.lower():
        if len(parts) < 3 or not STAMP_RE.match(parts[1]):
            return None
        parts = parts[2:]
    by_name = {v.lower(): k for k, v in folder_names(plan.sources).items()}
    source = by_name.get(parts[0].lower())
    if source is None:
        return None
    return Path(source, *parts[1:])


def _beside(target: Path) -> Path:
    """"report (from backup).docx", or "report (from backup 2).docx" when that's taken too."""
    from .i18n import tr
    word = tr("from backup")
    n = 1
    while True:
        tag = word if n == 1 else f"{word} {n}"
        cand = target.with_name(f"{target.stem} ({tag}){target.suffix}")
        if not os.path.lexists(long_path(cand)):
            return cand
        n += 1


def restore(plan: Plan, items: list[Path], to: Path | None = None, progress=None, cancel=None) -> Done:
    """Folders or files from the backup (or an Older versions folder) put back: where they came from (to=None) or
    into the folder `to`. Nothing that's there is ever replaced: a file just like the backup's is left alone, and
    next to a different one the backup's copy comes as "name (from backup)". progress(files done, bytes, name)."""
    out = Done()
    jobs: list[tuple[Path, Path]] = []  # (in the backup, put back as)
    for item in items:
        item = Path(item)
        if to is not None:
            target_top = Path(to) / item.name
        else:
            target_top = original_of(plan, item)
            if target_top is None:
                out.failed.append((str(item), "It isn't in the backup"))
                continue
        jobs.append((item, target_top))
    try:
        for item, target_top in jobs:
            if os.path.isdir(long_path(item)):
                files = ((item / rel, target_top / rel, size, mtime)
                         for rel, _full, size, mtime in _walk(item, cancel, out.failed, set()))
            else:
                try:
                    st = os.stat(long_path(item))
                except OSError as e:
                    out.failed.append((str(item), e.strerror or str(e)))
                    continue
                files = iter([(item, target_top, st.st_size, st.st_mtime)])
            for src, dst, size, mtime in files:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                try:
                    if os.path.lexists(long_path(dst)):
                        if _same(size, mtime, dst):
                            out.skipped += 1
                            continue
                        dst = _beside(dst)
                        out.side_by_side += 1
                    got = _copy(src, dst)
                    os.replace(long_path(dst.with_name(dst.name + PARTIAL)), long_path(dst))
                    out.files += 1
                    out.bytes += got
                except OSError as e:
                    out.failed.append((str(src), e.strerror or str(e)))
                if progress is not None:
                    progress(out.files + out.skipped, out.bytes, src.name)
    except Cancelled:
        out.problem = "Stopped"
    return out
