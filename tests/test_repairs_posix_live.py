"""4.3.0 round 6: Super Optimizer > Repair with the real system on the CI runners (macos-latest, ubuntu-latest).
Skipped unless STELLARHUB_REPAIRS_LIVE=1, which only .github/workflows/tests.yml sets, together with
STELLARHUB_TEST_SUDO=1 (the runners have sudo without a password: `sudo -n` stands in for the password window).

Each repair the runner has really runs through the engine the page calls: the read-only checks (the packages' files
on Linux, the startup disk on macOS) and the ones that need root (empty the DNS cache; on Debian/Ubuntu finish
interrupted installs, which is a no-op on a healthy runner; shrink the journal; empty the package cache). A routine
still can't start a root one."""
import os
import unittest

from stellarhub import platform

LIVE = os.environ.get("STELLARHUB_REPAIRS_LIVE") == "1" and platform.OS in ("macos", "linux")


class Job:
    cancelled = False
    parent = None

    def __init__(self):
        self.lines = []

    def check(self):
        pass

    def log(self, line):
        self.lines.append(line)

    def progress(self, *a, **k):
        pass


@unittest.skipUnless(LIVE, "STELLARHUB_REPAIRS_LIVE=1 on macOS / Linux only (the CI runners)")
class RepairsLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from stellarhub import engine
        cls.O = engine.module("optimizer")
        cls.items = {r["id"]: r for r in cls.O.repair_list()["items"]}
        print("\n  repairs:", cls.items)

    def run_one(self, rid):
        if rid not in self.items:
            self.skipTest(rid + " isn't on this runner")
        j = Job()
        r = self.O.repair(j, rid)
        print(f"  {rid}: {r.get('msg') or r.get('error')}  ({len(j.lines)} lines)")
        for ln in j.lines[:12]:
            print("    " + ln[:160])
        self.assertNotIn("error", r, (rid, r, j.lines[-5:]))
        self.assertEqual(r["code"], 0)
        return r, j

    def test_engine_is_the_posix_one(self):
        self.assertTrue(self.O.__name__.endswith("optimizer_posix"))
        want = {"macos": {"disk", "dns"}, "linux": {"pkgs"}}[platform.OS]
        self.assertTrue(want <= set(self.items), self.items)

    def test_package_check(self):
        if platform.OS != "linux":
            self.skipTest("Linux")
        r, j = self.run_one("pkgs")
        self.assertTrue(j.lines and j.lines[0].startswith("> "))
        self.assertIsInstance(r["changed"], list)

    def test_disk_check(self):
        if platform.OS != "macos":
            self.skipTest("macOS")
        self.run_one("disk")

    def test_dns_with_the_password(self):
        self.run_one("dns")

    def test_finish_interrupted_installs(self):
        self.run_one("dpkg")

    def test_shrink_the_logs(self):
        self.run_one("logs")

    def test_empty_the_package_cache(self):
        r, _j = self.run_one("pkgcache")
        self.assertGreaterEqual(r["freed"], 0)

    def test_never_from_a_routine(self):
        rid = next((k for k, v in self.items.items() if v["root"]), None)
        if not rid:
            self.skipTest("no root repair here")
        j = Job()
        j.parent = object()
        with self.assertRaises(PermissionError):
            self.O.repair(j, rid)
        self.assertEqual(j.lines, [])


if __name__ == "__main__":
    unittest.main()
