"""Renaming never loses a name: cut short at any step (the app closed, the power gone), the next start puts every
file back under its old name; files whose new name is free are renamed straight away (renamesafe.py)."""
from __future__ import annotations

from pathlib import Path

import pytest

from corefold import renamer, renamesafe


class PowerCut(BaseException):
    """Not an OSError: nothing in the renaming catches it, like the process ending there."""


def _files(tmp_path: Path, names: list[str]) -> dict[str, Path]:
    d = tmp_path / "f"
    d.mkdir()
    out = {}
    for n in names:
        p = d / n
        p.write_text(f"content of {n}")
        out[n] = p
    return out


def _contents(folder: Path) -> dict[str, str]:
    return {p.name: p.read_text() for p in folder.iterdir()}


def test_free_names_are_renamed_straight_away(tmp_path):
    f = _files(tmp_path, ["a.txt", "b.txt"])
    steps = renamesafe.plan([(f["a.txt"], f["a.txt"].with_name("x.txt")),
                             (f["b.txt"], f["b.txt"].with_name("y.txt"))])
    assert all(not s["temp"] for s in steps)
    chain = renamesafe.plan([(f["a.txt"], f["b.txt"]), (f["b.txt"], f["b.txt"].with_name("c.txt"))])
    assert chain[0]["temp"].startswith(str(f["a.txt"].parent / renamesafe.TEMP_PREFIX)) and not chain[1]["temp"]


@pytest.mark.parametrize("kind", ["swap", "chain", "mixed"])
def test_renames_and_leaves_no_note(tmp_path, kind):
    f = _files(tmp_path, ["a", "b", "c", "d"])
    d = f["a"].parent
    pairs = {"swap": [(f["a"], f["b"]), (f["b"], f["a"])],
             "chain": [(f["a"], f["b"]), (f["b"], f["c"]), (f["c"], d / "z")],
             "mixed": [(f["a"], f["b"]), (f["b"], d / "x"), (f["c"], d / "y"), (f["d"], f["c"])]}[kind]
    notes = tmp_path / "notes"
    done = renamesafe.rename_all(pairs, folder=notes)
    after = _contents(d)
    for old, new in pairs:
        assert after[new.name] == f"content of {old.name}"
    assert len(done) == len(pairs) and not list(notes.glob("*.json"))
    assert not any(n.startswith(renamesafe.TEMP_PREFIX) for n in after)


def test_cut_short_at_any_step_is_put_back_at_next_start(tmp_path, monkeypatch):
    names = ["a", "b", "c", "d", "e"]
    real = Path.rename
    for cut_at in range(1, 9):
        root = tmp_path / str(cut_at)
        root.mkdir()
        f = _files(root, names)
        d = f["a"].parent
        before = _contents(d)
        # a → b → c chain, a swap d ⇄ e, and nothing free: every kind of step
        pairs = [(f["a"], f["b"]), (f["b"], f["c"]), (f["c"], d / "new-c"), (f["d"], f["e"]), (f["e"], f["d"])]
        calls = {"n": 0}

        def cut(self, target, _real=real, _calls=calls, _at=cut_at):
            _calls["n"] += 1
            if _calls["n"] == _at:
                raise PowerCut()
            return _real(self, target)
        notes = root / "notes"
        monkeypatch.setattr(Path, "rename", cut)
        with pytest.raises(PowerCut):
            renamesafe.rename_all(pairs, folder=notes)
        monkeypatch.setattr(Path, "rename", real)
        assert list(notes.glob("rename-*.json")), "the note is there until the renaming ends"
        back, left = renamesafe.finish_unfinished(notes)
        assert left == 0
        assert _contents(d) == before, f"cut at step {cut_at}"
        assert not list(notes.glob("rename-*.json"))


def test_a_failure_puts_everything_back_and_drops_the_note(tmp_path, monkeypatch):
    f = _files(tmp_path, ["a", "b", "c"])
    d = f["a"].parent
    before = _contents(d)
    real = Path.rename
    calls = {"n": 0}

    def fail_third(self, target):
        calls["n"] += 1
        if calls["n"] == 3:
            raise PermissionError("in use")
        return real(self, target)
    monkeypatch.setattr(Path, "rename", fail_third)
    notes = tmp_path / "notes"
    with pytest.raises(OSError):
        renamesafe.rename_all([(f["a"], f["b"]), (f["b"], f["c"]), (f["c"], d / "z")], folder=notes)
    monkeypatch.setattr(Path, "rename", real)
    assert _contents(d) == before and not list(notes.glob("*.json"))


def test_a_note_for_a_missing_drive_waits(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    gone = tmp_path / "not-plugged-in"
    (notes / "rename-1.json").write_text(
        '{"version": 1, "steps": [{"old": "%s", "new": "%s", "temp": ""}]}'
        % ((gone / "a").as_posix(), (gone / "b").as_posix()))
    assert renamesafe.finish_unfinished(notes) == (0, 1)
    assert (notes / "rename-1.json").exists()
    (notes / "rename-1.json").write_text("not json")
    renamesafe.finish_unfinished(notes)
    assert not (notes / "rename-1.json").exists()


@pytest.mark.parametrize("pattern,risky", [("(a+)+", True), ("(.*)*b", True), ("(x{2,})+", True),
                                           ("((ab)+)*", True), ("(a+)", False), ("a+b*", False),
                                           (r"\(a+\)+", False), ("[(]a+[)]+", False), ("(IMG)_(\\d+)", False)])
def test_patterns_that_could_freeze_are_refused(pattern, risky):
    assert renamer.repeats_a_repeat(pattern) is risky
    p = {"find": pattern, "pattern": True}
    assert (renamer.pattern_problem(p) == renamer.RISKY) is risky
