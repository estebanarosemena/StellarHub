"""4.3.0: App Hangar with the real tools on the CI runners (macos-latest with Homebrew; ubuntu-latest with Flatpak,
which .github/workflows/tests.yml installs without Flathub). Skipped unless STELLARHUB_PKG_LIVE=1, which only that
workflow sets: these ask the network and really install inside the runner (never on anyone's computer).

- status / setup: Homebrew is found; on Linux Flatpak is found, Flathub is missing, and setup("flathub") adds it for
  the user (no password).
- search: a catalog app's package is among the results, in the page's shape.
- install, through the engine (engine/hangar.py install, as the page calls it): macOS a small formula, Linux a small
  Flathub app; the next scan lists it as installed.
- macOS: a cask whose installer asks for the password (a .pkg) is NOT started: Terminal is offered instead.
- Linux: a distribution tool already there (git) is skipped without asking for anything."""
import json
import os
import time
import unittest

from stellarhub import platform

LIVE = os.environ.get("STELLARHUB_PKG_LIVE") == "1"
MAC = platform.OS == "macos"
# small and quick: GNU hello (a bottle, < 1 MB) and Flatseal (Flathub, verified; it brings the GNOME runtime)
APP = "formula:hello" if MAC else "flatpak:com.github.tchx84.Flatseal"
FIND = ("rectangle", "cask:rectangle") if MAC else ("flatseal", "flatpak:com.github.tchx84.Flatseal")


class Job:
    cancelled = False

    def __init__(self):
        self.data, self.lines = {}, []

    def log(self, line):
        self.lines.append(line)
        print("   |", line[:160], flush=True)

    def progress(self, *a, **k):
        pass

    def check(self):
        pass


@unittest.skipUnless(LIVE and platform.POSIX, "the real package managers: CI only (STELLARHUB_PKG_LIVE=1)")
class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pk = platform.get("packages")
        # (as test_packages_live: the real HOME, which Homebrew and Flatpak's user installation need)
        cls._env = dict(os.environ)
        if os.environ.get("STELLARHUB_TEST_REAL_HOME"):
            os.environ["HOME"] = os.environ["STELLARHUB_TEST_REAL_HOME"]
            for v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
                os.environ.pop(v, None)

    @classmethod
    def tearDownClass(cls):
        os.environ.clear()
        os.environ.update(cls._env)

    def test_1_status_and_setup(self):
        st = self.pk.hangar_status()
        print("\nhangar_status:", json.dumps(st), flush=True)
        self.assertTrue(st["found"], st)
        if MAC:
            self.assertEqual(st["tool"], "brew")
            self.assertIsNone(st["setup"])
            return
        self.assertEqual(st["tool"], "flatpak")
        if st["setup"] == "flathub":
            from stellarhub.engine import hangar
            t0 = time.monotonic()
            r = hangar.setup(Job(), "flathub")
            print(f"setup('flathub') in {time.monotonic() - t0:.1f} s:", json.dumps(r), flush=True)
            self.assertEqual(r["state"], "done", r)
            st = r["status"]["pkg"]
        self.assertIsNone(st["setup"], st)
        self.assertEqual(st["remote"], "user", st)

    def test_2_search(self):
        t0 = time.monotonic()
        r = self.pk.hangar_search(Job(), FIND[0])
        took = time.monotonic() - t0
        items = r["items"] if isinstance(r, dict) else r
        print(f"\nhangar_search({FIND[0]!r}) in {took:.1f} s: {len(items)}", flush=True)
        for x in items[:10]:
            print("  ", json.dumps(x), flush=True)
        self.assertIn(FIND[1], [x["id"] for x in items])
        for x in items:
            self.assertTrue({"id", "name", "version", "source"} <= set(x), x)
            json.dumps(x)
        self.assertLess(took, 120)

    def test_3_install_through_the_engine(self):
        from stellarhub.engine import hangar
        item = {"id": APP, "name": APP.split(":")[-1], "pkg": APP, "source": "brew" if MAC else "flathub"}
        t0 = time.monotonic()
        res = hangar.install(Job(), [item], {"skipInstalled": True, "run": "ci-live"})
        print(f"\ninstall({APP}) in {time.monotonic() - t0:.1f} s:", json.dumps(res), flush=True)
        self.assertIn(res["items"][0]["st"], ("done", "skip"), res)
        self.assertFalse(res["dry"])
        r = hangar.scan_installed(Job(), [[APP, item["name"], APP]])
        print("scan_installed:", json.dumps({k: r[k] for k in ("installed", "winget")}), flush=True)
        self.assertIn(APP, r["installed"])

    @unittest.skipUnless(MAC, "macOS")
    def test_4_a_pkg_installer_goes_to_terminal(self):
        """zoom's cask ships a .pkg (sudo): the engine says so before anything starts, and offers Terminal."""
        state, msg, extra = self.pk.hangar_install(Job(), "cask:zoom")
        print("\ncask:zoom ->", state, msg, json.dumps(extra), flush=True)
        self.assertEqual(state, "fail")
        self.assertTrue(extra.get("terminal"), extra)
        self.assertFalse(os.path.exists("/Applications/zoom.us.app"))
        # (what "Open in Terminal" copies; not opened here: a window on the runner)
        from stellarhub.platform.posix import apps
        self.assertTrue(apps.brew_command("cask", "zoom").endswith("brew install --cask zoom"))

    @unittest.skipIf(MAC, "Linux")
    def test_4_a_distribution_tool_already_there_is_skipped(self):
        state, msg, extra = self.pk.hangar_install(Job(), "native:git:git|git|git|git")
        print("\nnative git ->", state, msg, json.dumps(extra), flush=True)
        self.assertEqual(state, "skip")


if __name__ == "__main__":
    unittest.main()
