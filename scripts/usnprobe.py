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
    desc = struct.pack("<IIq8x", 24, 0, frn)
    h = k32.OpenFileById(hint, desc, 0x80, SHARE, None, 0x02000000)  # FILE_READ_ATTRIBUTES, backup semantics
    if h in (None, INVALID):
        return None, ctypes.get_last_error()
    buf = ctypes.create_unicode_buffer(1024)
    n = k32.GetFinalPathNameByHandleW(h, buf, 1024, 0)
    k32.CloseHandle(h)
    return (buf.value if n else None), 0


admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
print(f"drive {LETTER}:, administrator: {admin}")
journal = None
for name, access in (("no access", 0), ("FILE_TRAVERSE", 0x20), ("FILE_READ_ATTRIBUTES", 0x80),
                     ("GENERIC_READ", 0x80000000)):
    h, err = open_volume(access)
    if h is None:
        print(f"open volume with {name}: FAILED error {err}")
        continue
    data, err = ioctl(h, QUERY)
    if data:
        jid, first, nxt = struct.unpack_from("<QqQ", data)[0], *struct.unpack_from("<qq", data, 8)
        journal = (jid, first, nxt)
        print(f"open volume with {name}: ok | QUERY ok id={jid:#x} first={first} next={nxt} "
              f"(journal holds {(nxt - first) / 2**20:.1f} MB)")
    else:
        print(f"open volume with {name}: ok | QUERY failed error {err}")
    if journal:
        for code_name, code in (("READ_UNPRIVILEGED", READ_UNPRIV), ("READ (privileged)", READ_PRIV)):
            jid, first, nxt = journal
            start = max(first, nxt - (8 << 20))
            t = time.perf_counter()
            records = named = 0
            parents = set()
            usn = start
            err = 0
            while usn < nxt:
                inbuf = struct.pack("<qIIQQQ", usn, 0xFFFFFFFF, 0, 0, 0, jid)
                data, err = ioctl(h, code, inbuf, 1 << 20)
                if not data or len(data) <= 8:
                    break
                usn = struct.unpack_from("<q", data)[0]
                at = 8
                while at + 60 <= len(data):
                    length, major = struct.unpack_from("<IH", data, at)
                    if length == 0:
                        break
                    if major == 2:
                        parent = struct.unpack_from("<q", data, at + 16)[0]
                        nlen = struct.unpack_from("<H", data, at + 56)[0]
                    else:
                        parent = struct.unpack_from("<q", data, at + 24)[0]
                        nlen = struct.unpack_from("<H", data, at + 72)[0]
                    records += 1
                    named += nlen > 0
                    parents.add(parent)
                    at += length
            took = time.perf_counter() - t
            print(f"  {code_name}: {'ok' if records else f'FAILED error {err}'} | {records:,} records "
                  f"({named:,} with a name), {len(parents):,} folders, last 8 MB read in {took:.3f} s")
            if records:
                hint = k32.CreateFileW(f"{LETTER}:\\", 0x80, SHARE, None, 3, 0x02000000, None)
                t = time.perf_counter()
                shown = 0
                ok = 0
                sample = list(parents)[:2000]
                for p in sample:
                    full, _e = path_of(hint, p)
                    ok += full is not None
                    if full and shown < 5:
                        print(f"    folder {p:#x} -> {full}")
                        shown += 1
                took = time.perf_counter() - t
                print(f"    {ok}/{len(sample)} folders found by their number in {took:.3f} s")
                k32.CloseHandle(hint)
    k32.CloseHandle(h)
