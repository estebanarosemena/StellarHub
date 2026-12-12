"""4.0.0, WP-0: the contracts the macOS / Linux work builds on (multiplataforma/plan.md, section 5).

- stellarhub/platform: OS, get() (lazy, cached, only known interfaces), NotAvailable.
- caps: every dock id has a value on the three systems; Windows has everything (nothing changes there); macOS and
  Linux have exactly the phase 1 modules; every engine module is listed in caps.ENGINE; the engine refuses a hidden
  module before importing it (simulated system) and the API answers it as {"ok": False}; Api.info() sends them.
- base.py: every system's module of every interface defines every name of the contract with the same arguments, and
  imports on any system (read with ast, so a macOS module is checked on Windows too).
- The interface decides "inside the app" in one place (SH.inApp in core.js): WebView2, ?app=1 or the bridge.
- tests/__init__.py: the macOS/Linux suite skips the Windows-only modules, one skipped test each, with the reason."""
import ast
import importlib
import os
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from stellarhub import platform as P
from stellarhub.platform import base, caps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAT = os.path.join(ROOT, "stellarhub", "platform")
UI_JS = os.path.join(ROOT, "stellarhub", "ui", "js")
SYSTEMS = ("windows", "macos", "linux")


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def dock_ids():
    m = re.search(r"const DOCK = \[([^\]]+)\]", read("stellarhub", "ui", "js", "shell.js"))
    return [s for s in re.findall(r"'([^']+)'", m.group(1)) if s != "|"]


class Platform(unittest.TestCase):
    def test_os(self):
        want = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
        self.assertEqual(P.OS, want)
        self.assertEqual(P.POSIX, want != "windows")

    def test_get_is_lazy_cached_and_only_for_interfaces(self):
        with self.assertRaises(ValueError):
            P.get("winreg")
        with self.assertRaises(ValueError):
            P.get("../engine")
        m = P.get("paths")
        self.assertEqual(m.__name__, f"stellarhub.platform.{P.OS}.paths")
        self.assertIs(P.get("paths"), m)

    def test_the_package_imports_nothing_heavy(self):
        src = read("stellarhub", "platform", "__init__.py")
        imports = {n.names[0].name for n in ast.parse(src).body if isinstance(n, ast.Import)}
        self.assertEqual(imports, {"importlib", "sys"})

    def test_not_available_is_a_permission_error(self):
        e = P.NotAvailable("drivers")
        self.assertIsInstance(e, PermissionError)
        self.assertIn("not available on this system", str(e))
        self.assertEqual(e.what, "drivers")

    def test_todo_names_its_owner(self):
        f = base.todo("linux.fs.trash", "WP-B")
        with self.assertRaisesRegex(NotImplementedError, r"linux\.fs\.trash.*WP-B"):
            f("/tmp/x")
        self.assertEqual(f.todo, "WP-B")


