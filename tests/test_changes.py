"""Rakiza Core Changes: what counts as new, what's worth a look, the diary, and the files it reads when its
page opens. Everything here runs on made-up readings, so it's the same on any PC."""
import json
import os
import struct
import sys
import time
from pathlib import Path

import pytest

from corefold import changes
from corefold.changes import (CHANGED, DEFENDER, HOSTS, LOOK, NOTE, ONLINE, PORT, PROXY, SERVICE, STARTUP,
                              STATE, TASK, Item, Record, Signatures)

NOW = 1_800_000_000.0
DAY = 86400


class FakeReaders(changes.Readers):
    def __init__(self):
        self.started: list[Item] | None = []
        self.svcs: list[Item] | None = []
        self.net: tuple[list[Item], list[Item]] | None = ([], [])
        self.stands: list[Item] = []
        self.runs: list[str] = []

    def startup(self):
        return None if self.started is None else [Item(**i.as_dict()) for i in self.started]

    def services(self):
        return None if self.svcs is None else [Item(**i.as_dict()) for i in self.svcs]

    def online(self):
        return None if self.net is None else ([Item(**i.as_dict()) for i in self.net[0]],
                                              [Item(**i.as_dict()) for i in self.net[1]])

    def state(self, running):
        return [Item(**i.as_dict()) for i in self.stands]

    def running(self):
        return list(self.runs)

    def risky_ports(self):
        return frozenset({3389, 445})


def make(tmp_path, signed=None):
    """A record in a throwaway folder, and signatures answered from a table ({file name: signer})."""
    signed = signed or {}

    def check(path):
        who = signed.get(os.path.basename(path))
        return ("signed", who) if who else ("unsigned", "")
    record = Record(tmp_path / "Changes")
    return record, Signatures(record.folder, check=check)


def program(folder: Path, name: str, body: bytes = b"x") -> str:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(body)
    return str(path)


def take(record, sigs, readers, now=NOW, **kw):
    return changes.look(record, readers, Signatures(record.folder, check=sigs.check), now=now, **kw)


@pytest.fixture(autouse=True)
def places(monkeypatch, tmp_path):
    """A file is in an odd place when it's under .../odd/ (the real answer asks Windows' folders)."""
    from corefold import scan
    monkeypatch.setattr(scan, "where_it_is", lambda p: "temp" if os.sep + "odd" + os.sep in p else "")


def test_the_first_look_only_learns_and_says_so(tmp_path):
    record, sigs = make(tmp_path)
    r = FakeReaders()
    r.started = [Item(STARTUP, "HKCU-Run|Old", "Old", path=program(tmp_path / "apps", "old.exe"))]
    first = take(record, sigs, r)
    assert first["first"] is True and first["fresh"] == []
    assert record.events(NOW) == []
    again = take(record, sigs, r, now=NOW + 60)
    assert again["first"] is False and again["fresh"] == []


def test_a_new_startup_entry_is_in_the_diary_once(tmp_path):
    record, sigs = make(tmp_path, {"good.exe": "Good Maker"})
    r = FakeReaders()
    take(record, sigs, r)
    r.started = [Item(STARTUP, "HKCU-Run|Good", "Good", path=program(tmp_path / "apps", "good.exe")),
                 Item(STARTUP, "HKCU-Run|Odd", "Odd", path=program(tmp_path / "odd", "odd.exe")),
                 Item(TASK, "Task|\\Updater", "Updater", path=program(tmp_path / "apps", "good.exe"))]
    found = take(record, sigs, r, now=NOW + 60)["fresh"]
    by_key = {d["key"]: d for d in found}
    assert set(by_key) == {"HKCU-Run|Good", "HKCU-Run|Odd", "Task|\\Updater"}
    assert by_key["HKCU-Run|Good"]["level"] == NOTE and by_key["HKCU-Run|Good"]["signer"] == "Good Maker"
    assert by_key["HKCU-Run|Odd"]["level"] == LOOK      # (no signature, and it starts by itself)
    assert by_key["Task|\\Updater"]["kind"] == TASK
    assert take(record, sigs, r, now=NOW + 120)["fresh"] == []    # (said once)
    assert [e.key for e in record.events(NOW + 120)] and len(record.events(NOW + 120)) == 3


