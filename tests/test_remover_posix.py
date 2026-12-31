"""Program Remover on macOS / Linux (4.3.0), the engine (engine/remover_posix.py): the page's shapes (program rows,
leftover items, uninstall steps, batch, quarantine sessions, history) with a stand-in platform. Portable."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from stellarhub.engine import remover_posix as R
from stellarhub.platform.posix import uninstall as U


class Job:
    def __init__(self):
        self.cancelled = False
        self.msgs = []
        self.data = {}

    def check(self):
        if self.cancelled:
            raise RuntimeError("cancelled")

    def progress(self, pct, text=None, force=False, **data):
        self.data.update(data)
        self.msgs.append((pct, text, dict(data)))


class FakePlat:
    def __init__(self, home):
        self.home = home
        self.removed = []
        self.progs = [
            {"id": "app|/Applications/Tool.app", "name": "Tool", "version": "1.2", "publisher": "tool",
             "location": os.path.join(home, "Tool.app"), "date": 1_700_000_000, "source": "cask", "cask": "tool",
             "bid": "org.tool.Tool", "protected": ""},
            {"id": "app|/Applications/Safari.app", "name": "Safari", "version": "18", "publisher": "",
             "location": "/Applications/Safari.app", "date": None, "source": "app", "bid": "com.apple.Safari",
             "protected": "Part of macOS"},
        ]
        self.answer = ("done", None, {})

    def programs(self):
        return [dict(p) for p in self.progs if p["id"] not in self.removed]

    def leftovers(self, prog, installed=()):
        lib = os.path.join(self.home, "Library")
        return [U.item(os.path.join(lib, "Caches", "org.tool.Tool"), "high", "Named after the app's id", "Caches"),
                U.item(os.path.join(lib, "Containers", "org.tool.Tool"), "high", "Named after the app's id", "Containers"),
                U.item(os.path.join(lib, "Application Support", "Tool"), "low", "Named like the app", "Application Support"),
                {"path": "/Library/Caches/org.tool.Tool", "kind": "folder", "size": 0, "files": 0, "conf": "high",
                 "reason": "x", "group": "System", "blocked": "Needs your password"}]

    def uninstall(self, job, prog, on_line=None):
        if self.answer[0] == "done":
            self.removed.append(prog["id"])
            shutil.rmtree(prog["location"], ignore_errors=True)
        return self.answer

    def icon(self, prog):
        return "data:image/png;base64,AAAA"

    def running(self, prog):
        return None


class Engine(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="sh-rmv-"))
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.home = os.path.join(self.d, "home")
        lib = os.path.join(self.home, "Library")
        for rel, size in (("Caches/org.tool.Tool/a", 100), ("Containers/org.tool.Tool/doc", 50), ("Application Support/Tool/x", 7)):
            p = os.path.join(lib, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fh:
                fh.write(b"0" * size)
        os.makedirs(os.path.join(self.home, "Tool.app", "Contents"))
        self.plat = FakePlat(self.home)
        for p in (mock.patch.object(R, "_plat", return_value=self.plat),
                  mock.patch.object(U, "home", return_value=self.home),
                  mock.patch.object(R._app_paths, "data_dir", return_value=os.path.join(self.d, "data")),
                  mock.patch.object(U._app_paths, "data_dir", return_value=os.path.join(self.d, "data"))):
            p.start()
            self.addCleanup(p.stop)
        R._progs.clear()
        R._scans.clear()
        R._ICONS.clear()

    def test_program_rows(self):
        rows = {r["name"]: r for r in R.programs()}
        t = rows["Tool"]
        for k in R.__dict__.get("UI_KEYS", ()) or ("id", "name", "version", "publisher", "location", "size", "date", "kind",
                                                     "kind_label", "source", "arch", "protected", "broken", "no_uninstaller",
                                                     "can_quiet", "icon"):
            self.assertIn(k, t)
        self.assertEqual(t["source"], "cask")
        self.assertNotEqual(t["source"], "store")
        self.assertEqual(t["date"], __import__("time").strftime("%Y-%m-%d", __import__("time").localtime(1_700_000_000)))
        self.assertIsNone(t["protected"])
        self.assertTrue(t["can_quiet"])
        self.assertEqual(rows["Safari"]["protected"]["label"], "Part of macOS")
        self.assertFalse(rows["Safari"]["can_quiet"])
        self.assertEqual(R.details(t["id"])["command"], "brew uninstall --cask tool")

    def test_background_sends_icons_and_sizes(self):
        R.programs()
        job = Job()
        R.background(job)
        icons = {k: v for _p, _t, d in job.msgs for k, v in (d.get("icons") or {}).items()}
        self.assertEqual(set(icons), {"app|/Applications/Tool.app", "app|/Applications/Safari.app"})
        self.assertTrue(all("store" in d and d["store"] is None for _p, _t, d in job.msgs))

    def test_uninstall_steps_scan_and_quarantine(self):
        R.programs()
        job = Job()
        res = R.uninstall(job, "app|/Applications/Tool.app", {"mode": "quiet", "level": "moderate", "restore_point": True})
        steps = [(d.get("step"), d.get("status")) for _p, _t, d in job.msgs if d.get("step")]
        self.assertEqual([s for s, _ in steps if s != "scan"][:4], ["close", "close", "uninstall", "uninstall"])
        self.assertIn(("uninstall", "done"), steps)
        self.assertNotIn("restore", [s for s, _ in steps])
        labels = [d.get("label") for _p, _t, d in job.msgs if d.get("label")]
        self.assertEqual(labels, ["Files and folders", "Shortcuts"])
        self.assertFalse(res["still_registered"])
        self.assertEqual(res["uninstall"]["lingering"], [])
        items = {os.path.basename(os.path.dirname(i["target"])): i for i in res["scan"]["items"] if not i["blocked"]}
        self.assertTrue(items["Caches"]["selected"])
        self.assertTrue(items["Containers"]["personal"])
        self.assertFalse(items["Containers"]["selected"])
        self.assertEqual(res["scan"]["key"], "app|/Applications/Tool.app")
        self.assertNotIn("Application Support", items)        # low (60) is below "moderate" (70)
        blocked = [i for i in res["scan"]["items"] if i["blocked"]]
        self.assertEqual(len(blocked), 1)
        self.assertFalse(blocked[0]["selected"])
        self.assertTrue(res["scan"]["items"][-1]["blocked"])   # blocked last
        self.assertTrue(items["Caches"]["display"].startswith("~"))
        # remove the chosen ones: to the quarantine, then back
        ids = [i["id"] for i in res["scan"]["items"]]
        r = R.remove(Job(), res["scan"]["key"], ids)
        self.assertEqual((r["ok"], r["failed"]), (2, 0))         # the blocked one is never sent
        self.assertEqual(r["freed"], 150)
        self.assertFalse(os.path.exists(items["Caches"]["target"]))
        ss = R.quarantine_list()
        self.assertEqual(len(ss), 1)
        self.assertEqual((ss[0]["program"], ss[0]["mode"], ss[0]["restorable"], ss[0]["waitingRestart"]), ("Tool", "quarantine", True, False))
        self.assertTrue(all(i["status"] == "done" and isinstance(i["idx"], int) for i in ss[0]["items"]))
        one = next(i["idx"] for i in ss[0]["items"] if i["target"] == items["Caches"]["target"])
        back = R.quarantine_restore(Job(), ss[0]["id"], [one])
        self.assertEqual((back["ok"], back["failed"], back["needs_reboot"]), (1, 0, False))
        self.assertTrue(os.path.exists(items["Caches"]["target"]))
        self.assertEqual(R.quarantine_empty(), 1)
        self.assertEqual(R.quarantine_list(), [])
        acts = [h["action"] for h in R.history()]
        self.assertEqual(acts, ["empty", "restore", "remove", "uninstall"])
        with self.assertRaises(KeyError):
            R.remove(Job(), res["scan"]["key"], ids)            # the scan is used once

    def test_restore_the_same_item_twice(self):
        R.programs()
        res = R.scan(Job(), "app|/Applications/Tool.app", "moderate")
        R.remove(Job(), res["key"], [i["id"] for i in res["items"]])
        s = R.quarantine_list()[0]
        self.assertEqual(s["count"], 2)
        first, other = s["items"]
        self.assertEqual(R.quarantine_restore(Job(), s["id"], [first["idx"]])["ok"], 1)
        # it is back already: nothing to do, and the other one stays in the quarantine
        self.assertEqual(R.quarantine_restore(Job(), s["id"], [first["idx"]])["ok"], 0)
        self.assertFalse(os.path.exists(other["target"]))
        self.assertEqual([i["target"] for i in R.quarantine_list()[0]["items"]], [other["target"]])

    def test_safe_level_and_exclusions(self):
        R.programs()
        R.set_settings({"exclusions": [os.path.join(self.home, "Library", "Caches")]})
        res = R.scan(Job(), "app|/Applications/Tool.app", "safe")
        self.assertNotIn("Caches", [os.path.basename(os.path.dirname(i["target"])) for i in res["items"] if not i["blocked"]])
        res = R.scan(Job(), "app|/Applications/Tool.app", "advanced")
        self.assertIn("Application Support", [os.path.basename(os.path.dirname(i["target"])) for i in res["items"]])

    def test_protected_and_failures(self):
        R.programs()
        with self.assertRaises(PermissionError):
            R.uninstall(Job(), "app|/Applications/Safari.app")
        self.plat.answer = ("fail", "Homebrew said no", {})
        with self.assertRaises(RuntimeError) as cm:
            R.uninstall(Job(), "app|/Applications/Tool.app")
        self.assertIn("Homebrew said no", str(cm.exception))
        self.plat.answer = ("cancel", None, {})
        self.assertTrue(R.uninstall(Job(), "app|/Applications/Tool.app")["cancelled"])

    def test_one_at_a_time(self):
        R.programs()
        R._busy.acquire()
        try:
            with self.assertRaises(RuntimeError):
                R.uninstall(Job(), "app|/Applications/Tool.app")
            with self.assertRaises(RuntimeError):
                R.batch_uninstall(Job(), ["app|/Applications/Tool.app"])
        finally:
            R._busy.release()

    def test_batch(self):
        R.programs()
        job = Job()
        res = R.batch_uninstall(job, ["app|/Applications/Tool.app", "app|/Applications/Safari.app", "gone"], {"quiet": True})
        by = [r for r in res["results"]]
        self.assertEqual(by[0]["program"]["name"], "Tool")
        self.assertIn("scan", by[0])
        self.assertIn("error", by[1])
        self.assertIn("error", by[2])
        ends = [(d["pid"], d["status"]) for _p, _t, d in job.msgs if d.get("stage") == "end"]
        self.assertEqual(ends, [("app|/Applications/Tool.app", "done"), ("app|/Applications/Safari.app", "error"), ("gone", "error")])
        self.assertTrue(all(d.get("pid") is not None for _p, _t, d in job.msgs))       # no restore step on POSIX
        self.assertIn("scan", [d.get("stage") for _p, _t, d in job.msgs])
        job = Job()
        job.cancelled = True
        self.assertTrue(R.batch_uninstall(job, ["app|/Applications/Tool.app"])["results"][0]["skipped"])

    def test_settings_and_init(self):
        self.assertEqual(R.init()["settings"]["quarantine_days"], 14)
        R.set_settings({"quarantine_days": 7, "delete_mode": "nonsense", "unknown": 1, "default_level": 3})
        s = R.init()["settings"]
        self.assertEqual((s["quarantine_days"], s["delete_mode"], s["default_level"]), (7, "quarantine", "moderate"))
        self.assertEqual((R.init()["purgeKept"], R.init()["pending_reboot"]), (0, False))

    def test_windows_only_calls_answer_nothing(self):
        self.assertEqual(R.traces(), [])
        self.assertIsNone(R.hunter_file())
        self.assertEqual(R.uninstall_wait("x", "show"), 0)
        self.assertFalse(R.uninstall_wait("x", "stop"))
        self.assertFalse(R.open_path("relative/path"))
        for name in R.EXPORTS | R.JOBS:
            self.assertTrue(callable(getattr(R, name)), name)

    def test_only_a_real_bundle_id_reaches_applescript(self):
        for good in ("com.apple.Safari", "org.videolan.vlc", "com.1password.1password"):
            self.assertTrue(R._BUNDLE_ID.match(good), good)
        for bad in ('x" to quit\ndo shell script "rm -rf ~', "a.b\n", "a b", "", "-x", "x;y", 'a"b'):
            self.assertFalse(R._BUNDLE_ID.match(bad), bad)

    def test_export(self):
        os.makedirs(os.path.join(self.home, "Downloads"))
        path = R.export_programs()
        self.assertTrue(path.startswith(os.path.join(self.home, "Downloads")))
        with open(path, encoding="utf-8-sig") as fh:
            self.assertIn("Tool;1.2", fh.read())


if __name__ == "__main__":
    unittest.main()
