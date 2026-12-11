"""Duplicates (round 6, #35): what can lose data or show stale data.

- The copy the user keeps is checked again right before each other copy goes (still there, another file, same
  content); if it is not, nothing of that group is deleted.
- While a group's copies are being sent away, the copy kept can't be changed, and the clean uses the copy that was
  kept when it began (a click meanwhile used to make the next clean send the last copy away too).
- An Undo that brings a file back from the Recycle Bin puts it back in the scan (sizes, Largest, a new search).
- Taking a file out of the scan finds it by its path (it compared the path of every file of the scan each time).
Temp folders only; the Recycle Bin is a fake one (nothing is sent to the real one)."""
import os
import shutil
import struct
import tempfile
import time
import unittest
from unittest import mock

from stellarhub.engine import storage
from tests.test_storage_rest import Job, write
from tests.test_ui_runtime import block, node, read


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def flip(fh):
    """An edit that keeps the size and surely changes the content: the first byte inverted (writing a fixed letter
    left random data unchanged once in 256 runs, when it already began with that letter)."""
    first = fh.read(1)
    fh.seek(0)
    fh.write(bytes([first[0] ^ 0xFF]))


class KeepChecked(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="sh_keep_")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.gone = []

        def shell_delete(path, undo):
            self.gone.append(path)
            os.remove(path)
            return True
        for p in (mock.patch.object(storage, "_protected", return_value=None),
                  mock.patch.object(storage, "can_recycle", return_value=(True, "")),
                  mock.patch.object(storage, "_shell_delete", side_effect=shell_delete),
                  # macOS/Linux send it to the Trash through the platform layer
                  mock.patch.object(storage._platform.get("fs"), "trash", side_effect=lambda p: shell_delete(p, True))):
            p.start()
            self.addCleanup(p.stop)
        storage._HASHES.clear()
        self.keep, self.copy = os.path.join(self.d, "a", "x.bin"), os.path.join(self.d, "b", "x.bin")
        data = os.urandom(300 * 1024)
        put(self.keep, data)
        put(self.copy, data)

    def test_the_same_content_goes(self):
        r = storage.trash_copy(self.copy, self.keep)
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.gone, [self.copy])
        self.assertTrue(os.path.exists(self.keep))

    def test_the_kept_copy_gone_deletes_nothing(self):
        os.remove(self.keep)
        r = storage.trash_copy(self.copy, self.keep)
        self.assertFalse(r["ok"])
        self.assertTrue(r["keepGone"])
        self.assertEqual(self.gone, [])
        self.assertTrue(os.path.exists(self.copy), "the last copy on disk stays")

    def test_the_kept_copy_edited_deletes_nothing(self):
        with open(self.keep, "r+b") as fh:       # same size, other content
            fh.seek(200 * 1024)
            fh.write(b"edited")
        r = storage.trash_copy(self.copy, self.keep)
        self.assertFalse(r["ok"])
        self.assertEqual(self.gone, [])

    def test_a_remembered_hash_is_not_trusted_after_an_edit(self):
        self.assertTrue(storage.trash_copy(self.copy, self.keep)["ok"])      # hashes now remembered
        shutil.copyfile(self.keep, self.copy)
        with open(self.keep, "r+b") as fh:
            flip(fh)
        self.gone.clear()
        self.assertFalse(storage.trash_copy(self.copy, self.keep)["ok"])
        self.assertEqual(self.gone, [])

    def test_the_remembered_hash_never_decides_alone(self):
        """A file system that stamps two writes with the same time (tmpfs: ~1 ms, FAT/exFAT: 2 s, HFS+: 1 s) leaves
        the tuple _identity compares untouched when an edit keeps the size, so the hash the search remembered is
        served again for content it no longer describes. The check that decides whether a copy is deleted must read
        the files, not ask the cache -- and must keep doing that however long ago the edit was. Both dates are moved
        back here: the second click on the same group comes later, and a file system may also have rounded the write
        down. A check that only treats "changed a moment ago" as suspicious trusts the stale hash and sends the last
        copy away."""
        same_tick = lambda p: (7, 0, 1 if p == self.keep else 2, 0, os.path.getsize(p), 0, 0, 0)   # noqa: E731
        # 4.2.0: such a file system (FAT/exFAT, HFS+, a network share...) is not one whose times are trusted
        with mock.patch.object(storage, "_identity", side_effect=same_tick),                 mock.patch.object(storage, "_times_trusted", return_value=False):
            # what the search does: hash both copies and remember them
            hk = storage._remembered(self.keep, "whole", lambda: storage._whole_hash(self.keep))
            storage._remembered(self.copy, "whole", lambda: storage._whole_hash(self.copy))
            with open(self.keep, "r+b") as fh:       # same size, other content, nothing in the times to show it
                flip(fh)
            past = time.time() - 60
            for f in (self.keep, self.copy):         # long after that edit (both dates are old by then)
                os.utime(f, (past, past))
            # the stale hash is what the cache answers now, for the edited file: it is not the content on disk
            self.assertEqual(storage._remembered(self.keep, "whole", lambda: "read again"), hk)
            self.assertNotEqual(storage._whole_hash(self.keep), hk)
            self.gone.clear()
            r = storage.trash_copy(self.copy, self.keep)
        self.assertFalse(r["ok"], r)
        self.assertEqual(self.gone, [])
        self.assertTrue(os.path.exists(self.copy), "the copy stays: it is no longer a duplicate of what is kept")

    def test_the_kept_copy_is_read_again_for_every_copy_sent_away(self):
        """No hash cache, no three-second window: the two files are read for each copy, so an edit is caught whether
        the click comes a moment or an hour after it (and the second copy of a group is checked as the first)."""
        third = os.path.join(self.d, "c", "x.bin")
        with open(self.keep, "rb") as fh:
            put(third, fh.read())
        self.assertEqual(storage.trash_copy(self.copy, self.keep)["ok"], True)
        with open(self.keep, "r+b") as fh:           # after the first copy went: the one kept is edited again
            flip(fh)
        self.gone.clear()
        r = storage.trash_copy(third, self.keep)
        self.assertFalse(r["ok"], r)
        self.assertEqual(self.gone, [])
        self.assertTrue(os.path.exists(third))

    def test_a_copy_that_changes_while_it_is_checked_is_not_deleted(self):
        """The two files are read whole, and a big one takes a while: a program may write it meantime. The identity is
        asked for once more after the hashes, so what goes to the Recycle Bin is what was compared, not what a write
        left there."""
        seen = {"copy": 0}

        def identity(p):
            if p == self.copy:
                seen["copy"] += 1
                if seen["copy"] > 1:       # the second time it is asked, after the hashes: it changed under us
                    return (7, 0, 99, 0, os.path.getsize(p), 0, 0, 0)
            return (7, 0, 1 if p == self.keep else 2, 0, os.path.getsize(p), 0, 0, 0)
        with mock.patch.object(storage, "_identity", side_effect=identity):
            r = storage.trash_copy(self.copy, self.keep)
        self.assertFalse(r["ok"], r)
        self.assertEqual(self.gone, [])
        self.assertTrue(os.path.exists(self.copy))

    def test_where_times_are_trusted_the_search_hash_spares_the_reading(self):
        """4.2.0: on NTFS, ReFS, APFS, ext4, btrfs, xfs... every write moves _identity(), so the hash the search kept is
        used and a click on a big copy reads no gigabytes; anywhere else both files are read again, whole."""
        for f in (self.keep, self.copy):
            storage._remembered(f, "whole", lambda f=f: storage._whole_hash(f))
        with mock.patch.object(storage, "_times_trusted", return_value=True),                 mock.patch.object(storage, "_whole_hash", side_effect=AssertionError("read again")):
            self.assertIsNone(storage._keep_problem(self.keep, self.copy))
        reads = []
        real = storage._whole_hash
        with mock.patch.object(storage, "_times_trusted", return_value=False),                 mock.patch.object(storage, "_whole_hash", side_effect=lambda f: reads.append(f) or real(f)):
            self.assertIsNone(storage._keep_problem(self.keep, self.copy))
        self.assertEqual(sorted(reads), sorted([self.keep, self.copy]))

    def test_an_edit_on_a_trusted_file_system_is_still_seen(self):
        """Where times are trusted, an edit moves _identity(): the remembered hash is not served and the copy stays."""
        for f in (self.keep, self.copy):
            storage._remembered(f, "whole", lambda f=f: storage._whole_hash(f))
        time.sleep(0.05)
        with open(self.keep, "r+b") as fh:
            flip(fh)
        with mock.patch.object(storage, "_times_trusted", return_value=True):
            r = storage.trash_copy(self.copy, self.keep)
        self.assertFalse(r["ok"], r)
        self.assertTrue(os.path.exists(self.copy))

    def test_network_and_unknown_drives_are_not_trusted(self):
        b = chr(92)
        if storage._POSIX:
            fs = storage._platform.get("fs")
            with mock.patch.object(fs, "drive_type", return_value="network"):
                self.assertFalse(storage._times_trusted("/mnt/share/x.bin"))
            with mock.patch.object(fs, "drive_type", return_value="removable"),                     mock.patch.object(fs, "mount_of", return_value=("/media/usb", "vfat", "/dev/sdb1")):
                self.assertFalse(storage._times_trusted("/media/usb/x.bin"))
            with mock.patch.object(fs, "drive_type", return_value="fixed"),                     mock.patch.object(fs, "mount_of", return_value=("/", "ext4", "/dev/sda2")):
                self.assertTrue(storage._times_trusted("/home/x.bin"))
        else:
            self.assertFalse(storage._times_trusted(b * 2 + "server" + b + "share" + b + "x.bin"))
            with mock.patch.object(storage, "drives", return_value=[{"letter": "E:", "fs": "exFAT"},
                                                                    {"letter": "F:", "fs": "NTFS"}]):
                storage._fs_kind["t"] = 0
                self.assertFalse(storage._times_trusted("E:" + b + "x.bin"))
                self.assertTrue(storage._times_trusted("F:" + b + "x.bin"))
                self.assertFalse(storage._times_trusted("Z:" + b + "x.bin"))   # a mapped network drive is not listed
            storage._fs_kind["t"] = 0

    def test_the_same_file_under_two_names_is_not_a_copy(self):
        os.remove(self.copy)
        os.link(self.keep, self.copy)
        r = storage.trash_copy(self.copy, self.keep)
        self.assertFalse(r["ok"])
        self.assertTrue(r["keepGone"])
        self.assertEqual(self.gone, [])
        self.assertFalse(storage.trash_copy(self.keep, self.keep)["ok"])
        self.assertEqual(self.gone, [])

    def test_the_page_can_call_it(self):
        self.assertIn("trash_copy", storage.EXPORTS)


