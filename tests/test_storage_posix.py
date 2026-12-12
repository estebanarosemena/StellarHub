"""4.0.0 phase 1 (WP-B): the Storage Checker on macOS / Linux.

  - The POSIX walker (storage._scan_folders_posix over platform/posix/fs.scandir) on a tree of 2000 files: its totals
    are exactly the sum of os.lstat over every entry that is not a folder, and symbolic links are counted as
    themselves, never followed (a link to a folder must not add that folder twice).
  - The freedesktop.org Trash (platform/linux/fs.py): an item goes to files/ with its .trashinfo, two items with one
    name never collide, restore puts back the latest one, and nothing is ever overwritten or deleted.
  - On a real macOS / Linux system: the drives, a whole scan through storage.scan_private, and the other calls Home,
    Live Monitor and Benchmark make at start answer without an error.

The walker and Trash tests run on Windows too (os.scandir and os.rename are the same there); links need the right to
make them, else that part is left out."""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from stellarhub import platform
from stellarhub.engine import storage
from stellarhub.platform.linux import fs as linux_fs
from stellarhub.platform.posix import fs as posix_fs


class _Job:
    cancelled = False

    def progress(self, *a, **k):
        pass

    def stop(self):
        raise RuntimeError("cancelled")

    def check(self):
        pass


def _tree(root, links=True):
    """20 folders x 100 files (sizes 0 .. ~1.6 MB, a few above storage.FILE_MIN), and, when the system lets us, a link
    to a file and a link to a folder. Returns whether links were made."""
    for i in range(20):
        d = os.path.join(root, f"dir{i:02d}", "sub" if i % 3 == 0 else "")
        os.makedirs(d, exist_ok=True)
        for j in range(100):
            n = i * 100 + j
            size = (n * 7919) % 4096 if n % 97 else storage.FILE_MIN + n * 3
            with open(os.path.join(d, f"f{j:03d}.{('txt', 'jpg', 'log', '')[j % 4] or 'noext'}"), "wb") as fh:
                fh.truncate(size)
    if not links:
        return False
    try:
        os.symlink(os.path.join(root, "dir01", "f000.txt"), os.path.join(root, "link-to-file"))
        os.symlink(os.path.join(root, "dir02"), os.path.join(root, "dir03", "link-to-dir"), target_is_directory=True)
        return True
    except (OSError, NotImplementedError, AttributeError):
        return False


def _lstat_totals(root):
    """(entries, bytes) of everything that is not a folder, links counted as themselves (os.lstat)."""
    n = b = 0
    for here, dirs, files in os.walk(root, followlinks=False):
        for name in files + [d for d in dirs if os.path.islink(os.path.join(here, d))]:
            n += 1
            b += os.lstat(os.path.join(here, name)).st_size
    return n, b


def _walk(target):
    """storage's POSIX walker over platform/posix/fs on `target` (a folder, not a whole drive)."""
    s = storage.Scan(target)
    s.disk = {"root": target, "total": 0, "free": 0, "used": 0}
    s.root = storage.D(target.rstrip("/\\") or "/", None)
    s.index[s.root.id] = s.root
    real = platform.get
    with mock.patch.object(storage._platform, "get", side_effect=lambda n: posix_fs if n == "fs" else real(n)):
        storage._scan_folders_posix(_Job(), s, target, False, 4, time.monotonic())
    storage._finish(s)
    return s


class PosixWalker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="sh_walk_")
        cls.links = _tree(cls.root)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_totals_match_lstat(self):
        n, b = _lstat_totals(self.root)
        self.assertEqual(n, 2000 + (2 if self.links else 0))
        s = _walk(self.root)
        self.assertEqual(s.files, n)
        self.assertEqual(s.bytes, b)
        self.assertEqual(s.root.size, b)
        self.assertEqual(s.errors, 0)

    def test_links_are_not_followed(self):
        if not self.links:
            self.skipTest("this system does not let the test make symbolic links")
        s = _walk(self.root)
        by_name = {d.name: d for d in s.index.values()}
        self.assertNotIn("link-to-dir", by_name)                 # never walked into as a folder
        d02 = _lstat_totals(os.path.join(self.root, "dir02"))[1]
        d03 = by_name["dir03"]
        own = _lstat_totals(os.path.join(self.root, "dir03"))[1]
        self.assertEqual(d03.size, own)                         # dir02's bytes are not added again through the link
        self.assertLess(d03.size, own + d02)

    def test_listing(self):
        rows = {r[0]: r for r in posix_fs.scandir(os.path.join(self.root, "dir01"))}
        self.assertEqual(len(rows), 100)
        name, is_dir, is_link, size, mtime = rows["f000.txt"]
        self.assertEqual((is_dir, is_link), (False, False))
        self.assertEqual(size, os.lstat(os.path.join(self.root, "dir01", "f000.txt")).st_size)
        self.assertGreater(mtime, 0)
        sub = {r[0]: r for r in posix_fs.scandir(os.path.join(self.root, "dir00"))}["sub"]
        self.assertEqual((sub[1], sub[3]), (True, 0))
        if self.links:
            link = {r[0]: r for r in posix_fs.scandir(os.path.join(self.root, "dir03"))}["link-to-dir"]
            self.assertEqual((link[1], link[2]), (False, True))


