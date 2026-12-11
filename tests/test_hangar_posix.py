"""4.3.0: App Hangar on macOS and Linux (platform/posix/apps.py, the hangar_* functions of platform/{macos,linux}/
packages.py and engine/hangar.py's POSIX paths).

- References are checked against their source's own format before anything runs (no shell, ever).
- macOS: what Homebrew installed plus the catalog's apps already in /Applications; a cask whose installer is a .pkg
  is never started here (it asks for the password): the row offers Terminal.
- Linux: Flathub in the user's installation (the remote is added for the user when missing, no root); the
  distribution's packages through PackageKit or pkexec pacman (polkit asks).
- engine/hangar.py: Windows paths untouched; on POSIX the catalog ids map to their references, search results are
  marked installed, the dry run installs nothing, kits keep package references.
Pure: every command is mocked, so this runs on every system. The real tools: test_packages_live.py in CI."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from stellarhub.engine import hangar as h
from stellarhub.platform.linux import packages as lin
from stellarhub.platform.macos import packages as mac
from stellarhub.platform.posix import apps as A
from stellarhub.platform.posix import packages as P

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "platform", "packages")


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as fh:
        return fh.read()


class Job:
    cancelled = False

    def __init__(self):
        self.lines, self.prog, self.data = [], [], {}

    def log(self, line):
        self.lines.append(line)

    def progress(self, *a, **k):
        self.prog.append((a, json.loads(json.dumps(k))))   # a copy: the rows change in place

    def check(self):
        pass


class Tools:
    """Fake which / run / stream: `answers` maps the start of a command line (joined with spaces, without the tool's
    folder) to (code, stdout, stderr); every command run is kept in self.cmds."""

    def __init__(self, have=("brew",), answers=None, streams=None):
        self.have, self.answers, self.streams, self.cmds = set(have), answers or {}, streams or {}, []

    def which(self, name):
        return f"/usr/bin/{name}" if name in self.have else None

    def _key(self, cmd):
        return " ".join([os.path.basename(cmd[0])] + list(cmd[1:]))

    def run(self, cmd, timeout=120, env=None):
        k = self._key(cmd)
        self.cmds.append(k)
        for start, ans in self.answers.items():
            if k.startswith(start):
                return ans
        return 0, "", ""

    def stream(self, cmd, job=None, on_line=None, timeout=3600, env=None):
        k = self._key(cmd)
        self.cmds.append(k)
        for start, (code, out) in self.streams.items():
            if k.startswith(start):
                for ln in out.splitlines():
                    if on_line:
                        on_line(ln)
                return code, out
        return 0, ""

    def patch(self):
        return mock.patch.multiple(P, which=self.which, run=self.run, stream=self.stream,
                                   _brew_lists_age=lambda b=None: 10)


class References(unittest.TestCase):
    def test_valid_references(self):
        self.assertEqual(A.parse_ref("cask:firefox"), ("cask", "firefox"))
        self.assertEqual(A.parse_ref("formula:python@3.13"), ("formula", "python@3.13"))
        self.assertEqual(A.parse_ref("flatpak:org.mozilla.firefox"), ("flatpak", "org.mozilla.firefox"))
        self.assertEqual(A.parse_ref("flatpak:io.gitlab.librewolf-community"), ("flatpak", "io.gitlab.librewolf-community"))
        k, v = A.parse_ref("native:go:golang|golang|go|go")
        self.assertEqual((k, v["bin"], v["deb"], v["arch"]), ("native", "go", "golang", "go"))
        self.assertEqual(A.parse_ref("native:gh:gh||github-cli|")[1]["rpm"], "")

    def test_anything_else_is_refused(self):
        for bad in ("", "firefox", "Mozilla.Firefox", "cask:Firefox", "cask:fire fox", "cask:-x", "cask:x;rm -rf ~",
                    "cask:$(id)", "formula:", "flatpak:firefox", "flatpak:org.mozilla", "flatpak:org..x.y",
                    "flatpak:org.x.y --system", "native:git:git|git|git", "native:git:|||", "native:Git:git|git|git|git",
                    "native:git:git;x|git|git|git", "winget:Mozilla.Firefox", None, 42, "cask:" + "a" * 300):
            self.assertIsNone(A.parse_ref(bad), bad)

    def test_the_engine_shape_check_is_never_looser_than_the_layer(self):
        # what the layer accepts, the engine lets through; the engine's check is only the first gate
        for ref in ("cask:firefox", "formula:python@3.13", "flatpak:org.mozilla.firefox", "native:go:golang|golang|go|go"):
            self.assertRegex(ref, h.PKG_RE)

    def test_family(self):
        self.assertEqual(A.family('NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\n'), "deb")
        self.assertEqual(A.family("ID=linuxmint\nID_LIKE=\"ubuntu debian\"\n"), "deb")
        self.assertEqual(A.family("ID=fedora\n"), "rpm")
        self.assertEqual(A.family("ID=manjaro\nID_LIKE=arch\n"), "arch")
        self.assertEqual(A.family('ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n'), "suse")
        self.assertIsNone(A.family("ID=nixos\n"))

    def test_clean_query(self):
        self.assertEqual(A.clean_query("  --fire   fox  "), "fire fox")
        self.assertEqual(A.clean_query("/fire.*/"), "fire.*")
        self.assertEqual(len(A.clean_query("x" * 200)), 60)


class Parsers(unittest.TestCase):
    def test_cask_info_apps_and_pkg(self):
        info = A.parse_cask_info(fixture("brew_info_hangar.json"))
        self.assertEqual(info["firefox"]["apps"], ["Firefox.app"])
        self.assertEqual((info["firefox"]["name"], info["firefox"]["pkg"]), ("Mozilla Firefox", False))
        self.assertTrue(info["zoom"]["pkg"])
        self.assertEqual(info["rectangle"]["apps"], ["Rectangle.app"])
        self.assertEqual(A.parse_cask_info("not json"), {})

    def test_flatpak_search_keeps_flathub_once(self):
        rows = A.parse_flatpak_search(fixture("flatpak_search.txt"))
        self.assertEqual([r["id"] for r in rows], ["flatpak:org.mozilla.firefox", "flatpak:io.gitlab.librewolf-community"])
        self.assertEqual((rows[0]["name"], rows[0]["version"], rows[0]["source"]), ("Firefox", "146.0", "flathub"))

    def test_remotes_user_wins(self):
        self.assertEqual(A.parse_remotes(fixture("flatpak_remotes.txt")), {"fedora": "system", "flathub": "user"})
        self.assertEqual(A.parse_remotes("flathub\tsystem\n"), {"flathub": "system"})

    def test_flatpak_apps(self):
        self.assertEqual(A.parse_flatpak_apps(fixture("flatpak_list.txt")),
                         {"org.mozilla.firefox", "org.freedesktop.Platform.GL.default", "org.gimp.GIMP"})


class MacOS(unittest.TestCase):
    def test_status(self):
        with Tools(have=()).patch():
            self.assertEqual(mac.hangar_status()["setup"], "brew")
        with Tools().patch():
            st = mac.hangar_status()
            self.assertTrue(st["found"])
            self.assertIsNone(st["setup"])

    def test_installed_by_homebrew_and_by_hand(self):
        t = Tools(answers={"brew list --cask": (0, "firefox\nvlc\n", ""), "brew list --formula": (0, "git\npython@3.13\n", ""),
                           "brew info --json=v2 --cask": (0, fixture("brew_info_hangar.json"), "")})
        apps = {"/Applications/Rectangle.app"}
        with t.patch(), mock.patch.object(A.os.path, "isdir", lambda p: p.replace("\\", "/") in apps):
            r = mac.hangar_installed(Job(), ["cask:firefox", "cask:rectangle", "cask:zoom", "formula:git",
                                             "flatpak:org.gimp.GIMP"])
        self.assertEqual(r["installed"], ["cask:firefox", "cask:rectangle", "formula:git"])
        self.assertIn("cask:vlc", r["all"])
        self.assertIn("formula:python@3.13", r["all"])
        # only the catalog's casks Homebrew didn't install are looked up
        info = [c for c in t.cmds if c.startswith("brew info")][0]
        self.assertTrue(info.endswith("--cask rectangle zoom"), info)

    def test_search(self):
        t = Tools(answers={"brew search --cask": (0, fixture("brew_search_cask.txt"), ""),
                           "brew info --json=v2 --cask": (0, fixture("brew_info_hangar.json"), "")})
        with t.patch():
            r = mac.hangar_search(Job(), "firefox", limit=3)
        self.assertEqual([x["id"] for x in r["items"]], ["cask:firefox", "cask:firefox@beta", "cask:firefox@developer-edition"])
        self.assertEqual((r["items"][0]["name"], r["items"][0]["version"]), ("Mozilla Firefox", "162.0"))
        self.assertEqual(r["more"], 2)

    def test_install_a_cask(self):
        t = Tools(answers={"brew info": (0, fixture("brew_info_hangar.json"), "")},
                  streams={"brew install --cask firefox": (0, "==> Downloading https://x\n==> Installing Cask firefox\n")})
        lines = []
        with t.patch():
            self.assertEqual(mac.hangar_install(Job(), "cask:firefox", lines.append), ("done", None, {}))
        self.assertIn("brew install --cask firefox", t.cmds)
        self.assertIn("==> Installing Cask firefox", lines)

    def test_a_pkg_cask_is_never_started_and_offers_terminal(self):
        t = Tools(answers={"brew info": (0, fixture("brew_info_hangar.json"), "")})
        with t.patch():
            st, msg, extra = mac.hangar_install(Job(), "cask:zoom")
        self.assertEqual((st, extra), ("fail", {"terminal": True}))
        self.assertFalse([c for c in t.cmds if c.startswith("brew install")])

    def test_sudo_without_a_terminal_offers_terminal(self):
        t = Tools(answers={"brew info": (0, '{"casks": []}', "")},
                  streams={"brew install": (1, "==> Installing Cask x\nsudo: a terminal is required to read the password\n")})
        with t.patch():
            self.assertEqual(mac.hangar_install(Job(), "cask:rectangle")[2], {"terminal": True})

    def test_an_app_already_there_is_skipped(self):
        t = Tools(answers={"brew info": (0, '{"casks": []}', "")},
                  streams={"brew install": (1, "Error: It seems there is already an App at '/Applications/Firefox.app'.\n")})
        with t.patch():
            self.assertEqual(mac.hangar_install(Job(), "cask:firefox")[0], "skip")

    def test_refused_without_running_anything(self):
        t = Tools()
        with t.patch():
            for ref in ("flatpak:org.mozilla.firefox", "cask:x;rm", "Mozilla.Firefox", "native:git:git|git|git|git"):
                self.assertEqual(mac.hangar_install(Job(), ref)[0], "fail", ref)
        self.assertEqual(t.cmds, [])

    def test_terminal_copies_the_command_and_opens_terminal(self):
        ran = []

        def fake_run(argv, **k):
            ran.append((argv, k.get("input")))
            return mock.Mock(returncode=0)
        with Tools().patch(), mock.patch.object(A.subprocess, "run", fake_run):
            r = mac.hangar_terminal("cask:zoom")
            self.assertIsNone(mac.hangar_terminal("cask:x y"))
        self.assertEqual(r, {"ok": True, "cmd": "/usr/bin/brew install --cask zoom", "copied": True})
        self.assertEqual(ran[0], (["/usr/bin/pbcopy"], b"/usr/bin/brew install --cask zoom"))
        self.assertEqual(ran[1][0], ["/usr/bin/open", "-a", "Terminal"])

    def test_setup_brew_only_opens_terminal(self):
        ran = []
        with Tools(have=()).patch(), mock.patch.object(A.subprocess, "run", lambda argv, **k: ran.append(argv) or mock.Mock(returncode=0)):
            st, _m, extra = mac.hangar_setup(Job(), "brew")
        self.assertEqual(st, "done")
        self.assertIn("install.sh", extra["cmd"])
        self.assertEqual([a[0] for a in ran], ["/usr/bin/pbcopy", "/usr/bin/open"])


class Linux(unittest.TestCase):
    def setUp(self):
        self.fam = mock.patch.object(A, "family", lambda text=None: "deb")
        self.fam.start()

    def tearDown(self):
        self.fam.stop()

    def test_status_says_what_to_set_up(self):
        with Tools(have=("pkcon",)).patch():
            self.assertEqual(lin.hangar_status()["setup"], "flatpak")
        with Tools(have=("flatpak",), answers={"flatpak remotes": (0, "fedora\tsystem\n", "")}).patch():
            self.assertEqual(lin.hangar_status()["setup"], "flathub")
        with Tools(have=("flatpak",), answers={"flatpak remotes": (0, "flathub\tsystem\n", "")}).patch():
            st = lin.hangar_status()
            self.assertEqual((st["setup"], st["remote"], st["family"]), (None, "system", "deb"))

    def test_installed(self):
        t = Tools(have=("flatpak", "git"), answers={"flatpak list --app": (0, "org.mozilla.firefox\t146.0\nio.lmms.LMMS\n", "")})
        with t.patch():
            r = lin.hangar_installed(Job(), ["flatpak:org.mozilla.firefox", "flatpak:org.gimp.GIMP",
                                             "native:git:git|git|git|git", "native:gh:gh|gh|github-cli|gh", "cask:vlc"])
        self.assertEqual(r["installed"], ["flatpak:org.mozilla.firefox", "native:git:git|git|git|git"])
        self.assertIn("flatpak:io.lmms.LMMS", r["all"])

    def test_install_adds_flathub_for_the_user_first(self):
        t = Tools(have=("flatpak",), answers={"flatpak remotes": (0, "flathub\tsystem\n", "")},
                  streams={"flatpak install": (0, "Installing app/org.mozilla.firefox/x86_64/stable\n")})
        with t.patch():
            self.assertEqual(lin.hangar_install(Job(), "flatpak:org.mozilla.firefox")[0], "done")
        streamed = [c for c in t.cmds if c.startswith(("flatpak remote-add", "flatpak update", "flatpak install"))]
        self.assertEqual(streamed, [
            "flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo",
            "flatpak update --appstream --user flathub",
            "flatpak install --user -y --noninteractive flathub org.mozilla.firefox"])

    def test_install_with_the_users_flathub_and_already_installed(self):
        t = Tools(have=("flatpak",), answers={"flatpak remotes": (0, "flathub\tuser\n", ""),
                                              "flatpak list --app": (0, "org.gimp.GIMP\n", "")})
        with t.patch():
            self.assertEqual(lin.hangar_install(Job(), "flatpak:org.gimp.GIMP")[0], "skip")
            self.assertEqual(lin.hangar_install(Job(), "flatpak:org.mozilla.firefox")[0], "done")
        self.assertFalse([c for c in t.cmds if c.startswith("flatpak remote-add")])

    def test_native_through_packagekit_or_pacman(self):
        t = Tools(have=("pkcon",))
        with t.patch():
            self.assertEqual(lin.hangar_install(Job(), "native:go:golang|golang|go|go")[0], "done")
        self.assertIn("pkcon --plain --noninteractive install golang", t.cmds)
        t = Tools(have=("pacman", "pkexec"))
        with t.patch(), mock.patch.object(A, "family", lambda text=None: "arch"):
            self.assertEqual(lin.hangar_install(Job(), "native:gh:gh|gh|github-cli|gh")[0], "done")
        self.assertIn("pkexec /usr/bin/pacman -S --needed --noconfirm github-cli", t.cmds)

    def test_native_already_there_or_refused(self):
        with Tools(have=("pkcon", "git")).patch():
            self.assertEqual(lin.hangar_install(Job(), "native:git:git|git|git|git")[0], "skip")
        t = Tools(have=("pkexec", "pacman"), streams={"pkexec": (126, "Error executing command as another user: Not authorized")})
        with t.patch(), mock.patch.object(A, "family", lambda text=None: "arch"):
            st, msg, _e = lin.hangar_install(Job(), "native:go:golang|golang|go|go")
        self.assertEqual(st, "fail")
        self.assertIn("permission", msg)
        with Tools(have=("pkcon",)).patch():
            self.assertEqual(lin.hangar_install(Job(), "native:gh:||github-cli|")[0], "fail")   # none for deb

    def test_setup_flatpak_installs_it_then_adds_flathub(self):
        t = Tools(have=("pkcon",))
        orig = t.stream

        def stream(cmd, *a, **k):
            r = orig(cmd, *a, **k)
            if "install" in cmd and "flatpak" in cmd:
                t.have.add("flatpak")
            return r
        t.stream = stream
        with t.patch():
            st, _m, extra = lin.hangar_setup(Job(), "flatpak")
        self.assertEqual((st, extra), ("done", {"relogin": True}))
        self.assertEqual(t.cmds[0], "pkcon --plain --noninteractive install flatpak")
        self.assertTrue(any(c.startswith("flatpak remote-add --user") for c in t.cmds))
        with Tools().patch():
            self.assertEqual(lin.hangar_setup(Job(), "rm -rf")[0], "fail")


class EngineOnPosix(unittest.TestCase):
    """engine/hangar.py with POSIX on, and the macOS layer (its tools mocked)."""
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hangar_posix_")
        self.env = mock.patch.dict(os.environ, {"STELLARHUB_HANGAR_DATA": self.dir, "STELLARHUB_HANGAR_DRYRUN_SPEED": "50"})
        self.env.start()
        os.environ.pop("STELLARHUB_HANGAR_DRYRUN", None)
        self.posix = mock.patch.multiple(h, POSIX=True, _pk=lambda: mac)
        self.posix.start()

    def tearDown(self):
        self.posix.stop()
        self.env.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_ids(self):
        self.assertTrue(h._okid("cask:firefox"))
        self.assertTrue(h._okid("Mozilla.Firefox"))
        self.assertFalse(h._okid("cask:fire fox"))
        with mock.patch.object(h, "POSIX", False):
            self.assertFalse(h._okid("cask:firefox"))

    def test_scan_maps_catalog_ids_to_their_packages(self):
        t = Tools(answers={"brew list --cask": (0, "firefox\n", ""), "brew list --formula": (0, "git\n", ""),
                           "brew info": (0, '{"casks": []}', "")})
        with t.patch():
            r = h.scan_installed(Job(), [["Mozilla.Firefox", "Firefox", "cask:firefox"], ["Git.Git", "Git", "formula:git"],
                                         ["VideoLAN.VLC", "VLC", "cask:vlc"], ["Microsoft.PowerToys", "PowerToys"]])
        self.assertEqual(r["installed"], ["Git.Git", "Mozilla.Firefox"])
        self.assertEqual(r["ids"], ["cask:firefox", "formula:git"])
        self.assertEqual(h.cached()["installed"]["installed"], ["Git.Git", "Mozilla.Firefox"])

    def test_search_marks_what_is_installed(self):
        t = Tools(answers={"brew list --cask": (0, "firefox\n", ""), "brew search --cask": (0, "firefox\nfirefox@beta\n", ""),
                           "brew info": (0, fixture("brew_info_hangar.json"), "")})
        with t.patch():
            h.scan_installed(Job(), [["Mozilla.Firefox", "Firefox", "cask:firefox"]])
            r = h.search(Job(), "firefox")
        self.assertEqual([(x["id"], x["installed"]) for x in r["items"]], [("cask:firefox", True), ("cask:firefox@beta", False)])

    def test_status(self):
        with Tools().patch():
            st = h.status()
        self.assertEqual((st["winget"], st["admin"], st["pkg"]["tool"]), (False, False, "brew"))

    def test_dry_run_installs_nothing(self):
        t = Tools()
        job = Job()
        with t.patch(), mock.patch.dict(os.environ, {"STELLARHUB_HANGAR_DRYRUN_PW": "cask:zoom"}):
            r = h.install(job, [{"id": "Mozilla.Firefox", "name": "Firefox", "source": "brew", "pkg": "cask:firefox"},
                                {"id": "Zoom.Zoom", "name": "Zoom", "source": "brew", "pkg": "cask:zoom"},
                                {"id": "Microsoft.PowerToys", "name": "PowerToys"}], {"dry": True})
        self.assertEqual([s["st"] for s in r["items"]], ["done", "fail", "fail"])
        self.assertTrue(r["items"][1].get("terminal"))
        self.assertEqual(t.cmds, [])
        self.assertTrue(any("Installing Cask firefox" in x for x in job.lines))
        hist = h.history()[0]["items"]
        self.assertEqual(hist[0]["pkg"], "cask:firefox")

    def test_install_goes_through_the_layer(self):
        t = Tools(answers={"brew info": (0, fixture("brew_info_hangar.json"), "")},
                  streams={"brew install --cask rectangle": (0, "==> Downloading x\n######## 45.0%\n==> Moving App 'Rectangle.app' to '/Applications/Rectangle.app'\n")})
        job = Job()
        with t.patch():
            r = h.install(job, [{"id": "cask:rectangle", "name": "Rectangle", "source": "brew", "pkg": "cask:rectangle"}], {})
        self.assertEqual(r["items"][0]["st"], "done")
        phases = [k.get("items", [{}])[0].get("st") for _a, k in job.prog if k.get("items")]
        self.assertIn("inst", phases)

    def test_kits_keep_package_references(self):
        k = h.clean_kit({"name": "Mac", "apps": [{"id": "cask:rectangle", "name": "Rectangle"}, "Mozilla.Firefox",
                                                 {"id": "flatpak:org.gimp.GIMP", "source": "evil"}, "cask:bad name"]})
        self.assertEqual(k["apps"], [{"id": "cask:rectangle", "name": "Rectangle", "source": "brew"},
                                     {"id": "Mozilla.Firefox", "name": "Mozilla.Firefox", "source": "winget"},
                                     {"id": "flatpak:org.gimp.GIMP", "name": "flatpak:org.gimp.GIMP", "source": "flathub"}])
        with mock.patch.object(h, "POSIX", False):
            self.assertEqual([a["id"] for a in h.clean_kit(["cask:rectangle", "Mozilla.Firefox"])["apps"]], ["Mozilla.Firefox"])

    def test_terminal_and_setup_are_posix_only(self):
        with mock.patch.object(h, "POSIX", False):
            self.assertIsNone(h.open_terminal("cask:zoom"))
            with self.assertRaises(PermissionError):
                h.setup(Job(), "brew")
        self.assertIsNone(h.open_terminal("rm -rf"))
        with Tools(have=()).patch(), mock.patch.object(A.subprocess, "run", lambda *a, **k: mock.Mock(returncode=0)):
            r = h.setup(Job(), "brew")
        self.assertEqual(r["state"], "done")
        self.assertEqual(r["status"]["pkg"]["setup"], "brew")


if __name__ == "__main__":
    unittest.main()