def test_something_taken_out_and_put_back_is_new_again(tmp_path):
    record, sigs = make(tmp_path)
    r = FakeReaders()
    one = Item(STARTUP, "HKCU-Run|A", "A", path=program(tmp_path / "apps", "a.exe"))
    two = Item(STARTUP, "HKCU-Run|B", "B", path=program(tmp_path / "apps", "b.exe"))
    r.started = [one, two]
    take(record, sigs, r)
    r.started = [one]
    assert take(record, sigs, r, now=NOW + 60)["fresh"] == []
    r.started = [one, two]
    assert [d["key"] for d in take(record, sigs, r, now=NOW + 120)["fresh"]] == ["HKCU-Run|B"]


def test_a_list_that_could_not_be_read_forgets_nothing(tmp_path):
    record, sigs = make(tmp_path)
    r = FakeReaders()
    r.started = [Item(STARTUP, "HKCU-Run|A", "A", path=program(tmp_path / "apps", "a.exe"))]
    r.svcs = [Item(SERVICE, "svc", "Svc", path=program(tmp_path / "apps", "svc.exe"))]
    take(record, sigs, r)
    kept = (r.started, r.svcs)
    r.started, r.svcs = None, []          # (couldn't be read; read but empty, which can't be right either)
    out = take(record, sigs, r, now=NOW + 60)
    assert out["fresh"] == []
    r.started, r.svcs = kept
    assert take(record, sigs, r, now=NOW + 120)["fresh"] == []


def test_an_unsigned_file_replaced_by_another_is_said_a_signed_update_is_not(tmp_path):
    record, sigs = make(tmp_path, {"signed.exe": "Maker"})
    r = FakeReaders()
    plain = program(tmp_path / "apps", "plain.exe", b"one")
    signed = program(tmp_path / "apps", "signed.exe", b"one")
    r.started = [Item(STARTUP, "HKCU-Run|Plain", "Plain", path=plain),
                 Item(STARTUP, "HKCU-Run|Signed", "Signed", path=signed)]
    take(record, sigs, r)
    Path(plain).write_bytes(b"another one")
    Path(signed).write_bytes(b"another one")
    found = take(record, sigs, r, now=NOW + 60)["fresh"]
    assert [(d["key"], d["what"]) for d in found] == [("HKCU-Run|Plain", CHANGED)]


def test_a_signed_program_that_updates_into_a_new_folder_is_not_new_online(tmp_path):
    record, sigs = make(tmp_path, {"Chat.exe": "Chat Inc."})
    r = FakeReaders()
    old = program(tmp_path / "app-1.0", "Chat.exe")
    r.net = ([Item(ONLINE, old.lower(), "Chat", path=old)], [])
    take(record, sigs, r)
    newer = program(tmp_path / "app-1.1", "Chat.exe", b"newer")
    plain = program(tmp_path / "odd", "tool.exe")
    r.net = ([Item(ONLINE, newer.lower(), "Chat", path=newer), Item(ONLINE, plain.lower(), "tool", path=plain)], [])
    found = take(record, sigs, r, now=NOW + 60)["fresh"]
    assert [(d["name"], d["level"]) for d in found] == [("tool", LOOK)]    # (unsigned, from an odd place)
    r.net = ([], [])     # (a program that's stopped using the internet isn't forgotten: it's not new tomorrow)
    take(record, sigs, r, now=NOW + 120)
    r.net = ([Item(ONLINE, plain.lower(), "tool", path=plain)], [])
    assert take(record, sigs, r, now=NOW + 180)["fresh"] == []


def test_ports_other_devices_can_reach(tmp_path):
    record, sigs = make(tmp_path, {"game.exe": "Game Maker"})
    r = FakeReaders()
    take(record, sigs, r)
    game = program(tmp_path / "apps", "game.exe")
    r.net = ([], [Item(PORT, f"{game.lower()}|27015", "Game", path=game, detail="27015"),
                  Item(PORT, f"{game.lower()}|3389", "Game", path=game, detail="3389")])
    found = {d["detail"]: d["level"] for d in take(record, sigs, r, now=NOW + 60)["fresh"]}
    assert found == {"27015": NOTE, "3389": LOOK}