class FreedesktopTrash(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="sh_trash_")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.work = os.path.join(self.root, "work")
        os.makedirs(self.work)
        env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.join(self.root, "data")})
        env.start()
        self.addCleanup(env.stop)
        self.trash = os.path.join(self.root, "data", "Trash")

    def make(self, name, text):
        p = os.path.join(self.work, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def test_trash_and_restore(self):
        p = self.make("report.txt", "first")
        self.assertTrue(linux_fs.put(p, now=1_700_000_000))
        self.assertFalse(os.path.exists(p))
        with open(os.path.join(self.trash, "files", "report.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "first")                 # moved, not copied or deleted
        with open(os.path.join(self.trash, "info", "report.txt.trashinfo"), encoding="utf-8") as fh:
            got = linux_fs.parse_trashinfo(fh.read())
        self.assertEqual(got[0], os.path.normpath(p))
        self.assertRegex(got[1], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
        # a second item with the same name: its own name in the Trash; restore brings back the latest
        p2 = self.make("report.txt", "second")
        self.assertTrue(linux_fs.put(p2, now=1_700_000_100))
        self.assertTrue(os.path.exists(os.path.join(self.trash, "files", "report.txt.2")))
        self.assertTrue(linux_fs.restore(p))
        with open(p, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "second")
        self.assertFalse(linux_fs.restore(p))                    # something is in its place: never overwritten
        os.rename(p, p + ".kept")
        self.assertTrue(linux_fs.restore(p))
        with open(p, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "first")
        self.assertEqual(os.listdir(os.path.join(self.trash, "info")), [])

    def test_nothing_to_restore(self):
        self.assertFalse(linux_fs.restore(os.path.join(self.work, "never-there.txt")))
        self.assertFalse(linux_fs.trash(os.path.join(self.work, "missing.txt")))

    def test_names_with_spaces_and_accents(self):
        p = self.make("año 2024 #1.txt", "x")
        self.assertTrue(linux_fs.trash(p))
        with open(os.path.join(self.trash, "info", "año 2024 #1.txt.trashinfo"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("%20", text)                               # the Path is URL-encoded, as the spec asks
        self.assertTrue(linux_fs.restore(p))
        self.assertTrue(os.path.exists(p))

    def test_parse(self):
        self.assertIsNone(linux_fs.parse_trashinfo("nothing"))
        self.assertIsNone(linux_fs.parse_trashinfo("[Trash Info]\nPath=relative/x\n"))   # relative needs its drive
        got = linux_fs.parse_trashinfo("[Trash Info]\nPath=docs/a%20b.txt\nDeletionDate=2024-01-02T03:04:05\n", "/mnt/usb")
        self.assertEqual(got, (os.path.normpath("/mnt/usb/docs/a b.txt"), "2024-01-02T03:04:05"))


@unittest.skipUnless(platform.POSIX, "macOS / Linux only")
class OnThisSystem(unittest.TestCase):
    """The real system (CI's macOS and Linux runners): the calls the interface makes at start answer."""

    def test_drives(self):
        ds = storage.drives()
        self.assertTrue(ds)
        self.assertEqual(ds[0]["root"], "/")
        for d in ds:
            self.assertGreaterEqual(d["total"], d["free"])

    def test_scan_a_folder(self):
        root = tempfile.mkdtemp(prefix="sh_scan_")
        self.addCleanup(shutil.rmtree, root, True)
        _tree(root)
        n, b = _lstat_totals(root)
        with mock.patch.object(storage, "_save_snapshot"):
            s = storage.scan_private(_Job(), root, threads=4)
        self.assertEqual((s.files, s.bytes, s.root.size), (n, b, b))

    def test_engine_calls(self):
        from stellarhub.engine import benchmark, monitor, pcfit, system, telemetry
        info = system.pc_info_fresh()
        self.assertTrue(info["components"])
        self.assertIsInstance(system.displays(), list)
        self.assertIsInstance(system.counts()["programs"], int)    # 4.3.0: Program Remover counts them
        self.assertTrue(monitor.processes()["list"])
        self.assertIn("threads", benchmark.info())
        self.assertIn("tier", pcfit.assess())
        s = telemetry.Sampler(lambda *_: None)
        s.sample()
        out = s.sample()
        for k in ("cpu", "ram", "ramTotal"):
            self.assertIsInstance(out[k], (int, float))

    def test_permanent_delete_is_refused(self):
        root = tempfile.mkdtemp(prefix="sh_del_")
        self.addCleanup(shutil.rmtree, root, True)
        p = os.path.join(root, "keep.txt")
        with open(p, "w") as fh:
            fh.write("x")
        r = storage.trash(p, permanent=True)
        self.assertFalse(r["ok"])
        self.assertTrue(os.path.exists(p))                       # never deleted for good on macOS / Linux


class NoDeleteForGoodOffered(unittest.TestCase):
    """macOS / Linux: a file that cannot go to the Trash answers noBin and noPermanent; the interface then never asks
    "Delete permanently?" (Largest files) nor offers it in the toast (Duplicates): the engine's reason is shown."""

    def test_the_engine_says_so(self):
        if not platform.POSIX:
            self.skipTest("macOS / Linux")
        root = tempfile.mkdtemp(prefix="sh_nobin_")
        self.addCleanup(shutil.rmtree, root, True)
        p = os.path.join(root, "x.txt")
        with open(p, "w") as fh:
            fh.write("x")
        with mock.patch.object(storage, "can_recycle", return_value=(False, "drive")), \
                mock.patch.object(storage, "_protected", return_value=None):   # (macOS' temp folder is under /var)
            r = storage.trash(p)
        self.assertEqual((r["ok"], r.get("noBin"), r.get("noPermanent")), (False, True, True))
        self.assertTrue(os.path.exists(p))

    def test_the_interface_does_not_offer_it(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "stellarhub", "ui", "js", "modules", "storage.js"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual(src.count("r.noBin && !r.noPermanent"), 2)   # Largest files' question, Duplicates' toast
        self.assertNotIn("if (r && r.noBin) {", src)


if __name__ == "__main__":
    unittest.main()