class Capabilities(unittest.TestCase):
    def test_every_dock_id_has_a_value_on_every_system(self):
        ids = dock_ids()
        self.assertEqual(sorted(ids), sorted(caps.MODULES))
        for osn in SYSTEMS:
            t = caps.table(osn)
            self.assertEqual(sorted(t["modules"]), sorted(caps.MODULES), osn)
            self.assertEqual(sorted(t["features"]), sorted(caps.FEATURES), osn)
            self.assertEqual(t["os"], osn)
            self.assertTrue(all(isinstance(v, bool) for v in [*t["modules"].values(), *t["features"].values()]))

    def test_windows_has_everything(self):
        t = caps.table("windows")
        self.assertTrue(all(t["modules"].values()))
        self.assertTrue(all(t["features"].values()))
        for key in [*caps.MODULES, *caps.FEATURES, "anything.new"]:
            self.assertTrue(caps.has(key, "windows"), key)

    def test_phase_1_modules_on_macos_and_linux(self):
        """Phase 1's portable modules, and the phase 2 ones whose macOS / Linux side is in (2.1: the Program Updater;
        4.3.0: App Hangar, Super Optimizer's Cleanup and Startup, Privacy & Security, Program Remover, Scheduled Tasks)."""
        for osn in ("macos", "linux"):
            mods = caps.table(osn)["modules"]
            self.assertEqual(sorted(k for k, v in mods.items() if v),
                             ["autopilot", "benchmark", "hangar", "home", "monitor", "optimizer", "privacy", "remover", "storage", "tester", "updater"])
            self.assertEqual(caps.PHASE2_MODULES, ("updater", "hangar", "optimizer", "privacy", "remover", "autopilot"))
            f = caps.table(osn)["features"]
            for off in ("customChrome", "trayPanel", "admin", "settings.alwaysAdmin", "profiles", "cpuTempOffer",
                        "monitor.dns", "storage.fastScan", "health.restorePoints", "backups", "hangar.scope",
                        "optimizer.services", "optimizer.registry",
                        "optimizer.debloat", "privacy.tracking", "privacy.persistence", "privacy.quickScan",
                        "remover.watch", "remover.hunter", "remover.restorePoint"):
                self.assertFalse(f[off], (osn, off))
            # (selfUpdate since phase 3: the .app, the AppImage and the .deb update themselves)
            # (optimizer.repair since 4.3.0 round 6: each system's own checks, platform/<os>/repairs.py)
            for on in ("widget", "autostart", "storage.restore", "health", "weekly", "monitor.batteryReport",
                       "selfUpdate", "optimizer.repair"):
                self.assertTrue(f[on], (osn, on))
            # (Performance on Linux only: power-profiles-daemon's profile; macOS has nothing to switch without root)
            self.assertEqual(f["optimizer.performance"], osn == "linux")
            self.assertFalse(caps.has("anything.new", osn))

    def test_table_is_a_fresh_copy(self):
        caps.table("linux")["modules"]["drivers"] = True
        self.assertFalse(caps.table("linux")["modules"]["drivers"])

    def test_current_is_this_system(self):
        c = caps.current()
        self.assertEqual(c["os"], P.OS)
        self.assertTrue(c["osName"])
        self.assertEqual(c["modules"], caps.table(P.OS)["modules"])

    def test_every_engine_module_is_listed(self):
        eng = os.path.join(ROOT, "stellarhub", "engine")
        on_disk = {f[:-3] for f in os.listdir(eng) if f.endswith(".py") and f != "__init__.py"}
        on_disk |= {d for d in os.listdir(eng) if os.path.isfile(os.path.join(eng, d, "__init__.py"))}
        self.assertEqual(sorted(caps.ENGINE), sorted(on_disk))
        for name, gate in caps.ENGINE.items():
            self.assertTrue(isinstance(gate, bool) or gate in caps.MODULES or gate in caps.FEATURES, (name, gate))

    def test_module_allowed(self):
        for name in [*caps.ENGINE, "nonexistent"]:
            self.assertTrue(caps.module_allowed(name, "windows"), name)
        for osn in ("macos", "linux"):
            for name in ("system", "monitor", "storage", "benchmark", "pcfit", "health", "weekly", "jobs", "updater",
                         "hangar", "optimizer", "optimizer_posix", "privacy", "privacy_posix", "remover", "remover_posix", "autopilot"):
                self.assertTrue(caps.module_allowed(name, osn), (osn, name))
            for name in ("drivers", "removal", "wingetfail", "debloat", "startapps", "secstatus",
                         "profiles", "lhm", "sensors", "ntfs", "wmi", "ps", "backups", "nonexistent"):
                self.assertFalse(caps.module_allowed(name, osn), (osn, name))


class EngineGate(unittest.TestCase):
    """plan.md, phase 1 criterion 4: engine.resolve('drivers', 'list', 'export') raises NotAvailable on macOS/Linux."""

    def setUp(self):
        from stellarhub import engine
        self.engine = engine
        saved = dict(engine._cache)
        self.addCleanup(lambda: (engine._cache.clear(), engine._cache.update(saved)))

    def test_hidden_module_refused_before_import(self):
        self.engine._cache.pop("drivers", None)
        with mock.patch.object(caps, "OS", "linux"), mock.patch("importlib.import_module") as imp:
            with self.assertRaises(P.NotAvailable):
                self.engine.resolve("drivers", "list", "call")
            with self.assertRaises(PermissionError):
                self.engine.module("drivers")
        imp.assert_not_called()

    def test_the_api_answers_it_as_an_error(self):
        from stellarhub.api.engine_api import EngineApi
        self.engine._cache.pop("drivers", None)
        with mock.patch.object(caps, "OS", "macos"), mock.patch("builtins.print"):
            r = EngineApi().engine("drivers", "list")
            j = EngineApi().engine_job("drivers", "search")
        self.assertEqual(r["ok"], False)
        self.assertIn("not available on this system", r["error"])
        self.assertEqual(j["ok"], False)

    def test_allowed_module_loads(self):
        self.engine._cache.pop("jobs", None)
        with mock.patch.object(caps, "OS", "linux"):
            self.assertEqual(self.engine.module("jobs").__name__, "stellarhub.engine.jobs")

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_allows_every_module_as_before(self):
        self.engine._cache.pop("drivers", None)
        self.assertEqual(self.engine.module("drivers").__name__, "stellarhub.engine.drivers")


