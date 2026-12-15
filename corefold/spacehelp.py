"""Space's helper processes: an ordinary look (no administrator) shared between a few small copies of Rakiza Core
that read folders side by side, each on a processor of its own.

Reading a folder is quick for the disk, but Python then spends a few microseconds on each file, and only one
thread of a program runs Python at a time: helper threads stopped helping past eight (2 million files took 18 s
on a 32-thread PC whatever their number). Copies of their own each have a Python of their own.

The window's copy hands each helper folders to read, a few at a time, over the helper's own unnamed pipe (no
other program can reach it), and puts what comes back on the map: each folder's own files come already sorted
out (names, sizes, times), so the window's copy only does a little for each folder, not for each file. Only
bytes travel, never Python objects. A helper that can't start, or stops, is replaced by a thread of the window's
copy doing the same, so a look always finishes. No Qt here."""
from __future__ import annotations

import logging
import os
import queue
import struct
import subprocess
import sys
import threading
import time
from array import array
from pathlib import Path

from . import space

log = logging.getLogger("corefold")

ARG = "--space-helper"
MAX_FRAME = 1 << 30           # (a frame saying it's bigger than this is not believed)
BATCH = 48                    # folders handed to a helper at most at once
IN_HAND = 2                   # batches handed to each helper before its answer is waited for
# (timed on a 2 million file drive: 5.6 s with these, 6.9 s with a folder's folders kept together in one batch)
_HEAD = struct.Struct("<I")


