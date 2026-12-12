"""4.3.0: Super Optimizer's Cleanup and Startup on macOS and Linux (platform/posix/clean.py, platform/{macos,linux}/
cleaner.py and startitems.py, engine/optimizer_posix.py).

- The cleaner only empties the contents of its folders: the folder itself stays, a refused root (the home folder, a
  system folder, a relative or missing path) is never used.
- Shared cache folders go by first-level entry: recent ones, ones a running program uses and ones the user excluded
  stay whole; loose files the same, one by one.
- A Cancel stops the deleting and marks the category partial.
- Startup: launchctl's disabled list and launch agents' plists are read as they are; Linux autostart entries are
  turned off with Hidden=true (a system entry in a marked copy of the user's, removed again when turned back on), and
  the desktop's own entries are refused.
Pure: fake folder trees in a temporary folder, commands mocked, so this runs on every system. The real thing on
macOS and Linux: test_optimizer_posix_live.py in CI."""
import os
import plistlib
import shutil
import tempfile
import time
import unittest
from unittest import mock

from stellarhub.engine import optimizer_posix as E
from stellarhub.platform.linux import startitems as LS
from stellarhub.platform.macos import startitems as MS
from stellarhub.platform.posix import clean as P

OLD = time.time() - 40 * 86400


def write(path, size=10, old=True):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"x" * size)
    if old:
        os.utime(path, (OLD, OLD))


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def age(root):
    """Every folder under root (deepest first) dated 40 days ago: creating files changed their dates."""
    for cur, dirs, _ in sorted(os.walk(root), key=lambda x: -x[0].count(os.sep)):
        os.utime(cur, (OLD, OLD))


class Tree(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="sh_clean_")
        self.addCleanup(shutil.rmtree, self.d, True)

    def p(self, *parts):
        return os.path.join(self.d, *parts)


class Roots(Tree):
    def test_refused_roots(self):
        self.assertEqual(P.root_problem("relative/path"), "not an absolute path")
        self.assertEqual(P.root_problem(self.p("missing")), "missing")
        with mock.patch.object(P, "home", return_value=os.path.realpath(self.d)):
            self.assertEqual(P.root_problem(self.d), "a folder that is never emptied")
        os.makedirs(self.p("cache"))
        self.assertIsNone(P.root_problem(self.p("cache")))

    def test_expand_leaves_out_refused_roots(self):
        os.makedirs(self.p("a"))
        os.makedirs(self.p("g", "one"))
        os.makedirs(self.p("g", "two"))
        cat = {"roots": [self.p("a"), self.p("missing"), "rel"], "globs": [self.p("g", "*")]}
        self.assertEqual(P.expand(cat), [self.p("a"), self.p("g", "one"), self.p("g", "two")])

    def test_never_list(self):
        for p in ("/", "/usr", "/etc", "/System", "/Users", "/private/var"):
            self.assertIn(p, P._NEVER)