CLEAN_STAGE = r"""
const out = x => console.log(JSON.stringify(x));
const calls = []; let clicked = null; let handler = null; const ST = { real: true };
const T = (s, v) => s; const fmtB = b => b + ' B'; const ic = () => '';
const $ = () => null; const $$ = () => []; const anim = () => ({ finished: Promise.resolve() }); const EASE = {};
const updDups = () => {}; const ID = 'storage';
const SH = { caps: { os: 'windows' }, toast() {}, logActivity() {}, sound() {},
  engine: async (mod, fn, ...args) => { calls.push([fn, ...args]);
    if (clicked) { const f = clicked; clicked = null; f(); }       // the user picks another copy while the first one goes
    return fn === 'can_delete' ? { ok: true } : { ok: true, size: 1 }; } };
const el = { dataset: {}, addEventListener: (t, fn) => { handler = fn; } };
"""


class CleanRace(unittest.TestCase):
    def run_clean(self):
        src = read("js", "modules", "storage.js")
        src = src.replace("\r\n", "\n")
        code = CLEAN_STAGE + "let DUPS = [];\n" + block(src, "async function toTrash(path, permanent) {", "\n}\n")
        if "async function toTrashCopy(" in src:
            code += block(src, "async function toTrashCopy(", "\n}\n")
        code += block(src, "function bindDups(el) {", "\n}\n") + block(src, "async function cleanGroups(groups, el) {", "\n}\n")
        code += block(src, "const copyPath =", ";\n") + block(src, "const dupPaths =", ";\n") + "function finishGroup(d) { d.done = true; }\n"
        code += r"""
const d = { id: 0, name: 'x.bin', size: 1, keep: 0, done: false, copies: [['C:\\a', '', 'C:\\a\\x.bin'], ['C:\\b', '', 'C:\\b\\x.bin'], ['C:\\c', '', 'C:\\c\\x.bin']] };
DUPS = [d]; bindDups(el);
const pick = j => handler({ target: { closest: s => s === '[data-dk]' ? { dataset: { dk: '0:' + j } } : null } });
clicked = () => pick(1);
(async () => {
  await cleanGroups([d], el);
  const sent = calls.filter(c => c[0] === 'trash' || c[0] === 'trash_copy');
  out({ keep: d.keep, sent: sent.map(c => c[1]), keeps: sent.map(c => c[0] === 'trash_copy' ? c[2] : null), done: d.done });
})();
"""
        return node(code)

    def test_the_kept_copy_stays_while_the_others_go(self):
        r = self.run_clean()
        self.assertEqual(r["sent"], ["C:\\b\\x.bin", "C:\\c\\x.bin"])
        self.assertEqual(r["keeps"], ["C:\\a\\x.bin", "C:\\a\\x.bin"], "each copy goes only after the kept one is checked")
        self.assertEqual(r["keep"], 0, "the pick can't move to a copy that is on its way to the Recycle Bin")
        self.assertTrue(r["done"])