def helpers_for(cpus: int | None = None, root=None, spinning: bool | None = None,
                on_battery: bool | None = None) -> int:
    """How many helpers a look uses: half the processor threads (the other half keep the PC quick), 2 to 10.
    A spinning disk (Windows says reading it has a seek penalty) gets one: its head jumping between folders
    for many readers at once is slower than one reading in turn, and noisy. On battery, half as many."""
    n = max(2, min(10, (cpus or os.cpu_count() or 4) // 2))
    if spinning is None:
        spinning = root is not None and spins(root)
    if spinning:
        return 1
    if on_battery is None:
        on_battery = running_on_battery()
    return max(1, n // 2) if on_battery else n


_spins: dict[str, bool] = {}


def spins(root) -> bool:
    """Whether the drive root is on is a spinning hard disk (not an SSD), as Windows tells it: the "seek penalty"
    of the disk (no administrator needed). False when it can't say."""
    if os.name != "nt":
        return False
    drive = os.path.splitdrive(os.path.abspath(str(root)))[0].rstrip("\\")
    if len(drive) != 2 or drive[1] != ":":  # (a network share: not a disk of this PC's)
        return False
    key = drive.upper()
    if key in _spins:
        return _spins[key]
    answer = False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        k32.DeviceIoControl.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                        wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                        wintypes.LPVOID)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = k32.CreateFileW(f"\\\\.\\{key}", 0, 3, None, 3, 0, None)  # (no access asked: only a question)
        if handle and handle != wintypes.HANDLE(-1).value:
            try:
                query = (ctypes.c_uint32 * 3)(7, 0, 0)   # StorageDeviceSeekPenaltyProperty, PropertyStandardQuery
                found = (ctypes.c_uint32 * 3)()          # version, size, incurs seek penalty
                got = wintypes.DWORD()
                if k32.DeviceIoControl(handle, 0x2D1400, query, ctypes.sizeof(query), found, ctypes.sizeof(found),
                                       ctypes.byref(got), None) and got.value >= 9:
                    answer = bool(found[2] & 0xFF)
            finally:
                k32.CloseHandle(handle)
    except Exception:
        log.info("couldn't ask whether %s is a spinning disk", key, exc_info=True)
    _spins[key] = answer
    return answer


def running_on_battery() -> bool:
    """A laptop that isn't plugged in (False on a PC without a battery, or when Windows can't say)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        status = (ctypes.c_ubyte * 12)()  # SYSTEM_POWER_STATUS: AC line, battery flag, percent…
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            return False
        ac, flag = status[0], status[1]
        return ac == 0 and not (flag & 128 or flag == 255)
    except Exception:
        return False


# ----------------------------------------------------------------------------- the frames on the pipes

def _send(f, data: bytes) -> None:
    f.write(_HEAD.pack(len(data)))
    f.write(data)
    f.flush()


def _recv(f) -> bytes | None:
    head = f.read(4)
    if len(head) < 4:
        return None
    n = _HEAD.unpack(head)[0]
    if n > MAX_FRAME:
        raise ValueError("frame too big")
    data = f.read(n)
    if len(data) < n:
        return None
    return data


def _pack(parts: list[bytes]) -> bytes:
    return struct.pack(f"<I{len(parts)}Q", len(parts), *(len(p) for p in parts)) + b"".join(parts)


def _unpack(data: bytes) -> list[bytes]:
    n = struct.unpack_from("<I", data)[0]
    if n > 64:
        raise ValueError("too many parts")
    lens = struct.unpack_from(f"<{n}Q", data, 4)
    at = 4 + 8 * n
    out = []
    for size in lens:
        out.append(data[at:at + size])
        at += size
    if at != len(data):
        raise ValueError("bad frame")
    return out


def _text(parts: list[str]) -> bytes:
    return "\0".join(parts).encode("utf-8", "surrogatepass")


def _untext(data: bytes) -> list[str]:
    return data.decode("utf-8", "surrogatepass").split("\0")


# ----------------------------------------------------------------------------- reading folders (in a helper)

def read_folders(paths: list[str], keys: dict[str, int], numbers=None) -> bytes:
    """Reads these folders (the same as a look's helper threads: space._read_dir), each one's own files sorted
    out as space._put_folder keeps them, and packs it all in one frame. keys: each extension's number, kept by
    the helper from one batch to the next (the new ones are sent along). numbers: each folder's number on the
    map, put beside each of its files."""
    known = len(keys)
    where = array("q")
    flags = bytearray(len(paths))         # 1: Windows said no
    counts = array("I")                   # each folder's files, folders, files only in the cloud
    linked = array("q")
    newest = array("d")
    own_bytes = array("q")
    sizes, times, used, ext = array("q"), array("f"), array("d"), array("i")
    dir_text, file_text = [], []
    for i, path in enumerate(paths):
        try:
            dirs, names, fsizes, fused, fchanged, cloud, link, denied = space._read_dir(path)
        except Exception:
            dirs, names, fsizes, fused, fchanged, cloud, link, denied = [], [], [], [], [], 0, 0, True
        if denied:
            flags[i] = 1
        if os.name != "nt" and any("\n" in n for n in names):
            names = [n.replace("\n", " ") for n in names]
        rows = sorted(zip(fsizes, names, fchanged, fused), reverse=True)
        counts.extend((len(rows), len(dirs), cloud))
        linked.append(link)
        dir_text.append("\n".join(d.replace("\n", " ") for d in dirs))
        file_text.append("\n".join([r[1] for r in rows]))
        own = [r[0] for r in rows]
        sizes.extend(own)
        own_bytes.append(sum(own))
        t = [r[2] for r in rows]
        times.extend(t)
        newest.append(max(t) if t else 0.0)
        used.extend([r[3] for r in rows])
        ext.extend([keys.setdefault(space._ext_key(r[1]), len(keys)) for r in rows])
        if rows and numbers is not None:
            where.extend(array("q", [numbers[i]]) * len(rows))
    new_keys = list(keys)[known:]
    return _pack([bytes(flags), counts.tobytes(), linked.tobytes(), newest.tobytes(), own_bytes.tobytes(),
                  sizes.tobytes(), times.tobytes(), used.tobytes(), ext.tobytes(), where.tobytes(), _text(dir_text),
                  _text(file_text), _text(["#"] + new_keys)])  # (a first entry: [""] is a new key too)


def _std(which: int, mode: str):
    """The helper's end of a pipe (a copy without a console can start with sys.stdin/stdout unset)."""
    f = sys.stdin if which == 0 else sys.stdout
    if f is not None and hasattr(f, "buffer"):
        return f.buffer
    import ctypes
    import msvcrt
    handle = ctypes.windll.kernel32.GetStdHandle(-10 if which == 0 else -11)
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY if which == 0 else 0), mode)


def helper_main(argv: list[str]) -> int:
    """A helper's life: folders in (one frame of paths), what's in them out, until an empty frame or the end."""
    if os.name == "nt":
        try:  # (below the window's own threads: the window stays quick while it reads)
            import ctypes
            ctypes.windll.kernel32.SetThreadPriority(ctypes.windll.kernel32.GetCurrentThread(), -1)
        except Exception:
            pass
    import gc
    gc.disable()  # (nothing it makes points back at itself: Python's collector would only slow it down)
    inp, out = _std(0, "rb"), _std(1, "wb")
    keys: dict[str, int] = {}
    # (what comes in is read on a thread of its own, so the window's copy never waits to hand over the next
    # folders while this one is still writing its answer: each would wait for the other for ever)
    frames: queue.SimpleQueue = queue.SimpleQueue()

    def take_in():
        while True:
            try:
                data = _recv(inp)
            except (OSError, ValueError):
                data = None
            frames.put(data)
            if not data:
                return
    threading.Thread(target=take_in, daemon=True, name="corefold-space-helper-in").start()
    while True:
        data = frames.get()
        if not data:
            return 0
        try:
            numbers_b, text = _unpack(data)
            numbers = array("q")
            numbers.frombytes(numbers_b)
            paths = _untext(text)
            if len(paths) != len(numbers):
                return 1
        except ValueError:
            return 1
        try:
            _send(out, read_folders(paths, keys, numbers))
        except OSError:  # (the window's copy is gone, or stopped the look)
            return 0


# ----------------------------------------------------------------------------- the look (in the window's copy)

def _command() -> tuple[list[str], dict]:
    """The helper's command line, and what it needs added to its environment."""
    if getattr(sys, "frozen", False):
        return [sys.executable, ARG], {}
    return [sys.executable, "-m", "corefold.spacehelp", ARG], {"PYTHONPATH": str(Path(__file__).resolve().parent.parent)}


class _Helper:
    """One helper process, or (when it can't start or stops) the window's copy reading by itself."""

    def __init__(self, low: bool):
        self.proc = None
        try:
            flags = 0
            if os.name == "nt":
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                if low:
                    flags |= getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
            command, more = _command()
            env = dict(os.environ, OPENBLAS_NUM_THREADS="1", **more)
            self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, creationflags=flags, env=env,
                                         close_fds=True)
        except OSError:
            log.info("a Space helper couldn't start: reading in this copy instead", exc_info=True)
            self.proc = None

        self.sent: list[tuple[list[str], array]] = []   # folders handed over, not answered yet (oldest first)

    def hand(self, paths: list[str], numbers: array) -> None:
        """Folders to read (answered in turn by answer(): the helper reads the next while this copy puts the
        last ones on the map)."""
        self.sent.append((paths, numbers))
        if self.proc is not None:
            try:
                _send(self.proc.stdin, _pack([numbers.tobytes(), _text(paths)]))
            except (OSError, ValueError):
                log.info("a Space helper stopped: reading in this copy instead", exc_info=True)
                self.close(kill=True)

    def answer(self, keys: dict[str, int]) -> list[bytes]:
        """What's in the oldest folders handed over (read_folders' frame, unpacked). keys: the extension numbers
        the helper has given so far (reading here carries on from them)."""
        paths, numbers = self.sent.pop(0)
        if self.proc is not None:
            try:
                data = _recv(self.proc.stdout)
                if data is None:
                    raise OSError("the helper stopped")
                return _unpack(data)
            except (OSError, ValueError):
                log.info("a Space helper stopped: reading in this copy instead", exc_info=True)
                self.close(kill=True)
        return _unpack(read_folders(paths, dict(keys), numbers))

    def close(self, kill: bool = False) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if kill:
                proc.kill()
            else:
                _send(proc.stdin, b"")
                proc.stdin.close()
        except OSError:
            pass

        def reap():
            try:
                proc.wait(5)
            except Exception:
                proc.kill()
        threading.Thread(target=reap, daemon=True, name="corefold-space-helper-end").start()