def test_how_things_stand_shows_from_the_first_look_and_changes_go_in_the_diary(tmp_path):
    record, sigs = make(tmp_path)
    r = FakeReaders()
    r.stands = [Item(HOSTS, "update.microsoft.com", "update.microsoft.com", detail="6.6.6.6", what=STATE)]
    first = take(record, sigs, r)
    assert first["first"] and [d["kind"] for d in first["state"]] == [HOSTS]      # (shown, never "learned")
    assert first["state"][0]["level"] == LOOK and first["fresh"] == []
    r.stands.append(Item(DEFENDER, "disablerealtimemonitoring", "DisableRealtimeMonitoring", what=STATE))
    second = take(record, sigs, r, now=NOW + 60)
    assert [d["kind"] for d in second["fresh"]] == [DEFENDER]
    assert [i.kind for i in changes.top_news(second)] == [DEFENDER]
    assert take(record, sigs, r, now=NOW + 120)["fresh"] == []
    assert len(take(record, sigs, r, now=NOW + 120)["state"]) == 2                  # (still standing: still shown)


def test_a_proxy_on_this_pc_is_only_good_to_know():
    here = Item(PROXY, "proxy|127.0.0.1:8080", "proxy", detail="127.0.0.1:8080", what=STATE)
    away = Item(PROXY, "proxy|203.0.113.9:3128", "proxy", detail="203.0.113.9:3128", what=STATE)
    both = Item(PROXY, "proxy|x", "proxy", detail="http=localhost:8888", what=STATE)
    assert changes.rate(here) == NOTE and changes.rate(both) == NOTE and changes.rate(away) == LOOK


def test_unsigned_alone_is_never_worth_a_look():
    assert changes.rate(Item(ONLINE, "k", "n", path="C:\\x\\a.exe", signed="unsigned")) == NOTE
    assert changes.rate(Item(ONLINE, "k", "n", path="C:\\x\\a.exe", signed="unsigned", place="temp")) == LOOK
    assert changes.rate(Item(ONLINE, "k", "n", path="C:\\x\\a.exe", signed="signed", place="appdata")) == NOTE
    assert changes.rate(Item(STARTUP, "k", "n", path="C:\\Windows\\System32\\wscript.exe", signed="signed")) == LOOK
    assert changes.rate(Item(SERVICE, "k", "n", path="C:\\x\\a.sys", signed="signed")) == NOTE
    assert changes.rate(Item(SERVICE, "k", "n", path="C:\\x\\a.sys", signed="broken")) == LOOK
    assert changes.rate(Item(SERVICE, "k", "n")) == NOTE      # (no file to check says nothing)


def test_dont_mention_again_and_this_was_me(tmp_path):
    record, sigs = make(tmp_path)
    r = FakeReaders()
    take(record, sigs, r)
    path = program(tmp_path / "odd", "mine.exe")
    r.started = [Item(STARTUP, "HKCU-Run|Mine", "Mine", path=path)]
    r.stands = [Item(PROXY, "proxy|10.0.0.1:1", "proxy", detail="10.0.0.1:1", what=STATE)]
    out = take(record, sigs, r, now=NOW + 60)
    event = record.events(NOW + 60)[0]
    record.set_mine(event.id)
    assert event.id in record.marks()["mine"]
    record.set_quiet(Item.from_dict(out["state"][0]).mark)
    record.set_quiet("startup|HKCU-Run|Mine")
    r.started = []
    take(record, sigs, r, now=NOW + 120)
    r.started = [Item(STARTUP, "HKCU-Run|Mine", "Mine", path=path)]
    again = take(record, sigs, r, now=NOW + 180)
    assert again["fresh"] == [] and again["state"] == [] and again["quiet_state"] == 1   # (counted, never hidden)
    record.set_quiet("startup|HKCU-Run|Mine", False)
    assert "startup|HKCU-Run|Mine" not in record.marks()["quiet"]