def recycle_bin_entry(folder, original, name):
    """A $I/$R pair as Windows 10+ writes them (version 2)."""
    p = original + "\0"
    raw = struct.pack("<qqqi", 2, os.path.getsize(os.path.join(folder, "$R" + name)), 133_000_000_000_000_000 + int(time.time()), len(p))
    with open(os.path.join(folder, "$I" + name), "wb") as fh:
        fh.write(raw + p.encode("utf-16-le"))


class UndoPutsItBack(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="sh_undo_")
        self.addCleanup(shutil.rmtree, self.d, True)
        self.root = os.path.join(self.d, "tree")
        for i in range(3):
            write(os.path.join(self.root, f"d{i}", "big.bin"), (3 + i) * 1024 * 1024)
        self.bin = os.path.join(self.d, "$Recycle.Bin", "S-1-5-21-test")
        os.makedirs(self.bin)
        prev = storage._cur["scan"]
        self.addCleanup(lambda: storage._cur.__setitem__("scan", prev))
        self.n = 0

        def shell_delete(path, undo):
            self.n += 1
            name = f"ABC{self.n}.bin"
            os.replace(path, os.path.join(self.bin, "$R" + name))
            recycle_bin_entry(self.bin, path, name)
            return True
        for p in (mock.patch.object(storage, "DATA", os.path.join(self.d, "_data")),
                  mock.patch.object(storage, "SCAN_KEEP", 3600),
                  mock.patch.object(storage, "_protected", return_value=None),
                  mock.patch.object(storage, "can_recycle", return_value=(True, "")),
                  mock.patch.object(storage, "_shell_delete", side_effect=shell_delete),
                  mock.patch.object(storage, "_bin_root", return_value=os.path.dirname(self.bin))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.reset)
        self.reset()
        storage.scan(Job(), self.root, 2)
        self.victim = os.path.join(self.root, "d2", "big.bin")

    def reset(self):
        t = storage._spill.get("timer")
        if t is not None:
            t.cancel()
        f = storage._spill.get("file")
        if f:
            storage._spill_remove(f)
        storage._spill.update({"file": None, "forget": [], "back": [], "used": 0.0, "busy": 0, "timer": None,
                               "mut": 0, "writing": False})

    def seen(self):
        s = storage._get()
        return s.root.size, sorted(x["name"] + x["dir"] for x in storage.largest(50))

    def test_undo_brings_it_back_to_the_scan(self):
        before = self.seen()
        self.assertTrue(storage.trash(self.victim)["ok"])
        self.assertNotEqual(self.seen(), before)
        self.assertTrue(storage.restore(self.victim)["ok"])
        self.assertTrue(os.path.exists(self.victim))
        self.assertEqual(self.seen(), before)

    def test_undo_while_the_scan_rests_on_the_disk(self):
        before = self.seen()
        self.assertTrue(storage.trash(self.victim)["ok"])
        storage._spill["used"] = time.monotonic() - storage.SCAN_KEEP - 1
        self.assertTrue(storage._spill_check())
        self.assertTrue(storage.restore(self.victim)["ok"])
        self.assertEqual(self.seen(), before)

    def test_sent_and_brought_back_while_it_rests(self):
        before = self.seen()
        storage._spill["used"] = time.monotonic() - storage.SCAN_KEEP - 1
        self.assertTrue(storage._spill_check())
        self.assertTrue(storage.trash(self.victim)["ok"])
        self.assertTrue(storage.restore(self.victim)["ok"])
        self.assertEqual(self.seen(), before)


class ForgetFindsByPath(unittest.TestCase):
    def test_one_file_out_reads_one_branch(self):
        d = tempfile.mkdtemp(prefix="sh_forget_")
        self.addCleanup(shutil.rmtree, d, True)
        for i in range(40):
            for j in range(5):
                write(os.path.join(d, f"d{i}", f"f{j}.bin"), 1024 * 1024 + i * 10 + j)
        with mock.patch.object(storage, "DATA", os.path.join(d, "_data")):
            s = storage.scan_private(Job(), d)
        size = s.root.size
        victim = os.path.join(d, "d7", "f3.bin")
        real, calls = storage._path, []
        with mock.patch.object(storage, "_path", side_effect=lambda x: calls.append(1) or real(x)):
            storage._forget(s, victim)
        self.assertLess(len(calls), 10, "it walked every file of the scan")
        self.assertEqual(s.root.size, size - (1024 * 1024 + 73))
        self.assertNotIn(victim, [os.path.join(real(dd), e[1]) for dd, e in s.fidx.values()])


if __name__ == "__main__":
    unittest.main()