def scan(root: Path, cancel: threading.Event | None = None, progress=None, helpers: int | None = None,
         low: bool = False) -> space.Scan:
    """The same look as space.scan (the same map, the same lists), with helper processes reading the folders.
    low: the helpers run below normal priority (a look the person isn't waiting for)."""
    import gc
    was = gc.isenabled()
    gc.disable()
    try:
        return _scan(root, cancel, progress, helpers or helpers_for(root=root), low)
    finally:
        if was:
            gc.enable()


def _scan(root: Path, cancel, progress, n: int, low: bool) -> space.Scan:
    import itertools
    started = time.monotonic()
    made = time.time()
    top = space.Folder(str(root))
    result = space.Scan(top)
    todo: queue.SimpleQueue = queue.SimpleQueue()
    numbers = itertools.count(1)
    left = [1]
    count_lock = threading.Lock()
    finished = threading.Event()
    stop = threading.Event()
    found = [space._Found() for _ in range(n)]
    last = {"path": str(top.path)}
    helpers: list[_Helper] = []
    stats = {"waiting": 0.0, "putting": 0.0, "batches": 0}
    helpers_lock = threading.Lock()

    def take(wait: bool = True) -> list | None:
        """Folders to read next (the queue holds lists of them): a few to begin with, more once there are plenty
        waiting (so each helper gets its share), None when the look is over (or, not waiting, when there are
        none right now)."""
        try:
            batch = todo.get() if wait else todo.get_nowait()
        except queue.Empty:
            return None
        if batch is None:
            if not wait:
                todo.put(None)
            return None
        want = max(1, min(BATCH, left[0] // n))
        while len(batch) < want:
            try:
                more = todo.get_nowait()
            except queue.Empty:
                break
            if more is None:
                todo.put(None)
                break
            batch = batch + more
        if len(batch) > want:
            todo.put(batch[want:])
            batch = batch[:want]
        return batch

    def work(mine: space._Found):
        helper = _Helper(low)
        with helpers_lock:
            helpers.append(helper)
        def hand(batch):
            helper.hand([p for _f, p, _a in batch], array("q", [a for _f, _p, a in batch]))
            waiting.append(batch)

        waiting: list = []   # (handed to the helper, oldest first: two at most, so it's never idle for long)
        try:
            while True:
                if not waiting:
                    batch = take()
                    if batch is None:
                        return
                    hand(batch)
                if len(waiting) < IN_HAND:
                    more = take(wait=False)
                    if more:
                        hand(more)
                batch = waiting.pop(0)
                try:
                    try:
                        t0 = time.perf_counter()
                        parts = helper.answer(mine.keys)
                        t1 = time.perf_counter()
                        if not (stop.is_set() or (cancel is not None and cancel.is_set())):
                            _put(batch, parts, mine)
                        t2 = time.perf_counter()
                        with count_lock:  # (how the time went: for scripts/spacespeed.py)
                            stats["waiting"] += t1 - t0
                            stats["putting"] += t2 - t1
                            stats["batches"] += 1
                    except Exception:
                        # (an answer that can't be used: those folders, and all inside them, would be missing from
                        # the map without a word. They're read here instead, and so is the rest of this helper's
                        # share: its extension numbers may no longer match)
                        log.warning("a helper's answer for %d folders couldn't be used: read here instead",
                                    len(batch), exc_info=True)
                        helper.close(kill=True)
                        try:
                            parts = _unpack(read_folders([p for _f, p, _a in batch], dict(mine.keys),
                                                         array("q", [a for _f, _p, a in batch])))
                            if not (stop.is_set() or (cancel is not None and cancel.is_set())):
                                _put(batch, parts, mine)
                        except Exception:
                            log.warning("couldn't read %d folders", len(batch), exc_info=True)
                finally:
                    with count_lock:
                        left[0] -= len(batch)
                        if left[0] == 0:
                            finished.set()
        finally:
            helper.close(kill=stop.is_set() and not finished.is_set())

    def _put(batch, parts, mine: space._Found):
        flags, counts_b, linked_b, newest_b, own_b, sizes_b, times_b, used_b, ext_b, where_b, dir_t, file_t, keys_t = \
            parts
        counts, linked, newest, own_bytes = array("I"), array("q"), array("d"), array("q")
        counts.frombytes(counts_b)
        linked.frombytes(linked_b)
        newest.frombytes(newest_b)
        own_bytes.frombytes(own_b)
        sizes, times = array("q"), array("f")
        sizes.frombytes(sizes_b)
        times.frombytes(times_b)
        dirs_of = _untext(dir_t)
        files_of = _untext(file_t)
        new_keys = _untext(keys_t)[1:]
        if len(dirs_of) != len(batch) or len(files_of) != len(batch) or len(counts) != 3 * len(batch) or \
                len(where_b) != 8 * len(sizes) or len(used_b) != 8 * len(sizes) or len(ext_b) != 4 * len(sizes):
            raise ValueError("a helper's answer doesn't match")
        for k in new_keys:  # (the helper's extension numbers, in the order it gave them: see _wrap_up)
            mine.keys.setdefault(k, len(mine.keys))
        at_s = 0
        queued = []
        sep = os.sep
        with mine.lock:
            if mine.closed:
                return
            mine.sizes.frombytes(sizes_b)
            mine.used.frombytes(used_b)
            mine.ext.frombytes(ext_b)
            mine.where.frombytes(where_b)
            for i, (folder, path, _index) in enumerate(batch):
                files, ndirs, cloud = counts[3 * i], counts[3 * i + 1], counts[3 * i + 2]
                if flags[i]:
                    folder.denied = True
                    mine.denied += 1
                mine.cloud += cloud
                mine.linked += linked[i]
                if files:
                    end = at_s + files
                    folder.names = files_of[i]
                    folder.sizes = sizes[at_s:end]
                    folder.times = times[at_s:end]
                    folder.files = files
                    folder.size = own_bytes[i]
                    if newest[i] > folder.newest:
                        folder.newest = newest[i]
                    mine.files += files
                    mine.bytes += own_bytes[i]
                    at_s = end
                    last["path"] = path
                if ndirs:
                    inside = path if path.endswith(("\\", "/")) else path + sep
                    kids = folder.children
                    for name in dirs_of[i].split("\n"):
                        child = space.Folder(name, folder)
                        kids.append(child)
                        number = next(numbers)
                        mine.folders.append((number, child))
                        queued.append((child, inside + name, number))
        if queued:
            with count_lock:
                left[0] += len(queued)
            for q in queued:  # (one by one: folders side by side on the disk go to different helpers)
                todo.put([q])

    threads = [threading.Thread(target=work, args=(f,), name="corefold-scan", daemon=True) for f in found]
    todo.put([(top, str(top.path), 0)])
    for t in threads:
        t.start()
    try:
        while not finished.wait(0.25):
            if cancel is not None and cancel.is_set():
                result.cancelled = True
                break
            if progress is not None:
                progress(sum(f.files for f in found), sum(f.bytes for f in found), last["path"])
        if cancel is not None and cancel.is_set():
            result.cancelled = True
    finally:
        stop.set()
        for _ in threads:
            todo.put(None)
        until = time.monotonic() + 0.5
        for t in threads:
            t.join(max(0.0, until - time.monotonic()) if result.cancelled else None)
        with helpers_lock:
            for h in helpers:
                h.close(kill=result.cancelled)
    for f in found:
        with f.lock:
            f.closed = True
    made_folders = [x for f in found for x in list(f.folders)]
    by_index: list = [None] * (max((i for i, _ in made_folders), default=0) + 1)
    by_index[0] = top
    for index, folder in made_folders:
        by_index[index] = folder
    order = [f for f in by_index if f is not None]
    t = time.monotonic()
    space._wrap_up(result, by_index, found)
    wrapped = time.monotonic() - t
    result.denied = sum(f.denied for f in found)
    result.cloud = sum(f.cloud for f in found)
    result.linked = sum(f.linked for f in found)
    space.add_up(order)
    result.folders = top.folders
    result.seconds = time.monotonic() - started
    result.made = made
    result.helper_stats = dict(stats, wrap_up=wrapped, helpers=n)
    return result


if __name__ == "__main__":  # (from source: python -m corefold.spacehelp --space-helper)
    sys.exit(helper_main(sys.argv[1:]))
