"""Times Space's helper look with different settings (Windows): python scripts/spacehelpknobs.py <code> <drive>."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy  # noqa: E402,F401
from corefold import spacehelp as h  # noqa: E402

ROOT = Path(sys.argv[2])
for in_hand, spread, chunks, batch in [(2, 2, True, 48), (1, 2, True, 48), (1, 1, False, 48), (2, 1, False, 48),
                                       (1, 1, True, 48), (2, 2, True, 16), (2, 2, True, 128), (1, 1, False, 48)]:
    h.IN_HAND, h.SPREAD, h.CHUNKS, h.BATCH = in_hand, spread, chunks, batch
    times = []
    for _ in range(2):
        t = time.perf_counter()
        r = h.scan(ROOT, helpers=10)
        times.append(time.perf_counter() - t)
    st = r.helper_stats
    print(f"in_hand={in_hand} spread={spread} chunks={chunks} batch={batch}: {times[0]:.2f} {times[1]:.2f} s, "
          f"{st['batches']} batches, waited {st['waiting']:.1f} s", flush=True)