class Walking(Tree):
    def test_counts_files_and_bytes(self):
        write(self.p("r", "a.bin"), 100)
        write(self.p("r", "sub", "b.bin"), 50)
        write(self.p("r", "sub", "deep", "c.bin"), 5)
        (files, size, newest, found), = P.walk([self.p("r")], collect=True)
        self.assertEqual((files, size), (3, 155))
        self.assertEqual(sorted(s for _, s in found), [5, 50, 100])

    def test_links_are_not_followed(self):
        write(self.p("outside", "keep.bin"), 1000)
        os.makedirs(self.p("r"))
        try:
            os.symlink(self.p("outside"), self.p("r", "link"), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("links can't be made here")
        (files, size, _, _), = P.walk([self.p("r")], collect=True)
        self.assertEqual((files, size), (0, 0))

    def test_remove_empty_dirs_keeps_the_root(self):
        os.makedirs(self.p("r", "a", "b"))
        P.remove_empty_dirs(self.p("r"))
        self.assertTrue(os.path.isdir(self.p("r")))
        self.assertEqual(os.listdir(self.p("r")), [])


class TempEntries(Tree):
    def setUp(self):
        super().setUp()
        write(self.p("c", "old", "x.bin"), 300)
        write(self.p("c", "excl", "x.bin"), 7)
        write(self.p("c", "used", "x.bin"), 9)
        write(self.p("c", "skipme", "x.bin"), 11)
        write(self.p("c", "loose_old.bin"), 20)
        age(self.p("c"))
        write(self.p("c", "new", "x.bin"), 40, old=False)
        write(self.p("c", "loose_new.bin"), 3, old=False)

    def rows(self, **kw):
        kw.setdefault("in_use", {self.p("c", "used", "x.bin"): "tool"})
        return {r["name"]: r for r in P.temp_entries(self.p("c"), 7, ["excl"], skip=("skip*",), **kw)}

    def test_statuses(self):
        r = self.rows()
        self.assertEqual(r["old"]["status"], "clean")
        self.assertEqual(r["old"]["size"], 300)
        self.assertEqual(r["new"]["status"], "recent")
        self.assertEqual(r["excl"]["status"], "excluded")
        self.assertEqual(r["used"]["status"], "in_use")
        self.assertEqual(r["used"]["process"], "tool")
        self.assertNotIn("skipme", r)
        loose = r[P.tr(P.LOOSE)]
        self.assertEqual((loose["files"], loose["size"], loose["kept"]), (1, 20, 1))

    def test_grace_period(self):
        self.assertEqual(self.rows()["new"]["status"], "recent")
        r = {x["name"]: x for x in P.temp_entries(self.p("c"), 0, [])}
        self.assertEqual(r["new"]["status"], "clean")

    def test_loose_files_can_be_kept(self):
        r = {x["name"]: x for x in P.temp_entries(self.p("c"), 7, [P.LOOSE_TOKEN + self.p("c")])}
        self.assertEqual(r[P.tr(P.LOOSE)]["status"], "excluded")

    def test_absolute_exclusion(self):
        r = {x["name"]: x for x in P.temp_entries(self.p("c"), 7, [self.p("c", "old")])}
        self.assertEqual(r["old"]["status"], "excluded")

    def test_in_use_under_the_folders_real_path(self):
        """#68: macOS's $TMPDIR is /var/folders/…, a link to /private/var/folders/…, and psutil gives a program's
        working folder resolved: the entry it uses is still in use, and a loose file it has open is kept."""
        root, real = self.p("c"), self.p("private-c")
        orig = os.path.realpath
        with mock.patch.object(P.os.path, "realpath", side_effect=lambda x: real if x == root else orig(x)):
            r = self.rows(in_use={os.path.join(real, "used"): "Python", os.path.join(real, "loose_old.bin"): "Python"})
        self.assertEqual(r["used"]["status"], "in_use")
        self.assertEqual(r["used"]["process"], "Python")
        self.assertEqual(r["old"]["status"], "clean")
        loose = r[P.tr(P.LOOSE)]
        self.assertEqual((loose["files"], loose["kept"]), (0, 2))


def cats_for(d):
    return {
        "caches": {"label": "App caches", "group": "System", "roots": [os.path.join(d, "c")], "temp": True,
                   "default": True, "skipNames": ["skip*"]},
        "thumbs": {"label": "Thumbnail cache", "group": "System", "roots": [os.path.join(d, "t")], "default": True},
        "nothing": {"label": "Trash", "group": "System", "roots": [os.path.join(d, "missing")], "default": False},
    }


class CleanAndScan(Tree):
    def setUp(self):
        super().setUp()
        write(self.p("c", "old", "a", "x.bin"), 300)
        write(self.p("c", "excl", "x.bin"), 7)
        write(self.p("c", "skipme", "x.bin"), 11)
        write(self.p("c", "loose_old.bin"), 20)
        age(self.p("c"))
        write(self.p("c", "new", "x.bin"), 40, old=False)
        write(self.p("t", "1", "big.png"), 1000, old=False)
        write(self.p("t", "2.png"), 24, old=False)
        self.cats = cats_for(self.d)
        patch = mock.patch.object(P, "processes", return_value=[])
        patch.start()
        self.addCleanup(patch.stop)

    def test_scan_shape(self):
        with mock.patch.object(P, "in_use_paths", return_value={}):
            got = {i["id"]: i for i in P.scan(self.cats, 7, ["excl"])}
        self.assertEqual(list(got), ["caches", "thumbs", "nothing"])
        c = got["caches"]
        self.assertEqual((c["size"], c["count"]), (320, 2))
        self.assertEqual(c["keptCount"], 2)          # new, excl
        self.assertTrue(c["default"])
        self.assertEqual(got["thumbs"]["size"], 1024)
        self.assertFalse(got["nothing"]["default"])  # nothing to clean: unticked
        for k in ("id", "label", "group", "desc", "size", "count", "default", "needs_admin", "busy", "process"):
            self.assertIn(k, c)

    def test_clean_empties_contents_never_the_root(self):
        with mock.patch.object(P, "in_use_paths", return_value={}):
            r = P.clean(self.cats, ["caches", "thumbs"], 7, ["excl"])
        self.assertEqual(r["freed"], 320 + 1024)
        self.assertEqual(r["deleted"], 4)
        self.assertFalse(r["cancelled"])
        self.assertEqual(r["per"], {"caches": 320, "thumbs": 1024})
        self.assertTrue(os.path.isdir(self.p("c")))
        self.assertTrue(os.path.isdir(self.p("t")))
        self.assertEqual(os.listdir(self.p("t")), [])
        self.assertEqual(sorted(os.listdir(self.p("c"))), ["excl", "new", "skipme"])

    def test_cancel_marks_partial(self):
        for i in range(30):
            write(self.p("t", f"f{i}.bin"), 1, old=False)
        calls = {"n": 0}

        def cancel():
            calls["n"] += 1
            return calls["n"] > 3
        r = P.clean(self.cats, ["thumbs"], 7, [], cancel=cancel)
        self.assertTrue(r["cancelled"] or r["partial"] == ["thumbs"])
        self.assertTrue(os.listdir(self.p("t")))

    def test_running_program_is_matched(self):
        self.assertEqual(P.running(["firefox"], {"firefox", "bash"}), "firefox")
        self.assertFalse(P.running(["Discord"], {"bash"}))



class Engine(Tree):
    """engine/optimizer_posix.py hands the platform's results to the Windows screen's shape."""
    class Job:
        cancelled = False

        def __init__(self):
            self.msgs = []

        def progress(self, frac, text=None, force=False, **data):
            self.msgs.append((frac, text, data))

    def fake(self):
        cats = cats_for(self.d)
        m = mock.Mock()
        m.categories.return_value = cats
        m.scan.side_effect = lambda days, exclude, on_item: P.scan(cats, days, exclude, on_item)
        m.clean.side_effect = lambda ids, days, exclude, cancel, on_progress: P.clean(cats, ids, days, exclude, cancel,
                                                                                    on_progress)
        return m

    def setUp(self):
        super().setUp()
        write(self.p("t", "a.png"), 64, old=False)
        os.makedirs(self.p("c"))

    def test_clean_scan_rows(self):
        with mock.patch.object(E, "_cl", return_value=self.fake()), mock.patch.object(P, "in_use_paths", return_value={}):
            rows = E.clean_scan(self.Job(), {"days": 30, "exclude": []})
        by = {r["id"]: r for r in rows}
        self.assertEqual([r["id"] for r in rows], ["caches", "thumbs", "nothing"])
        t = by["thumbs"]
        for k in ("id", "g", "label", "size", "files", "def", "admin", "needs_admin", "busy", "desc", "paths", "temp"):
            self.assertIn(k, t)
        self.assertEqual((t["size"], t["files"], t["admin"]), (64, 1, False))
        self.assertTrue(by["caches"]["temp"])
        self.assertIn("rows", by["caches"])

    def test_clean_skips_open_apps(self):
        cats = cats_for(self.d)
        cats["thumbs"]["process"] = ["viewer"]
        m = self.fake()
        m.categories.return_value = cats
        with mock.patch.object(E, "_cl", return_value=m), mock.patch.object(P, "processes", return_value=[("viewer", 1)]):
            r = E.clean(self.Job(), ["thumbs"], {})
        self.assertEqual(r["busyCats"], ["thumbs"])
        self.assertEqual(r["freed"], 0)
        self.assertTrue(os.path.exists(self.p("t", "a.png")))

    def test_options(self):
        self.assertEqual(E._clean_opts({"days": 30, "exclude": ["a", " "]}), (30, ["a"]))
        self.assertEqual(E._clean_opts({"days": 5}), (7, []))
        self.assertEqual(E._clean_opts(None), (7, []))

    def test_boot_time_parsing(self):
        self.assertEqual(E._total_seconds("Startup finished in 3.1s (kernel) + 9.2s (userspace) = 12.345s\n"), 12.3)
        self.assertEqual(E._total_seconds("Startup finished in 1.2s (firmware) + 800ms (loader) = 1min 2.500s"), 62.5)
        self.assertEqual(E._total_seconds("... = 1500ms"), 1.5)
        self.assertIsNone(E._total_seconds("Bootup is not yet finished"))
        self.assertIsNone(E._total_seconds(""))

    def test_startup_set_raises_on_error(self):
        st = mock.Mock()
        st.set_enabled.return_value = {"ok": False, "error": "nope", "changed": []}
        with mock.patch.object(E, "_st", return_value=st):
            with self.assertRaises(RuntimeError):
                E.startup_set(["x|y"], False)
        st.set_enabled.return_value = {"ok": True, "changed": ["x|y"]}
        with mock.patch.object(E, "_st", return_value=st):
            self.assertEqual(E.startup_set(["x|y"], True)["changed"], ["x|y"])

    def test_exports_and_jobs_exist(self):
        for n in E.EXPORTS | E.JOBS:
            self.assertTrue(callable(getattr(E, n)), n)
        from stellarhub import engine
        self.assertEqual(engine.POSIX_ENGINE["optimizer"], "optimizer_posix")


class MacStartup(Tree):
    def test_parse_disabled(self):
        text = '''disabled services = {
\t"com.example.helper" => disabled
\t"com.example.on" => enabled
\t"org.old" => true
\t"org.old2" => false
}'''
        self.assertEqual(MS.parse_disabled(text), {"com.example.helper": True, "com.example.on": False,
                                                   "org.old": True, "org.old2": False})
        self.assertEqual(MS.parse_disabled(""), {})

    def test_read_plist(self):
        p = self.p("com.example.helper.plist")
        with open(p, "wb") as fh:
            plistlib.dump({"Label": "com.example.helper", "RunAtLoad": True,
                           "ProgramArguments": ["/Applications/Example.app/Contents/MacOS/helper", "--quiet"]}, fh)
        got = MS.read_plist(p)
        self.assertEqual(got["label"], "com.example.helper")
        self.assertTrue(got["atLoad"])
        self.assertFalse(got["off"])
        self.assertEqual(MS._app_name(got["program"]), "Example")
        with open(p, "wb") as fh:
            plistlib.dump({"Label": "bad label; rm -rf"}, fh)
        self.assertIsNone(MS.read_plist(p))
        with open(p, "wb") as fh:
            fh.write(b"not a plist")
        self.assertIsNone(MS.read_plist(p))

    def test_list_and_refusals(self):
        user, allu = self.p("ua"), self.p("la")
        os.makedirs(user)
        os.makedirs(allu)
        for folder, label in ((user, "com.example.mine"), (allu, "com.example.everyone"), (user, "com.apple.thing")):
            with open(os.path.join(folder, label + ".plist"), "wb") as fh:
                plistlib.dump({"Label": label, "Program": "/usr/bin/true", "RunAtLoad": True}, fh)
        with mock.patch.object(MS, "_folders", return_value=[(user, "user"), (allu, "all")]), \
                mock.patch.object(MS.os, "getuid", create=True, return_value=501), \
                mock.patch.object(MS, "_launchctl", return_value=(0, '"com.example.mine" => disabled', "")):
            items = {i["id"]: i for i in MS.list_items()["items"]}
        self.assertEqual(sorted(items), ["launchd|all|com.example.everyone", "launchd|user|com.example.mine"])
        self.assertFalse(items["launchd|user|com.example.mine"]["on"])
        self.assertTrue(items["launchd|all|com.example.everyone"]["locked"])
        self.assertFalse(items["launchd|all|com.example.everyone"]["hklm"])
        r = MS.set_enabled(["launchd|all|com.example.everyone"], False)
        self.assertFalse(r["ok"])
        self.assertFalse(MS.set_enabled(["launchd|user|bad label"], False)["ok"])

    def test_set_enabled_calls_launchctl(self):
        calls = []
        with mock.patch.object(MS.os, "getuid", create=True, return_value=501), \
                mock.patch.object(MS, "_launchctl", side_effect=lambda *a, **k: calls.append(a) or (0, "", "")), \
                mock.patch.object(MS, "_plist_of", return_value="/Users/u/Library/LaunchAgents/x.plist"):
            self.assertTrue(MS.set_enabled(["launchd|user|com.example.mine"], False)["ok"])
            self.assertEqual(calls, [("disable", "gui/501/com.example.mine")])
            calls.clear()
            self.assertTrue(MS.set_enabled(["launchd|user|com.example.mine"], True)["ok"])
            self.assertEqual(calls[0], ("enable", "gui/501/com.example.mine"))
            self.assertEqual(calls[1][0], "bootstrap")


class LinuxStartup(Tree):
    def setUp(self):
        super().setUp()
        self.user = self.p("config", "autostart")
        self.sys = self.p("xdg", "autostart")
        os.makedirs(self.user)
        os.makedirs(self.sys)
        env = {"XDG_CONFIG_HOME": self.p("config"), "XDG_STATE_HOME": self.p("state"), "XDG_CURRENT_DESKTOP": "GNOME"}
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(LS, "system_dirs", return_value=[self.sys]),
                      mock.patch.object(LS, "_units", return_value={})):
            patch.start()
            self.addCleanup(patch.stop)

    def entry(self, folder, name, **keys):
        body = {"Type": "Application", "Name": name.split(".")[0].title(), "Exec": "/usr/bin/true", **keys}
        with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
            fh.write("[Desktop Entry]\n" + "".join(f"{k}={v}\n" for k, v in body.items()))

    def items(self):
        return {i["id"]: i for i in LS.list_items()["items"]}

    def test_read_desktop(self):
        self.entry(self.user, "a.desktop", Comment="Hello = world", Hidden="false")
        d = LS.read_desktop(os.path.join(self.user, "a.desktop"))
        self.assertEqual((d["Name"], d["Comment"], d["Hidden"]), ("A", "Hello = world", "false"))
        self.assertEqual(LS.read_desktop(self.p("missing.desktop")), {})

    def test_list(self):
        self.entry(self.sys, "chat.desktop")
        self.entry(self.sys, "kdeonly.desktop", OnlyShowIn="KDE;")
        self.entry(self.sys, "pipewire.desktop")
        self.entry(self.user, "mine.desktop", **{"X-GNOME-Autostart-enabled": "false"})
        it = self.items()
        self.assertEqual(sorted(it), ["xdg|chat.desktop", "xdg|mine.desktop", "xdg|pipewire.desktop"])
        self.assertTrue(it["xdg|chat.desktop"]["on"])
        self.assertFalse(it["xdg|mine.desktop"]["on"])
        self.assertTrue(it["xdg|pipewire.desktop"]["locked"])
        self.assertEqual(it["xdg|chat.desktop"]["origin"], "autostart")

    def test_system_entry_off_and_on_again(self):
        self.entry(self.sys, "chat.desktop")
        before = read(os.path.join(self.sys, "chat.desktop"))
        self.assertTrue(LS.set_enabled(["xdg|chat.desktop"], False)["ok"])
        copy = LS.read_desktop(os.path.join(self.user, "chat.desktop"))
        self.assertEqual((copy["Hidden"], copy[LS.MARK]), ("true", "true"))
        self.assertFalse(self.items()["xdg|chat.desktop"]["on"])
        self.assertTrue(LS.set_enabled(["xdg|chat.desktop"], True)["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.user, "chat.desktop")))
        self.assertTrue(self.items()["xdg|chat.desktop"]["on"])
        self.assertEqual(read(os.path.join(self.sys, "chat.desktop")), before)

    def test_user_entry_toggles_in_place(self):
        self.entry(self.user, "mine.desktop", **{"X-GNOME-Autostart-enabled": "false"})
        self.assertTrue(LS.set_enabled(["xdg|mine.desktop"], True)["ok"])
        d = LS.read_desktop(os.path.join(self.user, "mine.desktop"))
        self.assertEqual(d["X-GNOME-Autostart-enabled"], "true")
        self.assertNotIn(LS.MARK, d)
        self.assertTrue(LS.set_enabled(["xdg|mine.desktop"], False)["ok"])
        self.assertEqual(LS.read_desktop(os.path.join(self.user, "mine.desktop"))["Hidden"], "true")

    def test_refusals_change_nothing(self):
        self.entry(self.sys, "chat.desktop")
        self.entry(self.sys, "helper.desktop", Exec="/usr/libexec/gsd-power")
        for ids in (["xdg|pipewire.desktop"], ["xdg|helper.desktop"], ["xdg|../x.desktop"], ["unit|dbus.service"],
                    ["xdg|chat.desktop", "bogus"], ["unit|rm -rf.service"]):
            self.assertFalse(LS.set_enabled(ids, False)["ok"], ids)
        self.assertEqual(os.listdir(self.user), [])

    def test_units(self):
        with mock.patch.object(LS, "_units", return_value={"syncthing.service": "enabled", "pipewire.service": "enabled",
                                                           "other.service": "disabled", "x.service": "static"}):
            it = self.items()
        self.assertEqual(sorted(it), ["unit|pipewire.service", "unit|syncthing.service"])
        self.assertTrue(it["unit|pipewire.service"]["locked"])
        runs = []

        def run(argv, **kw):
            runs.append(argv)
            return mock.Mock(returncode=0, stderr="", stdout="")
        with mock.patch.object(LS.subprocess, "run", side_effect=run):
            self.assertTrue(LS.set_enabled(["unit|syncthing.service"], False)["ok"])
        self.assertEqual(runs, [["systemctl", "--user", "disable", "syncthing.service"]])
        # ours to turn back on: listed while disabled
        with mock.patch.object(LS, "_units", return_value={"syncthing.service": "disabled"}):
            it = self.items()
        self.assertFalse(it["unit|syncthing.service"]["on"])
        with mock.patch.object(LS.subprocess, "run", side_effect=run):
            self.assertTrue(LS.set_enabled(["unit|syncthing.service"], True)["ok"])
        self.assertEqual(LS._state().get("units"), [])


if __name__ == "__main__":
    unittest.main()
