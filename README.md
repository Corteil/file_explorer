# File Explorer

A file manager for the EMF Tildagon badge. Look through the badge and any SD card, view
files, and copy, move, rename and delete them, or make new folders and empty files.

## Controls

The six edge buttons, the joystick, or a keyboard's arrows, Enter and Esc. The bottom of the screen says what
the two menus, E and B, are for.

| Button | In a list | In a menu | Viewing a file |
|---|---|---|---|
| A / D | move (hold to repeat) | move | scroll a line |
| C | open a folder, view a file | select | |
| B | menu for the picked file, folder or card: copy, delete, name card.. | | page down |
| E | menu for this folder: new folder, new file.. On the first page: apps on cards, colours | | page up |
| F | up a folder; on the first page, leave the app | back | back |

On a keyboard a letter goes to the next name that starts with it, and Page Up and Page Down go a page.

- **B, for a file or folder:** Open, Copy, Cut, Rename, Delete (asks first), Info. On an app folder
  (one holding `app.py`) or an `app.py` file, "Run app" replaces Open.
- **Apps on cards (E on the first page):** a list of every app folder found on the SD
  card, at its top level or in an `apps/` folder. C runs the
  picked app, B opens a menu (Run app, Move to badge, Info), and F goes back.
- **Run app:** starts a badge app straight from any storage, e.g. `/sdcard/my_app/`, without
  installing it. It is imported the way the launcher does for `/apps`, so the folder needs an
  `app.py` exporting `__app_export__` and a name of letters, digits and `_`. Running it again
  brings the running copy to the front. Limits: no launcher entry, and the folder name must not
  match another top-level module.
- **Move to card / Move to badge:** in B's menu for an app's folder, and in Apps on cards. An app in `/apps` moves
  to `apps/` on an SD card: with more than one card in, it asks which. An app on a card moves into `/apps`, where the
  badge's menu shows it straight away. Taking an app off the badge (Move to card, or Delete on an app in `/apps`)
  offers to restart the badge, because the app may still be running. File Explorer can't move itself.
- **Paste here / Move here:** at the top of B's menu once something is copied or cut. It goes into the folder
  you are in; on the first page, into the top of the picked card.
- **E, in a folder:** New folder, New file (empty), Refresh, Storage info.
- **E, on the first page:** Apps on cards, Refresh, and Colours: normal, high contrast or colour blind, for every app
  that has the setting.
- **Deleting** asks first, with Keep picked.
- **Copy and move** show how far they are, and F stops them (a stopped copy leaves
  the part already written). Moving inside one storage is an instant rename; between the badge and
  a card it copies and then deletes. Pasting a name that already exists makes `name (2).ext`.
- **Long names** are shortened with `..`; the highlighted one scrolls to its end and back.
- **Viewing:** text files show the first 4 KB wrapped to the screen; anything else shows as hex.
- The first page has the badge and every card, and follows the cards as they come and go. (A card is any
  mount of 256 KB or more, so the small memory on a hexpansion isn't shown.)
- **Card names:** a card is called by its volume label, the name a computer gives it, and its place: `PHOTOS (6_1)` is
  the card in port 6, slot 1. With no name it is `Card 6_1`. To name a card, pick it, press B and select **Name card**:
  up to 11 letters, digits, spaces, `-` or `_`. An empty name takes it away. Files are not touched, but the
  card is unmounted for a moment, so close any app that is writing to it first. Folders keep using the
  `sdcard_...` path. It needs a hexpansion driver that keeps its card where other apps can find it, as the
  [Tildagon SD driver](https://github.com/Corteil/tildagon-sd-driver) does; the Dual's first driver doesn't.

## Tests

On a computer: `python3 tests/test_storages.py` (cards, buttons, text), `python3 tests/test_label.py` (needs dosfstools) and
`python3 tests/render.py` (needs Pillow), which draws every page and checks that the text fits.

## Files

- `fs.py` - all file operations, with no badge imports so it can be tested on a PC. Copy, move
  and delete are generators that report progress.
- `app.py` - the app: browsing, menus, jobs, viewer, text entry (the firmware's own, which a
  USB keyboard can type into).
- `ui.py` - the icons, the ring round the edge, and names that scroll.
- `inputs.py`, `look.py`, `sdcards.py`, `label.py` - buttons, colours and text, cards and their names: shared with our
  other apps.

## Install

From the badge's app store. Or copy the `.py` files, `tildagon.toml` and `metadata.json` to `/apps/file_explorer/` on the
badge, e.g. with `mpremote fs cp`, then restart the badge.

License: MIT
