"""4.3.0: Privacy & Security on the CI runners (macos-latest, ubuntu-latest), reading the real system. Skipped unless
STELLARHUB_PRIVACY_LIVE=1, which only .github/workflows/tests.yml sets. Read-only like the module: nothing is changed,
no settings page is opened.

- The engine's "privacy" is privacy_posix there.
- Protection: every row has a known state; the readings a runner always has (macOS: System Integrity Protection,
  Gatekeeper, the firewall; Ubuntu: AppArmor, the last package change) come out read, not "Couldn't check".
- Network: a socket this test opens on every interface is listed with this process (on a Mac without root that is
  the per-process path), and one on 127.0.0.1 as "this PC only"; the hosts file is read.
- App permissions: the caps have the page's shape; on a Mac the TCC list is either read or reported with the way to
  let StellarHub read it."""
import os
import socket
import unittest

from stellarhub import platform

LIVE = os.environ.get("STELLARHUB_PRIVACY_LIVE") == "1" and platform.OS in ("macos", "linux")
MAC = platform.OS == "macos"


class Job:
    cancelled = False

    def progress(self, *a, **k):
        pass


@unittest.skipUnless(LIVE, "STELLARHUB_PRIVACY_LIVE=1 on macOS / Linux only (the CI runners)")
class PrivacyLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from stellarhub import engine
        cls.P = engine.module("privacy")

    def test_engine_is_the_posix_one(self):
        self.assertEqual(self.P.__name__, "stellarhub.engine.privacy_posix")

    def test_protection(self):
        r = self.P.protection(Job())
        rows = {x["id"]: x for x in r["checks"]}
        for x in r["checks"]:
            print(f"  {x['id']:<11} {x['state']:<8} {x['detail']}")
            self.assertIn(x["state"], ("ok", "warn", "bad", "unknown", "info"))
            self.assertTrue(x["title"] and x["detail"])
        if MAC:
            self.assertEqual(set(rows), {"sip", "gatekeeper", "filevault", "firewall", "updates", "patch", "xprotect"})
            for k in ("sip", "gatekeeper", "firewall"):
                self.assertNotEqual(rows[k]["state"], "unknown", k)
        else:
            self.assertEqual(set(rows), {"secureboot", "encryption", "firewall", "lsm", "patch", "reboot", "tpm"})
            self.assertEqual(rows["lsm"]["state"], "ok")            # Ubuntu: AppArmor
            self.assertNotEqual(rows["patch"]["state"], "unknown")  # dpkg's log
        self.assertLessEqual(len(r["findings"]) + len(r["passed"]), len(rows))
        for f in r["findings"]:
            self.assertEqual((f["area"], f["tab"]), ("protection", "protection"))

    def test_network_sees_this_process(self):
        a = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        b = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            a.bind(("0.0.0.0", 0))
            a.listen(1)
            b.bind(("127.0.0.1", 0))
            b.listen(1)
            pa, pb = a.getsockname()[1], b.getsockname()[1]
            n = self.P.network()
        finally:
            a.close()
            b.close()
        print(f"  partial={n['partial']} listen={len(n['listen'])} apps={len(n['apps'])} hosts={n['hosts']['total']}")
        mine = {x["port"]: x for x in n["listen"] if x["pid"] == os.getpid()}
        self.assertIn(pa, mine)
        self.assertEqual(mine[pa]["scope"], "all")
        self.assertFalse(mine[pa]["system"])
        self.assertIn(pb, mine)
        self.assertEqual(mine[pb]["scope"], "local")
        self.assertTrue(n["hosts"]["readable"])
        self.assertIn("findings", n)
        self.assertIn("passed", n)

    def test_permissions(self):
        r = self.P.permissions()
        print(f"  readable={r['readable']} caps={[(c['id'], len(c['apps'])) for c in r['caps']]}")
        for c in r["caps"]:
            self.assertTrue(c["name"] and c["page"])
            for a in c["apps"]:
                self.assertIn(a["value"], ("Allow", "Deny", "Prompt"))
        if MAC:
            self.assertTrue(all(c["page"].startswith("x-apple.systempreferences:") for c in r["caps"]))
            if not r["readable"]:
                self.assertEqual([f["id"] for f in r["findings"]], ["tcc-unreadable"])
        self.assertEqual(self.P.perm_live()["active"], [])

    def test_cached_after_reading(self):
        self.P.network()
        c = self.P.cached()
        self.assertIn("network", c)
        self.assertFalse(c["admin"])


if __name__ == "__main__":
    unittest.main()
