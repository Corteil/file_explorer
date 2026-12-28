"""File operations for the explorer. No badge imports, so it can be tested on a PC.

Long jobs (copy, move, delete) are generators that yield (done, total) after each chunk or
item, so the UI can draw progress and stay responsive. Errors are raised as FSError with a
message fit to show on the badge's screen.
"""
import os

try:
    import vfs
except ImportError:  # off the badge
    vfs = None
try:
    import gc
except ImportError:
    gc = None

CHUNK = 2048              # smallest copy buffer
CHUNKS = (32768, 8192)    # bigger buffers, used when there is memory to spare: between two
                          # cards on one bus each piece costs a bus switch (2 KB: 62 KB/s,
                          # 8 KB: 144 KB/s, 32 KB: 164 KB/s on the dual SD hexpansion)
MIN_STORAGE = 256 << 10   # smaller mounts (hexpansion EEPROMs, ~8 KB) are not storage
S_IFDIR = 0x4000
SPACE_MARGIN = 16384      # free space to leave on the filesystem


class FSError(Exception):
    pass


# --- paths ---

def join(base, name):
    return base + name if base.endswith("/") else base + "/" + name


def parent(path):
    p = path.rstrip("/")
    return p[:p.rfind("/")] or "/"


def basename(path):
    return path.rstrip("/").rsplit("/", 1)[-1] or "/"


