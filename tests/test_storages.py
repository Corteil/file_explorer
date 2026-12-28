"""SD cards that come and go while File Explorer is open. Run: python3 tests/test_storages.py"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def mod(name, **kw):
    m = types.ModuleType(name)
    m.__dict__.update(kw)
    sys.modules[name] = m


class App:
    def minimise(self):
        self.left = True


class Button:
    def __init__(self, name): self.name = name
    def __contains__(self, other): return other == self.name
    def find_parent_in_group(self, group): return None


mod("app", App=App)
for n in ("app_components", "events", "system", "system.scheduler"):
    mod(n)
mod("app_components.dialog", TextDialog=object)
mod("events.input", ButtonDownEvent="down", ButtonUpEvent="up",
    BUTTON_TYPES={k: k for k in ("UP", "DOWN", "LEFT", "RIGHT", "CONFIRM", "CANCEL")})
SET, SENT = {}, []
mod("settings", get=lambda k, d=None: SET.get(k, d), set=SET.__setitem__, save=lambda: None)
HANDLERS = []
mod("system.eventbus", eventbus=types.SimpleNamespace(
    on=lambda kind, f, app: HANDLERS.append((kind, f)), on_async=lambda *a: None, remove=lambda *a: None, emit=SENT.append))
mod("system.scheduler.events", RequestForegroundPushEvent=object, RequestStartAppEvent=object,
    RequestStopAppEvent=object)
pkg = types.ModuleType("fe")
pkg.__path__ = [ROOT]
sys.modules["fe"] = pkg
CLOCK = [0]
mod("vfs", mount=lambda: [])
mod("machine", SDCard=type("SDCard", (), {}))
app_time = types.SimpleNamespace(ticks_ms=lambda: CLOCK[0], ticks_diff=lambda a, b: a - b)
import time  # noqa: E402
time.ticks_ms, time.ticks_diff = app_time.ticks_ms, app_time.ticks_diff
from fe import app, fs, label, look  # noqa: E402

MB = 1 << 20
SIZE = {"/": 8 * MB, "/hexpansion_6": 8192, "/sdcard": 4000 * MB, "/sdcard_1": 4000 * MB, "/sdcard_2": 16000 * MB}
HERE = []          # what is mounted, in the order it was
STATS = []


def statvfs(p):
    STATS.append(p)
    return (512, 512, SIZE[p] // 512, 100)


def listdir(p):
    if p == "/":
        return [(m[1:], True, 0) for m in HERE] + [("apps", True, 0), ("boot.py", False, 9)]
    if p not in HERE and "/" + p.split("/")[1] not in HERE:
        raise OSError(2)
    return [("music", True, 0), ("a.txt", False, 5)]


fs._missed = 0                                                # tried by itself, at the end
fs.recount = lambda: None
fs.vfs = types.SimpleNamespace(mount=lambda: [(None, p) for p in HERE])
fs.os = types.SimpleNamespace(statvfs=statvfs)
fs.listdir = listdir
fs.exists = lambda p: p == "/" or any(p == m or p.startswith(m + "/") for m in HERE)


def names(a):
    return [e[0] for e in a.entries]


def wait(a):
    CLOCK[0] += app.LOOK_MS
    a.update(app.LOOK_MS)


HERE[:] = ["/hexpansion_6"]
a = app.FileExplorer()
assert names(a) == ["Badge"]                                  # opened before the cards were there

HERE += ["/sdcard_2", "/sdcard_1"]                            # the order the driver used on the badge
del STATS[:]
wait(a)
assert names(a) == ["Badge", "Card 1", "Card 2"], names(a)
assert "/" not in STATS                                       # the slow one isn't asked again
del STATS[:]
wait(a)
assert not STATS and names(a) == ["Badge", "Card 1", "Card 2"]

a._enter()
assert a.path == "/" and names(a) == ["hexpansion_6", "apps", "boot.py"], names(a)   # not in Flash too
a._move(1)
HERE.remove("/sdcard_1")                                      # Flash is on the screen: stay where we are
wait(a)
assert a.path == "/" and a._selected()[0] == "apps"
a._up()
assert names(a) == ["Badge", "Card 2"] and a._selected()[0] == "Badge"

a._move(1)
a._enter()
assert a.path == "/sdcard_2" and names(a) == ["music", "a.txt"]
HERE.append("/sdcard_1")                                      # another card: nothing to do with this one
wait(a)
assert a.path == "/sdcard_2"
a._up()
assert names(a) == ["Badge", "Card 1", "Card 2"] and a._selected()[0] == "Card 2"
a._enter(), a._enter()
assert a.path == "/sdcard_2/music"
HERE[:] = ["/hexpansion_6"]                                   # USB Drive takes both
wait(a)
assert a.path is None and names(a) == ["Badge"]

HERE.append("/sdcard")                                        # one card
a.mode = "menu"
a.menu_items = [("x", None)]
wait(a)
assert names(a) == ["Badge"]                                  # not while a menu is open
a.mode = "browse"
wait(a)
assert names(a) == ["Badge", "SD card"]
a._storage = a._load("/sdcard")
a._storage_info()
assert a.info_title == "SD card" and a.info_rows[2] == ("Path", "/sdcard"), a.info_rows
a._close_menu()

HERE[:] = ["/sdcard_2", "/sdcard_1"] + ["/sdcard_%d_%d" % (p, n) for p in (6, 5, 4, 3, 2) for n in (1, 2)]
for m in HERE:                                                # all six ports with two cards each
    SIZE[m] = 32000 * MB
a._load(None)
wait(a)
assert names(a) == ["Badge"] + sorted("Card " + m[8:] for m in HERE) and len(a.entries) == 13, names(a)
a._move(-1)
assert a._selected()[0] == "Card 6_2" and a.top == 13 - app.ROWS    # the list scrolls
a._enter()
assert a.path == "/sdcard_6_2"
a._load("/")
assert names(a) == ["apps", "boot.py"]

# the cards' names
NAMES = {"/sdcard_6_1": "PHOTOS"}
HERE[:] = ["/sdcard_6_1", "/sdcard_5"]
SIZE["/sdcard_5"] = 8000 * MB
label.device = lambda path, apps: path
label.read = lambda dev: NAMES.get(dev, "")
a = app.FileExplorer()
assert names(a) == ["Badge", "Card 5", "PHOTOS (6_1)"] and a.labels == {"/sdcard_6_1": "PHOTOS"}
a._goto(2)
a._info(a._selected())
assert a.info_title == "PHOTOS (6_1)" and [r[0] for r in a.info_rows] == ["Size", "Free", "Path"], a.info_rows
a._close_menu()
NAMES["/sdcard_6_1"] = "HOLIDAY"                              # renamed on a computer: USB Drive was in front
CLOCK[0] += 60000
wait(a)
assert a.labels["/sdcard_6_1"] == "HOLIDAY" and a._selected()[0] == "HOLIDAY (6_1)"
del STATS[:]
wait(a)
assert not STATS                                              # and then not again and again

ASKED = []
a.ask_text = lambda prompt, initial, done: ASKED.append((prompt, initial, done))


def rename(path, text, apps):
    if text == "bad.":
        raise ValueError("Letters, digits, - and _")
    NAMES[path] = text.upper()
    return NAMES[path]


label.rename = rename
a._item_menu()
assert [i[0] for i in a.menu_items] == ["Open", "Name card", "Info"]
a.menu_items[1][1]()
assert ASKED[-1][:2] == ("Card name", "HOLIDAY")
ASKED[-1][2]("bad.")
assert a._note.startswith("Letters") and a.labels["/sdcard_6_1"] == "HOLIDAY"
ASKED[-1][2]("music")
assert a.labels["/sdcard_6_1"] == "MUSIC" and a._note == "Named MUSIC" and a._selected()[1] == "/sdcard_6_1"
ASKED[-1][2]("")
assert "/sdcard_6_1" not in a.labels and a._note == "Name removed"
a._goto(0)
a._item_menu()
assert [i[0] for i in a.menu_items] == ["Open", "Info"]       # the badge itself has no name
print("ok storages")


# --- the buttons ---
def press(*keys):
    for k in keys:
        name = {"A": "UP", "B": "RIGHT", "C": "CONFIRM", "D": "DOWN", "E": "LEFT", "F": "CANCEL"}[k]
        for kind in ("down", "up"):
            for want, f in list(HANDLERS):
                if want == kind:
                    f(types.SimpleNamespace(button=Button(name)))
        for _ in range(8):                                    # C and F rest for a moment after a page opens
            CLOCK[0] += 80
            a.update(80)


def rest():
    for _ in range(8):
        CLOCK[0] += 80
        a.update(80)


def fresh():
    global a
    del HANDLERS[:]
    a = app.FileExplorer()
    a.overlays = []
    for _ in range(8):
        CLOCK[0] += 80
        a.update(80)


def labels():
    return [i[0] for i in a.menu_items]


fresh()
press("E")
assert labels() == ["Apps on cards", "Refresh", "Colours: Normal"], labels()
press("D", "D", "C")
assert a.mode == "menu" and labels()[2] == "Colours: High contrast" and SET["app_colours"] == "contrast" and a.menu_cur == 2
press("C", "C")
assert SET["app_colours"] == "normal"
press("F", "D", "C")
assert a.mode == "browse" and a.path == "/sdcard_5" and names(a) == ["music", "a.txt"]
fs.find_app = lambda p: None
press("D", "B")
assert labels() == ["Open", "Copy", "Cut", "Rename", "Delete", "Info"] and a.menu_title == "a.txt"
press("C")                                                    # Open: this file can't be read here
assert a._note == "Can't read that file"
DONE = []
fs.delete = lambda p: iter([(DONE.append(p) or 1, 1)])
press("B", "D", "D", "D", "D", "C")
assert a.menu_title == "Delete file" and labels() == ["Keep", "Delete"] and a.menu_cur == 0
press("C")
assert not DONE and a.mode == "browse"
press("B", "D", "D", "D", "D", "C", "F")
assert not DONE and a.mode == "browse"
press("B", "D", "D", "D", "D", "C", "D", "C")
assert DONE == ["/sdcard_5/a.txt"] and a.mode == "browse" and a._note == "Deleted a.txt", (DONE, a._note)
press("D", "B", "D", "C")
assert a.clipboard == ("/sdcard_5/a.txt", "copy")
press("B")
assert labels()[0] == "Paste here"
press("F")


def slow(src, dst):
    for i in range(100):
        CLOCK[0] += 50
        yield i, 100


fs.copy, fs.unique = slow, lambda p: p
a._paste("/sdcard_5")
for _ in range(6):                                            # F rests for half a second first
    CLOCK[0] += 80
    a.update(80)
assert a.mode == "job" and a.job_unit == "bytes"
press("F")
assert a.mode == "browse" and a._note == "Stopped"
press("F")
assert a.path is None and a._selected()[1] == "/sdcard_5"
press("F")
assert a.left

# an app going to one of two cards: which one is asked, and nothing moves without a yes
MOVED = []
fs.find_app = lambda p: p if p.endswith("app") else None
fs.move = lambda s, d: iter([(MOVED.append((s, d)) or 1, 1)])
fs.mkdir = lambda p: None
app.sys.print_exception = lambda e: None
item = a._app_move_item("/apps/my_app")
assert item[0] == "Move to card"
item[1]()
rest()
assert a.menu_title == "Select card" and labels() == ["Card 5", "Card 6_1"], labels()
press("D", "C")
assert a.menu_title == "Move app" and a.menu_about == ("my_app", "To Card 6_1") and labels() == ["Cancel", "Move"], a.menu_about
press("C")
assert not MOVED
a._app_move_item("/apps/my_app")[1]()
rest()
press("C", "D")
real, fs.exists = fs.exists, lambda p: not p.endswith("my_app")
press("C")
assert MOVED == [("/apps/my_app", "/sdcard_5/apps/my_app")], MOVED
assert a.menu_title == "App moved" and labels() == ["Later", "Restart"]
press("C")
fs.exists = real
assert a._app_move_item("/sdcard_5/apps/my_app")[0] == "Move to badge"
HERE[:] = ["/sdcard_5"]
a.mounted = None
a._app_move_item("/apps/my_app")[1]()
assert a.menu_title == "Move app"                             # one card: no need to ask which
print("ok buttons")

# lines of text, and sizes
six = types.SimpleNamespace(text_width=lambda s: 6 * len(s))
assert a._wrap(six, "one two three\n  four\nabcdefghijklmnop\n", 60) == ["one two", "three", "  four", "abcdefghij", "klmnop", ""]
assert "".join(a._wrap(six, "x" * 999, 60)) == "x" * 999
assert [fs.human(n) for n in (1, 512, 1536, 270 << 10, 1843200, 28 << 30, 1 << 20)] == \
    ["1 byte", "512 bytes", "1.5 KB", "270 KB", "1.7 MB", "28 GB", "1 MB"], [fs.human(n) for n in (1, 512, 1536, 270 << 10, 1843200, 28 << 30, 1 << 20)]
print("ok text")

# the badge counts each folder's space twice, so it can seem to have less than nothing free
TREE = {"/": [("apps", True, 0), ("sdcard", True, 0), ("a.txt", False, 5)], "/apps": [("x", True, 0), ("y", True, 0)],
        "/apps/x": [("z", True, 0)], "/apps/y": [], "/apps/x/z": [], "/sdcard": [("many", True, 0)] * 50}
HERE[:] = ["/sdcard"]
fs.listdir = lambda p: TREE[p]


def badge(free, counts):
    """free: blocks that are really free. counts: how many are taken off for an empty folder."""
    tried = []
    fs._missed = None
    fs.exists = lambda p: False
    fs.os = types.SimpleNamespace(
        statvfs=lambda p: (4096, 4096, 784, free - (counts - 2) * 4 - counts * len(tried)),
        mkdir=tried.append, rmdir=tried.remove)
    for _ in fs.count():
        pass
    out = fs.free_space("/")
    assert not tried                                          # the empty folder is gone again
    return out // 4096


assert badge(60, 4) == 60 and fs.missed()                      # 4 folders: not the card, nor what is on it
assert badge(3, 4) == 3 and fs.missed()                         # it said less than none
assert badge(60, 2) == 60 and fs.missed() == 0                   # a firmware that counts them once

# the app counts only while the badge's free space is on the screen, and not while buttons are pressed
fs._missed = None
HERE[:] = ["/sdcard"]
SIZE["/"] = 3 * MB
fresh()
assert fs.missed() is None and "counting" in a._detail(), a._detail()
press("D")
for _ in range(20):
    a.update(80)
assert fs.missed() is None and "counting" not in a._detail()  # looking at a card
press("A")
for _ in range(40):
    a.update(80)
assert fs.missed() == 0 and a._detail().endswith("free of 3 MB"), (fs.missed(), a._detail())
fs._missed = None
press("B", "D", "C")
assert a.info_rows[1] == ("Free", "Counting..")
for _ in range(40):
    a.update(80)
assert a.info_rows[1][1] != "Counting..", a.info_rows
print("ok free space")
