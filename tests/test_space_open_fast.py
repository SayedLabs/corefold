"""Rakiza Core Space opening at once: the map kept on the disk from the last look (shown straight away, then
made again quietly), and the look shared between helper processes (the same map as helper threads make)."""
import os
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHBoxLayout

from corefold import settings as settings_mod
from corefold import space, spacehelp

sys.path.insert(0, str(Path(__file__).parent))
from test_space_live import _same, _tree  # noqa: E402


def _bigger_tree(tmp_path: Path) -> Path:
    root = _tree(tmp_path)
    for i in range(30):  # (enough folders that the helpers get batches, not one folder each)
        d = root / "Lots" / f"group {i}" / "inner"
        d.mkdir(parents=True)
        (d.parent / f"notes {i}.txt").write_bytes(b"n" * (i + 5))
        (d / f"clip{i}.mp4").write_bytes(b"c" * (100 + i))
        (d / "README").write_bytes(b"r" * 7)        # (no extension)
        (d / ".hidden").write_bytes(b"h" * 3)       # (a name that's all extension)
        (d / f"archive.{i}.tar.gz").write_bytes(b"a" * 11)
    (root / "Empty").mkdir()
    (root / "Arabic ملفات").mkdir()
    (root / "Arabic ملفات" / "صورة.jpg").write_bytes(b"p" * 333)
    return root


# ---- the look shared between helper processes

def test_helper_processes_make_the_same_map_as_threads(tmp_path):
    root = _bigger_tree(tmp_path)
    _same(space.scan(root, workers=4), spacehelp.scan(root, helpers=3))


def test_a_helper_that_cant_start_is_replaced_by_reading_here(tmp_path, monkeypatch):
    root = _bigger_tree(tmp_path)
    monkeypatch.setattr(spacehelp, "_command", lambda: ([str(tmp_path / "no such program.exe"), "x"], {}))
    _same(space.scan(root, workers=4), spacehelp.scan(root, helpers=2))


def test_a_helper_that_stops_is_replaced_by_reading_here(tmp_path, monkeypatch):
    root = _bigger_tree(tmp_path)
    monkeypatch.setattr(spacehelp, "_command", lambda: ([sys.executable, "-c", "import sys; sys.stdin.read(5)"], {}))
    _same(space.scan(root, workers=4), spacehelp.scan(root, helpers=2))


def test_frames_are_checked():
    parts = [b"one", b"", b"three"]
    assert spacehelp._unpack(spacehelp._pack(parts)) == parts
    with pytest.raises(ValueError):
        spacehelp._unpack(spacehelp._pack(parts) + b"x")
    assert spacehelp.helpers_for(32) == 10 and spacehelp.helpers_for(2) == 2 and spacehelp.helpers_for(8) == 4


def test_stopping_a_shared_look(tmp_path):
    import threading
    root = _bigger_tree(tmp_path)
    cancel = threading.Event()
    cancel.set()
    result = spacehelp.scan(root, cancel, helpers=2)
    assert result.cancelled


# ---- the map kept for next time

def test_a_kept_map_reads_back_the_same(tmp_path):
    root = _bigger_tree(tmp_path)
    result = spacehelp.scan(root, helpers=2)
    result.made = 1234.5
    file = space.map_file(root, tmp_path / "maps")
    assert space.save_map(result, file)
    back = space.load_map(file)
    _same(result, back)
    assert back.old == result.old and back.made == 1234.5 and back.saved > 0
    assert str(back.root.path) == str(result.root.path)

    def walk(x, y):
        assert x.times == y.times and x.newest == y.newest and x.denied == y.denied
        for cx, cy in zip(x.children, y.children):
            assert cy.parent is y
            walk(cx, cy)
    walk(result.root, back.root)
    assert space.find(back, "clip")[1] == 30                   # (searching works on it)


def test_odd_names_survive_being_kept(tmp_path):
    top = space.Folder("D:\\")
    odd = space.Folder("bad \udc80 name", top)                 # (Windows allows half a UTF-16 pair in a name)
    top.children.append(odd)
    odd.set_files([(5, "x\udcff.bin", 1.0), (3, "ملف.txt", 2.0)])
    odd.size, odd.files = 8, 2
    top.size, top.files, top.folders = 8, 2, 1
    result = space.Scan(top, files=2, folders=1, biggest=[(5, "D:\\bad \udc80 name\\x\udcff.bin")])
    file = tmp_path / "odd.map"
    assert space.save_map(result, file)
    back = space.load_map(file)
    assert back.root.children[0].name == "bad \udc80 name"
    assert back.root.children[0].own_files() == [(5, "x\udcff.bin"), (3, "ملف.txt")]
    assert back.biggest == result.biggest


