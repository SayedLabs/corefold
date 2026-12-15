"""Space opening a drive with its map from last time: not looked through again when the map is new enough and
followed from here on, one helper on a spinning disk, half as many on battery, a helper's answer that can't be
used read again in the window's copy, and a kept map never unpacked past what it says it holds."""
import zlib

from corefold import space, spacehelp
from corefold.spacepage import FRESH_ENOUGH, FRESH_ENOUGH_SLOW, again_on_open


def test_again_on_open():
    now = 1_800_000_000
    assert not again_on_open(now - 60, True, False, False, now)
    assert again_on_open(now - FRESH_ENOUGH - 1, True, False, False, now)
    assert again_on_open(now - 60, False, False, False, now)  # (nothing tells what changes: looked again)
    assert not again_on_open(now - 2 * 3600, True, True, False, now)  # spinning disk
    assert not again_on_open(now - 2 * 3600, True, False, True, now)  # on battery
    assert again_on_open(now - FRESH_ENOUGH_SLOW - 1, True, True, True, now)
    assert again_on_open(now + 600, True, False, False, now)  # (a clock that went back)


def test_helpers_for_disks_and_battery():
    assert spacehelp.helpers_for(16, spinning=False, on_battery=False) == 8
    assert spacehelp.helpers_for(16, spinning=True, on_battery=False) == 1
    assert spacehelp.helpers_for(16, spinning=False, on_battery=True) == 4
    assert spacehelp.helpers_for(4, spinning=False, on_battery=True) == 1
    assert spacehelp.helpers_for(64, spinning=False, on_battery=False) == 10


def test_a_helper_answer_that_cant_be_used_is_read_here(tmp_path, monkeypatch):
    for i in range(30):
        d = tmp_path / f"d{i}" / "inner"
        d.mkdir(parents=True)
        (d / "f.bin").write_bytes(b"x" * (i + 1))
    whole = spacehelp.scan(tmp_path, helpers=2)
    real = spacehelp._Helper.answer
    calls = {"n": 0}

    def broken(self, keys):
        calls["n"] += 1
        parts = real(self, keys)
        if calls["n"] == 2:
            parts[1] = parts[1][:-4]  # (a frame that doesn't match: one folder's counts cut short)
        return parts
    monkeypatch.setattr(spacehelp._Helper, "answer", broken)
    again = spacehelp.scan(tmp_path, helpers=2)
    assert calls["n"] >= 2
    assert again.files == whole.files == 30 and again.folders == whole.folders


def test_a_kept_map_is_never_unpacked_past_its_size(tmp_path):
    folder = tmp_path / "drive"
    (folder / "a").mkdir(parents=True)
    (folder / "a" / "f.txt").write_text("hello")
    scan = space.scan(folder)
    file = tmp_path / "map.bin"
    space.save_map(scan, file)
    assert space.load_map(file) is not None
    data = file.read_bytes()
    head_n = int.from_bytes(data[len(space.MAP_MAGIC):len(space.MAP_MAGIC) + 4], "little")
    start = len(space.MAP_MAGIC) + 4 + head_n
    body = zlib.decompress(data[start:])
    file.write_bytes(data[:start] + zlib.compress(body + b"\0" * 5_000_000))  # (unpacks to far more)
    assert space.load_map(file) is None
