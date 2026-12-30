"""Program Remover on macOS / Linux (4.3.0), the system's side: platform/posix/uninstall.py (what may be offered as a
leftover, the quarantine), platform/macos/uninstall.py and platform/linux/uninstall.py (listing, leftovers, the
package simulation). Portable: a temporary home and the tools' answers as text."""
import json
import os
import plistlib
import shutil
import tempfile
import unittest
from unittest import mock

from stellarhub.platform.linux import uninstall as L
from stellarhub.platform.macos import uninstall as M
from stellarhub.platform.posix import uninstall as U


def write(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


class Home(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="sh-uninst-"))
        self.home = os.path.join(self.d, "home")
        os.makedirs(self.home)
        self.data = os.path.join(self.d, "data")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        for p in (mock.patch.object(U, "home", return_value=self.home),
                  mock.patch.object(U._app_paths, "data_dir", return_value=self.data)):
            p.start()
            self.addCleanup(p.stop)

    def h(self, *a):
        return os.path.join(self.home, *a)


class Rules(Home):
    def test_offerable(self):
        allowed = [self.h("Library", "Caches")]
        write(self.h("Library", "Caches", "com.x.app", "a"))
        self.assertEqual(U.offerable(self.h("Library", "Caches", "com.x.app"), allowed), (True, ""))
        self.assertEqual(U.offerable(self.h("Library", "Caches"), allowed)[1], "root")
        self.assertEqual(U.offerable(self.h("Documents", "x"), allowed)[1], "outside")
        self.assertEqual(U.offerable(os.path.join(self.d, "elsewhere"), allowed)[1], "outside")
        self.assertEqual(U.offerable(self.h("Library", "Caches", "gone"), allowed)[1], "missing")
        self.assertEqual(U.offerable(self.home, allowed)[1], "root")

    def test_generic_names(self):
        for n in ("Google", "Microsoft", "cache", "app", "abc", "", "Mozilla"):
            self.assertTrue(U.generic(n), n)
        for n in ("Spotify", "obsidian", "com.spotify.client"):
            self.assertFalse(U.generic(n), n)

    def test_measure(self):
        write(self.h("f", "a"), b"12345")
        write(self.h("f", "s", "b"), b"123")
        self.assertEqual(U.measure(self.h("f")), ("folder", 8, 2))
        self.assertEqual(U.measure(self.h("f", "a")), ("file", 5, 1))
        self.assertEqual(U.measure(self.h("nope"))[0], "missing")


