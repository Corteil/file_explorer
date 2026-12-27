"""Card names, on real FAT images that fatlabel and fsck.fat (dosfstools) check afterwards.
Run: python3 tests/test_label.py"""
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["PATH"] += ":/usr/sbin:/sbin"
if not shutil.which("mkfs.fat"):
    sys.exit("needs dosfstools")
sys.modules["vfs"] = types.ModuleType("vfs")
sys.modules["machine"] = types.ModuleType("machine")


class SDCard:
    def __init__(self, path, start=0):
        self.path, self.writes = path, []

    def readblocks(self, n, b):
        with open(self.path, "rb") as f:
            f.seek(n * 512)
            b[:] = f.read(len(b))

    def writeblocks(self, n, b):
        assert len(b) == 512
        self.writes.append(n)
        with open(self.path, "r+b") as f:
            f.seek(n * 512)
            f.write(b)


sys.modules["machine"].SDCard = SDCard
sys.path.insert(0, ROOT)
import label  # noqa: E402

TMP = tempfile.TemporaryDirectory()


def run(*a):
    return subprocess.run(a, capture_output=True, text=True)


def make(bits, mb, name=None, part=0, cluster=None):
    path = TMP.name + "/%d_%d_%s_%d.img" % (bits, mb, name, part)
    with open(path, "wb") as f:
        f.truncate(mb << 20)
    r = run("mkfs.fat", "-F", str(bits), *(["-n", name] if name else []),
            *(["-s", str(cluster)] if cluster else []), path)
    assert r.returncode == 0, r.stderr
    if part:                                             # the same card with a partition table before it
        with open(path, "rb") as f:
            body = f.read()
        mbr = bytearray(512)
        mbr[446 + 4], mbr[510], mbr[511] = 0x0C, 0x55, 0xAA
        mbr[446 + 8:446 + 12] = part.to_bytes(4, "little")
        with open(path, "wb") as f:
            f.write(mbr + bytes((part - 1) * 512) + body)
    return SDCard(path)


def body(card, part):
    """The image without its partition table, for the tools."""
    if not part:
        return card.path
    out = card.path + ".body"
    with open(card.path, "rb") as f, open(out, "wb") as g:
        f.seek(part * 512)
        shutil.copyfileobj(f, g)
    return out


def sound(p):
    """fsck.fat finds nothing but the old copy of the name in the boot sector, which is left alone:
    a card whose boot sector is damaged can't be read at all."""
    lines = run("fsck.fat", "-n", p).stdout.splitlines()
    rest = [x for x in lines[1:-1] if x.strip() and not re.search("(?i)label|Leaving filesystem", x)]
    assert not rest and "clusters" in lines[-1], lines


def agree(card, name, part=0):
    p = body(card, part)
    assert label.read(card) == name, label.read(card)
    if name:
        assert run("fatlabel", p).stdout.strip() == name
    sound(p)


for bits, mb in ((12, 4), (16, 64), (32, 64)):
    for part in (0, 2048):
        old = make(bits, mb, "HOLIDAY", part)            # one that has a name
        assert label.read(old) == "HOLIDAY"
        card = make(bits, mb, None, part)
        assert label.read(card) == ""
        label.write(card, "")                            # nothing to take away
        assert not card.writes
        with open(card.path, "rb") as f:
            before = f.read()
        label.write(card, "music 1-_")
        with open(card.path, "rb") as f:
            after = f.read()
        changed = [i for i in range(len(before)) if before[i] != after[i]] if len(before) < 5 << 20 else None
        if changed:
            assert max(changed) - min(changed) < 32      # one directory entry and nothing else
        assert len(card.writes) == 1
        agree(card, "MUSIC 1-_", part)
        label.write(card, "ELEVEN CHAR")
        agree(card, "ELEVEN CHAR", part)
        label.write(card, "")
        agree(card, "", part)
        label.write(card, "BACK")                        # uses the place that was freed
        agree(card, "BACK", part)
        print("ok FAT%d%s" % (bits, " with a partition table" if part else ""))

