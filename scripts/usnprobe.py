"""Can an ordinary (not administrator) copy follow what changed on a drive since last time through its change
journal? python scripts/usnprobe.py C  — only reads, prints what worked and how long it took."""
import ctypes
import struct
import sys
import time
from ctypes import wintypes as wt

LETTER = (sys.argv[1] if len(sys.argv) > 1 else "C")[0].upper()
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateFileW.restype = wt.HANDLE
k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE]
k32.DeviceIoControl.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, wt.DWORD,
                                ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
k32.OpenFileById.restype = wt.HANDLE
k32.OpenFileById.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD]
k32.GetFinalPathNameByHandleW.argtypes = [wt.HANDLE, wt.LPWSTR, wt.DWORD, wt.DWORD]
INVALID = wt.HANDLE(-1).value
SHARE = 1 | 2 | 4
QUERY, READ_PRIV, READ_UNPRIV = 0x000900F4, 0x000900BB, 0x000903AB


def open_volume(access):
    h = k32.CreateFileW(f"\\\\.\\{LETTER}:", access, SHARE, None, 3, 0, None)
    return None if h in (None, INVALID) else h, ctypes.get_last_error()


def ioctl(h, code, inbuf=b"", size=64):
    out = ctypes.create_string_buffer(size)
    got = wt.DWORD()
    inb = ctypes.create_string_buffer(inbuf, len(inbuf)) if inbuf else None
    ok = k32.DeviceIoControl(h, code, inb, len(inbuf), out, size, ctypes.byref(got), None)
    return (out.raw[:got.value] if ok else None), ctypes.get_last_error()


def path_of(hint, frn):
    desc = struct.pack("<IIQ8x", 24, 0, frn & 0xFFFFFFFFFFFFFFFF)
    h = k32.OpenFileById(hint, desc, 0x80, SHARE, None, 0x02000000)  # FILE_READ_ATTRIBUTES, backup semantics
    if h in (None, INVALID):
        return None, ctypes.get_last_error()
    buf = ctypes.create_unicode_buffer(1024)
    n = k32.GetFinalPathNameByHandleW(h, buf, 1024, 0)
    k32.CloseHandle(h)
    return (buf.value if n else None), 0


admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
print(f"drive {LETTER}:, administrator: {admin}")
h, err = open_volume(0x20)
data, err = ioctl(h, QUERY)
jid, first, nxt = struct.unpack_from("<Q", data)[0], *struct.unpack_from("<qq", data, 8)
print(f"QUERY id={jid:#x} first={first} next={nxt} ({(nxt - first) / 2**20:.1f} MB)")
root = k32.CreateFileW(f"{LETTER}:\\", 0x20, SHARE, None, 3, 0x02000000, None)
root_h = None if root in (None, INVALID) else root
print(f"root folder handle with FILE_TRAVERSE: {'ok' if root_h else ctypes.get_last_error()}")


def variants(usn):
    yield "V0 40", struct.pack("<qIIQQQ", usn, 0xFFFFFFFF, 0, 0, 0, jid)
    for lo, hi in ((2, 2), (2, 3), (3, 3), (2, 4)):
        yield f"V1 44 {lo}-{hi}", struct.pack("<qIIQQQHH", usn, 0xFFFFFFFF, 0, 0, 0, jid, lo, hi)
        yield f"V1 48 {lo}-{hi}", struct.pack("<qIIQQQHH4x", usn, 0xFFFFFFFF, 0, 0, 0, jid, lo, hi)


def walk(data):
    out = []
    at = 8
    while at + 60 <= len(data):
        length, major = struct.unpack_from("<IH", data, at)
        if length == 0:
            break
        if major == 2:
            frn, parent = struct.unpack_from("<qq", data, at + 8)
            reason = struct.unpack_from("<I", data, at + 40)[0]
            nlen, noff = struct.unpack_from("<HH", data, at + 56)
        else:
            frn = data[at + 8:at + 24]
            parent = data[at + 24:at + 40]
            reason = struct.unpack_from("<I", data, at + 56)[0]
            nlen, noff = struct.unpack_from("<HH", data, at + 72)
        name = data[at + noff:at + noff + nlen].decode("utf-16-le", "replace") if nlen else ""
        out.append((major, frn, parent, reason, name))
        at += length
    return out


good = None
for label, handle in (("volume", h), ("root folder", root_h)):
    if not handle:
        continue
    for name, inbuf in variants(max(first, nxt - (1 << 20))):
        for code_name, code in (("UNPRIV", READ_UNPRIV), ("PRIV", READ_PRIV)):
            data, err = ioctl(handle, code, inbuf, 1 << 16)
            if data and len(data) > 8:
                recs = walk(data)
                print(f"{label} {code_name} {name}: ok, {len(recs)} records, majors "
                      f"{sorted({r[0] for r in recs})}, with names {sum(1 for r in recs if r[4])}")
                if good is None:
                    good = (handle, code, name, inbuf)
            else:
                print(f"{label} {code_name} {name}: error {err}")

if good:
    handle, code, name, _ = good
    print(f"using {name}")
    t = time.perf_counter()
    usn, records, parents, majors = first, 0, set(), set()
    pack = next(b for n, b in variants(0) if n == name)
    while usn < nxt:
        inbuf = struct.pack("<q", usn) + pack[8:]
        data, err = ioctl(handle, code, inbuf, 1 << 20)
        if not data or len(data) <= 8:
            print(f"  stopped: error {err}")
            break
        usn = struct.unpack_from("<q", data)[0]
        for major, frn, parent, reason, nm in walk(data):
            records += 1
            majors.add(major)
            parents.add(parent if major == 2 else int.from_bytes(parent, "little"))
    took = time.perf_counter() - t
    print(f"  whole journal: {records:,} records, {len(parents):,} folders, read in {took:.3f} s, majors {majors}")
    hint = k32.CreateFileW(f"{LETTER}:\\", 0x80, SHARE, None, 3, 0x02000000, None)
    t = time.perf_counter()
    ok = shown = 0
    sample = list(parents)[:3000]
    for p in sample:
        full, _e = path_of(hint, p & 0xFFFFFFFFFFFFFFFF)
        ok += full is not None
        if full and shown < 5:
            print(f"    folder {p:#x} -> {full}")
            shown += 1
    took = time.perf_counter() - t
    print(f"  {ok}/{len(sample)} folders found by their number in {took:.3f} s")
