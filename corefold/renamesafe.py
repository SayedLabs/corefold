"""Renaming many files so that names are never lost, even if Rakiza Core is closed, the PC loses power or the
drive is pulled out half-way.

Before the first file is touched, a small note (the old, temporary and new name of every file) is written to the
settings folder; it goes once the last file has its name. If Rakiza Core finds such a note when it starts, the
renaming didn't finish, and every file gets its old name back (all or nothing, like a renaming that fails).

Only the files whose new name is another file's old name in the same renaming ("a → b, b → c", two names swapped,
"photo → Photo") go through a temporary name; the others are renamed straight away, which is half the work for a
folder that OneDrive or Dropbox keeps in sync.

No Qt and no heavy imports here: the app looks for notes as it starts."""
from __future__ import annotations

import json
import logging
import os
import uuid
from pathlib import Path
from typing import Callable

log = logging.getLogger("corefold")

TEMP_PREFIX = ".rakiza-rename-"
OLD_TEMP_PREFIXES = (".corefold-rename-",)  # (left by versions before 2.4.1: only ever recognised)
FOLDER = "rename-notes"


def _key(p: Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def notes_folder() -> Path:
    from .settings import CONFIG_DIR
    return CONFIG_DIR / FOLDER


def temp_name(p: Path) -> Path:
    return p.with_name(f"{TEMP_PREFIX}{uuid.uuid4().hex[:8]}")


def plan(pairs: list[tuple[Path, Path]]) -> list[dict]:
    """[(old, new)] → the steps: {"old", "new", "temp"} where temp is "" when the file is renamed straight away."""
    olds = {_key(o) for o, _ in pairs}
    steps = []
    for old, new in pairs:
        t = str(temp_name(old)) if _key(new) in olds else ""
        steps.append({"old": str(old), "new": str(new), "temp": t})
    return steps


def _write_note(steps: list[dict], folder: Path | None) -> Path | None:
    """The note, written in full before anything is renamed (atomically: a note cut short is no note)."""
    folder = folder or notes_folder()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        note = folder / f"rename-{uuid.uuid4().hex[:12]}.json"
        tmp = note.with_name(note.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "steps": steps}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, note)
        return note
    except OSError:
        # (a full or read-only settings folder mustn't stop the renaming: it only loses the safety net)
        log.exception("couldn't write the renaming note")
        return None


def _drop_note(note: Path | None):
    if note is not None:
        try:
            note.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            log.exception("couldn't remove the renaming note %s", note)


def put_back(steps: list[dict]) -> tuple[int, int]:
    """Every file of an unfinished renaming gets its old name back, whichever step it had reached.
    Returns (files put back, files that couldn't be). Safe to run more than once."""
    ex = os.path.lexists
    back = failed = 0
    temps = [s for s in steps if s.get("temp")]
    straight = [s for s in steps if not s.get("temp")]
    # 1. files that already have a new name that was someone's old name: back to their temporary name first,
    #    to free those old names (a file is there only if its old and temporary names are both gone)
    for s in temps:
        old, new, t = Path(s["old"]), Path(s["new"]), Path(s["temp"])
        if not ex(t) and not ex(old) and ex(new):
            try:
                new.rename(t)
            except OSError:
                log.exception("couldn't put back %s", old)
    # 2. files renamed straight away (their new name was nobody's old name)
    for s in straight:
        old, new = Path(s["old"]), Path(s["new"])
        if ex(old) or not ex(new):
            continue
        try:
            new.rename(old)
            back += 1
        except OSError:
            failed += 1
            log.exception("couldn't put back %s", old)
    # 3. files waiting under a temporary name
    for s in temps:
        old, t = Path(s["old"]), Path(s["temp"])
        if not ex(t):
            continue
        try:
            if ex(old) and _key(old) != _key(t):
                raise FileExistsError(old)
            t.rename(old)
            back += 1
        except OSError:
            failed += 1
            log.exception("couldn't put back %s", old)
    return back, failed


def rename_all(pairs: list[tuple[Path, Path]], progress: Callable[[float], None] | None = None,
               folder: Path | None = None) -> list[tuple[Path, Path]]:
    """Renames every (old, new), all or nothing. Returns [(new, old)] for Undo. Raises OSError (with every file
    back under its old name) if one can't be renamed."""
    steps = plan(pairs)
    note = _write_note(steps, folder)
    n, i = len(steps), 0

    def step():
        nonlocal i
        i += 1
        if progress:
            progress(i / n)
    try:
        for s in steps:  # the ones in the way move aside
            if s["temp"]:
                Path(s["old"]).rename(s["temp"])
        for s in steps:  # the ones whose new name is free
            if not s["temp"]:
                old, new = Path(s["old"]), Path(s["new"])
                if os.path.lexists(new):  # (taken since the check: never over another file)
                    raise FileExistsError(new)
                old.rename(new)
                step()
        for s in steps:  # the ones that waited
            if s["temp"]:
                new = Path(s["new"])
                if os.path.lexists(new):
                    raise FileExistsError(new)
                Path(s["temp"]).rename(new)
                step()
    except OSError:
        _back, failed = put_back(steps)
        if not failed:
            _drop_note(note)  # (otherwise it stays, and the next start tries again)
        raise
    _drop_note(note)
    return [(Path(s["new"]), Path(s["old"])) for s in steps]


def finish_unfinished(folder: Path | None = None) -> tuple[int, int]:
    """At start: renamings that never finished are put back. Returns (files put back, files still left).
    A note whose files can't be reached at all (a drive that isn't plugged in) stays for next time."""
    folder = folder or notes_folder()
    try:
        notes = sorted(folder.glob("rename-*.json"))
    except OSError:
        return 0, 0
    back = left = 0
    for note in notes:
        try:
            if note.stat().st_size > 20_000_000:  # (not something this wrote)
                raise ValueError("too big")
            steps = json.loads(note.read_text("utf-8")).get("steps", [])
            steps = [s for s in steps if isinstance(s, dict) and {"old", "new", "temp"} <= set(s)]
        except (OSError, ValueError, AttributeError):
            log.exception("couldn't read the renaming note %s", note)
            _drop_note(note)
            continue
        if steps and not any(Path(s["old"]).parent.exists() for s in steps):
            log.info("renaming note %s: its folder isn't there now, kept for later", note.name)
            left += len(steps)
            continue
        b, failed = put_back(steps)
        log.info("an unfinished renaming was put back: %d files (%d couldn't be)", b, failed)
        back += b
        left += failed
        if not failed:
            _drop_note(note)
    return back, left