def test_the_diary_keeps_30_days_and_clear_keeps_what_was_seen(tmp_path):
    record, sigs = make(tmp_path)
    r = FakeReaders()
    take(record, sigs, r)
    r.started = [Item(STARTUP, "HKCU-Run|A", "A", path=program(tmp_path / "apps", "a.exe"))]
    take(record, sigs, r, now=NOW + 60)
    assert len(record.events(NOW + 29 * DAY)) == 1
    assert record.events(NOW + 31 * DAY) == []
    take(record, sigs, r, now=NOW + 31 * DAY)                       # (the next look drops the old line for good)
    assert (record.folder / "journal.jsonl").read_text(encoding="utf-8") == ""
    r.started.append(Item(STARTUP, "HKCU-Run|B", "B", path=program(tmp_path / "apps", "b.exe")))
    take(record, sigs, r, now=NOW + 32 * DAY)
    record.clear()
    assert record.events(NOW + 32 * DAY) == [] and record.last() == {}
    assert take(record, sigs, r, now=NOW + 33 * DAY)["fresh"] == []  # (not everything new again)


def test_a_broken_diary_line_or_file_never_stops_a_look(tmp_path):
    record, sigs = make(tmp_path)
    record.folder.mkdir(parents=True)
    (record.folder / "journal.jsonl").write_text('{"kind":"startup"}\nnot json\n[1,2]\n{"kind":5,"key":"x"}\n',
                                                 encoding="utf-8")
    (record.folder / "baseline.json").write_text("[]", encoding="utf-8")
    (record.folder / "marks.json").write_text('{"quiet": 5}', encoding="utf-8")
    (record.folder / "signatures.json").write_text("{", encoding="utf-8")
    assert record.events(NOW) == []
    assert take(record, sigs, FakeReaders())["first"] is True


def test_the_pages_hand_what_they_read_to_the_same_record(tmp_path):
    """What the Startup page marks New is in the diary too, and the next look doesn't say it twice."""
    record, sigs = make(tmp_path)
    r = FakeReaders()
    take(record, sigs, r)
    path = program(tmp_path / "apps", "a.exe")
    fresh = changes.hand_over([Item(STARTUP, "HKCU-Run|A", "A", path=path)], whole=True, record=record)
    assert [i.key for i in fresh] == ["HKCU-Run|A"] and fresh[0].level in (LOOK, NOTE) and fresh[0].id
    assert len(record.events()) == 1
    r.started = [Item(STARTUP, "HKCU-Run|A", "A", path=path)]
    assert take(record, sigs, r, now=time.time() + 5)["fresh"] == []
    assert changes.hand_over([Item(STARTUP, "HKCU-Run|A", "A", path=path)], whole=True, record=record) == []


def test_signatures_are_checked_once_per_file_and_again_when_it_changes(tmp_path):
    asked = []

    def check(path):
        asked.append(path)
        return "signed", "Maker"
    folder = tmp_path / "Changes"
    path = program(tmp_path / "apps", "a.exe", b"one")
    sigs = Signatures(folder, check=check)
    assert sigs.get(path) == ("signed", "Maker") and sigs.get(path) == ("signed", "Maker")
    sigs.save()
    fresh = Signatures(folder, check=check)                        # (the next look, in a new small copy)
    assert fresh.get(path) == ("signed", "Maker") and len(asked) == 1
    Path(path).write_bytes(b"another, longer")
    assert fresh.get(path) == ("signed", "Maker") and len(asked) == 2
    assert fresh.get("") == ("", "") and fresh.get(str(tmp_path / "gone.exe")) == ("", "")