def test_a_broken_map_is_not_believed(tmp_path):
    root = _tree(tmp_path)
    file = tmp_path / "m.map"
    assert space.save_map(space.scan(root, workers=2), file)
    data = file.read_bytes()
    for bad in (b"", b"nonsense", data[:len(data) // 2], data[:-10] + b"0123456789", b"RKMAP1\0\0" + b"\xff" * 40):
        file.write_bytes(bad)
        assert space.load_map(file) is None
    assert space.load_map(tmp_path / "missing.map") is None


def test_only_the_latest_maps_are_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(space, "KEEP_MAPS_SAVED", 2)
    root = _tree(tmp_path)
    result = space.scan(root, workers=2)
    folder = tmp_path / "maps"
    for i in range(4):
        f = folder / f"{i}.map"
        assert space.save_map(result, f)
        os.utime(f, (1000 + i, 1000 + i))
    space._tidy_maps(folder)
    assert sorted(p.name for p in folder.glob("*.map")) == ["2.map", "3.map"]
    space.forget_saved_maps(folder)
    assert not list(folder.glob("*.map"))


def test_a_map_kept_while_it_changes(tmp_path):
    """What freeze() took is written as it was, whatever happens to the map after."""
    root = _tree(tmp_path)
    result = space.scan(root, workers=2)
    frozen = space.freeze(result)
    disks = next(c for c in result.root.children if c.name == "Disks")
    space.forget(result, root / "Disks" / "win.iso", None)    # (changed after: not in what's kept)
    assert disks.size == 0
    file = tmp_path / "m.map"
    assert space.save_map(None, file, frozen)
    back = space.load_map(file)
    assert next(c for c in back.root.children if c.name == "Disks").size == 9000


# ---- the page: the map from last time at once, then the fresh one in its place

@pytest.fixture
def page(qtbot, monkeypatch):
    from corefold import app as A
    from corefold import spacepage
    from corefold.spacepage import SpacePage
    # (these maps are seconds old: as after a day away, they're looked through again as they open. Whether a new
    # one is: tests/test_space_open_sense.py)
    monkeypatch.setattr(spacepage, "FRESH_ENOUGH", 0)
    monkeypatch.setattr(spacepage, "FRESH_ENOUGH_SLOW", 0)
    s = settings_mod.Settings.load()
    s.first_run = False
    s.tour_done = True
    s.animations = False
    s.space_keep_maps = True
    s.save()
    c = A.Controller(A.QApplication.instance(), QIcon())
    p = SpacePage(c, QHBoxLayout())
    qtbot.addWidget(p)
    p.resize(1200, 800)
    p.show()
    yield p
    from PySide6.QtCore import QTimer
    from shiboken6 import delete
    c.tray.hide()
    for timer in c.findChildren(QTimer):
        timer.stop()
    delete(c)


def test_opening_again_shows_the_map_from_last_time_then_the_fresh_one(page, qtbot, tmp_path):
    root = _bigger_tree(tmp_path)
    space.forget_saved_maps()
    page.start_scan(root)                                      # the first look: made, shown, kept on the disk
    qtbot.waitUntil(lambda: page.scan is not None, timeout=20000)
    qtbot.waitUntil(lambda: space.map_file(root).is_file(), timeout=10000)
    first = page.scan
    assert not first.stale
    page._back_to_drives()
    page.kept.clear()                                          # (as after a restart)
    (root / "Disks" / "new.iso").write_bytes(b"n" * 5000)      # (changed since: the fresh look finds it)
    page.start_scan(root)
    qtbot.waitUntil(lambda: page.scan is not None, timeout=10000)
    old = page.scan
    assert old.stale and old.root.size == first.root.size      # the map from last time, at once…
    assert "Updating" in page.live_badge.text() and page.live_badge.isVisible()
    page.open_folder(next(c for c in old.root.children if c.name == "Disks"))
    qtbot.waitUntil(lambda: page.scan is not old, timeout=20000)  # …then the fresh one, at the same folder
    assert not page.scan.stale and page.scan.root.size == first.root.size + 5000
    assert page.here.name == "Disks" and page.here.size == 14000
    assert "Updating" not in page.live_badge.text()
    _same(page.scan, space.scan(root, workers=2))
    qtbot.waitUntil(lambda: space.load_map(space.map_file(root)).root.size == page.scan.root.size, timeout=10000)


def test_look_again_skips_the_map_from_last_time(page, qtbot, tmp_path):
    root = _tree(tmp_path)
    space.forget_saved_maps()
    page.start_scan(root)
    qtbot.waitUntil(lambda: page.scan is not None and space.map_file(root).is_file(), timeout=20000)
    page._rescan()
    qtbot.waitUntil(lambda: page.scan is not None, timeout=20000)
    assert not page.scan.stale


def test_a_map_that_cant_be_read_is_looked_through_instead(page, qtbot, tmp_path):
    root = _tree(tmp_path)
    file = space.map_file(root)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"RKMAP1\0\0broken")
    page.start_scan(root)
    qtbot.waitUntil(lambda: page.scan is not None, timeout=20000)
    assert not page.scan.stale and page.scan.root.size == space.scan(root, workers=2).root.size


def test_turning_keeping_off_deletes_the_maps(page, qtbot, tmp_path):
    root = _tree(tmp_path)
    page.start_scan(root)
    qtbot.waitUntil(lambda: page.scan is not None and space.map_file(root).is_file(), timeout=20000)
    page.keep_maps.setChecked(False)
    qtbot.waitUntil(lambda: not space.map_file(root).is_file(), timeout=5000)
    assert page.c.settings.space_keep_maps is False
    page._back_to_drives()
    page.kept.clear()
    page.start_scan(root)
    qtbot.waitUntil(lambda: page.scan is not None, timeout=20000)
    assert not page.scan.stale and not space.map_file(root).is_file()
