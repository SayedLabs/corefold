"""Rakiza Core Changes' page: what it says from what a look wrote down (the look itself is faked), what its
actions do, and the words it must never use."""
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton

from corefold import changes, settings as settings_mod, tools
from corefold.changes import (DEFENDER, LOOK, NOTE, ONLINE, REMOTE_TOOL, SERVICE, STARTUP, STATE, Item, Record,
                              Signatures)


class Readers:
    def __init__(self):
        self.started, self.svc, self.net, self.stand, self.run = [], [], ([], []), [], []

    def startup(self):
        return list(self.started)

    def services(self):
        return list(self.svc)

    def online(self):
        return list(self.net[0]), list(self.net[1])

    def state(self, running):
        return [Item(**i.as_dict()) for i in self.stand]

    def running(self):
        return list(self.run)

    def risky_ports(self):
        return frozenset({3389})


class Proc:
    """The small copy that looks, faked: it has "quit" as soon as it's asked."""
    def __init__(self, code=0):
        self.code = code

    def poll(self):
        return self.code

    def kill(self):
        pass


@pytest.fixture
def world(tmp_path, monkeypatch):
    from corefold import scan
    monkeypatch.setattr(scan, "where_it_is", lambda path: "temp" if "odd" in Path(path).parts else "")
    record = Record(tmp_path / "Changes")
    readers = Readers()

    def file(rel: str) -> str:   # (a real file: a signature is only read for one that's there)
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return str(path)
    readers.file = file
    sigs = Signatures(record.folder, check=lambda path: ("unsigned", "") if "odd" in Path(path).parts else ("signed", "Good Co"))
    return record, readers, sigs


@pytest.fixture
def make_page(qtbot, world, monkeypatch):
    from corefold import app as A
    from corefold import changespage
    record, readers, sigs = world
    s = settings_mod.Settings.load()
    s.first_run = False
    s.tour_done = True
    s.animations = False
    s.save()
    c = A.Controller(A.QApplication.instance(), QIcon())
    looks = []

    def start_look(files):
        looks.append(files)
        monkeypatch.setattr(changes, "new_files", lambda **_: [
            {"name": "invoice.pdf.exe", "path": "C:/Users/me/Downloads/invoice.pdf.exe", "t": time.time() - 60,
             "folder": False, "size": 2048, "runs": True, "looks_like": ".pdf", "from": "files.example.com",
             "signed": "unsigned", "signer": ""}])
        monkeypatch.setattr(changes, "deleted_files", lambda **_: [
            {"name": "notes.txt", "path": "C:\\Users\\me\\Documents\\notes.txt", "t": time.time() - 3600,
             "size": 10}])
        changes.look(record, readers, sigs, files=files)
        return Proc()

    pages = []

    def make():
        p = changespage.ChangesPage(c, QHBoxLayout(), record=record, start_look=start_look)
        qtbot.addWidget(p)
        p.resize(1100, 900)
        p.show()
        pages.append(p)
        return p
    make.looks = looks
    yield make
    from shiboken6 import delete
    for p in pages:
        p.poll.stop()
    c.tray.hide()
    for timer in c.findChildren(QTimer):
        timer.stop()
    delete(c)


def _texts(widget) -> str:
    return "\n".join(lab.text() for lab in widget.findChildren(QLabel) if lab.isVisibleTo(widget))


def _opened(page, qtbot):
    page.ensure_loaded()
    qtbot.waitUntil(lambda: page.proc is None and "files_t" in (page.data.get("last") or {}), timeout=5000)
    qtbot.wait(50)


def test_the_tool_is_ready_in_computer_and_waits_switched_off():
    assert tools.state("changes") == tools.AVAILABLE
    assert tools.SECTION_OF["changes"].id == "computer"
    s = settings_mod.Settings()
    s.known_tools = [t.id for t in tools.TOOLS if t.id != "changes"]
    assert "changes" in [t.id for t in tools.offer_new_tools(s)]
    assert not tools.is_on(s, "changes")


