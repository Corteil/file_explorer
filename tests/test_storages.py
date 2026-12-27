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


class Buttons(dict):
    def __init__(self, app):
        pass

    def pressed(self, b):
        return False

    def __getattr__(self, name):
        return lambda *a: False


mod("app", App=App)
for n in ("app_components", "events", "system", "system.scheduler"):
    mod(n)
mod("app_components.dialog", TextDialog=object)
mod("app_components.tokens", clear_background=None)
mod("events.input", Buttons=Buttons, ButtonDownEvent=object,
    BUTTON_TYPES={k: k for k in ("UP", "DOWN", "LEFT", "RIGHT", "CONFIRM", "CANCEL")})
mod("system.eventbus", eventbus=types.SimpleNamespace(on=lambda *a: None, emit=lambda *a: None))
mod("system.scheduler.events", RequestForegroundPushEvent=object, RequestStartAppEvent=object,
    RequestStopAppEvent=object)
pkg = types.ModuleType("fe")
pkg.__path__ = [ROOT]
sys.modules["fe"] = pkg
mod("fe.ui")
sys.modules["fe"].ui = sys.modules["fe.ui"]
from fe import app, fs  # noqa: E402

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


fs.vfs = types.SimpleNamespace(mount=lambda: [(None, p) for p in HERE])
fs.os = types.SimpleNamespace(statvfs=statvfs)
fs.listdir = listdir
fs.exists = lambda p: p == "/" or any(p == m or p.startswith(m + "/") for m in HERE)


def names(a):
    return [e[0] for e in a.entries]


def wait(a):
    a.update(app.LOOK_MS)


HERE[:] = ["/hexpansion_6"]
a = app.FileExplorer()
assert names(a) == ["Flash"]                                  # opened before the cards were there

HERE += ["/sdcard_2", "/sdcard_1"]                            # the order the driver used on the badge
del STATS[:]
wait(a)
assert names(a) == ["Flash", "sdcard_1", "sdcard_2"], names(a)
assert "/" not in STATS                                       # the slow one isn't asked again
del STATS[:]
wait(a)
assert not STATS and names(a) == ["Flash", "sdcard_1", "sdcard_2"]

a._enter()
assert a.path == "/" and names(a) == ["hexpansion_6", "apps", "boot.py"], names(a)   # not in Flash too
a._move(1)
HERE.remove("/sdcard_1")                                      # Flash is on the screen: stay where we are
wait(a)
assert a.path == "/" and a._selected()[0] == "apps"
a._up()
assert names(a) == ["Flash", "sdcard_2"] and a._selected()[0] == "Flash"

a._move(1)
a._enter()
assert a.path == "/sdcard_2" and names(a) == ["music", "a.txt"]
HERE.append("/sdcard_1")                                      # another card: nothing to do with this one
wait(a)
assert a.path == "/sdcard_2"
a._up()
assert names(a) == ["Flash", "sdcard_1", "sdcard_2"] and a._selected()[0] == "sdcard_2"
a._enter(), a._enter()
assert a.path == "/sdcard_2/music"
HERE[:] = ["/hexpansion_6"]                                   # USB Drive takes both
wait(a)
assert a.path is None and names(a) == ["Flash"]

HERE.append("/sdcard")                                        # one card
a.mode = "menu"
a.menu_items = [("x", None)]
wait(a)
assert names(a) == ["Flash"]                                  # not while a menu is open
a.mode = "browse"
wait(a)
assert names(a) == ["Flash", "sdcard"]
a._storage = a._load("/sdcard")
a._storage_info()
assert a.info_lines[0] == "sdcard"

HERE[:] = ["/sdcard_2", "/sdcard_1"] + ["/sdcard_%d_%d" % (p, n) for p in (6, 5, 4, 3, 2) for n in (1, 2)]
for m in HERE:                                                # all six ports with two cards each
    SIZE[m] = 32000 * MB
a._load(None)
wait(a)
assert names(a) == ["Flash"] + sorted(m[1:] for m in HERE) and len(a.entries) == 13, names(a)
a._move(-1)
assert a._selected()[0] == "sdcard_6_2" and a.top == 13 - app.ROWS    # the list scrolls
a._enter()
assert a.path == "/sdcard_6_2"
a._load("/")
assert names(a) == ["apps", "boot.py"]
print("ok storages")
