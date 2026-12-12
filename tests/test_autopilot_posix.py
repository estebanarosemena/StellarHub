"""Scheduled Tasks (Autopilot) on macOS / Linux (4.3.0): engine/autopilot.py's `if _POSIX:` branches with a stand-in
platform (presence.py), and the platform's parsers. Portable: runs on Windows too."""
import os
import tempfile
import shutil
import unittest
from types import SimpleNamespace
from unittest import mock

from stellarhub.engine import autopilot as AP
from stellarhub.platform.linux import presence as LP
from stellarhub.platform.macos import presence as MP
from stellarhub.platform.posix import presence as PP


class Job:
    cancelled = False
    id = "t"

    def __init__(self):
        self.lines = []

    def check(self):
        pass

    def log(self, line):
        self.lines.append(line)

    def progress(self, *a, **k):
        pass


class FakePresence:
    APP_PROCS = {"spotify": ["spotify"], "steam": ["steam"]}

    def __init__(self):
        self.calls = []
        self.idle = 120.0
        self.call = None

    def idle_seconds(self):
        return self.idle

    def locked(self):
        return True

    def battery_saver(self):
        return True

    def fullscreen(self):
        return 2

    def in_call(self):
        return self.call

    def wifi_ssid(self):
        return "Home"

    def metered(self):
        return None

    def downloads_dir(self):
        return "/home/you/Descargas"

    def closable(self, pr):
        return pr.pid != 1

    def open_path(self, path):
        self.calls.append(("open", path))

    def run_command(self, cmd, timeout=None):
        self.calls.append(("cmd", cmd, timeout))
        return 0, "line 1\nline 2\n"

    def sleep(self):
        self.calls.append(("sleep",))
        return True, None

    def me(self):
        return "you"

    def unavailable(self):
        return {"t": {"wifi": "no wifi here"}, "c": {"noFull": "no full screen here"}, "a": {}}