# a top folder that is full, nearly full, or ends exactly at a sector or cluster boundary
random.seed(1)


def entry(i):
    e = bytearray(32)
    e[0:11] = b"F%07dTXT" % i
    e[11] = 0x20
    return bytes(e)


for bits, mb, cluster in ((16, 64, None), (32, 64, 1)):
    for files in (15, 16, 17, 31, 32, 511, 512) if bits == 16 else (15, 16, 17):
        card = make(bits, mb, None, cluster=cluster)
        os.rename(card.path, card.path + str(files))
        card.path += str(files)
        v = label._Volume(card)
        room = len(list(v.sectors())) * 16
        for s, n in enumerate(list(v.sectors())):
            b = bytearray(512)
            for i in range(16):
                k = s * 16 + i
                if k < files:
                    b[i * 32:i * 32 + 32] = entry(k)
            card.writeblocks(n, b)
        with open(card.path, "rb") as f:
            before = f.read()
        if files >= room:
            try:
                label.write(card, "FULL")
            except OSError as e:
                assert "full" in str(e)
            else:
                raise AssertionError("wrote to a full folder")
            with open(card.path, "rb") as f:
                assert f.read() == before                # untouched
            continue
        label.write(card, "SOME")
        assert label.read(card) == "SOME"
        sound(card.path)
        with open(card.path, "rb") as f:
            assert f.read().count(b"TXT\x20") == files   # every file still listed
print("ok full folders")

for bad in ("TWELVE CHARS", "a/b", "caf\u00e9", "x.y"):
    try:
        label.check(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(bad)
assert label.check("  photos ") == "PHOTOS"

junk = SDCard(TMP.name + "/junk")
with open(junk.path, "wb") as f:
    f.write(bytes(4096))
assert label.read(junk) == ""
try:
    label.write(junk, "NO")
except OSError:
    pass
else:
    raise AssertionError("named a card that isn't FAT")
assert not junk.writes
print("ok names")

# which device is mounted where, and naming it
vfs = sys.modules["vfs"]
MOUNTS, LOG = {}, []


def mount(*a):
    if not a:
        return [(object(), p) for p in MOUNTS]
    MOUNTS[a[1]] = a[0]
    LOG.append("mount")


def umount(p):
    del MOUNTS[p]
    LOG.append("umount")


vfs.mount, vfs.umount = mount, umount
one, two, three = make(32, 64, "ONE"), make(32, 64, "TWO", 2048), make(16, 64, "THREE")
MOUNTS.update({"/": 0, "/sdcard_6_1": one, "/sdcard_6_2": two, "/sdcard_5": three})
dual = types.SimpleNamespace(cards={1: one, 2: two}, mounts={1: "/sdcard_6_1", 2: "/sdcard_6_2"})
other = types.SimpleNamespace(sd=three, same=three)      # somebody else's driver
assert label.device("/sdcard_6_2", [other, dual]) is two and label.device("/sdcard_5", [other, dual]) is three
assert label.device("/sdcard_5", [dual]) is None and label.device("/sdcard_5", [other]) is None
assert label.device("/sdcard_7", [other, dual]) is None
del LOG[:]
assert label.rename("/sdcard_6_2", "photos", [other, dual]) == "PHOTOS"
assert LOG == ["umount", "mount"] and MOUNTS["/sdcard_6_2"] is two
assert [label.read(c) for c in (one, two, three)] == ["ONE", "PHOTOS", "THREE"] and not one.writes
two.writeblocks = None                                   # a card that fails is still mounted again
try:
    label.rename("/sdcard_6_2", "x", [dual])
except TypeError:
    pass
assert MOUNTS["/sdcard_6_2"] is two
try:
    label.rename("/sdcard_6_1", "too long a name", [dual])
except ValueError:
    pass
assert LOG == ["umount", "mount"] * 2 and label.read(one) == "ONE"
print("ok devices")