class Info(unittest.TestCase):
    def test_info_sends_the_platform_and_its_caps(self):
        from stellarhub import config, elevation, winmgr
        from stellarhub.api import Api
        with mock.patch.object(config, "is_admin", return_value=False), \
                mock.patch.object(elevation, "uses_admin_task", return_value=False), \
                mock.patch.object(winmgr, "apps_light", return_value=None):
            i = Api().info()
        self.assertEqual(i["platform"], P.OS)
        self.assertIs(i["caps"], caps.current())
        for k in ("version", "codename", "admin", "portable", "adminTask", "appsLight"):  # as before
            self.assertIn(k, i)
        if P.OS == "windows":
            self.assertTrue(all(i["caps"]["modules"].values()) and all(i["caps"]["features"].values()))


def _module_names(path):
    """{name: [args] | None} defined at the top level of a platform module (def, class, assignment, from-import);
    `from ..posix.X import *` brings the names of posix/X.py."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    out = {}
    for n in tree.body:
        if isinstance(n, ast.FunctionDef):
            out[n.name] = [a.arg for a in n.args.args + n.args.kwonlyargs]
        elif isinstance(n, ast.ClassDef):
            out[n.name] = None
            for m in n.body:
                if isinstance(m, ast.FunctionDef):
                    out[f"{n.name}.{m.name}"] = [a.arg for a in m.args.args + m.args.kwonlyargs]
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    out.setdefault(t.id, None)
        elif isinstance(n, ast.ImportFrom) and n.level == 2 and (n.module or "").startswith("posix."):
            if any(a.name == "*" for a in n.names):
                for k, v in _module_names(os.path.join(PLAT, "posix", n.module.split(".", 1)[1] + ".py")).items():
                    out.setdefault(k, v)
            else:
                shared = _module_names(os.path.join(PLAT, "posix", n.module.split(".", 1)[1] + ".py"))
                for a in n.names:
                    out.setdefault(a.asname or a.name, shared.get(a.name))
    return out


class Contract(unittest.TestCase):
    def test_every_system_implements_every_interface(self):
        self.assertEqual(sorted(base.SPEC), sorted(P.INTERFACES))
        for osn in SYSTEMS:
            for iface in P.INTERFACES:
                path = os.path.join(PLAT, osn, iface + ".py")
                self.assertTrue(os.path.isfile(path), path)
                have = _module_names(path)
                for name, args in base.signatures(iface, os=osn).items():
                    top = name.split(".")[0]
                    self.assertIn(top, have, f"{osn}/{iface}.py lacks {top}")
                    if args is not None and have.get(name) is not None:  # a def here: same arguments as the contract
                        self.assertEqual(have[name], args, f"{osn}/{iface}.py {name}")

    def test_posix_only_members_and_keyword_arguments(self):
        """The helpers the engine asks for only on macOS/Linux are in the contract for those two, not for Windows;
        autostart.write takes the entry it was just read as now= (keyword only) everywhere."""
        for iface, member in (("fs", "mount_of"), ("fs", "mounts_inside"), ("benchio", "drop_cache"),
                              ("hwinfo", "disks"), ("paths", "lock_dir")):
            self.assertIn(member, base.signatures(iface, os="linux"))
            self.assertIn(member, base.signatures(iface, os="macos"))
            self.assertNotIn(member, base.signatures(iface, os="windows"))
        self.assertIn("Handle", base.signatures("benchio", os="windows"))
        self.assertIn("Tray.refresh", base.signatures("tray", os="windows"))
        self.assertIn("remove_if_ours", base.signatures("autostart", os="windows"))
        self.assertEqual(base.signatures("autostart")["write"], ["on", "now"])

    def test_every_platform_module_imports_on_any_system(self):
        for d in ("", *SYSTEMS, "posix"):
            folder = os.path.join(PLAT, d)
            for f in sorted(os.listdir(folder)):
                if f.endswith(".py") and f != "__init__.py":
                    name = ".".join(p for p in ("stellarhub.platform", d, f[:-3]) if p)
                    importlib.import_module(name)

    def test_windows_wrappers_hand_over_to_todays_code(self):
        if P.OS != "windows":
            self.skipTest("Windows only")
        from stellarhub import paths
        from stellarhub.platform.windows import autostart, hwinfo, paths as wpaths, shell, window
        with mock.patch.dict(os.environ, {"STELLARHUB_ISOLATED": "", "STELLARHUB_PORTABLE": ""}):
            if not paths.PORTABLE:
                self.assertEqual(wpaths.data_dir(), paths.data_dir())
        self.assertTrue(wpaths.machine_dir().endswith(os.path.join("", "StellarHub")))
        self.assertEqual(window.GUI, "edgechromium")
        self.assertEqual(window.create_kwargs({"frameless": True}), {"frameless": True})
        self.assertEqual(window.start_kwargs()["gui"], "edgechromium")
        from stellarhub import autostart as real_auto
        self.assertEqual(autostart.command(), real_auto.command())
        self.assertEqual(autostart.program_of('"C:\\A b\\StellarHub.exe" --tray'), "C:\\A b\\StellarHub.exe")
        self.assertTrue(hwinfo.sys_drive().endswith(":\\"))
        from stellarhub import winmgr
        for light, dark in ((True, False), (False, True), (None, None)):
            with mock.patch.object(winmgr, "apps_light", return_value=light):
                self.assertIs(shell.system_dark(), dark)


class InApp(unittest.TestCase):
    FILES = ("admin-resume.js", "cputemp.js", "health.js", "pcfit.js", "profiles.js", "weekly.js")

    def test_one_place_decides(self):
        for f in os.listdir(UI_JS):
            if f.endswith(".js") and f != "core.js":
                self.assertNotIn("chrome.webview", read("stellarhub", "ui", "js", f), f)
        for f in self.FILES:
            self.assertIn("const IN_APP = !!SH.inApp;", read("stellarhub", "ui", "js", f), f)
        core = read("stellarhub", "ui", "js", "core.js")
        self.assertIn("  inApp: IN_APP,\n", core)

    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_webview2_app_param_or_bridge(self):
        core = read("stellarhub", "ui", "js", "core.js")
        i = core.index("const IN_APP = (() => {")
        expr = core[i + len("const IN_APP = "):core.index("})();", i) + len("})()")]
        js = ("const cases = [[{chrome: {webview: {}}}, ''], [{}, '?app=1'], [{}, '?lang=es&app=1'], [{pywebview: {api: {}}}, ''],"
              " [{}, ''], [{chrome: {}}, '?app=0'], [{pywebview: {}}, '']];\n"
              "console.log(JSON.stringify(cases.map(([w, q]) => { globalThis.window = w; globalThis.location = { search: q };"
              f" return {expr}; }})));")
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "[true,true,true,true,false,false,false]")


class PosixSuite(unittest.TestCase):
    def test_windows_only_modules_become_one_skip_each(self):
        import tests
        names = ["test_ed25519", "test_ntfs_mft", "test_weekly"]
        # (NOT_YET_PORTABLE is empty since the phase 1 integration: a module is put on it for this test)
        with mock.patch.dict(os.environ, {"STELLARHUB_TESTS_ALL": ""}), \
                mock.patch.dict(tests.NOT_YET_PORTABLE, {"test_weekly": "WP-B"}):
            suite, skipped = tests.posix_suite(unittest.TestLoader(), names=names)
        self.assertEqual(skipped, 2)
        result = unittest.TestResult()
        flat = list(_flatten(suite))
        skips = [t for t in flat if type(t).__name__ == "SkippedModule"]
        self.assertEqual(sorted(t.__class__.__module__ for t in skips),
                         ["tests.test_ntfs_mft", "tests.test_weekly"])
        unittest.TestSuite(skips).run(result)
        self.assertEqual(sorted(r for _t, r in result.skipped), ["Windows only", "Windows only until WP-B ports it"])
        self.assertTrue(any(t.__class__.__module__ == "tests.test_ed25519" for t in flat))

    def test_the_lists_name_real_modules(self):
        import tests
        here = os.path.dirname(os.path.abspath(__file__))
        files = {f[:-3] for f in os.listdir(here) if f.startswith("test") and f.endswith(".py")}
        self.assertFalse(tests.WINDOWS_ONLY & set(tests.NOT_YET_PORTABLE))
        self.assertEqual(sorted((tests.WINDOWS_ONLY | set(tests.NOT_YET_PORTABLE)) - files), [])
        self.assertTrue(set(tests.NOT_YET_PORTABLE.values()) <= {"WP-A", "WP-B", "WP-C"})
        self.assertEqual(tests.NOT_YET_PORTABLE, {}, "phase 1 ends with every module ported or Windows only")
        self.assertNotIn("test_caps", tests.WINDOWS_ONLY | set(tests.NOT_YET_PORTABLE))

    def test_windows_runs_every_module_as_before(self):
        import tests
        self.assertEqual(hasattr(tests, "load_tests"), sys.platform != "win32")


def _flatten(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            yield from _flatten(t)
        else:
            yield t


if __name__ == "__main__":
    unittest.main()
