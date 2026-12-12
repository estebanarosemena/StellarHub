"""4.3.0: Super Optimizer's Cleanup and Startup with the real system on the CI runners (macos-latest, ubuntu-latest).
Skipped unless STELLARHUB_OPT_LIVE=1, which only .github/workflows/tests.yml sets: these really delete caches and
change what starts at sign-in, inside the runner only (never on anyone's computer).

- Cleanup: in the user's real cache folder (~/Library/Caches, ~/.cache) an old entry goes, a recent one and one a
  running program uses stay, the folder itself stays; the scan through the engine has the page's row shape.
- macOS: a test launch agent in ~/Library/LaunchAgents is listed, turned off (launchctl's disabled list says so) and
  on again.
- Linux: a system autostart entry (/etc/xdg/autostart, written with sudo) is turned off with a copy in the user's
  folder and on again, the system's file untouched; a user systemd service is disabled and enabled again (when the
  runner has a user systemd: the workflow turns on lingering for it)."""
import os
import shutil
import subprocess
import sys
import time
import unittest

from stellarhub import platform

LIVE = os.environ.get("STELLARHUB_OPT_LIVE") == "1" and platform.OS in ("macos", "linux")
MAC = platform.OS == "macos"
OLD = time.time() - 40 * 86400
TAG = f"stellarhub-live-{os.getpid()}"


class Job:
    cancelled = False

    def progress(self, *a, **k):
        pass

    def log(self, *a):
        pass


def cache_root():
    if MAC:
        return os.path.expanduser("~/Library/Caches")
    v = os.environ.get("XDG_CACHE_HOME") or ""
    return v if os.path.isabs(v) else os.path.expanduser("~/.cache")


def make(path, n=3, size=4096, old=True):
    os.makedirs(path, exist_ok=True)
    for i in range(n):
        with open(os.path.join(path, f"f{i}.bin"), "wb") as fh:
            fh.write(os.urandom(size))
        if old:
            os.utime(os.path.join(path, f"f{i}.bin"), (OLD, OLD))
    if old:
        os.utime(path, (OLD, OLD))


@unittest.skipUnless(LIVE, "live: CI only (STELLARHUB_OPT_LIVE=1)")
class Cleanup(unittest.TestCase):
    def setUp(self):
        self.root = cache_root()
        os.makedirs(self.root, exist_ok=True)
        self.old = os.path.join(self.root, TAG + "-old")
        self.new = os.path.join(self.root, TAG + "-new")
        self.used = os.path.join(self.root, TAG + "-used")
        make(self.old)
        make(self.new, old=False)
        make(self.used)
        # a running program whose working folder is inside the old-looking entry: it must stay
        self.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], cwd=self.used,
                                     stdin=subprocess.DEVNULL)
        self.addCleanup(self.proc.kill)
        for p in (self.old, self.new, self.used):
            self.addCleanup(shutil.rmtree, p, True)

    def test_scan_then_clean(self):
        from stellarhub.engine import optimizer_posix as E
        from stellarhub.platform.posix import clean as P
        import psutil
        t0 = time.monotonic()
        iu = P.in_use_paths()
        try:
            cwd = psutil.Process(self.proc.pid).cwd()
        except Exception as ex:
            cwd = repr(ex)
        print(f"\n   in use: {len(iu)} paths in {time.monotonic() - t0:.2f} s; ours: "
              f"{ {k: v for k, v in iu.items() if TAG in k} }; the child's cwd: {cwd!r}; used: {self.used!r}", flush=True)
        t0 = time.monotonic()
        rows = {r["id"]: r for r in E.clean_scan(Job(), {"days": 7})}
        print(f"\n   scan: {len(rows)} categories in {time.monotonic() - t0:.1f} s", flush=True)
        uc = rows["user_caches"]
        by = {r["path"]: r for r in uc["rows"]}
        self.assertEqual(by[self.old]["status"], "clean", by.get(self.old))
        self.assertEqual(by[self.new]["status"], "recent")
        self.assertEqual(by[self.used]["status"], "in_use", by.get(self.used))
        for r in rows.values():
            for k in ("id", "g", "label", "size", "files", "def", "admin", "desc", "paths"):
                self.assertIn(k, r)
            self.assertFalse(r["admin"])
        self.assertFalse(rows["trash"]["def"])          # never ticked by default
        t0 = time.monotonic()
        res = E.clean(Job(), ["user_caches"], {"days": 7})
        print(f"   clean: {res['deleted']} files, {res['freed']} bytes in {time.monotonic() - t0:.1f} s", flush=True)
        self.assertFalse(os.path.exists(self.old))
        self.assertTrue(os.path.isdir(self.new))
        self.assertTrue(os.path.isdir(self.used))
        self.assertTrue(os.path.isdir(self.root))
        self.assertGreaterEqual(res["freed"], 3 * 4096)

    def test_startup_list_and_boot(self):
        from stellarhub.engine import optimizer_posix as E
        r = E.startup_list(Job())
        self.assertIn("items", r)
        print(f"\n   startup: {len(r['items'])} items: " + ", ".join(i["id"] for i in r["items"][:12]), flush=True)
        b = E.boot_info()
        print("   boot:", b, flush=True)
        self.assertIsNone(b["bios"])


