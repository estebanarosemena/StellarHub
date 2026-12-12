"""4.3.0: Scheduled Tasks (Autopilot) with the real system on the CI runners (macos-latest, ubuntu-latest). Skipped
unless STELLARHUB_AUTOPILOT_LIVE=1, which only .github/workflows/tests.yml sets.

Every detector answers without raising (what the runner has no screen or battery for comes back as "unknown"), the
editor's list of what isn't available is the right shape, and a routine really runs: a command through the user's
shell, a cleanup of the (test) user's caches and an empty quarantine, with its entry in the log. Nothing outside the
test's own folders is touched (tests/__init__.py points HOME's caches and StellarHub's data at temporary folders)."""
import os
import unittest

from stellarhub import platform

LIVE = os.environ.get("STELLARHUB_AUTOPILOT_LIVE") == "1" and platform.OS in ("macos", "linux")


class Job:
    cancelled = False
    id = "live"

    def __init__(self):
        self.lines = []

    def check(self):
        pass

    def log(self, line):
        self.lines.append(line)

    def progress(self, *a, **k):
        pass


@unittest.skipUnless(LIVE, "STELLARHUB_AUTOPILOT_LIVE=1 on macOS / Linux only (the CI runners)")
class AutopilotLive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from stellarhub import engine
        cls.A = engine.module("autopilot")

    def test_detectors_answer(self):
        A = self.A
        got = {"idle": A.idle_seconds(), "locked": A.locked(), "saver": A.battery_saver(), "power": A.power(),
               "full": A.fullscreen_state(), "call": A.in_call(), "wifi": A.wifi_ssid(), "metered": A.metered(),
               "free /": A.free_gb("/"), "cpu": A.cpu_temp(), "gpu": A.gpu_temp(), "downloads": A._downloads_dir("Downloads"),
               "idle known": A._idle_known()}
        for k, v in got.items():
            print(f"  {k:10} {v!r}")
        self.assertIsInstance(got["idle"], float)
        self.assertIn(got["full"], (0, 2))
        self.assertGreater(got["free /"], 0)
        self.assertTrue(os.path.isabs(got["downloads"]))

    def test_capabilities(self):
        na = self.A.capabilities()
        print("  not available:", {s: sorted(d) for s, d in na.items()})
        self.assertEqual(set(na), {"t", "c", "a"})
        for k in ("drvScan", "store", "defender", "restore", "sfc", "plan", "game", "mute", "net"):
            self.assertIn(k, na["a"])
        for k in ("clean", "recycle", "apps", "quar", "cmd", "closeApp", "power", "oldDl", "dupes", "scanDisk"):
            self.assertNotIn(k, na["a"], na["a"].get(k))
        self.assertTrue(all(isinstance(v, str) and v for d in na.values() for v in d.values()))

    def test_a_routine_runs(self):
        r = {"id": "live1", "name": "Live", "on": True, "triggers": [], "conds": [],
             "acts": [{"k": "cmd", "p": {"cmd": "echo stellarhub-live; uname -s"}},
                      {"k": "clean", "p": {"cats": ["App caches"]}},
                      {"k": "quar", "p": {"age": 0}}],
             "after": {}, "notify": {"when": "never"}}
        job = Job()
        entry = self.A.run(job, "live1", manual=True, routine=r)
        print("  steps:", entry["steps"], "lines:", job.lines[-3:])
        self.assertEqual(entry["st"], "ok", entry["steps"])
        self.assertEqual([s[0] for s in entry["steps"]], ["ok", "ok", "ok"])
        self.assertTrue(any("stellarhub-live" in ln for ln in job.lines))
        self.assertIn(entry["id"], [e["id"] for e in self.A.log(5)])

    def test_the_scheduler_ticks(self):
        A = self.A
        A._tick()                    # one check of every routine (a stray mute.json, battery readers): must not raise
        st = A.status()
        print("  status:", {k: st[k] for k in sorted(st)[:6]})
        self.assertFalse(st.get("admin"))


if __name__ == "__main__":
    unittest.main()
