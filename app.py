"""File Explorer for the Tildagon badge: browse the badge and any SD card, view
files, and copy, move, rename, delete and create folders and files.

Keys (the six edge buttons, the joystick, or a keyboard's arrows, Enter and Esc):
  A / D     move through the list (hold to repeat); a typed letter jumps to a name
  C         open a folder, or view a file
  F         up one folder; on the first page, leave the app
  B         menu for the picked item (Paste here / Move here when something is copied or
            cut, Open or Run app, Move to card / to badge for apps, Copy, Cut, Rename,
            Delete, Info); for an SD card, Name card
  E         menu for this folder (New folder, New file, Refresh, Storage info); on the
            first page, Apps on cards, Refresh and Colours

Inside, a storage is its path; on the screen it is "Badge" or the card's name.

License: MIT
"""
import sys
import time

import app

from app_components.dialog import TextDialog
from events.input import ButtonDownEvent
from system.eventbus import eventbus
from system.scheduler.events import RequestForegroundPushEvent, RequestStartAppEvent, RequestStopAppEvent

from . import fs, inputs, label, look, sdcards, ui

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

ROWS = 4
ROW_Y = (-60, -32, -4, 24)
MENU_Y = (-61, -33, -5, 23, 51)
VIEW_Y = -66
NOTE_MS = 2500
AWAY_MS = 1500     # this long without an update: another app was in front
QUIET_MS = 600     # no buttons for this long: time to count the badge's free space
LOOK_MS = 500      # how often to look for a card that was mounted or removed
JOB_SLICE_MS = 40  # how long a copy/delete works per frame before drawing again
VIEW_LINES = 6
HEX_BYTES = 6      # bytes per hex line; high contrast, with its larger text, has 4
TEXT_LIMIT = 4096  # how much of a text file is shown


