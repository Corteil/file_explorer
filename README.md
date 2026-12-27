# File Explorer

A file manager for the EMF Tildagon badge. Browse the badge's flash and any SD card, view
files, and copy, move, rename and delete them, or make new folders and empty files.

## Controls

The six edge buttons, or a USB keyboard (arrows, Enter, Escape; a typed letter jumps to the
next name starting with it).

| Button | Browsing | In a menu | Viewing a file |
|---|---|---|---|
| UP / DOWN | move (hold to repeat) | move | scroll a line |
| LEFT / RIGHT | LEFT: folder menu, RIGHT: item menu | | page up / down |
| OK | open a folder, view a file | choose | |
| CANCEL | up a folder (leaves the app from the storage list) | close | back |

- **Item menu (RIGHT):** Open, Copy, Cut, Rename, Delete (asks first), Info. On an app folder
  (one holding `app.py`) or an `app.py` file, "Run app" replaces Open.
- **SD apps (LEFT on the storage list):** a launcher list of every app folder found on the SD
  card or other non-flash storage, at its top level or in an `apps/` folder. OK runs the
  highlighted app, RIGHT opens a menu (Run app, Move to badge, Info); CANCEL goes back to the
  storage list.
- **Run app:** starts a badge app straight from any storage, e.g. `/sdcard/my_app/`, without
  installing it. It is imported the way the launcher does for `/apps`, so the folder needs an
  `app.py` exporting `__app_export__` and a name of letters, digits and `_`. Running it again
  brings the running copy to the front. Limits: no launcher entry, and the folder name must not
  match another top-level module.
- **Move to SD / Move to badge:** in the item menu of an app folder, and in the SD apps list's
  menu (RIGHT there). An app in `/apps` moves to `apps/` on the SD card; an app on the SD card
  moves into `/apps`, where the launcher shows it straight away. Taking an app off the badge
  (Move to SD, or Delete on an app in `/apps`) asks "Reset badge now?", as the app store does
  after an uninstall, because the app may still be loaded. File Explorer can't move itself.
- **Paste here / Move here:** at the top of the RIGHT menu once something is copied or cut. It
  pastes into the folder you are in; on the storage list it pastes into that storage's top
  folder, and in an empty folder RIGHT opens a menu with just this line.
- **Folder menu (LEFT):** New folder, New file (empty), Refresh, Storage info.
- **Copy and move** show a progress ring and can be stopped with CANCEL (a stopped copy leaves
  the part already written). Moving inside one storage is an instant rename; between flash and
  SD it copies and then deletes. Pasting a name that already exists makes `name (2).ext`.
- **Long names** are shortened with `..`; the highlighted one scrolls to its end and back.
- **Viewing:** text files show the first 4 KB wrapped to the screen; anything else shows as hex.
- Storages are the badge flash and any mount of 256 KB or more, so the SD card (`/sdcard`) shows
  up and the tiny hexpansion EEPROM mounts do not. The names come from the SD hexpansion's driver, such as `sdcard_6_1` for port 6, card 1. Cards are
  listed beside Flash, not as folders in it, and the list follows them as they come and go.
- **Card names:** a card's volume label, the name a computer gives it, is shown beside it, such as
  `sdcard_6_1  PHOTOS`. To name a card on the badge, highlight it, press RIGHT and choose **Name card**:
  up to 11 letters, digits, spaces, `-` or `_`. An empty name takes it away. Files are not touched, but the
  card is unmounted for a moment, so close any app that is writing to it first. Folders keep using the
  `sdcard_...` path. It needs a hexpansion driver that keeps its card where other apps can find it, as the
  [Tildagon SD driver](https://github.com/Corteil/tildagon-sd-driver) does; the Dual's first driver doesn't.

## Tests

On a computer: `python3 tests/test_storages.py` and `python3 tests/test_label.py` (needs dosfstools).

## Files

- `fs.py` - all file operations, with no badge imports so it can be tested on a PC. Copy, move
  and delete are generators that report progress.
- `app.py` - the app: browsing, menus, jobs, viewer, text entry (the firmware's own, which a
  USB keyboard can type into).
- `label.py` - reads and writes a card's volume label in its FAT.
- `ui.py` - drawing helpers for the round screen; text is shortened to the width of the screen at
  its height.

## Install

Copy `__init__.py app.py fs.py label.py ui.py tildagon.toml metadata.json` to `/apps/file_explorer/` on the
badge, e.g. with `mpremote fs cp`, then restart the badge.

License: MIT