class Posix(unittest.TestCase):
    def setUp(self):
        self.pr = FakePresence()
        for p in (mock.patch.object(AP, "_POSIX", True), mock.patch.object(AP, "_presence", return_value=self.pr),
                  mock.patch.object(AP, "_admin", return_value=False)):     # never elevated on macOS / Linux
            p.start()
            self.addCleanup(p.stop)

    # ------------------------------------------------------------------------------------------- detectors
    def test_readers_ask_the_platform(self):
        self.assertEqual(AP.idle_seconds(), 120.0)
        self.pr.idle = None
        self.assertEqual(AP.idle_seconds(), 0.0)              # unknown counts as "in use" (the weekly report waits)
        self.assertFalse(AP._idle_known())
        self.assertTrue(AP.battery_saver())
        self.assertEqual(AP.fullscreen_state(), 2)
        self.assertTrue(AP.locked())
        self.assertEqual(AP.wifi_ssid(), "Home")
        self.assertIsNone(AP.metered())
        self.assertEqual(AP._downloads_dir("Downloads"), "/home/you/Descargas")
        self.assertTrue(AP._downloads_dir("Music").endswith("Music"))

    def test_a_failing_reader_never_breaks_a_tick(self):
        self.pr.battery_saver = mock.Mock(side_effect=OSError("boom"))
        self.pr.locked = mock.Mock(side_effect=RuntimeError("boom"))
        self.assertFalse(AP.battery_saver())
        self.assertIsNone(AP.locked())

    def test_power_from_psutil(self):
        with mock.patch.object(AP.psutil, "sensors_battery", return_value=None):
            self.assertEqual(AP.power(), (None, None))
        with mock.patch.object(AP.psutil, "sensors_battery", return_value=SimpleNamespace(power_plugged=False, percent=41.6)):
            self.assertEqual(AP.power(), (False, 42))
        with mock.patch.object(AP.psutil, "sensors_battery", side_effect=NotImplementedError):
            self.assertEqual(AP.power(), (None, None))

    def test_no_call_when_unknown(self):
        self.pr.call = None
        self.assertTrue(AP._eval_cond({"k": "noMeeting"}, {}, {})[0])
        self.pr.call = True
        self.assertFalse(AP._eval_cond({"k": "noMeeting"}, {}, {})[0])

    def test_metered_unknown_says_the_system(self):
        ok, why = AP._eval_cond({"k": "unmetered"}, {}, {})
        self.assertTrue(ok)
        self.assertIn("system", why["t"])

    def test_apps_by_their_names_here(self):
        procs = [SimpleNamespace(info={"name": "Spotify"}), SimpleNamespace(info={"name": "bash"})]
        with mock.patch.object(AP.psutil, "process_iter", return_value=procs):
            self.assertTrue(AP.app_running("Spotify"))
            self.assertFalse(AP.app_running("Steam"))
            self.assertFalse(AP.app_running("Any game"))
            self.assertTrue(AP.app_running("bash"))

    def test_free_space_of_a_mount_point(self):
        with mock.patch.object(AP.psutil, "disk_usage", return_value=SimpleNamespace(free=10 * 1024 ** 3)) as du:
            self.assertEqual(AP.free_gb("/media/you/USB"), 10)
            du.assert_called_with("/media/you/USB")
            AP.free_gb("C:")
            du.assert_called_with("/")

    def test_mute_is_never_touched(self):
        self.assertIsNone(AP._toast_get())
        self.assertIsNone(AP._toast_set(0))
        kind, _txt, _gb, _n = AP._act(Job(), {"k": "mute", "p": {"min": 30}}, {})
        self.assertEqual(kind, "skip")

    def test_a_stray_mute_file_does_not_stop_the_scheduler(self):
        d = tempfile.mkdtemp(prefix="sh-ap-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        f = os.path.join(d, "mute.json")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write('{"prev": 1, "until": 0, "owners": []}')
        with mock.patch.object(AP, "_mute_file", return_value=f):
            AP.restore_mute(force=True)            # must not raise (it did: winreg is None there)

    # ---------------------------------------------------------------------------------------------- actions
    def test_cleanup_maps_this_systems_categories(self):
        seen = []
        with mock.patch.object(AP, "_job", side_effect=lambda j, label, m, f, *a: seen.append((m, f, a)) or {"freed": 2 * 1024 ** 3}):
            kind, txt, gb, _ = AP._act(Job(), {"k": "clean", "p": {"cats": ["App caches", "Browser caches", "Windows temporary files"]}}, {})
            self.assertEqual(kind, "ok")
            self.assertEqual(seen[-1][2][0], ["brave", "chrome", "chromium", "edge", "firefox", "opera", "user_caches"])
            kind, txt, gb, _ = AP._act(Job(), {"k": "recycle"}, {})
            self.assertEqual(seen[-1][2][0], ["trash"])
            self.assertEqual(txt["t"], "Trash emptied ({gb} GB)")
            kind, txt, _gb, _ = AP._act(Job(), {"k": "clean", "p": {"cats": ["Windows temporary files"]}}, {})
            self.assertEqual(kind, "skip")

    def test_unattended_updates_never_ask_for_a_password(self):
        rows = [{"id": "brew:formula:wget", "mgr": "brew", "scope": "formula", "to": "2"},
                {"id": "flatpak:user:org.gimp.GIMP", "mgr": "flatpak", "scope": "user", "to": "3"},
                {"id": "flatpak:system:org.x.Y", "mgr": "flatpak", "scope": "system", "to": "1"},
                {"id": "snap:firefox", "mgr": "snap", "to": "9"}, {"id": "mas:1", "mgr": "mas", "to": "1"}]
        sent = []

        def job(j, label, m, f, *a):
            if f == "scan_apps":
                return {"items": [dict(r) for r in rows]}
            sent.append([i["id"] for i in a[0]])
            return {"items": [{"st": "done"} for _ in a[0]]}
        with mock.patch.object(AP, "_job", side_effect=job), mock.patch.object(AP, "_settings", return_value={}):
            j = Job()
            kind, txt, _gb, n = AP._act(j, {"k": "apps", "p": {"scope": "all"}}, {})
        self.assertEqual(sent, [["brew:formula:wget", "flatpak:user:org.gimp.GIMP"]])
        self.assertEqual((kind, n), ("skip", 2))
        self.assertEqual(txt["v"]["total"], 5)
        self.assertTrue(any("password" in ln for ln in j.lines))

    def test_system_updates_are_only_looked_for(self):
        calls = []
        with mock.patch.object(AP, "_job", side_effect=lambda j, l, m, f, *a: calls.append(f) or {"updates": [1, 2, 3]}):
            kind, txt, _gb, _n = AP._act(Job(), {"k": "winUpd", "p": {"mode": "install"}}, {})
        self.assertEqual((kind, calls), ("ok", ["scan_windows"]))
        self.assertEqual(txt["t"], "{n} system updates available")

    def test_close_open_and_command(self):
        procs = [SimpleNamespace(info={"name": "spotify"}, pid=1, terminate=mock.Mock()),
                 SimpleNamespace(info={"name": "spotify"}, pid=50, terminate=mock.Mock())]
        with mock.patch.object(AP.psutil, "process_iter", return_value=procs), mock.patch.object(AP.psutil, "wait_procs"):
            kind, txt, _gb, _n = AP._act(Job(), {"k": "closeApp", "p": {"app": "Spotify"}}, {})
        self.assertEqual(kind, "ok")
        procs[0].terminate.assert_not_called()            # not closable (the desktop's, another user's…)
        procs[1].terminate.assert_called_once()
        d = tempfile.mkdtemp(prefix="sh-ap-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        kind, _t, _g, _n = AP._act(Job(), {"k": "openApp", "p": {"path": d}}, {})
        self.assertEqual((kind, self.pr.calls[-1]), ("ok", ("open", d)))
        j = Job()
        kind, txt, _g, _n = AP._act(j, {"k": "cmd", "p": {"cmd": "echo hi"}}, {"after": {"limit": 2}})
        self.assertEqual((kind, self.pr.calls[-1]), ("ok", ("cmd", "echo hi", 120.0)))
        self.assertEqual(j.lines, ["line 1", "line 2"])

    def test_sleep_only(self):
        kind, _t, _g, _n = AP._act(Job(), {"k": "power", "p": {"what": "restart"}}, {})
        self.assertEqual(kind, "skip")
        kind, txt, _g, _n = AP._act(Job(), {"k": "power", "p": {"what": "sleep", "count": 0}}, {})
        self.assertEqual((kind, txt["t"], self.pr.calls[-1]), ("ok", "the computer went to sleep", ("sleep",)))

    def test_scan_disk_names_the_mount_point(self):
        st = SimpleNamespace(scan_private=mock.Mock(return_value=None), _compare=mock.Mock(return_value={"prev": None}))
        with mock.patch.object(AP, "_storage", return_value=st):
            kind, txt, _g, _n = AP._act(Job(), {"k": "scanDisk", "p": {"drive": "/media/you/USB"}}, {})
        self.assertEqual(st.scan_private.call_args[0][1], "/media/you/USB")
        self.assertEqual(txt["v"]["drive"], "/media/you/USB")

    # ----------------------------------------------------------------------------------------- capabilities
    def test_what_the_editor_offers(self):
        with mock.patch.object(AP, "_engine_has", return_value=True):
            na = AP._caps()
        for k in ("drvScan", "drvInstall", "store", "defender", "restore", "sfc", "net", "explorer", "plan", "game", "mute"):
            self.assertIn(k, na["a"], k)
        for k in ("clean", "recycle", "apps", "winUpd", "quar", "closeApp", "openApp", "cmd", "power", "oldDl"):
            self.assertNotIn(k, na["a"], k)
        self.assertEqual(set(na["t"]), {"shutdown", "newDrivers", "wifi"})
        self.assertEqual(set(na["c"]), {"admin", "noFull"})
        self.assertTrue(all(isinstance(v, dict) and v.get("t") for s in na.values() for v in s.values()))

    def test_downloads_safety(self):
        home = tempfile.mkdtemp(prefix="sh-home-")
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        for d in ("Downloads", "Documents", "Downloads/inner", ".config/x", "Library/Caches"):
            os.makedirs(os.path.join(home, d))
        with mock.patch.object(os.path, "expanduser", side_effect=lambda p: p.replace("~", home)):
            self.assertTrue(AP._posix_downloads_ok(os.path.join(home, "Downloads")))
            self.assertFalse(AP._posix_downloads_ok(home))
            self.assertFalse(AP._posix_downloads_ok(os.path.join(home, ".config", "x")))
            self.assertFalse(AP._posix_downloads_ok(os.path.join(home, "Library", "Caches")))
            self.assertFalse(AP._posix_downloads_ok(os.path.dirname(home)))


class Parsers(unittest.TestCase):
    def test_macos(self):
        self.assertAlmostEqual(MP.parse_idle('  |   "HIDIdleTime" = 12500000000\n'), 12.5)
        self.assertIsNone(MP.parse_idle(""))
        users = '"IOConsoleUsers" = ({"kCGSSessionOnConsoleKey"=Yes,"CGSSessionScreenIsLocked"=Yes,"kCGSSessionUserNameKey"="you"})'
        self.assertTrue(MP.parse_locked(users))
        self.assertFalse(MP.parse_locked(users.replace('"CGSSessionScreenIsLocked"=Yes,', "")))
        self.assertIsNone(MP.parse_locked(""))
        self.assertTrue(MP.parse_low_power("System-wide power settings:\n lowpowermode         1\n"))
        self.assertFalse(MP.parse_low_power(" lowpowermode         0\n"))

    def test_linux(self):
        self.assertEqual(LP.parse_gdbus_uint("(uint64 93321,)"), 93321)
        self.assertIsNone(LP.parse_gdbus_uint("Error: GDBus.Error"))
        self.assertTrue(LP.parse_busctl_bool("b true\n"))
        self.assertFalse(LP.parse_busctl_bool("b false"))
        self.assertIsNone(LP.parse_busctl_bool(""))
        self.assertEqual(LP.parse_active_window("_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00007"), "0x3a00007")
        self.assertIsNone(LP.parse_active_window("_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0"))
        self.assertEqual(LP.parse_nmcli_wifi("no:Neighbour\nyes:Home\\:5G\n"), "Home:5G")
        self.assertIsNone(LP.parse_nmcli_wifi("no:Neighbour\n"))
        self.assertEqual(LP.parse_nmcli_devices("wlan0:connected\nlo:connected (externally)\neth0:unavailable\n"), ["wlan0"])
        self.assertTrue(LP.parse_metered("yes (guessed)"))
        self.assertFalse(LP.parse_metered("no"))
        self.assertIsNone(LP.parse_metered("unknown"))
        self.assertEqual(LP.parse_user_dirs('XDG_DOWNLOAD_DIR="$HOME/Descargas"\n', "/home/you"), "/home/you/Descargas")
        self.assertIsNone(LP.parse_user_dirs('XDG_DOWNLOAD_DIR="$HOME/"\n', "/home/you"))

    def test_linux_camera(self):
        root = tempfile.mkdtemp(prefix="sh-proc-")
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        fd = os.path.join(root, "123", "fd")
        os.makedirs(fd)
        uid = os.stat(root).st_uid
        with mock.patch.object(LP.os, "readlink", side_effect=lambda p: "/dev/video0" if p.endswith("4") else "/dev/null"):
            open(os.path.join(fd, "3"), "w").close()
            self.assertFalse(LP.camera_in_use(root, uid))
            open(os.path.join(fd, "4"), "w").close()
            self.assertTrue(LP.camera_in_use(root, uid))
            self.assertFalse(LP.camera_in_use(root, uid + 1))

    def test_closable(self):
        me = SimpleNamespace(pid=os.getpid(), username=lambda: "you", name=lambda: "python", exe=lambda: "/usr/bin/python3")
        app = SimpleNamespace(pid=999999, username=lambda: "you", name=lambda: "spotify", exe=lambda: "/usr/share/spotify/spotify")
        mine = SimpleNamespace(pid=999998, username=lambda: "you", name=lambda: "Spotify", exe=lambda: "/Applications/Spotify.app/Contents/MacOS/Spotify")
        shell = SimpleNamespace(pid=999997, username=lambda: "you", name=lambda: "gnome-shell", exe=lambda: "/opt/gnome-shell")
        other = SimpleNamespace(pid=999996, username=lambda: "root", name=lambda: "x", exe=lambda: "/opt/x")
        with mock.patch.object(PP, "me", return_value="you"):
            self.assertFalse(PP.closable(me))
            self.assertFalse(PP.closable(app))           # under /usr/share: a system package's program
            self.assertTrue(PP.closable(mine))
            self.assertFalse(PP.closable(shell))
            self.assertFalse(PP.closable(other))


if __name__ == "__main__":
    unittest.main()