class Quarantine(Home):
    def items(self):
        write(self.h("Library", "Caches", "com.x.app", "big"), b"0" * 100)
        write(self.h("Library", "Preferences", "com.x.app.plist"), b"0" * 10)
        return [U.item(self.h("Library", "Caches", "com.x.app"), "high", "", "Caches"),
                U.item(self.h("Library", "Preferences", "com.x.app.plist"), "high", "", "Preferences")]

    def test_round_trip(self):
        its = self.items()
        r = U.put_away("X", its)
        self.assertEqual((len(r["ok"]), r["failed"], r["freed"]), (2, [], 110))
        self.assertFalse(os.path.exists(its[0]["path"]))
        ss = U.q_sessions()
        self.assertEqual([(s["program"], s["count"], s["size"]) for s in ss], [("X", 2, 110)])
        self.assertEqual(U.q_stats(), {"sessions": 1, "size": 110, "count": 2})
        # one back; the place of the other is taken meanwhile: it stays in the quarantine
        write(its[1]["path"], b"new")
        res = U.q_restore(r["session"])
        self.assertEqual(res["restored"], [its[0]["path"]])
        self.assertEqual(res["failed"], [{"path": its[1]["path"], "error": "exists"}])
        self.assertTrue(os.path.isfile(os.path.join(its[0]["path"], "big")))
        with open(its[1]["path"], "rb") as fh:
            self.assertEqual(fh.read(), b"new")           # never overwritten
        self.assertEqual(U.q_sessions()[0]["count"], 1)
        self.assertTrue(U.q_delete(r["session"]))
        self.assertEqual(U.q_sessions(), [])

    def test_restore_only_some_and_empty(self):
        its = self.items()
        r = U.put_away("X", its)
        U.q_restore(r["session"], only=[its[1]["path"]])
        self.assertTrue(os.path.isfile(its[1]["path"]))
        self.assertFalse(os.path.exists(its[0]["path"]))
        self.assertEqual(U.q_empty(), 1)

    def test_restore_none_of_them(self):
        its = self.items()
        r = U.put_away("X", its)
        self.assertEqual(U.q_restore(r["session"], only=[]), {"restored": [], "failed": []})
        self.assertFalse(any(os.path.exists(i["path"]) for i in its))
        self.assertEqual(U.q_sessions()[0]["count"], 2)

    def test_modes(self):
        its = self.items()
        trashed = []
        r = U.put_away("X", its[:1], mode="recycle", trash=lambda p: trashed.append(p) or True)
        self.assertEqual((trashed, r["session"]), ([its[0]["path"]], None))
        r = U.put_away("X", its[1:], mode="delete")
        self.assertFalse(os.path.exists(its[1]["path"]))
        self.assertEqual(U.q_sessions(), [])
        r = U.put_away("X", [{"path": self.h("gone"), "size": 1}])
        self.assertEqual((r["ok"], r["session"]), ([self.h("gone")], None))
        r = U.put_away("X", [{"path": self.h("Library"), "size": 1}], mode="recycle", trash=lambda p: False)
        self.assertEqual(len(r["failed"]), 1)

    def test_bad_session_ids(self):
        for sid in ("..", "../x", "", None):
            with self.assertRaises((ValueError, KeyError)):
                U.q_restore(sid)

    def test_purge(self):
        its = self.items()
        r = U.put_away("X", its)
        self.assertEqual(U.q_purge(0), 0)
        self.assertEqual(U.q_purge(30), 0)
        m = os.path.join(U.q_root(), r["session"], "manifest.json")
        with open(m, encoding="utf-8") as fh:
            d = json.load(fh)
        d["t"] -= 31 * 86400
        with open(m, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
        self.assertEqual(U.q_purge(30), 1)


class Mac(Home):
    def app(self, folder, name, bid, receipt=False):
        p = os.path.join(self.d, folder, name + ".app")
        write(os.path.join(p, "Contents", "Info.plist"), plistlib.dumps(
            {"CFBundleIdentifier": bid, "CFBundleName": name, "CFBundleShortVersionString": "1.2", "CFBundleIconFile": "AppIcon"}))
        if receipt:
            write(os.path.join(p, "Contents", "_MASReceipt", "receipt"))
        return p

    def test_listing_and_sources(self):
        a = self.app("Applications", "Spotify", "com.spotify.client")
        self.app("Applications", "Safari", "com.apple.Safari")
        self.app("Applications", "Pages", "com.apple.iWork.Pages", receipt=True)
        self.app(os.path.join("Applications", "Utilities"), "Tool", "org.tool.Tool")
        found = M.find_apps([os.path.join(self.d, "Applications")])
        self.assertEqual(sorted(os.path.basename(x) for x in found), ["Pages.app", "Safari.app", "Spotify.app", "Tool.app"])
        progs = {os.path.basename(p): M.program(p, M.read_app(p), {"Spotify.app": "spotify"}.get(os.path.basename(p)))
                 for p in found}
        self.assertEqual(progs["Spotify.app"]["source"], "cask")
        self.assertEqual(progs["Spotify.app"]["cask"], "spotify")
        self.assertEqual(progs["Spotify.app"]["publisher"], "spotify")
        self.assertEqual(progs["Pages.app"]["source"], "appstore")
        self.assertFalse(progs["Pages.app"]["protected"])
        self.assertTrue(progs["Safari.app"]["protected"])
        self.assertEqual(progs["Tool.app"]["version"], "1.2")
        self.assertEqual(progs["Spotify.app"]["id"], "app|" + a)

    def test_parse_casks(self):
        txt = json.dumps({"formulae": [], "casks": [
            {"token": "visual-studio-code", "artifacts": [{"app": ["Visual Studio Code.app"]}, {"zap": [{"trash": []}]}]},
            {"token": "firefox", "artifacts": [{"uninstall": []}, {"app": [{"target": "/Applications/Firefox.app"}]}]},
            {"token": "font-x", "artifacts": [{"font": ["x.ttf"]}]}]})
        self.assertEqual(M.parse_casks(txt), {"Visual Studio Code.app": "visual-studio-code", "Firefox.app": "firefox"})
        self.assertEqual(M.parse_casks("nope"), {})
        self.assertTrue(M.valid_cask("visual-studio-code"))
        self.assertFalse(M.valid_cask("x; rm -rf ~"))
        self.assertFalse(M.valid_cask("-rf"))

    def test_leftovers_by_exact_id(self):
        lib = self.h("Library")
        bid = "com.spotify.client"
        for rel in ("Application Support/com.spotify.client/x", "Caches/com.spotify.client/x", "Preferences/com.spotify.client.plist",
                    "Preferences/ByHost/com.spotify.client.ABCD.plist", "Containers/com.spotify.client/x",
                    "Group Containers/2FNC3A47ZF.com.spotify.client/x", "Saved Application State/com.spotify.client.savedState/x",
                    "HTTPStorages/com.spotify.client.binarycookies", "LaunchAgents/com.spotify.client.startuphelper.plist",
                    "Application Support/Spotify/y", "Caches/com.spotify.clientX/x", "Application Support/Google/z",
                    "Caches/com.spotify.client.helper/x"):
            write(os.path.join(lib, rel))
        prog = {"id": "app|/Applications/Spotify.app", "name": "Spotify", "bid": bid}
        helper = {"id": "app|/Applications/Spotify Helper.app", "name": "Spotify Helper", "bid": "com.spotify.client.helper"}
        items = M.leftovers(prog, [prog, helper])
        got = {os.path.relpath(i["path"], lib).replace(os.sep, "/"): i["conf"] for i in items}
        self.assertEqual(got, {
            "Application Support/com.spotify.client": "high", "Caches/com.spotify.client": "high",
            "Preferences/com.spotify.client.plist": "high", "Preferences/ByHost/com.spotify.client.ABCD.plist": "high",
            "Containers/com.spotify.client": "high", "Group Containers/2FNC3A47ZF.com.spotify.client": "high",
            "Saved Application State/com.spotify.client.savedState": "high",
            "HTTPStorages/com.spotify.client.binarycookies": "high",
            "LaunchAgents/com.spotify.client.startuphelper.plist": "high",
            "Application Support/Spotify": "low"})
        self.assertTrue(all(i["blocked"] is None for i in items))

    def test_no_name_match_when_another_app_is_named_alike(self):
        write(self.h("Library", "Application Support", "Code", "x"))
        prog = {"id": "a", "name": "Code", "bid": "com.microsoft.VSCode"}
        self.assertEqual(M.leftovers(prog, [prog]), [])           # "code" is generic
        write(self.h("Library", "Application Support", "Obsidian", "x"))
        prog = {"id": "a", "name": "Obsidian", "bid": "md.obsidian"}
        other = {"id": "b", "name": "obsidian", "bid": "x.y.z"}
        self.assertEqual(M.leftovers(prog, [prog, other]), [])

    def test_uninstall_ways(self):
        p = self.app("Applications", "Tool", "org.tool.Tool")
        prog = M.program(p, M.read_app(p))
        with mock.patch.object(M, "running", return_value="Tool"):
            self.assertEqual(M.uninstall(None, prog, trash=lambda x: True)[0], "fail")
        with mock.patch.object(M, "running", return_value=None):
            self.assertEqual(M.uninstall(None, prog, trash=lambda x: True), ("done", None, {"how": "trash"}))
            self.assertEqual(M.uninstall(None, prog, trash=lambda x: False)[0], "fail")
            prot = dict(prog, protected="Part of macOS")
            self.assertEqual(M.uninstall(None, prot, trash=lambda x: True), ("fail", "Part of macOS", {}))
            cask = dict(prog, cask="tool")
            with mock.patch.object(M.P, "which", return_value="/opt/homebrew/bin/brew"), \
                    mock.patch.object(M.P, "stream", return_value=(0, "")) as st:
                self.assertEqual(M.uninstall(None, cask)[0], "done")
                self.assertEqual(st.call_args[0][0], ["/opt/homebrew/bin/brew", "uninstall", "--cask", "tool"])


class Linux(Home):
    def test_parsers(self):
        self.assertEqual(L.parse_flatpak_list("org.mozilla.firefox\tFirefox\t131.0\tsystem\ncom.spotify.Client\tSpotify\t1.2\tuser\n"
                                              "bad id\tx\n"),
                         [("org.mozilla.firefox", "Firefox", "131.0", "system"), ("com.spotify.Client", "Spotify", "1.2", "user")])
        snap = ("Name                       Version           Rev    Tracking         Publisher      Notes\n"
                "core22                     20240111          1122   latest/stable    canonical**    base\n"
                "firefox                    131.0-1           5091   latest/stable/…  mozilla**      -\n"
                "gnome-42-2204              0+git.510a601     176    latest/stable    canonical**    -\n"
                "snapd                      2.63              21759  latest/stable    canonical**    snapd\n"
                "spotify                    1.2.42            80     latest/stable    spotify✓       -\n")
        self.assertEqual(L.parse_snap_list(snap), [("firefox", "131.0-1", "mozilla"), ("spotify", "1.2.42", "spotify")])
        self.assertEqual(L.parse_owners("libreoffice-calc: /usr/share/applications/libreoffice-calc.desktop\n"
                                        "dpkg-query: no path found matching pattern /x.desktop\n", "deb"),
                         {"/usr/share/applications/libreoffice-calc.desktop": "libreoffice-calc"})
        self.assertEqual(L.parse_owners("/usr/share/applications/gimp.desktop is owned by gimp 2.10.38-1\n", "arch"),
                         {"/usr/share/applications/gimp.desktop": "gimp"})
        self.assertEqual(L.parse_dpkg_query("sl\t5.02-1\tno\toptional\t60\nbash\t5.2\tyes\trequired\t7000\n"),
                         {"sl": ("5.02-1", False, 61440), "bash": ("5.2", True, 7168000)})
        self.assertEqual(L.parse_rpm_test("error: Failed dependencies:\n\tlibfoo.so.1()(64bit) is needed by (installed) bar-1.2-3.fc40.x86_64\n"),
                         ["bar"])
        self.assertEqual(L.parse_pacman_print("sl-5.05-4\n"), ["sl"])

    def test_appimages_and_their_menu_entries(self):
        a = self.h("Applications", "Obsidian-1.5.3.AppImage")
        write(a)
        write(self.h("Downloads", "notes.txt"))
        write(self.h("Downloads", "krita-5.2.2-x86_64.appimage"))
        found = {x["name"]: x for x in L.appimages([self.h("Applications"), self.h("Downloads"), self.h("missing")])}
        self.assertEqual(sorted(found), ["Obsidian", "krita"])
        apps = self.h(".local", "share", "applications")
        write(os.path.join(apps, "appimagekit-obsidian.desktop"), f'[Desktop Entry]\nName=Obsidian\nExec="{a}" %U\n'.encode())
        write(os.path.join(apps, "other.desktop"), b"[Desktop Entry]\nName=Other\nExec=/usr/bin/other\n")
        self.assertEqual(L.desktop_entries_for(a, apps), [os.path.join(apps, "appimagekit-obsidian.desktop")])
        gone = []
        prog = found["Obsidian"]
        self.assertEqual(L.uninstall(None, prog, trash=lambda p: gone.append(p) or True)[0], "done")
        self.assertEqual([os.path.normpath(g) for g in gone], [a, os.path.join(apps, "appimagekit-obsidian.desktop")])

    def test_desktop_visibility(self):
        write(self.h("a.desktop"), b"[Desktop Entry]\nType=Application\nName=Calc\n[Desktop Action new]\nName=New\n")
        write(self.h("b.desktop"), b"[Desktop Entry]\nName=Hidden\nNoDisplay=true\n")
        self.assertEqual(L.read_desktop_name(self.h("a.desktop")), ("Calc", True))
        self.assertEqual(L.read_desktop_name(self.h("b.desktop")), ("Hidden", False))

    def test_simulation_blocks_the_desktop(self):
        prog = {"package": "gnome-calculator", "family": "deb"}
        with mock.patch.object(L.P, "which", side_effect=lambda n: "/usr/bin/" + n), \
                mock.patch.object(L.P, "run", side_effect=[(0, "Remv ubuntu-desktop [1.5]\nRemv gnome-calculator [46]\n", ""),
                                                           (0, "ubuntu-desktop\t1.5\tno\toptional\t1\ngnome-calculator\t46\tno\toptional\t1\n", "")]):
            sim = L.simulate(prog)
        self.assertFalse(sim["ok"])
        self.assertEqual(sim["protected"], ["ubuntu-desktop"])
        self.assertIn("ubuntu-desktop", sim["reason"])
        with mock.patch.object(L.P, "which", side_effect=lambda n: "/usr/bin/" + n), \
                mock.patch.object(L.P, "run", side_effect=[(0, "Remv sl [5]\n", ""), (0, "sl\t5\tno\toptional\t1\n", "")]):
            self.assertEqual(L.simulate({"package": "sl", "family": "deb"})["removes"], ["sl"])
        self.assertFalse(L.simulate({"package": "x; rm", "family": "deb"})["ok"])
        self.assertFalse(L.simulate({"package": "sl", "family": "suse"})["ok"])

    def test_package_removal_goes_through_the_password_window(self):
        prog = {"id": "pkg|sl", "source": "package", "package": "sl", "family": "deb", "protected": ""}
        which = lambda n: "/usr/bin/" + n
        with mock.patch.object(L, "simulate", return_value={"ok": True, "removes": ["sl"]}), \
                mock.patch.object(L.P, "which", side_effect=which), mock.patch.object(L.P, "stream", return_value=(0, "")) as st:
            self.assertEqual(L.uninstall(None, prog)[0], "done")
        self.assertEqual(st.call_args[0][0], ["/usr/bin/pkexec", "/usr/bin/apt-get", "remove", "-y", "sl"])
        with mock.patch.object(L, "simulate", return_value={"ok": True, "removes": ["sl"]}), \
                mock.patch.object(L.P, "which", side_effect=which), mock.patch.object(L.P, "stream", return_value=(126, "")):
            self.assertIn("permission", L.uninstall(None, prog)[1])
        with mock.patch.object(L, "simulate", return_value={"ok": False, "reason": "no"}), mock.patch.object(L.P, "stream") as st:
            self.assertEqual(L.uninstall(None, prog)[0], "fail")
            st.assert_not_called()
        with mock.patch.dict(os.environ, {"STELLARHUB_TEST_SUDO": "1"}), mock.patch.object(L.P, "which", side_effect=which):
            self.assertEqual(L.remove_command("sl", "arch"), ["/usr/bin/sudo", "-n", "/usr/bin/pacman", "-R", "--noconfirm", "sl"])

    def test_flatpak_and_snap_commands(self):
        which = lambda n: "/usr/bin/" + n
        with mock.patch.object(L.P, "which", side_effect=which), mock.patch.object(L.P, "stream", return_value=(0, "")) as st:
            L.uninstall(None, {"id": "f", "source": "flatpak", "app": "org.gimp.GIMP", "installation": "system", "protected": ""})
            self.assertEqual(st.call_args[0][0], ["/usr/bin/flatpak", "uninstall", "--system", "-y", "--noninteractive", "org.gimp.GIMP"])
            L.uninstall(None, {"id": "s", "source": "snap", "app": "spotify", "protected": ""})
            self.assertEqual(st.call_args[0][0], ["/usr/bin/snap", "remove", "spotify"])
            st.reset_mock()
            self.assertEqual(L.uninstall(None, {"id": "f", "source": "flatpak", "app": "bad id", "protected": ""})[0], "fail")
            st.assert_not_called()

    def test_leftovers(self):
        write(self.h(".var", "app", "org.gimp.GIMP", "config", "x"))
        write(self.h(".config", "GIMP", "x"))
        write(self.h(".config", "google-chrome", "x"))
        write(self.h(".cache", "sl", "x"))
        prog = {"id": "flatpak|org.gimp.GIMP", "name": "GIMP", "source": "flatpak", "app": "org.gimp.GIMP"}
        got = {os.path.relpath(i["path"], self.home).replace(os.sep, "/"): i["conf"] for i in L.leftovers(prog, [prog])}
        self.assertEqual(got, {".var/app/org.gimp.GIMP": "high", ".config/GIMP": "low"})
        pkg = {"id": "pkg|sl", "name": "Steam Locomotive", "source": "package", "package": "slx"}
        self.assertEqual(L.leftovers(pkg, [pkg]), [])
        chrome = {"id": "pkg|google-chrome-stable", "name": "Google Chrome", "source": "package", "package": "google-chrome-stable"}
        self.assertEqual(L.leftovers(chrome, [chrome]), [])     # ~/.config/google-chrome: not named exactly


if __name__ == "__main__":
    unittest.main()
