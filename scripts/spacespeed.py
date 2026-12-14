"""How long Space takes to show a drive's map (Windows): python scripts/spacespeed.py <code folder> <drive> [runs].

Times each part of an ordinary look (helper threads reading the folders, then putting it all together), the
whole look with a few numbers of helper threads, the fast look's parts when run as administrator, and the map
saved from the last look read back (what opening Space shows at once). Only reads: nothing is changed."""
import ctypes
import gc
import json
import os
import sys
import tempfile
import time
from pathlib import Path

CODE = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(CODE))
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy  # noqa: E402,F401  (the app has it loaded already)
from corefold import mftscan, space  # noqa: E402

ROOT = Path(sys.argv[2])
RUNS = int(sys.argv[3]) if len(sys.argv) > 3 else 2
out: dict = {"root": str(ROOT), "cpus": os.cpu_count(), "runs": []}


def timed(name, fn, *a, **k):
    t = time.perf_counter()
    r = fn(*a, **k)
    took = time.perf_counter() - t
    print(f"  {name}: {took:.2f} s", flush=True)
    return r, took


def parts():
    """The ordinary look, with its last steps timed on their own."""
    spent = {}
    wrap, add = space._wrap_up, space.add_up

    def wrap_up(*a):
        t = time.perf_counter()
        try:
            return wrap(*a)
        finally:
            spent["wrap_up"] = time.perf_counter() - t

    def add_up(*a):
        t = time.perf_counter()
        try:
            return add(*a)
        finally:
            spent["add_up"] = time.perf_counter() - t
    space._wrap_up, space.add_up = wrap_up, add_up
    try:
        res, took = timed("ordinary look (16 helpers)", space.scan, ROOT)
    finally:
        space._wrap_up, space.add_up = wrap, add
    spent["whole"] = took
    spent["reading"] = took - spent.get("wrap_up", 0) - spent.get("add_up", 0)
    print(f"    reading {spent['reading']:.2f} s, wrap_up {spent.get('wrap_up', 0):.2f} s, "
          f"add_up {spent.get('add_up', 0):.2f} s | {res.files:,} files, {res.folders:,} folders", flush=True)
    spent.update(files=res.files, folders=res.folders)
    return res, spent


print(f"{ROOT} on {os.cpu_count()} logical processors", flush=True)
gc.disable()
_, took = timed("space.drives()", space.drives)
out["drives_s"] = took
for i in range(RUNS):
    print(f"run {i + 1}", flush=True)
    res, spent = parts()
    run = {"ordinary": spent}
    if hasattr(space, "save_map") and hasattr(space, "load_map"):
        file = Path(tempfile.gettempdir()) / "rakiza-spacespeed.map"
        _, run["save_s"] = timed("save the map", space.save_map, res, file)
        run["map_mb"] = round(file.stat().st_size / 2**20, 1)
        del res
        gc.collect()
        back, run["load_s"] = timed(f"read the saved map back ({run['map_mb']} MB)", space.load_map, file)
        print(f"    {back.files:,} files back", flush=True)
        del back
        file.unlink(missing_ok=True)
    else:
        del res
    gc.collect()
    try:
        from corefold import spacehelp
        for n in (spacehelp.helpers_for(), 16):
            r, run[f"helpers_{n}_s"] = timed(f"look with {n} helper processes", spacehelp.scan, ROOT, None, None, n)
            st = getattr(r, "helper_stats", {})
            print(f"    {r.files:,} files, {r.folders:,} folders | {st.get('batches', 0):,} batches, threads waited "
                  f"{st.get('waiting', 0):.1f} s and put on the map {st.get('putting', 0):.1f} s in all, "
                  f"wrap_up {st.get('wrap_up', 0):.2f} s", flush=True)
            run[f"helpers_{n}_stats"] = st
            del r
            gc.collect()
    except ImportError:
        pass
    for workers in (8,):
        r, run[f"workers_{workers}_s"] = timed(f"ordinary look ({workers} helpers)", space.scan, ROOT, None, None,
                                               workers)
        del r
        gc.collect()
    out["runs"].append(run)

admin = False
try:
    admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
except Exception:
    pass
if admin and mftscan.is_ntfs(ROOT):
    print("fast look (as administrator)", flush=True)
    items, out["mft_read_s"] = timed("read the drive's table", mftscan.read_table, mftscan.drive_path(ROOT))
    res, out["mft_build_s"] = timed("build the map", mftscan.build, ROOT, items)
    print(f"    {res.files:,} files, {res.folders:,} folders", flush=True)
else:
    print("fast look: skipped (not running as administrator, or not an NTFS fixed drive)", flush=True)

print(json.dumps(out))
