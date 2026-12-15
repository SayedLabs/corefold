"""Clicks through a built RakizaCore.exe from the outside, with the real mouse, the way a person does:
switches every tool on in its section and opens it, and saves a picture of the whole screen after each click.

Run: python scripts/exetest.py <RakizaCore.exe> <folder>   (needs pywinauto and Pillow)
Prints one line per check and "exetest: N problem(s)"."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "exetest").resolve()
OUT.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="corefold-exetest-"))
os.environ["APPDATA"] = str(TMP / "roaming")
os.environ["LOCALAPPDATA"] = str(TMP / "local")
os.environ.pop("COREFOLD_WAKE_RESTING", None)  # (the built app ignores it: its sections rest as they ship)
os.environ.pop("COREFOLD_WAKE_ORGANIZER", None)
sys.path.insert(0, str(ROOT))
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

from PIL import ImageGrab, ImageStat  # noqa: E402
from pywinauto import Desktop, mouse  # noqa: E402

from corefold import filetools  # noqa: E402
from corefold import settings as st  # noqa: E402
from corefold import tools as all_tools  # noqa: E402

s = st.Settings()
s.first_run = False
s.tour_done = True
s.check_updates = False
s.appearance = "dark"
s.known_tools = sorted(t.id for t in all_tools.ready())
s.tools_off = sorted(t.id for t in all_tools.ready() if t.id not in all_tools.ORIGINAL)
s.back_on = list(all_tools.BACK_ON)  # (already switched on once: the start leaves the tools as set here)
s.save()
problems = []
shot_no = [0]


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        problems.append(what)
    return ok


def window():
    for _ in range(40):
        try:
            wins = [w for w in Desktop(backend="uia").windows() if w.window_text() == "Rakiza Core" and w.is_visible()
                    and w.rectangle().width() > 600]  # (not a toast)
        except Exception:  # a window (a toast, a menu) closed while Windows was listing them: look again
            wins = []
        if wins:
            return wins[0]
        time.sleep(0.5)
    return None


def shot(name, win):
    """The window as it is on the screen; returns how much of it is plain white."""
    time.sleep(1.5)
    shot_no[0] += 1
    try:
        r = win.rectangle()
    except Exception:  # the window was made again in the meantime (after adding a tool): the new one
        win = window()
        if win is None:
            return 1.0
        r = win.rectangle()
    img = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
    img.save(OUT / f"exe-{shot_no[0]:02}-{name}.png")
    small = img.convert("L").resize((80, 50))
    white = sum(1 for v in small.getdata() if v > 245) / 4000
    print(f"note  {name}: {white:.2f} white, mean {ImageStat.Stat(small).mean[0]:.0f}", flush=True)
    return white


def click(ctrl):
    r = ctrl.rectangle()
    mouse.click(coords=((r.left + r.right) // 2, (r.top + r.bottom) // 2))


def space_helpers():
    """Space's helper processes are the built RakizaCore.exe itself (--space-helper): each must answer, and a look
    shared between them must make the same map as one made in this copy."""
    from array import array

    from corefold import space, spacehelp
    real = spacehelp._command
    spacehelp._command = lambda: ([str(EXE), spacehelp.ARG], {})
    try:
        h = spacehelp._Helper(False)
        h.hand([str(ROOT)], array("q", [7]))
        parts = h.answer({})
        answered = h.proc is not None
        h.close()
        check(answered and "corefold" in spacehelp._untext(parts[10])[0].split("\n"),
              "RakizaCore.exe --space-helper reads a folder and answers")
        t = time.monotonic()
        shared = spacehelp.scan(ROOT / "corefold", helpers=3)  # (nothing in it changes meanwhile)
        took = time.monotonic() - t
        alone = space.scan(ROOT / "corefold", workers=4)
        check((shared.files, shared.folders, shared.root.size) == (alone.files, alone.folders, alone.root.size),
              f"a Space look shared between RakizaCore.exe helpers makes the same map ({shared.files:,} files, "
              f"{took:.1f} s)")
    finally:
        spacehelp._command = real


try:
    space_helpers()
except Exception as e:
    check(False, f"Space's helper processes: {e!r}")

proc = subprocess.Popen([str(EXE), "--page", "Files"])
watch = None
if os.name == "nt":  # every window RakizaCore.exe (and what it starts) shows: none may only flash
    sys.path.insert(0, str(ROOT / "scripts"))
    from flashwatch import FlashWatch
    watch = FlashWatch(proc.pid).start()
try:
    win = window()
    if check(win is not None, "RakizaCore.exe opens its window on Files"):
        win.set_focus()
        win.maximize()  # (every switch on the screen at once, the way most people keep it)
        check(shot("store", win) < 0.3, "the Files section isn't white")
        rested = set()
        for tool in all_tools.ready():
            if tool.id in all_tools.ORIGINAL:
                continue
            win = window()
            sec = all_tools.SECTION_OF[tool.id]
            # (a section resting for now is on the sidebar's one row for them all, Coming soon)
            row_name = "Coming soon" if all_tools.section_paused(sec) else sec.name
            row = [t for t in win.descendants(control_type="ListItem") if t.window_text() == row_name]
            if not check(bool(row), f"the sidebar has {row_name}"):
                continue
            click(row[0])
            time.sleep(0.8)
            switch = [b for b in win.descendants(control_type="CheckBox") if b.window_text() == tool.nav]
            if not switch and sec.one_tool and all_tools.state(tool.id) == all_tools.AVAILABLE:
                # (one tool: its tools' switches are in its library, behind Switch tools on or off)
                manage = [b for b in win.descendants(control_type="Button") if b.window_text() == "Switch tools on or off"]
                if not manage:
                    lib = [b for b in win.descendants(control_type="Button") if b.window_text().startswith("All tools")]
                    if check(bool(lib), f"{sec.name} has All tools"):
                        click(lib[0])
                        time.sleep(0.8)
                        # (⋯ opens its menu inside the window, drawn rows rather than controls: "Switch tools on
                        # or off" is its last row, End then Enter picks it, as from the keyboard)
                        from pywinauto.keyboard import send_keys
                        send_keys("{END}{ENTER}")
                        time.sleep(0.8)
                        switch = [b for b in win.descendants(control_type="CheckBox") if b.window_text() == tool.nav]
                        manage = [None] if switch else []
                if check(bool(manage), f"{sec.name}'s library can switch tools on or off") and manage[0] is not None:
                    click(manage[0])
                    time.sleep(0.8)
                    switch = [b for b in win.descendants(control_type="CheckBox") if b.window_text() == tool.nav]
            if tool.id in all_tools.PAUSED_TOOLS and not all_tools.section_paused(sec):
                # (resting on its own in a section that's in use: no switch, no tab, nothing to open)
                check(not switch, f"{tool.id} rests: no switch for it in {sec.name}")
                names = {n for n in (tool.nav, tool.use) if n}  # (a tool with no use name: not every unnamed button)
                tab = [b for b in win.descendants(control_type="Button") if b.window_text() in names]
                check(not tab, f"{tool.id} rests: no tab or card for it in {sec.name}")
                continue
            if all_tools.state(tool.id) != all_tools.AVAILABLE:  # (its section rests: shown, never switched on)
                check(not switch, f"{tool.id} can't be switched on while {sec.name} rests")
                if sec.name not in rested:
                    rested.add(sec.name)
                    soon = [t for t in win.descendants() if t.window_text() == "Coming back soon"]
                    check(bool(soon), f"{sec.name} says its tools are coming back soon")
                    check(shot(f"resting-{sec.id}", win) < 0.3, f"{sec.name}'s resting page isn't white")
                continue
            if not check(bool(switch), f"a switch for {tool.id} in {sec.name}"):
                for item in win.descendants(control_type="ListItem"):  # (what the sidebar showed, and where)
                    print(f"note  sidebar row {item.window_text()!r} at {item.rectangle()}", flush=True)
                print("note  page words: " + ", ".join(sorted({t.window_text() for t in win.descendants(control_type="Text")
                                                             if t.window_text()})[:40]), flush=True)
                continue
            r, wr = switch[0].rectangle(), win.rectangle()
            if wr.top < (r.top + r.bottom) // 2 < wr.bottom - 10:
                click(switch[0])
            else:
                switch[0].toggle()  # (below the bottom of the window)
            worst = 0.0
            end = time.time() + 1.0
            while time.time() < end:  # the moments right after the click
                img = ImageGrab.grab(bbox=(wr.left, wr.top, wr.right, wr.bottom), all_screens=True)
                worst = max(worst, sum(1 for v in img.convert("L").resize((80, 50)).getdata() if v > 245) / 4000)
            check(worst < 0.3, f"switching on {tool.id} doesn't flash a white window (whitest moment {worst:.2f})")
            time.sleep(0.6)
            win = window()
            check(win is not None, f"after switching on {tool.id} the window is there")
            if win is None:
                break
            check(shot(f"added-{tool.id}", win) < 0.3, f"after switching on {tool.id} the window isn't white")
            win = window() or win  # (the window may have been made again meanwhile)
            wr = win.rectangle()
            if sec.direct:  # (one tool on its own, like Cloud: switched on, it opens; no tab)
                check(shot(f"open-{tool.id}", win) < 0.3, f"{tool.id}'s page isn't white")
                continue
            # (its row in the sidebar, right under its section's; with icons only, its tab on the page)
            tab = [b for b in win.descendants(control_type="ListItem") if b.window_text() == (tool.use or tool.nav)]
            if tab:
                pass
            elif sec.one_tool:  # (its tools in the library's Available tab, a tile each)
                now = [b for b in win.descendants(control_type="Button") if b.window_text() == "Available"]
                if now:
                    click(now[0])
                    time.sleep(0.6)
                names = [t.name for t in filetools.all_tools_list() if t.owner == tool.id][:1]
                # (the workspace's search finds a tool by name; the heading's is lowest-first sorted away)
                find = sorted([e for e in win.descendants(control_type="Edit") if e.element_info.name == "Find a tool"],
                              key=lambda e: -e.rectangle().top)
                if names and find:  # (found by name: a long library may have it further down)
                    find[0].set_edit_text(names[0])
                    time.sleep(0.6)
                tab = sorted([b for b in win.descendants() if b.window_text() in names
                              and b.element_info.control_type not in ("ListItem", "Text")
                              and wr.top < (b.rectangle().top + b.rectangle().bottom) // 2 < wr.bottom - 10],
                             key=lambda b: b.rectangle().top)[:1]
            else:  # (its tab, in the strip at the top: not its switch or its name on the card)
                tab = [b for b in win.descendants() if b.window_text() == tool.nav and b.rectangle().top < wr.top + 150
                       and b.element_info.control_type not in ("ListItem", "Text")]
            if check(bool(tab), f"{tool.id} has a tab in {sec.name}"):
                click(tab[0])
                check(shot(f"open-{tool.id}", win) < 0.3, f"{tool.id}'s page isn't white")
    if watch is not None:
        time.sleep(5)
        watch.stop()
        for line in watch.notes():
            print("note  shown: " + line, flush=True)
        flashes = watch.problems()
        for line in flashes:
            check(False, line)
        check(not flashes, f"RakizaCore.exe flashed no window ({len(watch.events)} shown)")
finally:
    log = Path(os.environ["LOCALAPPDATA"]) / "Rakiza Core" / "rakizacore.log"
    if log.exists():
        (OUT / "exe-log.txt").write_text(log.read_text("utf-8", "replace"), "utf-8")
        if problems:  # (what the app itself wrote, right here in the run's output)
            for line in log.read_text("utf-8", "replace").splitlines()[-60:]:
                print("log   " + line, flush=True)
    proc.kill()
print(f"exetest: {len(problems)} problem(s)", flush=True)