def test_the_first_look_learns_and_says_so(make_page, world, qtbot):
    record, readers, _ = world
    readers.started = [Item(STARTUP, "HKCU-Run|Chat", "Chat", path=readers.file("apps/chat.exe"), ref="HKCU-Run|Chat")]
    page = make_page()
    _opened(page, qtbot)
    assert make_page.looks == [True]            # (the page's look reads the files too)
    assert not page.rows                        # what was there already isn't "new"
    words = _texts(page)
    assert "First look done" in words
    assert "Nothing is set in these places right now" in words
    assert "can't see" in words                 # what the page can't see is always said


def test_what_is_new_shows_with_its_level_and_the_headline_counts_it(make_page, world, qtbot):
    record, readers, sigs = world
    readers.started = [Item(STARTUP, "HKCU-Run|Chat", "Chat", path=readers.file("apps/chat.exe"), ref="HKCU-Run|Chat")]
    changes.look(record, readers, sigs)
    readers.started.append(Item(STARTUP, "HKCU-Run|Odd", "Odd helper", path=readers.file("odd/helper.exe"),
                                ref="HKCU-Run|Odd"))
    readers.svc = [Item(SERVICE, "goodsvc", "Good service", path=readers.file("apps/svc.exe"))]
    changes.look(record, readers, sigs)         # (services are read for the first time here: learned silently)
    readers.svc.append(Item(SERVICE, "newsvc", "Fresh service", path=readers.file("apps/fresh.exe")))
    page = make_page()
    _opened(page, qtbot)
    titles = [r.row.title.text() for r in page.rows]
    assert any("Odd helper now starts with Windows" in t for t in titles)
    assert any("New service: Fresh service" in t for t in titles)
    odd = next(r for r in page.rows if r.item.key == "HKCU-Run|Odd")
    assert odd.item.level == LOOK and "Not signed" in odd.row.description.text()
    fresh = next(r for r in page.rows if r.item.key == "newsvc")
    assert fresh.item.level == NOTE and "Good Co" in fresh.row.description.text()
    assert page.headline.text() == "1 thing worth a look"
    page._filter("look")
    assert [r.item.key for r in page.rows] == ["HKCU-Run|Odd"]


def test_how_things_stand_shows_from_the_first_look(make_page, world, qtbot):
    record, readers, _ = world
    readers.stand = [Item(DEFENDER, "disableantispyware", "DisableAntiSpyware", what=STATE),
                     Item(REMOTE_TOOL, "anydesk", "AnyDesk", path=readers.file("apps/AnyDesk.exe"), what=STATE)]
    page = make_page()
    _opened(page, qtbot)
    titles = [r.row.title.text() for r in page.standing_rows]
    assert any("Microsoft Defender" in t for t in titles) and any("AnyDesk" in t for t in titles)
    assert page.headline.text() == "Worth a look: 2"
    # "don't mention this again": it goes, the count of what's kept quiet shows, and it can come back
    row = next(r for r in page.standing_rows if r.item.kind == REMOTE_TOOL)
    page.set_quiet(row.item)
    qtbot.waitUntil(lambda: len(page.standing_rows) == 1, timeout=3000)
    assert page.quiet_btn.isVisible() and "1" in page.quiet_btn.text()
    assert page.headline.text() == "1 thing worth a look"
    page.record.set_quiet(row.item.mark, False)
    page.reload()
    qtbot.waitUntil(lambda: len(page.standing_rows) == 2, timeout=3000)
    assert not page.quiet_btn.isVisible()