def human(n):
    for size, unit in ((1 << 30, "GB"), (1 << 20, "MB"), (1 << 10, "KB")):
        if n >= size:
            n = n * 10 // size
            return "%d.%d %s" % (n // 10, n % 10, unit) if n < 100 and n % 10 else "%d %s" % (n // 10, unit)
    return "%d bytes" % n if n != 1 else "1 byte"


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def is_dir(path):
    try:
        return bool(os.stat(path)[0] & S_IFDIR)
    except OSError:
        return False


def size_of(path):
    return os.stat(path)[6]


# --- apps ---

def find_app(path):
    """The folder of the badge app at path: a folder holding app.py, or an app.py file's
    folder. None if path is neither."""
    if is_dir(path):
        return path if exists(join(path, "app.py")) else None
    return parent(path) if basename(path) == "app.py" else None


def find_apps(roots):
    """[(name, folder)] of app folders directly in each root or in its apps/ subfolder."""
    out = []
    for root in roots:
        for base in (root, join(root, "apps")):
            try:
                entries = listdir(base)
            except OSError:
                continue
            for name, d, _size in entries:
                folder = join(base, name)
                if d and exists(join(folder, "app.py")):
                    out.append((name, folder))
    out.sort(key=lambda a: a[0].lower())
    return out


def app_module(folder):
    """(folder to add to sys.path, module name) for importing the app in folder as a package."""
    name = basename(folder)
    # MicroPython's str has isalpha() and isdigit() but no isalnum()
    if not name or name[0].isdigit() or \
            not all(c == "_" or c.isalpha() or c.isdigit() for c in name):
        raise FSError("Rename folder: letters, digits, _")
    return parent(folder), name


def is_installed_app(folder):
    """True for an app the launcher lists: a folder directly in /apps on the flash."""
    return parent(folder) == "/apps" and mount_of(folder) == "/"


def app_move_target(folder, sd):
    """(label, destination) for moving the app in folder between the badge's /apps and the
    apps/ folder of the storage sd, or None if it can't go either way."""
    name = basename(folder)
    if is_installed_app(folder):
        return ("Move to card", join(join(sd, "apps"), name)) if sd else None
    if mount_of(folder) != "/":
        return "Move to badge", join("/apps", name)
    return None


# --- storages ---

def mounts():
    """Mount points, longest first, so the first one that prefixes a path is its own."""
    pts = ["/"]
    if vfs is not None:
        for _fs, p in vfs.mount():
            if p not in pts:
                pts.append(p)
    return sorted(pts, key=len, reverse=True)


def mount_of(path):
    for p in mounts():
        if p == "/" or path == p or path.startswith(p + "/"):
            return p
    return "/"


def storages(known=()):
    """[(label, path, total, free)] for the flash and every real storage mount. Slow on the
    badge's own flash (statvfs takes ~0.7 s), so callers cache it. Entries in known are
    used as they are."""
    out = list(known)
    have = [s[1] for s in out]
    for p in sorted(mounts(), key=lambda p: (p != "/", p)):
        if p in have or (p != "/" and p.count("/") != 1):
            continue
        try:
            v = os.statvfs(p)
        except OSError:
            continue
        total = v[1] * v[2]
        if p != "/" and total < MIN_STORAGE:
            continue
        out.append(("Flash" if p == "/" else p[1:], p, total, v[1] * v[3]))
    return out


TRY = "/file_explorer.try"
_missed = None   # bytes free on the badge that statvfs leaves out, once they are counted


def missed():
    return _missed


def recount():
    """Folders came or went on the badge: count again when it is next needed."""
    global _missed
    _missed = None


def free_space(path):
    mount = mount_of(path)
    v = os.statvfs(mount)
    return max(0, v[1] * v[3] + ((_missed or 0) if mount == "/" else 0))


def count():
    """Generator: works out missed(), one folder at a time: it takes the badge about 7 s in all.

    A folder takes two blocks of the badge's own storage, but MicroPython's statvfs counts them
    twice, so a badge with 48 folders seems to have 384 KB less than it has, or less than none.
    Making an empty folder shows whether it does."""
    global _missed
    v = os.statvfs("/")
    yield
    twice = v[3] < 0
    if not twice:
        try:
            if exists(TRY):        # the power went the last time
                os.rmdir(TRY)
                v = os.statvfs("/")
            os.mkdir(TRY)
            try:
                twice = v[3] - os.statvfs("/")[3] == 4
            finally:
                os.rmdir(TRY)
        except OSError:            # no room even for that
            pass
    folders, look, skip = 0, ["/"] if twice else [], mounts()
    while look:
        yield
        path = look.pop()
        try:
            inside = [join(path, name) for name, d, _size in listdir(path) if d]
        except OSError:            # it was deleted meanwhile
            continue
        inside = [p for p in inside if p not in skip]     # other storages only show up there
        folders += len(inside)
        look += inside
    _missed = 2 * v[1] * folders


def copy_buffer():
    """The biggest copy buffer that leaves plenty of memory free (4x its size)."""
    if gc is not None:
        gc.collect()
        free = gc.mem_free() if hasattr(gc, "mem_free") else 1 << 30
        for size in CHUNKS:
            if free > size * 4:
                try:
                    return bytearray(size)
                except MemoryError:
                    pass
    return bytearray(CHUNK)


def no_space(need, free):
    return FSError("Not enough room. It needs %s, and %s is free" % (human(need), human(free)))


# --- listing ---

def listdir(path):
    """[(name, is_dir, size)], folders first then by name."""
    out = []
    if hasattr(os, "ilistdir"):
        for e in os.ilistdir(path):
            if e[0] in (".", ".."):
                continue
            out.append((e[0], bool(e[1] & S_IFDIR), e[3] if len(e) > 3 else 0))
    else:
        for name in os.listdir(path):
            st = os.stat(join(path, name))
            out.append((name, bool(st[0] & S_IFDIR), st[6]))
    out.sort(key=lambda e: (not e[1], e[0].lower()))
    return out


def walk(path):
    """[(relative path, is_dir, size)] for path and everything below it, parents first."""
    items = [("", True, 0)] if is_dir(path) else [("", False, size_of(path))]
    if items[0][1]:
        stack = [""]
        while stack:
            rel = stack.pop()
            for name, d, size in listdir(join(path, rel) if rel else path):
                r = join(rel, name) if rel else name
                items.append((r, d, size))
                if d:
                    stack.append(r)
    return items


# --- names ---

def check_name(name):
    name = name.strip()
    if not name or name in (".", ".."):
        raise FSError("Enter a name")
    if "/" in name:
        raise FSError("Name cannot contain /")
    if len(name) > 63:
        raise FSError("Name is too long")
    return name


def unique(path):
    """path, or path with " (2)", " (3)"... before the extension if it exists already."""
    if not exists(path):
        return path
    head, _, ext = basename(path).rpartition(".")
    if not head:
        head, ext = ext, ""
    for n in range(2, 100):
        name = "%s (%d)%s" % (head, n, "." + ext if ext else "")
        cand = join(parent(path), name)
        if not exists(cand):
            return cand
    raise FSError("Too many copies")


# --- operations ---

def mkdir(path):
    if exists(path):
        raise FSError("Name already exists")
    try:
        os.mkdir(path)
    except OSError:
        raise FSError("Could not create folder")


def mkfile(path):
    """Create a new, empty file."""
    if exists(path):
        raise FSError("Name already exists")
    try:
        with open(path, "wb"):
            pass
    except OSError:
        raise FSError("Could not create file")


def rename(path, new_name):
    new_name = check_name(new_name)
    dst = join(parent(path), new_name)
    if dst == path:
        return dst
    if exists(dst):
        raise FSError("Name already exists")
    try:
        os.rename(path, dst)
    except OSError:
        raise FSError("Could not rename")
    return dst


def delete(path):
    """Generator: remove a file, or a folder and everything in it."""
    if path == "/" or path in mounts():
        raise FSError("Cannot delete a storage")
    items = walk(path)
    total = len(items)
    for n, (rel, d, _size) in enumerate(reversed(items)):
        p = join(path, rel) if rel else path
        try:
            os.rmdir(p) if d else os.remove(p)
        except OSError:
            raise FSError("Could not delete " + basename(p))
        yield n + 1, total


def copy(src, dst):
    """Generator: copy a file or folder to the new path dst, yielding (bytes done, bytes total)."""
    if exists(dst):
        raise FSError("Name already exists")
    if is_dir(src) and (dst == src or dst.startswith(src.rstrip("/") + "/")):
        raise FSError("Cannot copy into itself")
    items = walk(src)
    total = sum(s for _r, d, s in items if not d)
    where = dst if exists(parent(dst)) else "/"
    try:
        free = free_space(where)
        if total + SPACE_MARGIN > free and _missed is None and mount_of(where) == "/":
            for _ in count():      # there may be more than it says
                yield 0, max(total, 1)
            free = free_space(where)
    except OSError:
        free = None
    if free is not None and total + SPACE_MARGIN > free:
        raise no_space(total + SPACE_MARGIN, free)
    buf = copy_buffer()
    mv = memoryview(buf)
    done = 0
    yield 0, max(total, 1)
    for rel, d, _size in items:
        s = join(src, rel) if rel else src
        t = join(dst, rel) if rel else dst
        try:
            if d:
                os.mkdir(t)
                continue
            with open(s, "rb") as fi, open(t, "wb") as fo:
                while True:
                    n = fi.readinto(buf)
                    if not n:
                        break
                    fo.write(mv[:n])
                    done += n
                    yield done, max(total, 1)
        except OSError:
            raise FSError("Copy failed at " + basename(s))
    yield max(total, 1), max(total, 1)


def move(src, dst):
    """Generator: rename within a storage, else copy then delete the original."""
    if exists(dst):
        raise FSError("Name already exists")
    if is_dir(src) and dst.startswith(src.rstrip("/") + "/"):
        raise FSError("Cannot move into itself")
    if mount_of(src) == mount_of(dst):
        try:
            os.rename(src, dst)
        except OSError:
            raise FSError("Could not move")
        yield 1, 1
        return
    for done, total in copy(src, dst):
        yield done, total * 2    # the copy is the first half
    for done, total in delete(src):
        yield total + done, total * 2


# --- reading ---

def read_at(path, offset, n):
    with open(path, "rb") as f:
        f.seek(offset)
        return f.read(n)


def sniff(path, limit=4096):
    """(is_text, text) for the start of a file. Binary data gives (False, "")."""
    data = read_at(path, 0, limit)
    if any(b < 9 or 13 < b < 32 for b in data):
        return False, ""
    try:
        return True, str(data, "utf-8")
    except Exception:
        return False, ""
