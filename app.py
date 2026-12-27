"""File Explorer for the Tildagon badge: browse the badge's flash and any SD card, view
files, and copy, move, rename, delete and create folders and files.

Keys (the six edge buttons, or a USB keyboard's arrows, Enter and Escape):
  UP / DOWN     move through the list (hold to repeat); a typed letter jumps to a name
  OK            open a folder, or view a file
  CANCEL        up one folder; on the storage list, leave the app
  RIGHT         menu for the highlighted item (Paste here / Move here when something is
                copied or cut, Open or Run app, Move to SD / to badge for apps, Copy, Cut,
                Rename, Delete, Info); for an SD card, Name card
  LEFT          menu for this folder (New folder, New file, Refresh, Storage info)

License: MIT
"""
import sys
import time

import app

from app_components.dialog import TextDialog
from app_components.tokens import clear_background
from events.input import Buttons, BUTTON_TYPES, ButtonDownEvent
from system.eventbus import eventbus
from system.scheduler.events import RequestForegroundPushEvent, RequestStartAppEvent, RequestStopAppEvent

from . import fs, label, ui

try:
    from events.keyboard import KEYBOARD_BUTTONS
except ImportError:
    KEYBOARD_BUTTONS = {}

try:
    from system.scheduler import scheduler
except ImportError:
    scheduler = None

try:   # tells the launcher to look at /apps again, as the app store does after an install
    from system.launcher.events import InstallNotificationEvent
except ImportError:
    InstallNotificationEvent = None

# File Explorer's own folder, which it can't move (the badge gives __file__ without the "/")
MY_FOLDER = fs.parent("/" + globals().get("__file__", "apps/file_explorer/app.py").lstrip("/"))

ROWS = 5
ROW_H = 24
ROW_Y0 = -50
TOAST_MS = 2500
HOLD_MS = 400      # how long UP/DOWN is held before it repeats
REPEAT_MS = 70
AWAY_MS = 1500     # this long without an update: another app was in front
LOOK_MS = 500      # how often to look for a card that was mounted or removed
JOB_SLICE_MS = 40  # how long a copy/delete works per frame before drawing again
VIEW_LINES = 6
HEX_BYTES = 6      # bytes per hex line
TEXT_LIMIT = 4096  # how much of a text file is shown