def test_this_was_me_takes_it_out_of_the_count_but_not_out_of_the_diary(make_page, world, qtbot):
    record, readers, sigs = world
    changes.look(record, readers, sigs)
    readers.started = [Item(STARTUP, "HKCU-Run|Odd", "Odd helper", path=readers.file("odd/helper.exe"), ref="HKCU-Run|Odd")]
    changes.look(record, Readers(), sigs)       # (an empty list forgets nothing)
    changes.look(record, readers, sigs)
    page = make_page()
    _opened(page, qtbot)
    assert page.headline.text() == "1 thing worth a look"
    page.set_mine(page.rows[0].item, True)
    qtbot.waitUntil(lambda: page.rows and page.rows[0].mine, timeout=3000)
    assert "worth a look" not in page.headline.text().lower()
    assert "You said this was you" in _texts(page)
    assert len(record.events()) == 1


def test_files_that_came_and_went(make_page, world, qtbot):
    page = make_page()
    _opened(page, qtbot)
    words = _texts(page)
    assert "invoice.pdf.exe" in words and "files.example.com" in words and "Not signed" in words
    assert "A program whose name looks like another kind of file" in words
    assert "notes.txt" in words and "Documents" in words
    assert "moves can't be shown" in words


def test_many_changes_from_one_look_are_folded(make_page, world, qtbot):
    record, readers, sigs = world
    changes.look(record, readers, sigs)
    readers.net = ([Item(ONLINE, f"c:/apps/p{n}.exe", f"Program {n}", path=readers.file(f"apps/p{n}.exe")) for n in range(9)],
                   [])
    changes.look(record, readers, sigs)
    page = make_page()
    _opened(page, qtbot)
    assert len(page.rows) == 9
    assert sum(1 for r in page.rows if r.isVisibleTo(page)) == 4
    more = next(b for b in page.findChildren(QPushButton) if "more from the same moment" in b.text())
    more.click()
    assert sum(1 for r in page.rows if r.isVisibleTo(page)) == 9


def test_clearing_the_diary_keeps_what_was_seen(make_page, world, qtbot, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from corefold import sheet
    record, readers, sigs = world
    changes.look(record, readers, sigs)
    readers.started = [Item(STARTUP, "HKCU-Run|Odd", "Odd helper", path=readers.file("odd/helper.exe"), ref="HKCU-Run|Odd")]
    changes.look(record, Readers(), sigs)
    changes.look(record, readers, sigs)
    page = make_page()
    _opened(page, qtbot)
    assert page.rows
    monkeypatch.setattr(sheet, "question", lambda *a, **k: QMessageBox.Yes)
    page.clear()
    qtbot.waitUntil(lambda: not page.rows, timeout=3000)
    assert not record.events()
    page.look_again(force=True)
    qtbot.waitUntil(lambda: page.proc is None, timeout=3000)
    qtbot.wait(100)
    assert not page.rows                        # (not new again)


def test_a_look_that_fails_is_said(qtbot, make_page):
    page = make_page()
    page.start_look = lambda files: None
    page.look_again(force=True)
    assert page.problem.isVisible() and "couldn't take a look" in page.problem.text()
    page.start_look = lambda files: Proc(1)
    page.look_again(force=True)
    qtbot.waitUntil(lambda: page.proc is None, timeout=3000)
    assert page.problem.isVisible()


FORBIDDEN = ("safe", "secure", "hacked", "infected", "virus", "malware", "threat", "suspicious", "clean",
             "protected", "at risk")


def test_the_page_never_says_safe_or_hacked():
    """Changes says what changed and what it looked at. It can't know a PC is safe, so no word of it says so."""
    import ast
    import corefold
    root = Path(corefold.__file__).parent
    found = []
    for name in ("changespage.py",):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and node.args \
                    and isinstance(node.args[0], ast.Constant):
                text = str(node.args[0].value).lower()
                found += [(w, text) for w in FORBIDDEN if w in text.replace("windows security", "").replace("antivirus", "")]
    words = " ".join(tools.BY_ID["changes"].features + (tools.BY_ID["changes"].line,)).lower()
    found += [(w, words) for w in FORBIDDEN if w in words]
    assert not found