def test_new_files_at_the_top_of_downloads(tmp_path, monkeypatch):
    from corefold import trust
    monkeypatch.setattr(trust, "downloaded_from",
                        lambda p: trust.Origin(zone=3, host="example.com") if p.endswith(".exe") else None)
    down = tmp_path / "Downloads"
    down.mkdir()
    (down / "holiday.jpg.exe").write_bytes(b"x")
    (down / "notes.txt").write_bytes(b"x")
    (down / "desktop.ini").write_bytes(b"x")
    (down / "Folder").mkdir()
    old = down / "old.exe"
    old.write_bytes(b"x")
    _record, sigs = make(tmp_path)
    found = changes.new_files([down, tmp_path / "missing"], sigs, now=time.time())
    names = {d["name"]: d for d in found}
    assert set(names) == {"holiday.jpg.exe", "notes.txt", "Folder", "old.exe"}
    exe = names["holiday.jpg.exe"]
    assert exe["runs"] and exe["looks_like"] == ".jpg" and exe["from"] == "example.com" and exe["signed"] == "unsigned"
    assert "runs" not in names["notes.txt"] and names["Folder"]["folder"] is True
    assert changes.new_files([down], sigs, now=time.time() + 8 * DAY) == []   # (only the last week)


def test_the_recycle_bins_notes(tmp_path):
    when = int((NOW - 3600) * 1e7) + changes.FILETIME_1970
    path = "C:\\Users\\me\\Documents\\report.docx"
    v2 = struct.pack("<qqq", 2, 1234, when) + struct.pack("<i", len(path) + 1) + (path + "\0").encode("utf-16-le")
    v1 = struct.pack("<qqq", 1, 99, when) + (path + "\0").encode("utf-16-le").ljust(520, b"\0")
    assert changes.deleted_note(v2) == (path, pytest.approx(NOW - 3600), 1234)
    assert changes.deleted_note(v1) == (path, pytest.approx(NOW - 3600), 99)
    assert changes.deleted_note(b"short") is None
    assert changes.deleted_note(struct.pack("<qqq", 7, 0, when) + b"\0" * 40) is None
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "$IABC123.docx").write_bytes(v2)
    (bin_ / "$RABC123.docx").write_bytes(b"the file itself")
    (bin_ / "$IBROKEN.txt").write_bytes(b"\0" * 10)
    found = changes.deleted_files([bin_, tmp_path / "someone-elses"], now=NOW)
    assert [(d["name"], d["size"]) for d in found] == [("report.docx", 1234)]
    assert changes.deleted_files([bin_], now=NOW + 8 * DAY) == []


def test_running_now_lists_only_what_runs_from_odd_places(tmp_path):
    _record, sigs = make(tmp_path, {"ok.exe": "Maker"})
    paths = [program(tmp_path / "apps", "installed.exe"), program(tmp_path / "odd", "ok.exe"),
             program(tmp_path / "odd", "plain.exe")]
    out = changes.running_now(paths, sigs)
    assert out["count"] == 3
    assert [(d["name"], d["signed"]) for d in out["odd"]] == [("plain.exe", "unsigned"), ("ok.exe", "signed")]


def test_remote_control_programs_are_found_by_their_files(monkeypatch):
    from corefold import scan
    for name in ("replaced_starts", "other_start_places", "proxy_settings", "defender_switched_off",
                 "browser_policies"):
        monkeypatch.setattr(scan, name, lambda: [])
    monkeypatch.setattr(scan, "hosts_redirects", lambda _p: [("update.microsoft.com", "0.0.0.0"),
                                                             ("paypal.com", "203.0.113.5")])
    monkeypatch.setattr(changes, "remote_desktop_on", lambda: True)
    found = changes.state_items(["C:\\Program Files\\AnyDesk\\AnyDesk.exe", "C:\\Windows\\explorer.exe",
                                 "C:\\x\\TeamViewer.exe", "C:\\x\\TeamViewer_Service.exe"])
    assert [(i.kind, i.name) for i in found] == [(HOSTS, "paypal.com"), (changes.REMOTE, "Remote Desktop"),
                                                 (changes.REMOTE_TOOL, "AnyDesk"), (changes.REMOTE_TOOL, "TeamViewer")]
    assert all(i.what == STATE for i in found)     # (a site only blocked in the hosts file isn't sent elsewhere)