class FileExplorer(app.App):
    def __init__(self):
        super().__init__()
        self.buttons = Buttons(self)
        self.keyboard = KEYBOARD_BUTTONS
        self.mode = "browse"      # browse | menu | job | view | info
        self.path = None          # None = the list of storages
        self.entries = []         # (name, full path, is_dir, size)
        self.cur = 0
        self.top = 0
        self.stores = None        # cached fs.storages(): the flash's statvfs is slow
        self.mounted = None       # fs.mounts() when that was read
        self.labels = {}          # storage path -> the card's name, if it has one
        self._look_ms = 0
        self._updated = time.ticks_ms()
        self.clipboard = None     # (path, "copy" | "cut")
        self.menu_title = ""
        self.menu_items = []      # (label, function)
        self.menu_cur = 0
        self.job = None
        self.job_label = ""
        self.job_done = 0
        self.job_total = 1
        self.job_then = None
        self.view_path = ""
        self.view_mode = "text"
        self.view_lines = []
        self.view_pos = 0
        self.view_size = 0
        self.info_lines = []
        self._held = 0
        self._scroll_ms = 0       # how long the highlighted row has been highlighted
        self._scroll_key = None
        self._toast = ""
        self._toast_ms = 0
        self._tdlg = None
        self._tdlg_done = None
        self.apps_view = False    # showing the launcher list of apps found on the SD card
        self._running = {}        # app folder -> the instance started from it
        eventbus.on(RequestStopAppEvent, self._app_stopped, self)
        self._load(None)
        self.note("Menus: RIGHT, LEFT")

    # --- small services ---

    def note(self, msg):
        self._toast, self._toast_ms = msg, TOAST_MS

    def _fail(self, e):
        self.note(str(e)[:40] or type(e).__name__)

    def ask_text(self, prompt, initial, on_done):
        """Firmware text entry: the badge's buttons pick letters, a USB keyboard types."""
        dlg = TextDialog(prompt, self, on_complete=self._text_done, on_cancel=self._text_close)
        dlg.text = initial
        self._tdlg, self._tdlg_done = dlg, on_done
        self.overlays.append(dlg)
        eventbus.on(ButtonDownEvent, self._text_extra_keys, self)

    def _text_close(self):
        if self._tdlg is not None:
            if self._tdlg in self.overlays:
                self.overlays.remove(self._tdlg)
            eventbus.remove(ButtonDownEvent, self._text_extra_keys, self)
            self._tdlg = None
        self.buttons.clear()

    def _text_done(self):
        text, done = (self._tdlg.text if self._tdlg else ""), self._tdlg_done
        self._text_close()
        if done:
            done(text)

    def _text_extra_keys(self, event):
        """Enter and Escape on a USB keyboard: the firmware dialog doesn't act on those."""
        dlg = self._tdlg
        if dlg is None or dlg._result is not None or "ENTER" not in self.keyboard:
            return
        if self.keyboard["ENTER"] in event.button and event.button.find_parent_in_group("Keyboard"):
            dlg._cleanup()
            dlg._result = dlg.text
            self._text_done()
        elif self.keyboard["ESCAPE"] in event.button and event.button.find_parent_in_group("Keyboard"):
            dlg._cleanup()
            dlg._result = False
            self._text_close()

    # --- browsing ---

    def _storages(self, refresh=False):
        """The storages. Read again when a card came or went, but without the flash then."""
        now = fs.mounts()
        if self.stores is None or refresh:
            self.stores = fs.storages()
        elif now != self.mounted:
            self.stores = fs.storages([s for s in self.stores if s[1] == "/"])
        else:
            return self.stores
        self.mounted = now
        self.labels = {}
        for _label, p, _total, _free in self.stores:
            dev = label.device(p, self._apps()) if p != "/" else None
            name = label.read(dev) if dev else ""
            if name:
                self.labels[p] = name
        return self.stores

    def _apps(self):
        return scheduler.apps if scheduler else ()

    def _look_for_cards(self):
        """Cards can come and go while this is open: the SD drivers mount them by themselves,
        and USB Drive takes them away for a while."""
        now = time.ticks_ms()
        away = time.ticks_diff(now, self._updated) > AWAY_MS
        self._updated = now
        if away:                  # a computer may have renamed or filled the cards meanwhile
            self.mounted = None
        if fs.mounts() == self.mounted:
            return
        e = self._selected()
        self._storages()
        if self.apps_view:
            self._load(None)
        elif self.path in (None, "/"):
            self._load(self.path, select=e[0] if e else None)
        elif not fs.exists(self.path):
            self._load(None)
            self.note("Card removed")

    def _load(self, path, select=None, refresh=False):
        """Show a folder (or the storage list for None). Returns False if it can't be read."""
        try:
            if path is None:
                entries = [(label, p, True, total) for label, p, total, _free in self._storages(refresh)]
            else:
                entries = [(n, fs.join(path, n), d, s) for n, d, s in fs.listdir(path)]
                if path == "/":      # the cards are beside the flash in the list, not in it
                    cards = [s[1] for s in self._storages()]
                    entries = [e for e in entries if e[1] not in cards]
        except OSError:
            self.note("Cannot read folder")
            return False
        self.path, self.entries, self.cur, self.top = path, entries, 0, 0
        self.apps_view = False
        if select:
            for i, e in enumerate(entries):
                if e[0] == select:
                    self._goto(i)
                    break
        return True

    def _goto(self, i):
        self.cur = i
        self.top = max(0, min(i - ROWS // 2, len(self.entries) - ROWS))

    def _move(self, d):
        n = len(self.entries)
        if not n:
            return
        self.cur = (self.cur + d) % n
        if self.cur < self.top:
            self.top = self.cur
        elif self.cur >= self.top + ROWS:
            self.top = self.cur - ROWS + 1

    def _jump(self, ch):
        n = len(self.entries)
        for k in range(1, n + 1):
            i = (self.cur + k) % n
            if self.entries[i][0].lower().startswith(ch):
                self._move(i - self.cur)
                return

    def _selected(self):
        return self.entries[self.cur] if self.entries else None

    def _load_apps(self):
        """Launcher list: every app folder on a non-flash storage (top level or in apps/)."""
        found = fs.find_apps([p for _label, p, _total, _free in self._storages() if p != "/"])
        if not found:
            self.note("No apps on SD card")
            return
        self.entries = [(n, f, True, 0) for n, f in found]
        self.path, self.cur, self.top, self.apps_view = "", 0, 0, True

    def _enter(self):
        e = self._selected()
        if e is None:
            return
        if self.apps_view:
            self._run_app(e[1])
        elif e[2]:
            self._load(e[1])
        else:
            self._open_file(e[1])

    def _up(self):
        if self.path is None:
            self.minimise()
        elif self.apps_view:
            self._load(None)
        elif self.path in fs.mounts():   # the top of a storage
            name = "Flash" if self.path == "/" else self.path[1:]
            self._load(None, select=name)
        else:
            self._load(fs.parent(self.path), select=fs.basename(self.path))

    def _reload(self, select=None):
        if self.apps_view:
            self._load(None)
        elif self.path is not None and not fs.exists(self.path):
            self._load(None)
        else:
            self._load(self.path, select=select, refresh=self.path is None)

    # --- menus ---

    def _open_menu(self, title, items):
        self.menu_title, self.menu_items, self.menu_cur, self.mode = title, items, 0, "menu"
        self.buttons.clear()

    def _close_menu(self):
        self.mode = "browse"
        self.buttons.clear()

    def _paste_item(self, folder):
        """The menu line that pastes the clipboard into folder, or None."""
        if not self.clipboard:
            return None
        verb = "Paste" if self.clipboard[1] == "copy" else "Move"
        return (verb + " here", lambda: self._after(lambda: self._paste(folder)))

    def _item_menu(self):
        e = self._selected()
        if e is None:
            paste = self._paste_item(self.path) if self.path else None
            if paste:   # an empty folder: pasting is the only thing to do
                self._open_menu(fs.basename(self.path), [paste])
            return
        name, full, is_dir, _size = e
        if self.path is None:   # a storage: paste goes into its top folder
            paste = self._paste_item(full)
            self._open_menu(name, ([paste] if paste else []) + [
                ("Open", lambda: self._after(self._enter))] + ([
                ("Name card", lambda: self._after(lambda: self._name_card(full)))] if full != "/" else []) + [
                ("Info", lambda: self._info(e))])
            return
        paste = self._paste_item(self.path)
        folder = fs.find_app(full)
        first = ("Run app", lambda: self._after(lambda: self._run_app(folder))) if folder else \
                ("Open", lambda: self._after(self._enter))   # OK still opens an app's folder
        move = self._app_move_item(folder) if folder else None
        self._open_menu(name, ([paste] if paste else []) + [first] + ([move] if move else []) + [
            ("Copy", lambda: self._clip(full, "copy")),
            ("Cut", lambda: self._clip(full, "cut")),
            ("Rename", lambda: self._after(lambda: self._rename(e))),
            ("Delete", lambda: self._confirm_delete(e)),
            ("Info", lambda: self._info(e)),
        ])

    def _apps_menu(self):
        """RIGHT in the SD apps list."""
        e = self._selected()
        if e is None:
            return
        move = self._app_move_item(e[1])
        self._open_menu(e[0], [("Run app", lambda: self._after(lambda: self._run_app(e[1])))]
                        + ([move] if move else []) + [("Info", lambda: self._info(e))])

    def _folder_menu(self):
        if self.path is None:
            self._open_menu("Storage", [("SD apps", lambda: self._after(self._load_apps)),
                                        ("Refresh", lambda: self._after(lambda: self._reload()))])
            return
        items = [("New folder", lambda: self._after(self._new_folder)),
                  ("New file", lambda: self._after(self._new_file)),
                  ("Refresh", lambda: self._after(lambda: self._reload())),
                  ("Storage info", self._storage_info)]
        self._open_menu(fs.basename(self.path), items)

    def _after(self, fn):
        """Close the menu, then do fn (which may open another mode)."""
        self._close_menu()
        fn()

    def _clip(self, full, mode):
        self.clipboard = (full, mode)
        self._close_menu()
        self.note(("Copied " if mode == "copy" else "Cut ") + fs.basename(full))

    # --- running apps from any storage (SD card, hexpansion drive) ---

    def _app_stopped(self, event):
        for folder in [f for f, a in self._running.items() if a is event.app]:
            del self._running[folder]

    def _run_app(self, folder):
        """Import the app in folder (it needs an app.py exporting __app_export__) and start it,
        the way the launcher does for apps in /apps. Running it again brings it to the front."""
        running = self._running.get(folder)
        if running is not None:
            eventbus.emit(RequestForegroundPushEvent(running))
            return
        try:
            where, name = fs.app_module(folder)
            if where not in sys.path:
                sys.path.append(where)   # kept: the app may import its own modules later
            loaded = sys.modules.get(name)
            path = getattr(loaded, "__file__", None)
            if path is not None and not path.startswith(folder):
                raise fs.FSError("Name clash: " + name)
            module = __import__(name + ".app", None, None, ("__app_export__",))
            instance = module.__app_export__()
        except Exception as e:   # bad folder name, import or syntax error, no export
            sys.print_exception(e)
            self._fail(e)
            return
        self._running[folder] = instance
        eventbus.emit(RequestStartAppEvent(instance, foreground=True))

    # --- moving apps between the badge (/apps) and the SD card ---

    def _app_move_item(self, folder):
        """The menu item that moves the app in folder to the SD card or onto the badge."""
        if folder == MY_FOLDER:
            return None
        sd = [p for _label, p, _total, _free in self._storages() if p != "/"]
        target = fs.app_move_target(folder, sd[0] if sd else None)
        if target is None:
            return None
        label, dst = target
        return (label, lambda: self._confirm_app_move(folder, dst, label))

    def _confirm_app_move(self, folder, dst, label):
        yes = "Yes, to SD" if label == "Move to SD" else "Yes, to badge"
        self._open_menu("Move %s?" % fs.basename(folder), [
            ("No", self._close_menu),
            (yes, lambda: self._after(lambda: self._move_app(folder, dst)))])

    def _move_app(self, folder, dst):
        name = fs.basename(folder)
        to_sd = fs.mount_of(dst) != "/"
        try:
            if fs.exists(dst):
                raise fs.FSError(("Already on SD: " if to_sd else "Already installed: ") + name)
            if not to_sd:
                fs.app_module(folder)   # the launcher imports it as apps.<name>
            if not fs.exists(fs.parent(dst)):
                fs.mkdir(fs.parent(dst))
        except fs.FSError as err:
            self._fail(err)
            return
        self._running.pop(folder, None)   # a copy run from the SD card keeps running

        def then():
            if self.clipboard and (self.clipboard[0] + "/").startswith(folder + "/"):
                self.clipboard = None
            if self.apps_view:
                self._load(None)
                self._load_apps()
            else:
                self._reload(select=name)
            self._launcher_changed(name, removed=to_sd)
        self._start_job(fs.move(folder, dst), "Moving " + name, then)

    def _launcher_changed(self, name, removed):
        """After an app is added to or removed from /apps: refresh the launcher's list. An
        app taken away may still be loaded, so offer a reset, as the app store does."""
        if InstallNotificationEvent is not None:
            eventbus.emit(InstallNotificationEvent())
        if removed or InstallNotificationEvent is None:
            self._open_menu("Reset badge now?", [
                ("Later", lambda: self._after(lambda: self.note("Reset later to finish"))),
                ("Reset now", self._reset_badge)])
        else:
            self.note(name + " is in the launcher")

    def _reset_badge(self):
        import machine
        machine.reset()

    # --- actions ---

    def _rename(self, e):
        def done(text):
            try:
                self._reload(select=fs.basename(fs.rename(e[1], text)))
            except fs.FSError as err:
                self._fail(err)
        self.ask_text("Rename", e[0], done)

    def _name_card(self, path):
        def done(text):
            try:
                name = label.rename(path, text, self._apps())
            except (OSError, ValueError) as err:
                self._fail(err)
                return
            self.mounted = None
            self._storages()
            self._load(None, select=path[1:])
            self.note("Named " + name if name else "Name removed")
        self.ask_text("Card name", self.labels.get(path, ""), done)

    def _new_folder(self):
        def done(text):
            try:
                name = fs.check_name(text)
                fs.mkdir(fs.join(self.path, name))
                self._reload(select=name)
            except fs.FSError as err:
                self._fail(err)
        self.ask_text("New folder", "", done)

    def _new_file(self):
        def done(text):
            try:
                name = fs.check_name(text)
                fs.mkfile(fs.join(self.path, name))
                self._reload(select=name)
                self.note("Created " + name)
            except fs.FSError as err:
                self._fail(err)
        self.ask_text("New file", "", done)

    def _confirm_delete(self, e):
        self._open_menu("Delete %s?" % e[0], [("No", self._close_menu),
                                              ("Yes, delete", lambda: self._after(lambda: self._delete(e)))])

    def _delete(self, e):
        app_removed = e[2] and fs.is_installed_app(e[1]) and fs.find_app(e[1]) is not None

        def then():
            if self.clipboard and self.clipboard[0] == e[1]:
                self.clipboard = None
            self._reload()
            self.note("Deleted " + e[0])
            if app_removed:
                self._launcher_changed(e[0], removed=True)
        self._start_job(fs.delete(e[1]), "Deleting " + e[0], then)

    def _paste(self, folder):
        if not self.clipboard:
            self.note("Nothing to paste")
            return
        src, mode = self.clipboard
        if not fs.exists(src):
            self.clipboard = None
            self.note("Item no longer exists")
            return
        if mode == "cut" and fs.parent(src) == folder:
            self.note("Already in this folder")
            return
        try:
            dst = fs.unique(fs.join(folder, fs.basename(src)))
        except fs.FSError as err:
            self._fail(err)
            return
        name = fs.basename(dst)

        def then():
            if mode == "cut":
                self.clipboard = None
            self._reload(select=name)
            self.note(("Copied " if mode == "copy" else "Moved ") + name)
        gen = fs.copy(src, dst) if mode == "copy" else fs.move(src, dst)
        self._start_job(gen, ("Copying " if mode == "copy" else "Moving ") + name, then)

    def _info(self, e):
        name, full, is_dir, size = e
        lines = [name, full]
        try:
            if self.path is None:
                free = [s for s in self.stores if s[1] == full][0][3]
                if full in self.labels:
                    lines.insert(1, self.labels[full])
                lines += ["Size " + fs.human(size), "Free " + fs.human(free)]
            elif is_dir:
                lines.append("%d items" % len(fs.listdir(full)))
            else:
                lines.append(fs.human(size))
        except OSError:
            pass
        self._show_info(lines)

    def _storage_info(self):
        try:
            v = fs.free_space(self.path)
            mount = fs.mount_of(self.path)
            total = [s for s in self._storages() if s[1] == mount][0][2]
            self._show_info([("Flash" if mount == "/" else mount[1:]), "Size " + fs.human(total), "Free " + fs.human(v)])
        except (OSError, IndexError):
            self._close_menu()
            self.note("No storage info")

    def _show_info(self, lines):
        self.info_lines, self.mode = lines, "info"
        self.buttons.clear()

    # --- jobs (copy, move, delete) ---

    def _start_job(self, gen, label, then):
        self.job, self.job_label, self.job_then = gen, label, then
        self.job_done, self.job_total, self.mode = 0, 1, "job"
        self.buttons.clear()

    def _end_job(self, ok):
        self.job = None
        self.mode = "browse"
        self.buttons.clear()
        if ok and self.job_then:
            self.job_then()
        else:
            self._reload()

    def _run_job(self):
        t = time.ticks_ms()
        try:
            while time.ticks_diff(time.ticks_ms(), t) < JOB_SLICE_MS:
                self.job_done, self.job_total = next(self.job)
        except StopIteration:
            self._end_job(True)
        except Exception as e:   # FSError, or the card going away
            self._end_job(False)
            self._fail(e)

    # --- viewing ---

    def _open_file(self, path):
        try:
            is_text, text = fs.sniff(path, TEXT_LIMIT)
            self.view_size = fs.size_of(path)
        except OSError:
            self.note("Cannot read file")
            return
        self.view_path, self.view_pos = path, 0
        if is_text:
            self.view_mode, self.view_lines = "text", fs.wrap(text, 24)
        else:
            self.view_mode, self.view_lines = "hex", []
            self._hex_read()
        self.mode = "view"
        self.buttons.clear()

    def _hex_read(self):
        try:
            data = fs.read_at(self.view_path, self.view_pos, HEX_BYTES * VIEW_LINES)
        except OSError:
            data = b""
        self.view_lines = ["%04X: %s" % (self.view_pos + i * HEX_BYTES,
                                         " ".join("%02X" % c for c in data[i * HEX_BYTES:(i + 1) * HEX_BYTES]))
                           for i in range((len(data) + HEX_BYTES - 1) // HEX_BYTES)]

    def _view_scroll(self, lines):
        if self.view_mode == "text":
            top = max(0, len(self.view_lines) - VIEW_LINES)
            self.view_pos = max(0, min(top, self.view_pos + lines))
        else:
            last = max(0, self.view_size - 1) // HEX_BYTES * HEX_BYTES
            self.view_pos = max(0, min(last, self.view_pos + lines * HEX_BYTES))
            self._hex_read()

    # --- input ---

    def _repeat(self, b, delta):
        """-1 / +1 when UP / DOWN is pressed, or repeats while held; otherwise 0."""
        for name, step in (("UP", -1), ("DOWN", 1)):
            t = BUTTON_TYPES[name]
            if b.pressed(t):
                self._held = 0
                return step
            if b.get(t):
                self._held += delta
                if self._held >= HOLD_MS:
                    self._held -= REPEAT_MS
                    return step
                return 0
        self._held = 0
        return 0

    def update(self, delta):
        if self._toast_ms > 0:
            self._toast_ms -= delta
        key = (self.path, self.cur, self.apps_view, len(self.entries))
        if key != self._scroll_key:   # a new row is highlighted: start its scroll again
            self._scroll_key, self._scroll_ms = key, 0
        else:
            self._scroll_ms += delta
        if self._tdlg is not None:   # the dialog owns the buttons
            return
        self._look_ms += delta
        if self._look_ms >= LOOK_MS and self.mode == "browse":
            self._look_ms = 0
            self._look_for_cards()
        b = self.buttons
        cancel = b.pressed(BUTTON_TYPES["CANCEL"])
        if self.mode == "job":
            if cancel:
                self.job.close()
                self._end_job(False)
                self.note("Stopped")
            else:
                self._run_job()
        elif self.mode == "menu":
            step = self._repeat(b, delta)
            if cancel:
                self._close_menu()
            elif step:
                self.menu_cur = (self.menu_cur + step) % len(self.menu_items)
            elif b.pressed(BUTTON_TYPES["CONFIRM"]):
                self.menu_items[self.menu_cur][1]()
        elif self.mode == "info":
            if cancel or b.pressed(BUTTON_TYPES["CONFIRM"]):
                self._close_menu()
        elif self.mode == "view":
            step = self._repeat(b, delta)
            if cancel:
                self._close_menu()
            elif step:
                self._view_scroll(step)
            elif b.pressed(BUTTON_TYPES["RIGHT"]):
                self._view_scroll(VIEW_LINES)
            elif b.pressed(BUTTON_TYPES["LEFT"]):
                self._view_scroll(-VIEW_LINES)
        else:
            step = self._repeat(b, delta)
            if cancel:
                self._up()
            elif step:
                self._move(step)
            elif b.pressed(BUTTON_TYPES["CONFIRM"]):
                self._enter()
            elif self.apps_view and b.pressed(BUTTON_TYPES["RIGHT"]):
                self._apps_menu()
            elif self.apps_view and b.pressed(BUTTON_TYPES["LEFT"]):
                pass   # no folder menu in the launcher list
            elif b.pressed(BUTTON_TYPES["RIGHT"]):
                self._item_menu()
            elif b.pressed(BUTTON_TYPES["LEFT"]):
                self._folder_menu()
            else:
                for ch in "abcdefghijklmnopqrstuvwxyz":
                    key = self.keyboard.get(ch.upper())
                    if key is not None and b.pressed(key):
                        self._jump(ch)
                        break

    # --- drawing ---

    def draw(self, ctx):
        ctx.save()
        clear_background(ctx)
        if self.mode == "job":
            self._draw_job(ctx)
        elif self.mode == "view":
            self._draw_view(ctx)
        else:
            self._draw_browse(ctx)
            if self.mode == "menu":
                self._draw_menu(ctx)
            elif self.mode == "info":
                self._draw_info(ctx)
        if self._toast_ms > 0:
            ui.toast(ctx, self._toast)
        ctx.restore()
        self.draw_overlays(ctx)

    def _draw_browse(self, ctx):
        title = "Storage" if self.path is None else "SD apps" if self.apps_view else self.path
        ui.text(ctx, title, 0, -92, ui.ACCENT, ui.tiny_font_size, tail=14)
        if not self.entries:
            ui.text(ctx, "Empty folder", 0, -2, ui.MUTED)
        for r in range(ROWS):
            i = self.top + r
            if i >= len(self.entries):
                break
            name, full, is_dir, _size = self.entries[i]
            y = ROW_Y0 + r * ROW_H
            if i == self.cur:
                ctx.rgb(*ui.DIM).rectangle(-96, y - 11, 192, 22).fill()
            if self.path is None:
                (ui.chip if full == "/" else ui.card)(ctx, -84, y, 6)
            elif is_dir:
                ui.folder(ctx, -84, y, 6)
            else:
                ui.file(ctx, -84, y, 6)
            colour = ui.FOLDER if is_dir else ui.TEXT
            row = name + ("/" if is_dir and self.path is not None else "")
            if self.path is None and full in self.labels:
                row += "  " + self.labels[full]
            if i == self.cur and self.mode == "browse":   # the whole name, scrolling if long
                ui.marquee(ctx, row, -68, y, self._scroll_ms, colour)
            else:
                ui.text(ctx, row, -68, y, colour, align="l", tail=0 if is_dir else 7)
        self._draw_footer(ctx)

    def _draw_footer(self, ctx):
        e = self._selected()
        if e is None:
            return
        name, full, is_dir, size = e
        if self.path is None:
            free = [s[3] for s in self.stores if s[1] == full]
            detail = "%s free of %s" % (fs.human(free[0]) if free else "?", fs.human(size))
        elif self.apps_view:
            detail = fs.parent(full)
        else:
            detail = "folder" if is_dir else fs.human(size)
        ui.text(ctx, detail, 0, 70, ui.MUTED, ui.tiny_font_size)
        count = "%d/%d" % (self.cur + 1, len(self.entries))
        if self.clipboard:
            count += "  " + ("Copy: " if self.clipboard[1] == "copy" else "Cut: ") + fs.basename(self.clipboard[0])
        ui.text(ctx, count, 0, 88, ui.WARN if self.clipboard else ui.MUTED, ui.tiny_font_size)

    def _panel(self, ctx):
        ctx.rgba(0, 0, 0, 0.93).rectangle(-82, -68, 164, 158).fill()

    def _draw_menu(self, ctx):
        self._panel(ctx)
        ui.text(ctx, self.menu_title, 0, -57, ui.ACCENT, ui.tiny_font_size, tail=6)
        step = 22 if len(self.menu_items) <= 6 else 19   # 7 items still fit the panel
        for i, (label, _fn) in enumerate(self.menu_items):
            y = -34 + i * step
            if i == self.menu_cur:
                ctx.rgb(*ui.DIM).rectangle(-70, y - step // 2 + 1, 140, step - 2).fill()
            ui.text(ctx, label, 0, y, ui.TEXT if i == self.menu_cur else ui.MUTED, ui.tiny_font_size)

    def _draw_info(self, ctx):
        self._panel(ctx)
        for i, line in enumerate(self.info_lines[:6]):
            ui.text(ctx, line, 0, -52 + i * 22, ui.TEXT if i == 0 else ui.MUTED, ui.tiny_font_size, tail=8)

    def _draw_job(self, ctx):
        frac = self.job_done / self.job_total
        ui.ring(ctx, frac, ui.ACCENT)
        ctx.font_size = ui.tiny_font_size   # keep inside the progress ring
        ui.text(ctx, ui.fit(ctx, self.job_label, 170, 8), 0, -34, ui.TEXT, ui.tiny_font_size)
        ui.text(ctx, "%d%%" % int(frac * 100), 0, 0, ui.ACCENT, ui.label_font_size)
        ui.bar(ctx, -70, 20, 140, 8, frac, ui.ACCENT)
        ui.text(ctx, "Cancel to stop", 0, 46, ui.MUTED, ui.tiny_font_size)

    def _draw_view(self, ctx):
        ui.text(ctx, fs.basename(self.view_path), 0, -92, ui.ACCENT, ui.tiny_font_size, tail=7)
        if self.view_mode == "text":
            shown = self.view_lines[self.view_pos:self.view_pos + VIEW_LINES]
            more = len(self.view_lines)
            foot = "line %d of %d" % (self.view_pos + 1, more) if more else "empty file"
            if self.view_size > TEXT_LIMIT:
                foot += "  (first 4 KB)"
        else:
            shown = self.view_lines
            foot = "%s  offset %X" % (fs.human(self.view_size), self.view_pos)
        for i, line in enumerate(shown):
            ui.text(ctx, line, 0, -62 + i * 20, ui.TEXT, ui.tiny_font_size)
        ui.text(ctx, foot, 0, 70, ui.MUTED, ui.tiny_font_size)


__app_export__ = FileExplorer