@unittest.skipUnless(LIVE and MAC, "live macOS only")
class MacAgents(unittest.TestCase):
    LABEL = "com.stellarhub.livetest"

    def setUp(self):
        import plistlib
        self.path = os.path.expanduser(f"~/Library/LaunchAgents/{self.LABEL}.plist")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "wb") as fh:
            plistlib.dump({"Label": self.LABEL, "ProgramArguments": ["/usr/bin/true"], "RunAtLoad": True}, fh)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        uid = os.getuid()
        subprocess.run(["launchctl", "enable", f"gui/{uid}/{self.LABEL}"], capture_output=True)
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{self.LABEL}"], capture_output=True)
        try:
            os.remove(self.path)
        except OSError:
            pass

    def item(self):
        st = platform.get("startitems")
        got = [i for i in st.list_items()["items"] if i["id"] == f"launchd|user|{self.LABEL}"]
        self.assertEqual(len(got), 1)
        return got[0]

    def test_off_and_on(self):
        st = platform.get("startitems")
        self.assertTrue(self.item()["on"])
        r = st.set_enabled([f"launchd|user|{self.LABEL}"], False)
        self.assertTrue(r["ok"], r)
        self.assertFalse(self.item()["on"])
        r = st.set_enabled([f"launchd|user|{self.LABEL}"], True)
        self.assertTrue(r["ok"], r)
        self.assertTrue(self.item()["on"])


@unittest.skipUnless(LIVE and not MAC, "live Linux only")
class LinuxAutostart(unittest.TestCase):
    NAME = "stellarhub-livetest.desktop"

    def setUp(self):
        self.sys = f"/etc/xdg/autostart/{self.NAME}"
        body = "[Desktop Entry]\nType=Application\nName=StellarHub live test\nExec=/bin/true\n"
        r = subprocess.run(["sudo", "-n", "tee", self.sys], input=body, text=True, capture_output=True)
        if r.returncode != 0:
            self.skipTest("no passwordless sudo to write a system autostart entry")
        self.addCleanup(subprocess.run, ["sudo", "-n", "rm", "-f", self.sys], capture_output=True)
        from stellarhub.platform.linux import startitems as LS
        self.LS = LS
        self.user = os.path.join(LS.user_dir(), self.NAME)
        self.addCleanup(lambda: os.path.exists(self.user) and os.remove(self.user))

    def item(self):
        got = [i for i in self.LS.list_items()["items"] if i["id"] == f"xdg|{self.NAME}"]
        self.assertEqual(len(got), 1)
        return got[0]

    def test_system_entry_off_and_on(self):
        with open(self.sys, encoding="utf-8") as fh:
            before = fh.read()
        self.assertTrue(self.item()["on"])
        self.assertTrue(self.LS.set_enabled([f"xdg|{self.NAME}"], False)["ok"])
        self.assertFalse(self.item()["on"])
        self.assertTrue(os.path.exists(self.user))
        self.assertTrue(self.LS.set_enabled([f"xdg|{self.NAME}"], True)["ok"])
        self.assertTrue(self.item()["on"])
        self.assertFalse(os.path.exists(self.user))
        with open(self.sys, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)


@unittest.skipUnless(LIVE and not MAC, "live Linux only")
class LinuxUserService(unittest.TestCase):
    UNIT = "stellarhub-livetest.service"

    def setUp(self):
        r = subprocess.run(["systemctl", "--user", "list-unit-files", "--no-pager"], capture_output=True, text=True)
        if r.returncode != 0:
            self.skipTest("no user systemd here: " + (r.stderr.strip() or str(r.returncode))[:200])
        d = os.path.expanduser("~/.config/systemd/user")
        os.makedirs(d, exist_ok=True)
        self.path = os.path.join(d, self.UNIT)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write("[Unit]\nDescription=StellarHub live test\n[Service]\nType=oneshot\nExecStart=/bin/true\n"
                     "[Install]\nWantedBy=default.target\n")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "enable", self.UNIT], check=True, capture_output=True)
        self.addCleanup(self.cleanup)
        from stellarhub.platform.linux import startitems as LS
        self.LS = LS

    def cleanup(self):
        subprocess.run(["systemctl", "--user", "disable", self.UNIT], capture_output=True)
        try:
            os.remove(self.path)
        except OSError:
            pass
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)

    def item(self):
        got = [i for i in self.LS.list_items()["items"] if i["id"] == f"unit|{self.UNIT}"]
        self.assertEqual(len(got), 1, [i["id"] for i in self.LS.list_items()["items"]])
        return got[0]

    def test_off_and_on(self):
        self.assertTrue(self.item()["on"])
        r = self.LS.set_enabled([f"unit|{self.UNIT}"], False)
        self.assertTrue(r["ok"], r)
        self.assertFalse(self.item()["on"])       # still listed: StellarHub turned it off
        r = self.LS.set_enabled([f"unit|{self.UNIT}"], True)
        self.assertTrue(r["ok"], r)
        self.assertTrue(self.item()["on"])


if __name__ == "__main__":
    unittest.main()