class FileExplorer(app.App):
    def __init__(self):
        super().__init__()
        look.load()
        self.inputs = inputs.Inputs(self)
        self.keyboard = KEYBOARD_BUTTONS
        self.mode = "browse"      # browse | menu | job | view | info
        self.path = None          # None = the list of storages
        self.entries = []         # (name, full path, is_dir, size)
        self.cur = 0
        self.top = 0
        self.stores = None        # cached fs.storages(): the flash's statvfs is slow
        self.mounted = None       # fs.mounts() when that was read
        self.labels = {}          # storage path -> the card's name, if it has one
        self.titles = {}          # storage path -> what to call it: "Badge", "PHOTOS (6_1)"
        self._counting = None     # fs.count(), while it is at work
        self._quiet_ms = 0
        self._look_ms = 0
        self._updated = time.ticks_ms()
        self.clipboard = None     # (path, "copy" | "cut")
        self.menu_title = ""
        self.menu_items = []      # (label, function)
        self.menu_cur = 0
        self.menu_about = None    # (name, what to know) above the choices, when it asks something
        self.job = None
        self.job_title = self.job_name = ""
        self.job_unit = None      # "bytes" or "items", if it can be counted
        self.job_done = 0
        self.job_total = 1
        self.job_then = None
        self.view_path = ""
        self.view_mode = "text"
        self.view_text = ""
        self.view_lines = []      # None: still to be wrapped, which needs ctx
        self.view_pos = 0
        self.view_size = 0
        self.info_title, self.info_rows = "", []
        self.info_path = None     # the storage it is about
        self._scroll_ms = 0       # how long the highlighted row has been highlighted
        self._scroll_key = None
        self._note, self._note_colour, self._note_ms = "", "TEXT", 0
        self._tdlg = None
        self._tdlg_done = None
        self.apps_view = False    # showing the launcher list of apps found on the SD card
        self._running = {}        # app folder -> the instance started from it
        eventbus.on(RequestStopAppEvent, self._app_stopped, self)
        eventbus.on_async(RequestForegroundPushEvent, self._front, self)
        self._load(None)

    async def _front(self, _event):
        look.load()               # another app may have changed the colours

    # --- small services ---

    def note(self, msg, colour="TEXT"):
        self._note, self._note_colour, self._note_ms = msg, colour, NOTE_MS

    def _fail(self, e):
        self.note(str(e)[:60] or type(e).__name__, "BAD")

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
        self.inputs.flush()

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
        self.labels, self.titles = {}, {"/": "Badge"}
        for _label, p, _total, _free in self.stores:
            if p.startswith(label.SD_PREFIX):
                card = sdcards.Card(p)
                self.titles[p] = card.title
                if card.name:
                    self.labels[p] = card.name
            elif p != "/":
                self.titles[p] = p[1:]
        return self.stores

    def _place(self, path):
        """A folder's path with its storage's name: "PHOTOS (6_1)/DCIM"."""
        mount = fs.mount_of(path)
        rest = path[len(mount):].strip("/")
        return self.titles.get(mount, mount[1:]) + ("/" + rest if rest else "")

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
            self._load(self.path, select=e[1] if e else None)
        elif not fs.exists(self.path):
            self._load(None)
            self.note("The card has gone", "WARN")

    def _load(self, path, select=None, refresh=False):
        """Show a folder (or the storage list for None). Returns False if it can't be read."""
        try:
            if path is None:
                entries = [(self.titles[p], p, True, total) for _label, p, total, _free in self._storages(refresh)]
            else:
                entries = [(n, fs.join(path, n), d, s) for n, d, s in fs.listdir(path)]
                if path == "/":      # the cards are beside the flash in the list, not in it
                    cards = [s[1] for s in self._storages()]
                    entries = [e for e in entries if e[1] not in cards]
        except OSError:
            self.note("Can't read that folder", "BAD")
            return False
        self.path, self.entries, self.cur, self.top = path, entries, 0, 0
        self.apps_view = False
        if select:
            for i, e in enumerate(entries):
                if select in (e[0], e[1]):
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
            self.note("No apps on a card")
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
            self._load(None, select=self.path)
        else:
            self._load(fs.parent(self.path), select=fs.basename(self.path))

    def _free(self, path):
        """What is free, in words. The badge's own has to be counted first."""
        if path == "/" and fs.missed() is None:
            return None
        for _label, p, _total, free in self.stores:
            if p == path:
                return fs.human(max(0, free + (fs.missed() if p == "/" else 0)))
        return "?"

    def _count_free(self):
        """A little of the counting, while the badge's free space is on the screen."""
        if self.mode == "info":
            wanted = self.info_path == "/"
        else:
            e = self._selected()
            wanted = self.mode == "browse" and self.path is None and e and e[1] == "/"
        if not wanted or fs.missed() is not None:
            return
        if self._counting is None:
            self._counting = fs.count()
        try:
            next(self._counting)
        except (StopIteration, OSError):
            self._counting = None
            if self.mode == "info" and fs.missed() is not None:
                self._storage_info("/")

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
        self.menu_about, self._scroll_ms = None, 0
        self.inputs.flush()

    def _ask(self, title, name, about, items):
        """A question: the first answer changes nothing."""
        self._open_menu(title, items)
        self.menu_about = (name, about)

    def _close_menu(self):
        self.mode = "browse"
        self.inputs.flush()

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
                self._open_menu(self._place(self.path), [paste])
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
        """B in the list of apps on cards."""
        e = self._selected()
        if e is None:
            return
        move = self._app_move_item(e[1])
        self._open_menu(e[0], [("Run app", lambda: self._after(lambda: self._run_app(e[1])))]
                        + ([move] if move else []) + [("Info", lambda: self._info(e))])

    def _folder_menu(self):
        if self.path is None:
            self._open_menu("File Explorer", [
                ("Apps on cards", lambda: self._after(self._load_apps)),
                ("Refresh", lambda: self._after(lambda: self._reload())),
                ("Colours: " + look.NAMES[look.which()], self._colours)])
            return
        items = [("New folder", lambda: self._after(self._new_folder)),
                  ("New file", lambda: self._after(self._new_file)),
                  ("Refresh", lambda: self._after(lambda: self._reload())),
                  ("Storage info", self._storage_info)]
        self._open_menu(self._place(self.path), items)

    def _colours(self):
        look.change()
        self._folder_menu()
        self.menu_cur = 2

    def _after(self, fn):
        """Close the menu, then do fn, which may open another page."""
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
        """The menu item that moves the app in folder to an SD card or onto the badge."""
        if folder == MY_FOLDER:
            return None
        cards = [p for _label, p, _total, _free in self._storages() if p != "/"]
        found = [fs.app_move_target(folder, card) for card in cards or [None]]
        if found[0] is None:
            return None
        text, dst = found[0]
        if len(cards) < 2 or fs.mount_of(folder) != "/":
            return (text, lambda: self._confirm_app_move(folder, dst))
        return (text, lambda: self._open_menu("Select card", [
            (self.titles[fs.mount_of(d)], lambda d=d: self._confirm_app_move(folder, d)) for _text, d in found]))

    def _confirm_app_move(self, folder, dst):
        self._ask("Move app", fs.basename(folder), "To " + self._place(fs.mount_of(dst)), [
            ("Cancel", self._close_menu),
            ("Move", lambda: self._after(lambda: self._move_app(folder, dst)))])

    def _move_app(self, folder, dst):
        name = fs.basename(folder)
        to_sd = fs.mount_of(dst) != "/"
        try:
            if fs.exists(dst):
                raise fs.FSError(("Already on the card: " if to_sd else "Already on the badge: ") + name)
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
            self._launcher_changed(name, "App moved", removed=to_sd)
        self._start_job(fs.move(folder, dst), "Moving", name, then)

    def _launcher_changed(self, name, what, removed):
        """After an app is added to or removed from /apps: refresh the launcher's list. An
        app taken away may still be loaded, so offer a restart, as the app store does."""
        if InstallNotificationEvent is not None:
            eventbus.emit(InstallNotificationEvent())
        if removed or InstallNotificationEvent is None:
            self._ask(what, name, "Restart the badge to finish", [
                ("Later", self._close_menu),
                ("Restart", self._reset_badge)])
        else:
            self.note(name + " is in the badge's menu", "OK")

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
            self._load(None, select=path)
            self.note("Named " + name if name else "Name removed", "OK")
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
                self.note("Made " + name, "OK")
            except fs.FSError as err:
                self._fail(err)
        self.ask_text("New file", "", done)

    def _confirm_delete(self, e):
        self._ask("Delete folder" if e[2] else "Delete file", e[0], "This can't be undone", [
            ("Keep", self._close_menu),
            ("Delete", lambda: self._after(lambda: self._delete(e)))])

    def _delete(self, e):
        app_removed = e[2] and fs.is_installed_app(e[1]) and fs.find_app(e[1]) is not None

        def then():
            if self.clipboard and self.clipboard[0] == e[1]:
                self.clipboard = None
            self._reload()
            self.note("Deleted " + e[0], "OK")
            if app_removed:
                self._launcher_changed(e[0], "App deleted", removed=True)
        self._start_job(fs.delete(e[1]), "Deleting", e[0], then, "items")

    def _paste(self, folder):
        if not self.clipboard:
            self.note("Nothing to paste")
            return
        src, mode = self.clipboard
        if not fs.exists(src):
            self.clipboard = None
            self.note(fs.basename(src) + " has gone", "WARN")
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
            self.note(("Copied " if mode == "copy" else "Moved ") + name, "OK")
        gen = fs.copy(src, dst) if mode == "copy" else fs.move(src, dst)
        self._start_job(gen, "Copying" if mode == "copy" else "Moving", name, then, "bytes" if mode == "copy" else None)

    def _info(self, e):
        name, full, is_dir, size = e
        if self.path is None:
            self._storage_info(full)
            return
        rows = []
        try:
            rows.append(("Items", str(len(fs.listdir(full)))) if is_dir else ("Size", fs.human(size)))
        except OSError:
            pass
        mount, folder = fs.mount_of(full), fs.parent(full)
        rows += [("On", self.titles.get(mount, mount[1:])), ("Folder", folder[len(mount):].strip("/") or "Top")]
        self._show_info(name, rows)

    def _storage_info(self, path=None):
        mount = fs.mount_of(path or self.path)
        for _label, p, total, _free in self._storages(path is None):
            if p == mount:
                self._show_info(self.titles[p], [("Size", fs.human(total)), ("Free", self._free(p) or "Counting.."), ("Path", p)])
                self.info_path = p
                return
        self._close_menu()
        self.note("The card has gone", "WARN")

    def _show_info(self, title, rows):
        self.info_title, self.info_rows, self.info_path, self.mode = title, rows, None, "info"
        self.inputs.flush()

    # --- jobs (copy, move, delete) ---

    def _start_job(self, gen, title, name, then, unit=None):
        self.job, self.job_title, self.job_name, self.job_then, self.job_unit = gen, title, name, then, unit
        self.job_done, self.job_total, self.mode = 0, 1, "job"
        self.inputs.flush()

    def _end_job(self, ok):
        self.job = self._counting = self.stores = None     # what is free has changed
        fs.recount()
        self.mode = "browse"
        self.inputs.flush()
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
            self.note("Can't read that file", "BAD")
            return
        self.view_path, self.view_pos = path, 0
        if is_text:
            self.view_mode, self.view_text, self.view_lines = "text", text, None
        else:
            self.view_mode, self.view_lines = "hex", []
            self.hex = 4 if look.which() == 1 else HEX_BYTES
            self._hex_read()
        self.mode = "view"
        self.inputs.flush()

    def _hex_read(self):
        try:
            data = fs.read_at(self.view_path, self.view_pos, self.hex * VIEW_LINES)
        except OSError:
            data = b""
        self.view_lines = ["%04X: %s" % (self.view_pos + i * self.hex,
                                         " ".join("%02X" % c for c in data[i * self.hex:(i + 1) * self.hex]))
                           for i in range((len(data) + self.hex - 1) // self.hex)]

    def _view_scroll(self, lines):
        if self.view_mode == "text":
            top = max(0, len(self.view_lines or ()) - VIEW_LINES)
            self.view_pos = max(0, min(top, self.view_pos + lines))
        else:
            last = max(0, self.view_size - 1) // self.hex * self.hex
            self.view_pos = max(0, min(last, self.view_pos + lines * self.hex))
            self._hex_read()

    def _wrap(self, ctx, text, wide):
        """text as lines no wider than that, in the font that is set."""
        out = []
        for raw in text.replace("\r", "").replace("\t", "    ").split("\n"):
            while True:
                w = ctx.text_width(raw)
                if w <= wide:
                    break
                n = max(1, min(len(raw) - 1, int(len(raw) * wide / w) + 3))
                while n > 1 and ctx.text_width(raw[:n]) > wide:
                    n -= 1
                cut = raw.rfind(" ", 0, n + 1)
                if cut > n // 2:
                    out.append(raw[:cut])
                    raw = raw[cut + 1:]
                else:
                    out.append(raw[:n])
                    raw = raw[n:]
            out.append(raw)
        return out

    # --- input ---

    def update(self, delta):
        keys = self.inputs.keys(delta)
        if self._note_ms > 0:
            self._note_ms -= delta
        key = (self.path, self.cur, self.apps_view, len(self.entries), self.mode, self.menu_cur)
        if key != self._scroll_key:   # a new row is picked: start its scroll again
            self._scroll_key, self._scroll_ms = key, 0
        else:
            self._scroll_ms += delta
        if self._tdlg is not None:   # the dialog has the buttons
            self.inputs.flush()
            return
        self._look_ms += delta
        if self._look_ms >= LOOK_MS and self.mode == "browse":
            self._look_ms = 0
            self._look_for_cards()
        if self.mode == "job":
            if "CANCEL" in keys:
                self.job.close()
                self._end_job(False)
                self.note("Stopped")
            else:
                self._run_job()
            return
        self._quiet_ms = 0 if keys else self._quiet_ms + delta
        if self._quiet_ms > QUIET_MS:
            self._count_free()
        for key in keys:
            page = (self.mode, self.path, self.menu_title)
            self._key(key)
            if (self.mode, self.path, self.menu_title) != page or self._tdlg:
                break   # what else was pressed was meant for the page before

    def _key(self, key):
        step = (key == "DOWN") - (key == "UP")
        page = (key in ("RIGHT", "CROSS")) - (key in ("LEFT", "TRIANGLE"))
        if self.mode == "menu":
            if key == "CANCEL":
                self._close_menu()
            elif step:
                self.menu_cur = (self.menu_cur + step) % len(self.menu_items)
            elif key == "CONFIRM":
                self.menu_items[self.menu_cur][1]()
        elif self.mode == "info":
            if key in ("CANCEL", "CONFIRM"):
                self._close_menu()
        elif self.mode == "view":
            if key == "CANCEL":
                self._close_menu()
            elif step or page:
                self._view_scroll(step or page * VIEW_LINES)
        elif key == "CANCEL":
            self._up()
        elif step:
            self._move(step)
        elif key == "CONFIRM":
            self._enter()
        elif key == "RIGHT":
            self._apps_menu() if self.apps_view else self._item_menu()
        elif key == "LEFT":
            if not self.apps_view:   # there is no folder to do something in
                self._folder_menu()
        elif key in ("TRIANGLE", "CROSS"):
            for _ in range(min(ROWS, len(self.entries))):
                self._move(page)
        elif len(key) == 1:
            self._jump(key.lower())

    # --- drawing ---

    def draw(self, ctx):
        ctx.save()
        look.clear(ctx)
        {"job": self._draw_job, "view": self._draw_view, "menu": self._draw_menu, "info": self._draw_info,
         "browse": self._draw_browse}[self.mode](ctx)
        if self._note_ms > 0:
            look.message(ctx, self._note, self._note_colour)
        ctx.restore()
        self.draw_overlays(ctx)

    def _title(self, ctx, s, tail=0):
        if "/" in s:              # a folder: only its own name, if there isn't room for where it is
            ctx.font_size = look.tiny()
            if ctx.text_width(s) > look.width(look.TITLE_Y, look.tiny()):
                s, tail = fs.basename(s), 0
        look.text(ctx, s, look.TITLE_Y, "MUTED", look.tiny(), tail)

    def _arrows(self, ctx, up, down):
        """There is more above, or below."""
        ctx.rgb(*look.colour("MUTED"))
        for show, y, d in ((up, -79, -1), (down, 68, 1)):
            if show:
                ctx.begin_path()
                ctx.move_to(-6, y - 3 * d).line_to(6, y - 3 * d).line_to(0, y + 3 * d).close_path().fill()

    def _hint(self, ctx):
        """What the two menus are for. The longer hint goes in the upper row, which is wider."""
        if self.apps_view:
            look.hint(ctx, self.inputs.hint(C="run") + "  " + self.inputs.hint(B="move"))
        elif not self.entries and not self.clipboard:
            look.hint(ctx, self.inputs.hint(E="new", F="back"))
        else:
            if self.path is None:
                left, right = "more", "info" if self._selected()[1] == "/" else "name card"
            else:
                left, right = "new", "copy, delete"
            if self.clipboard:
                right = "paste"
            look.hint(ctx, self.inputs.hint(B=right) + "  " + self.inputs.hint(E=left))

    def _draw_browse(self, ctx):
        first = self.path is None
        self._title(ctx, "File Explorer" if first else "Apps" if self.apps_view else self._place(self.path))
        if not self.entries:
            look.text(ctx, "Empty folder", -8)
        for r in range(ROWS):
            i = self.top + r
            if i < len(self.entries):
                self._draw_row(ctx, i, ROW_Y[r])
        self._arrows(ctx, self.top > 0, self.top + ROWS < len(self.entries))
        if self.clipboard:
            look.text(ctx, ("Copied: " if self.clipboard[1] == "copy" else "Cut: ") + fs.basename(self.clipboard[0]), 51,
                      "WARN", look.tiny(), 4)
        elif self.entries:
            look.text(ctx, self._detail(), 51, "MUTED", look.tiny())
        self._hint(ctx)

    def _draw_row(self, ctx, i, y):
        name, full, is_dir, _size = self.entries[i]
        picked = i == self.cur
        half = min(109, look.width(y, 26) / 2)
        if picked:
            ctx.rgb(*look.colour("DIM")).rectangle(-half, y - 13, 2 * half, 26).fill()
        if self.path is None:
            icon, rgb = (ui.chip, ui.CHIP) if full == "/" else (ui.card, ui.CARD)
        else:
            icon, rgb = (ui.folder, ui.FOLDER) if is_dir else (ui.file, ui.FILE)
        ink = look.colour("ACCENT" if picked else "TEXT")
        hole = look.colour("DIM") if picked else (0, 0, 0)
        x = 12 - min(half, 96)
        icon(ctx, x, y, 6, ink if picked or look.which() == 1 else rgb, hole)
        x += 15
        ctx.font_size = look.SMALL
        if picked:   # the whole name, scrolling if long
            ui.marquee(ctx, name, x, y, half - 6 - x, self._scroll_ms, ink)
        else:
            ctx.text_align = ctx.LEFT
            ctx.text_baseline = ctx.MIDDLE
            ctx.rgb(*ink).move_to(x, y).text(look.fit(ctx, name, half - 6 - x, 0 if is_dir else 6))

    def _detail(self):
        _name, full, is_dir, size = self.entries[self.cur]
        if self.path is None:
            free = self._free(full)
            return "%s free of %s" % (free, fs.human(size)) if free else "%s, counting free.." % fs.human(size)
        if self.apps_view:
            return "On " + self._place(fs.parent(full))
        return "Folder" if is_dir else fs.human(size)

    def _draw_menu(self, ctx):
        self._title(ctx, self.menu_title, 6)
        rows = [item[0] for item in self.menu_items]
        if self.menu_about:
            name, about = self.menu_about
            look.text(ctx, name, -45, tail=4)
            look.text(ctx, about, -20, "WARN", look.tiny())
            for i, row in enumerate(rows):
                look.line(ctx, row, 18 + 30 * i, i == self.menu_cur)
        else:
            top = max(0, min(self.menu_cur - 2, len(rows) - len(MENU_Y)))
            for y, i in zip(MENU_Y, range(top, len(rows))):
                look.line(ctx, rows[i], y, i == self.menu_cur, self._scroll_ms)
            self._arrows(ctx, top > 0, top + len(MENU_Y) < len(rows))
        look.hint(ctx, self.inputs.hint(C="select", F="back"))

    def _draw_info(self, ctx):
        self._title(ctx, self.info_title, 6)
        for i, (name, value) in enumerate(self.info_rows):
            y = -35 + 32 * i
            ctx.font_size = look.SMALL
            ctx.text_align = ctx.LEFT
            ctx.text_baseline = ctx.MIDDLE
            ctx.rgb(*look.colour("MUTED")).move_to(-94, y).text(name)
            value = look.fit(ctx, value, 178 - ctx.text_width(name), 6)
            ctx.rgb(*look.colour("TEXT")).move_to(94 - ctx.text_width(value), y).text(value)
        look.hint(ctx, self.inputs.hint(F="back"))

    def _draw_job(self, ctx):
        part = self.job_done / self.job_total
        ui.ring(ctx, part, look.colour("OK"))
        self._title(ctx, self.job_title)
        look.text(ctx, self.job_name, -30, tail=6)
        look.text(ctx, "%d%%" % int(part * 100), 8, "OK", look.BIG)
        if self.job_unit and self.job_total > 1:
            done, total = self.job_done, self.job_total
            if self.job_unit == "bytes":
                done, total = fs.human(done), fs.human(total)
            look.text(ctx, "%s of %s" % (done, total), 38, "MUTED", look.tiny())
        look.hint(ctx, self.inputs.hint(F="stop"))

    def _draw_view(self, ctx):
        self._title(ctx, fs.basename(self.view_path), 6)
        size = max(16, look.tiny())
        if self.view_lines is None:
            ctx.font_size = size
            self.view_lines = self._wrap(ctx, self.view_text, look.width(VIEW_Y, size))
            self.view_text = ""
        if self.view_mode == "hex":
            shown = self.view_lines
            foot = "%s, from %X" % (fs.human(self.view_size), self.view_pos)
        elif not self.view_size:
            shown, foot = (), "Empty file"
        else:
            shown = self.view_lines[self.view_pos:self.view_pos + VIEW_LINES]
            foot = "Line %d of %d" % (self.view_pos + 1, len(self.view_lines))
            if self.view_size > TEXT_LIMIT:
                foot += ", first 4 KB"
        for i, line in enumerate(shown):
            look.text(ctx, line, VIEW_Y + i * 20, size=look.tiny() if self.view_mode == "hex" else size)
        look.text(ctx, foot, 57, "MUTED", look.tiny())
        look.hint(ctx, ("Up/Down" if self.inputs.keyboard else "A, D") + ": scroll  " + self.inputs.hint(F="back"))


__app_export__ = FileExplorer