def test_one_reader_failing_leaves_the_others_standing(tmp_path):
    record, sigs = make(tmp_path)

    class Half(FakeReaders):
        def services(self):
            raise OSError("no")
    r = Half()
    take(record, sigs, r)
    r.started = [Item(STARTUP, "HKCU-Run|A", "A", path=program(tmp_path / "apps", "a.exe"))]
    out = take(record, sigs, r, now=NOW + 60)
    assert out["problems"] == ["services"] and len(out["fresh"]) == 1


def test_the_small_copy_prints_its_answer_and_loads_no_qt(tmp_path):
    """RakizaCore.exe --changes-look: one line of JSON, and nothing of Qt in its memory."""
    import subprocess
    root = Path(__file__).resolve().parent.parent
    code = ("import sys, json; sys.argv=['x']; "
            "from corefold import changes; "
            "r = changes.Readers(); "
            "changes.Readers.startup = lambda s: []; changes.Readers.services = lambda s: None; "
            "changes.Readers.online = lambda s: None; changes.Readers.state = lambda s, running: []; "
            "changes.Readers.running = lambda s: []; changes.Readers.risky_ports = lambda s: frozenset(); "
            "code = changes.helper_main(['--changes-look']); "
            "print('QT' if any(m.startswith('PySide6') for m in sys.modules) else 'NOQT'); sys.exit(code)")
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path), PYTHONPATH=str(root))
    if sys.platform != "win32":
        code = "import ctypes, unittest.mock as m; ctypes.windll = m.MagicMock(); " + code
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.strip().splitlines()
    assert lines[-1] == "NOQT"
    answer = json.loads(lines[0])
    assert answer["first"] is True and answer["fresh"] == []
    assert (tmp_path / "Rakiza Core" / "Changes" / "last.json").is_file()


windows = pytest.mark.skipif(sys.platform != "win32", reason="reads the real Windows it runs on")


@windows
def test_a_real_look_reads_everything_and_a_second_one_finds_nothing_new(tmp_path):
    """On a real Windows: every reader answers, the first look only learns, and a look right after it has
    nothing new among what starts with Windows, the scheduled tasks and the services (lists that only change
    when something is installed: anything "new" here would be noise on everyone's PC)."""
    record = Record(tmp_path / "Changes")
    first = changes.look(record)
    assert first["problems"] == []
    assert first["first"] is True and first["fresh"] == []
    seen = record.baseline()["seen"]
    assert len(seen.get(SERVICE, {})) > 20          # (Windows alone has far more)
    assert STARTUP in seen and TASK in seen
    for d in first["state"]:
        assert Item.from_dict(d) is not None
    second = changes.look(record)
    assert second["problems"] == [] and second["first"] is False
    noise = [d for d in second["fresh"] if d["kind"] in (STARTUP, TASK, SERVICE)]
    assert noise == []


@windows
def test_services_and_drivers_are_read_once_each():
    items = changes.Readers().services()
    assert items
    names = [i.key for i in items]
    assert len(names) == len(set(names))
    kinds = {i.detail for i in items}
    assert kinds == {"service", "driver"}
    assert sum(1 for i in items if i.path) > len(items) // 2     # (most say which file they run)


@windows
def test_the_real_small_copy_looks_with_the_files_and_quits(tmp_path):
    """python main.py --changes-look --files, as the page starts it: it ends by itself, and what it found is
    written down for the page (the files and the running programs too)."""
    import subprocess
    root = Path(__file__).resolve().parent.parent
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path))
    done = subprocess.run([sys.executable, str(root / "main.py"), changes.ARG, "--files"], capture_output=True,
                          text=True, env=env, timeout=170, cwd=str(tmp_path))
    assert done.returncode == 0, done.stderr[-2000:]
    answer = json.loads(done.stdout.strip().splitlines()[-1])
    assert answer["problems"] == [] and "files_t" in answer
    assert answer["running"]["count"] > 5
    last = json.loads((tmp_path / "Rakiza Core" / "Changes" / "last.json").read_text(encoding="utf-8"))
    assert last["t"] == answer["t"]
