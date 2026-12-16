"""Entry point for Rakiza Core (used by PyInstaller and for running from source)."""
import os
import sys
import time

if sys.platform != "win32":
    sys.exit("Rakiza Core only runs on Windows.")

# numpy's maths library (OpenBLAS) sets aside a buffer for each processor core as soon as numpy loads (Space,
# pictures): about 750 MB of the PC's memory on a 16-core PC, kept until Rakiza Core quits. Nothing here needs its
# many-core maths (Space's numbers are sorting and counting), so it gets one. Must come before numpy is imported.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

# The elevated helper used by the Apps page (removing leftovers in Program Files, restore points), by
# Space (Windows' own leftovers), by Unlock (deleting a file when the PC restarts) and by Startup
# (leftovers in everyone's Startup folder), and Space's fast look (reading a drive's table of files).
if any(a in ("--cleanup", "--restore", "--restore-point", "--space-clean", "--delete-at-restart",
             "--startup-clean", "--mft-scan", "--browser-ext") for a in sys.argv[1:]):
    from corefold.uninstall import helper_main  # noqa: E402
    sys.exit(helper_main(sys.argv[1:]))

# Space's helpers: a look shared between a few small copies, each reading folders on a processor of its own.
if "--space-helper" in sys.argv[1:]:
    from corefold.spacehelp import helper_main as space_helper_main  # noqa: E402
    sys.exit(space_helper_main(sys.argv[1:]))

# The background remover's helper process (runs the AI model, then quits so its memory is freed).
if "--bg-worker" in sys.argv[1:]:
    from corefold.bgworker import main as bg_main  # noqa: E402
    sys.exit(bg_main(sys.argv[1:]))

# Changes' look: reads what changed on this PC, writes it down and quits (never loads the window's parts).
if "--changes-look" in sys.argv[1:]:
    from corefold.changes import helper_main as changes_main  # noqa: E402
    sys.exit(changes_main(sys.argv[1:]))

# Fast path first: if Rakiza Core is already running, hand it this request and quit before loading
# the heavy parts (Qt). This keeps right-clicking many files quick and light.
from corefold import ipc  # noqa: E402

ipc.leave_start_folder(sys.argv)

if ipc.forward(sys.argv[1:]):
    sys.exit(0)

if "--remove-shell-menu" in sys.argv:  # used by the uninstaller
    from corefold import assoc, shellmenu  # noqa: E402
    shellmenu.remove()
    assoc.unregister()
    sys.exit(0)

from corefold import winutil  # noqa: E402

if not winutil.create_mutex():
    # Another copy is just starting (e.g. several files right-clicked at once) or just quitting
    # (a restart): wait for it, then hand over the request or take over.
    message = ipc.message_for(sys.argv[1:])
    for _ in range(60):
        time.sleep(0.2)
        if message is not None and ipc.send(message, wait_s=0.3):
            sys.exit(0)
        if winutil.create_mutex():
            break
    else:
        sys.exit(0)

from corefold.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
