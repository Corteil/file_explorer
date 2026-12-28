"""Every page, drawn with Pillow in the three colour sets and with the hints for a badge and a keyboard:
fails if text leaves the round screen, runs into other text or had to be shortened.
Pictures of them: python3 tests/render.py FOLDER"""
import contextlib
import io
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw, ImageFont
with contextlib.redirect_stdout(io.StringIO()):
    import test_storages as t

app, look, fs = t.app, t.look, t.fs
OUT = sys.argv[1] if len(sys.argv) > 1 else None
K, FONT = 2, "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"     # as wide as the badge's
MOST = 119                  # the glass
TEXT = "Things to bring:\ntent, torch, badge, spare batteries, waterproof coat and a good book\n\nTalks on Friday:\n" * 6


class Ctx:
    CENTER, MIDDLE, LEFT = "m", "mid", "l"

    def __init__(self):
        self.im = Image.new("RGB", (240 * K, 240 * K)); self.d = ImageDraw.Draw(self.im, "RGBA")
        self.font_size, self.text_align, self.line_width = 10, "m", 1
        self.path, self.at, self.c, self.boxes, self.more = [], (0, 0), (255,) * 4, [], []

    def _p(self, x, y): return ((x + 120) * K, (y + 120) * K)
    def _f(self): return ImageFont.truetype(FONT, round(self.font_size * K))
    def text_width(self, s): return self._f().getlength(s) / K
    def rgb(self, *c): return self.rgba(*c, 1)
    def rgba(self, *c): self.c = tuple(round(255 * v) for v in c); return self
    def begin_path(self): self.path, self.more = [], []; return self
    def close_path(self): return self
    def move_to(self, x, y): self.at = (x, y); self.path = [(x, y)]; return self
    def line_to(self, x, y): self.path.append((x, y)); return self
    def rectangle(self, x, y, w, h):
        if len(self.path) == 4: self.more.append(self.path)     # several in one path, as a QR code's rows are
        self.path = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]; return self
    def arc(self, x, y, r, a, b, _):
        self.path += [(x + r * math.cos(a + (b - a) * i / 90), y + r * math.sin(a + (b - a) * i / 90)) for i in range(91)]
        return self
    def fill(self):
        for path in self.more + [self.path] * (len(self.path) > 1):
            (x0, y0), (x1, y1) = self._p(*path[0]), self._p(*path[2])
            if len(path) == 4: self.d.rectangle((x0, y0, x1 - 1, y1 - 1), fill=self.c)
            else: self.d.polygon([self._p(*p) for p in path], fill=self.c)
        self.more = []
        if len(self.path) == 3:
            xs, ys = zip(*self.path); self.boxes.append([min(xs), min(ys), max(xs), max(ys), "an arrow"])
        self.path = []; return self
    def stroke(self): self.d.line([self._p(*p) for p in self.path], fill=self.c, width=round(self.line_width * K)); self.path = []; return self
    def clip(self): return self
    def save(self): return self
    def restore(self): return self
    def image(self, path, *a):
        w, h = PHOTO.size; m = min(w, h)
        self.im.paste(PHOTO.crop(((w - m) // 2, (h - m) // 2, (w + m) // 2, (h + m) // 2)).resize(self.im.size)); return self
    def text(self, s):
        w, h = self.text_width(s), self.font_size * .72
        x = self.at[0] - (w / 2 if self.text_align == "m" else 0)
        self.boxes.append([x, self.at[1] - h / 2, x + w, self.at[1] + h / 2, s])
        self.d.text(self._p(x, self.at[1]), s, font=self._f(), fill=self.c, anchor="lm"); return self


def check(name, c):
    out = []
    for i, (x0, y0, x1, y1, s) in enumerate(c.boxes):
        if max(math.hypot(x, y) for x in (x0, x1) for y in (y0, y1)) > MOST:
            out.append("%s: %r leaves the screen" % (name, s))
        if ".." in s and not s.endswith((".jpg", "ing..", "free..")):     # a long file name may be, but keeps its end
            out.append("%s: %r was shortened" % (name, s))
        for b in c.boxes[:i]:
            if x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1:
                out.append("%s: %r runs into %r" % (name, s, b[4]))
    return out


def screens(keyboard):
    t.SIZE.update({"/sdcard_5": 32 << 30, "/sdcard_6_1": 32 << 30})
    t.NAMES.clear()
    t.NAMES.update({"/sdcard_5": "MUSIC", "/sdcard_6_1": "BLUE"})
    t.HERE[:] = ["/sdcard_5", "/sdcard_6_1"]
    fs.find_app = lambda p: p if p.endswith("_app") else None
    fs.free_space = lambda p: 28 << 30
    fs._missed, fs.exists, fs.listdir = 0, lambda p: True, t.listdir
    a = app.FileExplorer()
    a.draw_overlays = lambda ctx: None
    a.inputs.keyboard = keyboard

    def shot(name):
        c = Ctx(); a.draw(c); return name, c
    yield shot("first-badge")
    fs._missed = None; yield shot("first-counting"); a._info(a._selected()); yield shot("badge-info"); a._close_menu(); fs._missed = 0
    a._goto(2); yield shot("first")
    a._folder_menu(); yield shot("first-menu"); a._close_menu()
    a._item_menu(); yield shot("card-menu"); a._close_menu()
    a._info(a._selected()); yield shot("card-info"); a._close_menu()
    a._load("/sdcard_6_1")
    names = [("DCIM", True, 0), ("my_app", True, 0), ("screenshots", True, 0), ("holiday-2026.jpg", False, 1843200),
             ("notes.txt", False, 2150), ("settings.json", False, 512)]
    a.entries = [(n, "/sdcard_6_1/DCIM/" + n, d, s) for n, d, s in names]
    for i in (0, 3, 5):
        a._goto(i); yield shot("folder-%d" % i)
    a.path = "/sdcard_6_1/DCIM"; yield shot("deeper"); a._goto(3)
    a._item_menu(); yield shot("file-menu")
    a.menu_cur = 5; yield shot("file-menu-end")
    a._confirm_delete(a._selected()); yield shot("delete")
    a.menu_cur = 1; yield shot("delete-yes"); a._close_menu()
    a._info(a._selected()); yield shot("file-info"); a._close_menu()
    a.clipboard = ("/a/notes.txt", "copy"); yield shot("copied")
    a._item_menu(); yield shot("paste-menu"); a._close_menu()
    a.clipboard = ("/a/notes.txt", "cut"); yield shot("cut"); a.clipboard = None
    a._goto(1); a._item_menu(); yield shot("app-menu"); a._close_menu()
    a._folder_menu(); yield shot("folder-menu"); a._close_menu()
    a._app_move_item("/apps/my_app")[1](); yield shot("which-card")
    a.menu_items[1][1](); yield shot("move-app")
    a._launcher_changed("my_app", "App moved", True); yield shot("restart"); a._close_menu()
    a.mode, a.job_title, a.job_name, a.job_unit = "job", "Copying", "holiday-2026.jpg", "bytes"
    a.job_done, a.job_total = 829440, 1843200; yield shot("copying")
    a.job_title, a.job_unit, a.job_done, a.job_total = "Deleting", "items", 112, 240; yield shot("deleting")
    a.mode, a.view_path, a.view_mode, a.view_text, a.view_lines, a.view_size = "view", "/x/notes.txt", "text", TEXT, None, 9000
    yield shot("view")
    a.view_pos = 12; yield shot("view-more")
    a.view_size = 0; yield shot("view-empty")
    fs.read_at = lambda p, pos, n: bytes((pos + i) * 37 & 255 for i in range(n))
    a.view_mode, a.view_path, a.view_size, a.view_pos = "hex", "/x/app.mpy", 99999, 65520
    a.hex = 4 if look.which() == 1 else app.HEX_BYTES
    a._hex_read(); yield shot("hex")
    a.mode, a.entries, a.path, a.cur, a.top = "browse", [], "/sdcard_6_1/new", 0, 0; yield shot("empty")
    a.clipboard = ("/a/notes.txt", "copy"); yield shot("empty-paste"); a.clipboard = None
    a.entries = [(n, "/sdcard_6_1/apps/" + n, True, 0) for n in ("camera", "clock", "gallery", "my_app", "snake")]
    a.path, a.apps_view = "", True; yield shot("apps")
    a._apps_menu(); yield shot("apps-menu")


def messages():
    """The longest messages, by themselves: they are meant to be over a page."""
    for i, text in enumerate(("Not enough room. It needs 128 MB, and 3.4 MB is free", "Rename folder: letters, digits, _",
                              "Can't read that folder", "Already on the card: my_long_app")):
        c = Ctx(); look.message(c, text, "BAD"); yield "message-%d" % i, c


if __name__ == "__main__":
    bad, count = [], 0
    for n, colours in enumerate(look.SETS):
        t.SET["app_colours"] = colours
        look.load()
        for keyboard in (False, True):
            for name, c in list(screens(keyboard)) + list(messages()):
                bad += check("%s %s%s" % (colours, name, " keyboard" if keyboard else ""), c)
                count += 1
                if OUT:
                    os.makedirs(OUT, exist_ok=True)
                    m = Image.new("L", c.im.size); ImageDraw.Draw(m).ellipse((0, 0, 479, 479), fill=255)
                    im = Image.new("RGB", c.im.size, (245, 245, 247)); im.paste(c.im, (0, 0), m)
                    im.save("%s/%d%d-%s.png" % (OUT, n, keyboard, name))
    print("\n".join(bad) or "ALL %d SCREENS FIT" % count)
    sys.exit(1 if bad else 0)
