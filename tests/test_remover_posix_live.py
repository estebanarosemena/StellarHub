"""4.3.0: Program Remover with the real system on the CI runners (macos-latest, ubuntu-latest). Skipped unless
STELLARHUB_REMOVER_LIVE=1, which only .github/workflows/tests.yml sets: these really remove apps and files, inside
the runner only.

- macOS: a test app (a bundle in ~/Applications with its own bundle id) and what it left in ~/Library are listed,
  the app goes to the Trash, its leftovers are found by the exact id, go to the quarantine and one comes back.
- Linux: a test AppImage in ~/Applications and its menu entry go to the Trash, its folder in ~/.config is found;
  and the distribution's xterm (the workflow installs it) is simulated and removed (sudo -n stands in for the
  password window through STELLARHUB_TEST_SUDO)."""
import os
import plistlib
import shutil
import subprocess
import unittest

from stellarhub import platform

LIVE = os.environ.get("STELLARHUB_REMOVER_LIVE") == "1" and platform.OS in ("macos", "linux")
MAC = platform.OS == "macos"
TAG = f"StellarHubLive{os.getpid()}"


class Job:
    cancelled = False

    def check(self):
        pass

    def progress(self, *a, **k):
        pass


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


@unittest.skipUnless(LIVE, "STELLARHUB_REMOVER_LIVE=1 on macOS / Linux only (the CI runners)")
class RemoverLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from stellarhub import engine
        cls.R = engine.module("remover")

    def test_engine_is_the_posix_one(self):
        self.assertEqual(self.R.__name__, "stellarhub.engine.remover_posix")

    @unittest.skipUnless(MAC, "macOS")
    def test_mac_app_to_the_trash_and_leftovers_to_the_quarantine(self):
        home = os.path.realpath(os.path.expanduser("~"))   # macOS: the runner's /var is /private/var
        bid = "org.stellarhub.live" + str(os.getpid())
        app = os.path.join(home, "Applications", TAG + ".app")
        write(os.path.join(app, "Contents", "Info.plist"), plistlib.dumps(
            {"CFBundleIdentifier": bid, "CFBundleName": TAG, "CFBundleShortVersionString": "1.0"}))
        lib = os.path.join(home, "Library")
        left = [os.path.join(lib, "Caches", bid), os.path.join(lib, "Preferences", bid + ".plist"),
                os.path.join(lib, "Application Support", bid)]
        write(os.path.join(left[0], "cache.bin"), b"0" * 4096)
        write(left[1], b"<plist/>")
        write(os.path.join(left[2], "data"), b"0" * 100)
        self.addCleanup(lambda: [shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.path.exists(p) and os.unlink(p)
                                 for p in left + [app]])
        rows = {r["id"]: r for r in self.R.programs()}
        pid = "app|" + app
        self.assertIn(pid, rows)
        self.assertEqual((rows[pid]["source"], rows[pid]["protected"]), ("app", None))
        print("  listed:", len(rows), "apps;", sum(1 for r in rows.values() if r["protected"]), "protected")
        res = self.R.uninstall(Job(), pid, {"level": "moderate"})
        self.assertFalse(os.path.exists(app), "the bundle went to the Trash")
        got = {i["target"]: i for i in res["scan"]["items"]}
        for p in left:
            self.assertIn(p, got)
            self.assertTrue(got[p]["selected"])
        r = self.R.remove(Job(), res["scan"]["key"], [got[p]["id"] for p in left])
        self.assertEqual((r["ok"], r["failed"]), (3, 0), r["errors"])
        self.assertFalse(any(os.path.exists(p) for p in left))
        s = self.R.quarantine_list()[0]
        idx = next(i["idx"] for i in s["items"] if i["target"] == left[1])
        self.assertEqual(self.R.quarantine_restore(Job(), s["id"], [idx])["ok"], 1)
        self.assertTrue(os.path.exists(left[1]))
        self.R.quarantine_delete(s["id"])

    @unittest.skipUnless(not MAC, "Linux")
    def test_linux_appimage(self):
        home = os.path.realpath(os.path.expanduser("~"))   # macOS: the runner's /var is /private/var
        img = os.path.join(home, "Applications", TAG + "-1.0-x86_64.AppImage")
        write(img, b"\x7fELF" + b"0" * 100)
        os.chmod(img, 0o755)
        entry = os.path.join(home, ".local", "share", "applications", TAG.lower() + ".desktop")
        write(entry, f"[Desktop Entry]\nType=Application\nName={TAG}\nExec={img} %U\n".encode())
        conf = os.path.join(home, ".config", TAG)
        write(os.path.join(conf, "settings.json"), b"{}")
        self.addCleanup(shutil.rmtree, conf, ignore_errors=True)
        rows = {r["id"]: r for r in self.R.programs()}
        pid = "appimage|" + img
        self.assertIn(pid, rows)
        self.assertEqual(rows[pid]["name"], TAG)
        print("  listed:", len(rows), "apps:", sorted({r["source"] for r in rows.values()}))
        res = self.R.uninstall(Job(), pid, {"level": "advanced"})
        self.assertFalse(os.path.exists(img))
        self.assertFalse(os.path.exists(entry))
        self.assertIn(conf, [i["target"] for i in res["scan"]["items"]])
        self.R.forget_scan(res["scan"]["key"])

    @unittest.skipUnless(not MAC and os.environ.get("STELLARHUB_TEST_SUDO") == "1", "Linux, with sudo -n")
    def test_linux_package_simulated_then_removed(self):
        if subprocess.run(["dpkg", "-s", "xterm"], capture_output=True).returncode != 0:
            self.skipTest("xterm is not installed")
        rows = {r["id"]: r for r in self.R.programs()}
        self.assertIn("pkg|xterm", rows)
        self.assertIsNone(rows["pkg|xterm"]["protected"])
        from stellarhub.platform.linux import uninstall as L
        sim = L.simulate(self.R._get("pkg|xterm"))
        print("  simulation:", sim)
        self.assertTrue(sim["ok"])
        self.assertIn("xterm", sim["removes"])
        res = self.R.uninstall(Job(), "pkg|xterm", {"level": "safe"})
        self.assertFalse(res["still_registered"])
        # apt-get remove keeps the settings: dpkg still knows the package ("config-files"), it is no longer installed
        st = subprocess.run(["dpkg-query", "--show", "-f=${db:Status-Status}", "xterm"], capture_output=True, text=True)
        self.assertNotEqual(st.stdout.strip(), "installed")

    @unittest.skipUnless(not MAC, "Linux")
    def test_linux_the_desktop_is_never_removed(self):
        from stellarhub.platform.linux import uninstall as L
        for pkg in ("bash", "apt", "systemd"):
            sim = L.simulate({"package": pkg, "family": "deb"})
            self.assertFalse(sim["ok"], pkg)


if __name__ == "__main__":
    unittest.main()
