"""App Hangar: catalog integrity, installed matching, winget search parsing, icons, kits, history and the install queue.
They never install anything: the queue runs on a fake winget (hangar.RUNNER) or on the built-in dry run."""
import io
import json
import os
import re
import shutil
import tempfile
import unittest

from stellarhub.engine import hangar as h
from stellarhub.i18n import tr

UI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stellarhub", "ui")


class FakeJob:
    def __init__(self, cancel_after=None):
        self.cancelled = False
        self.data = {}
        self.logs = []
        self.events = []
        self._cancel_after = cancel_after

    def progress(self, pct=None, text=None, force=False, **data):
        self.data.update(data)
        self.events.append((pct, text))

    def log(self, line):
        self.logs.append(line)
        if self._cancel_after and self._cancel_after in line:
            self.cancelled = True

    def check(self):
        pass


class TempData(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hangar_test_")
        self._env = {k: os.environ.get(k) for k in ("STELLARHUB_HANGAR_DATA", "STELLARHUB_HANGAR_DRYRUN")}
        os.environ["STELLARHUB_HANGAR_DATA"] = self.dir
        os.environ.pop("STELLARHUB_HANGAR_DRYRUN", None)
        h.RUNNER = None

    def tearDown(self):
        h.RUNNER = None
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.dir, ignore_errors=True)


class Catalog(unittest.TestCase):
    """The curated catalog lives in hangar.js: every id must be a valid winget id, unique, and the kits only use it."""
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(UI, "js", "modules", "hangar.js"), encoding="utf-8") as fh:
            cls.js = fh.read()
        cls.ids = re.findall(r"^\s*A\('([^']+)', '", cls.js, re.M)
        # 4.3.0: apps of macOS / Linux only, named by their package (platform/posix/apps.parse_ref)
        cls.mac = re.findall(r"^\s*M\('([^']+)', '", cls.js, re.M)
        cls.lin = re.findall(r"^\s*L\('([^']+)', '", cls.js, re.M)

    def test_size_and_ids(self):
        self.assertGreaterEqual(len(self.ids), 120)
        self.assertEqual(len(self.ids), len(set(i.lower() for i in self.ids)), "duplicate ids")
        for i in self.ids:
            self.assertRegex(i, h.ID_RE)

    def test_kits_only_use_catalog_apps(self):
        block = self.js[self.js.index("const KITS"):self.js.index("/* ---------------- sample data")]
        every = set(self.ids) | set(self.mac) | set(self.lin)
        for apps in re.findall(r"(?:apps|mac|linux): \[([^\]]+)\]", block):
            for i in re.findall(r"'([^']+)'", apps):
                self.assertIn(i, every, f"kit app {i} is not in the catalog")

    def test_macos_and_linux_apps_and_packages(self):
        """4.3.0: the apps of their own are real Homebrew casks / Flathub ids, after every Windows app (an app's
        position is its bit in share codes); each catalog app's package there has its source's format."""
        from stellarhub.platform.posix import apps as pa
        self.assertGreaterEqual(len(self.mac), 10)
        self.assertGreaterEqual(len(self.lin), 10)
        for i in self.mac:
            self.assertEqual((pa.parse_ref(i) or ("?",))[0], "cask", i)
        for i in self.lin:
            self.assertEqual((pa.parse_ref(i) or ("?",))[0], "flatpak", i)
        last_a = max(m.start() for m in re.finditer(r"^\s*A\('", self.js, re.M))
        first_ml = min(m.start() for m in re.finditer(r"^\s*[ML]\('", self.js, re.M))
        self.assertGreater(first_ml, last_a, "macOS / Linux apps go after every Windows app")
        block = self.js[self.js.index("const PKG = {"):self.js.index("};", self.js.index("const PKG = {"))]
        pairs = re.findall(r"'([^']+)': \['([^']*)', '([^']*)'\]", block)
        self.assertGreaterEqual(len(pairs), 90)
        for wid, mac, lin in pairs:
            self.assertIn(wid, self.ids, wid)
            self.assertTrue(mac or lin, wid)
            if mac:
                self.assertIn((pa.parse_ref(mac) or ("?",))[0], ("cask", "formula"), mac)
            if lin:
                self.assertIn((pa.parse_ref(lin) or ("?",))[0], ("flatpak", "native"), lin)
        for name in ("PW", "COMMUNITY"):
            m = re.search(r"const " + name + r" = new Set\(\[([^\]]*)\]\)", self.js)
            known = {x for _w, a, b in pairs for x in (a, b) if x}
            for ref in re.findall(r"'([^']+)'", m.group(1)):
                self.assertIn(ref, known, (name, ref))

    def test_every_category_is_known(self):
        cats = set(re.findall(r"^\s*A\('[^']+', '[^']*', '[^']*', '(\w+)'", self.js, re.M))
        self.assertEqual(cats, {"browsers", "communication", "media", "creative", "gaming", "dev", "productivity",
                                "utilities", "security", "runtimes"})


class Installed(unittest.TestCase):
    ROWS = [{"name": "Google Chrome", "id": "Google.Chrome"}, {"name": "7-Zip 24.08 (x64)", "id": "ARP\\Machine\\X64\\7-Zip"},
            {"name": "Python 3.12.4 (64-bit)", "id": "Python.Python.3.12"}, {"name": "Steam", "id": "ARP\\Machine\\X86\\Steam"}]

    def test_by_id_and_by_name(self):
        items = [["Google.Chrome", "Google Chrome"], ["7zip.7zip", "7-Zip"], ["Valve.Steam", "Steam"], ["Mozilla.Firefox", "Firefox"]]
        self.assertEqual(h.match_installed(items, self.ROWS), ["Google.Chrome", "7zip.7zip", "Valve.Steam"])

    def test_versioned_names_need_the_id(self):
        # "Python 3.13" must not match an installed Python 3.12
        self.assertEqual(h.match_installed([["Python.Python.3.13", "Python 3.13"]], self.ROWS), [])
        self.assertEqual(h.match_installed([["Python.Python.3.12", "Python 3.12"]], self.ROWS), ["Python.Python.3.12"])

    def test_notepad_plus_plus_is_not_windows_notepad(self):
        # "+" was dropped by the name match, so Windows' own Notepad made Notepad++ show as installed
        rows = [{"name": "Notepad", "id": "MSIX\\Microsoft.WindowsNotepad_11.2410.21.0_x64__8wekyb3d8bbwe"}]
        self.assertEqual(h.match_installed([["Notepad++.Notepad++", "Notepad++"]], rows), [])
        rows.append({"name": "Notepad++ (64-bit x64)", "id": "Notepad++.Notepad++"})
        self.assertEqual(h.match_installed([["Notepad++.Notepad++", "Notepad++"]], rows), ["Notepad++.Notepad++"])
        rows = [{"name": "Notepad++", "id": "ARP\\Machine\\X64\\Notepad++"}]
        self.assertEqual(h.match_installed([["Notepad++.Notepad++", "Notepad++"]], rows), ["Notepad++.Notepad++"])
        from stellarhub.engine import updater as U
        self.assertNotEqual(U._norm("Notepad++"), U._norm("Notepad"))


class Search(unittest.TestCase):
    EN = ("Name               Id                       Version   Match            Source\n"
          "-------------------------------------------------------------------------------\n"
          "Notepad++          Notepad++.Notepad++      8.8.8     Moniker: notepad winget\n"
          "Notepads App       9NHL4NSC67WM             Unknown                    msstore\n"
          "AkelPad            AkelPad.AkelPad          4.9.9     Tag: notepad     winget\n")
    ES = ("Nombre             Id                       Versión   Coincidencia     Origen\n"
          "-------------------------------------------------------------------------------\n"
          "Notepad++          Notepad++.Notepad++      8.8.8     Moniker: notepad winget\n")
    FR = ("Nom                Id                       Version   Correspondance\n"
          "------------------------------------------------------------------\n"
          "Notepad++          Notepad++.Notepad++      8.8.8     Moniker: notepad\n")

    def test_english_with_sources(self):
        rows = h.search_rows(self.EN)
        self.assertEqual([r["id"] for r in rows], ["Notepad++.Notepad++", "9NHL4NSC67WM", "AkelPad.AkelPad"])
        self.assertEqual(rows[1]["source"], "msstore")
        self.assertEqual(rows[1]["version"], "")
        self.assertEqual(rows[0]["version"], "8.8.8")

    def test_other_languages_by_position(self):
        self.assertEqual(h.search_rows(self.ES)[0]["id"], "Notepad++.Notepad++")
        fr = h.search_rows(self.FR)
        self.assertEqual((fr[0]["id"], fr[0]["source"]), ("Notepad++.Notepad++", "winget"))


class Icons(TempData):
    def _png(self, color, size=(80, 40), margin=20):
        from PIL import Image
        im = Image.new("RGBA", (size[0] + 2 * margin, size[1] + 2 * margin), (0, 0, 0, 0))
        im.paste(Image.new("RGBA", size, color), (margin, margin))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()

    def test_normalized_square_trimmed(self):
        from PIL import Image
        out = Image.open(io.BytesIO(h.normalize_icon(self._png((255, 120, 100, 255)))))
        self.assertEqual(out.size, (64, 64))
        # trimmed and centred: the wide mark now spans the full width, transparent above and below
        self.assertGreater(out.getpixel((2, 32))[3], 200)
        self.assertEqual(out.getpixel((32, 2))[3], 0)

    def test_dark_logo_gets_a_light_plate(self):
        from PIL import Image
        out = Image.open(io.BytesIO(h.normalize_icon(self._png((10, 10, 10, 255), (40, 40)))))
        r, g, b, a = out.getpixel((5, 32))
        self.assertGreater(r + g + b, 600)
        self.assertEqual(a, 255)

    def test_empty_image_is_not_an_icon(self):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGBA", (48, 48), (0, 0, 0, 0)).save(buf, "PNG")
        self.assertIsNone(h.normalize_icon(buf.getvalue()))

    def test_cache_roundtrip(self):
        h._save_png("Foo.Bar", h.normalize_icon(self._png((100, 200, 255, 255))))
        got = h.icons_cached(["Foo.Bar", "Nope.Nope", "../evil"])
        self.assertEqual(list(got), ["Foo.Bar"])
        self.assertTrue(got["Foo.Bar"].startswith("data:image/png;base64,"))

    def test_wikimedia_sizes_and_unigetui_keys(self):
        self.assertIn("/250px-Blender.svg.png", h._wiki_size("https://upload.wikimedia.org/wikipedia/commons/thumb/0/0c/Blender.svg/293px-Blender.svg.png"))
        self.assertEqual(h.udb_keys("Microsoft.VCRedist.2015+.x64")[0], "vcredist-2015+-x64")
        self.assertEqual(h.udb_keys("Mozilla.Firefox")[0], "firefox")


class Kits(TempData):
    def test_clean_kit(self):
        k = h.clean_kit({"name": "  My   PC ", "apps": ["7zip.7zip", {"id": "9NKSQGP7F2NH", "name": "WhatsApp"}, "7ZIP.7zip",
                                                        "-rf", "bad id", {"id": "Valve.Steam", "source": "evil"}]})
        self.assertEqual(k["name"], "My PC")
        self.assertEqual([a["id"] for a in k["apps"]], ["7zip.7zip", "9NKSQGP7F2NH", "Valve.Steam"])
        self.assertEqual([a["source"] for a in k["apps"]], ["winget", "msstore", "winget"])
        self.assertIsNone(h.clean_kit({"apps": ["--force"]}))
        self.assertIsNone(h.clean_kit("nope"))


class Queue(TempData):
    def fake(self, script):
        """script: {id: [(code, lines)...]} consumed per call; records the commands."""
        calls = []

        def run(cmd, on_text=None, job=None, timeout=None):
            calls.append(cmd)
            wid = cmd[cmd.index("--id") + 1]
            code, lines = script[wid].pop(0)
            for ln in lines:
                on_text(ln)
            return code, "\n".join(lines)
        h.RUNNER = run
        return calls

    def test_command_is_silent_exact_and_scoped(self):
        cmd = h.install_command({"id": "7zip.7zip"}, {"scope": "machine", "skipInstalled": True})
        for flag in ("install", "--exact", "--silent", "--accept-package-agreements", "--accept-source-agreements",
                     "--disable-interactivity", "--no-upgrade"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--scope") + 1], "machine")
        self.assertEqual(cmd[cmd.index("--source") + 1], "winget")
        store = h.install_command({"id": "9NKSQGP7F2NH"}, {"scope": "machine"})
        self.assertNotIn("--scope", store)  # Store apps are per user
        self.assertEqual(store[store.index("--source") + 1], "msstore")

    def test_progress_results_and_history(self):
        calls = self.fake({
            "Good.App": [(0, ["Found Good [Good.App]", "  ██▒▒  2.0 MB / 8.0 MB", "  ████  8.0 MB / 8.0 MB",
                               "Starting package install...", "Successfully installed"])],
            "Busy.App": [(0x8A150101, ["Installer failed"])],
            "Have.App": [(0x8A150061, ["Found an existing package already installed."])],
            "Scope.App": [(0x8A150010, ["No applicable installer found"]), (0, ["Successfully installed"])],
        })
        job = FakeJob()
        r = h.install(job, [{"id": "Good.App", "name": "Good"}, {"id": "Busy.App", "name": "Busy"},
                            {"id": "Have.App", "name": "Have"}, {"id": "Scope.App", "name": "Scope"}, {"id": "bad id"}],
                      {"scope": "user", "skipInstalled": True, "run": "r1"})
        st = [s["st"] for s in r["items"]]
        self.assertEqual(st, ["done", "fail", "skip", "done"])  # the invalid id never reaches winget
        self.assertEqual(r["items"][0]["mb"], 8.0)
        self.assertEqual(r["items"][1]["msg"], tr("The program is open: close it and try again."))
        self.assertEqual(r["items"][3]["msg"], tr("This app only installs for all users."))
        scope_calls = [c for c in calls if "Scope.App" in c]
        self.assertIn("--scope", scope_calls[0])
        self.assertNotIn("--scope", scope_calls[1])  # retried with the package's own scope
        run = h.history()[0]
        self.assertEqual(run["run"], "r1")
        self.assertEqual(run["scope"], "user")
        self.assertEqual([x["st"] for x in run["items"]], ["done", "fail", "skip", "done"])

    def test_an_install_windows_refuses_while_another_runs_waits_its_turn(self):
        from unittest import mock
        from stellarhub.engine import updater as U
        calls = self.fake({
            "Wait.App": [(0x8A150102, ["Another installation is already in progress."]),
                         (0x8A150049, ["Installer failed with exit code: 1618"]),
                         (0, ["Successfully installed"])],
            "Never.App": [(0x8A150102, ["busy"])] * U._BUSY_TRIES,
        })
        with mock.patch.object(U, "_BUSY_WAIT", 0):
            r = h.install(FakeJob(), [{"id": "Wait.App", "name": "Wait"}, {"id": "Never.App", "name": "Never"}], {})
        self.assertEqual([s["st"] for s in r["items"]], ["done", "fail"])
        self.assertEqual(sum(1 for c in calls if "Wait.App" in c), 3)
        self.assertEqual(sum(1 for c in calls if "Never.App" in c), U._BUSY_TRIES)  # then it says why
        self.assertEqual(r["items"][1]["msg"], tr("Another installation is running. Try again when it finishes."))

    def test_the_wait_and_the_install_phase_reach_the_ui(self):
        """jobs.Job sends progress at most every 0.1 s: the start and end of a busy wait and the switch to installing
        must still be sent (they were dropped, so "Waiting for another installation" never showed)."""
        from unittest import mock
        from stellarhub.engine import jobs, updater as U
        sent = []
        self.addCleanup(jobs.set_emitter, jobs._emit)
        jobs.set_emitter(lambda ev, m: sent.append([dict(s) for s in m["data"].get("items", [])]))
        self.fake({"Wait.App": [(0x8A150102, ["  ██  1.0 MB / 2.0 MB", "Another installation is already in progress."]),
                                (0, ["  ████  2.0 MB / 2.0 MB", "Starting package install...", "Successfully installed"])]})
        with mock.patch.object(U, "_BUSY_WAIT", 0):
            r = h.install(jobs.Job("t"), [{"id": "Wait.App", "name": "Wait"}], {})
        self.assertEqual(r["items"][0]["st"], "done")
        seen = [(s[0]["st"], bool(s[0].get("wait"))) for s in sent if s]
        self.assertIn(("down", True), seen)
        self.assertIn(("inst", False), seen)
        self.assertLess(seen.index(("down", True)), seen.index(("inst", False)))

    def test_cancel_stops_the_queue(self):
        def run(cmd, on_text=None, job=None, timeout=None):
            job.cancelled = True
            return None, ""
        h.RUNNER = run
        r = h.install(FakeJob(), [{"id": "A.A"}, {"id": "B.B"}], {})
        self.assertEqual([s["st"] for s in r["items"]], ["cancel", "cancel"])
        self.assertEqual(h.history(), [])

    def test_dry_run_installs_nothing_and_says_so(self):
        os.environ["STELLARHUB_HANGAR_DRYRUN"] = "1"
        os.environ["STELLARHUB_HANGAR_DRYRUN_SPEED"] = "50"
        try:
            self.assertIs(h._runner({}), h._fake_winget)
            job = FakeJob()
            r = h.install(job, [{"id": "Mozilla.Firefox", "name": "Firefox"}], {"run": "d1"})
            self.assertEqual(r["items"][0]["st"], "done")
            self.assertTrue(r["dry"])
            self.assertTrue(any("example.invalid" in ln for ln in job.logs))
            self.assertTrue(h.history()[0]["dry"])
        finally:
            os.environ.pop("STELLARHUB_HANGAR_DRYRUN_SPEED", None)

    def test_history_clear_and_restore(self):
        h._history_add("x", {"id": "A.A", "name": "A", "st": "done", "msg": None, "at": 1.0}, {"scope": "", "dry": True})
        old = h.history_clear()
        self.assertEqual(h.history(), [])
        self.assertTrue(h.history_restore(old))
        self.assertEqual(h.history()[0]["items"][0]["id"], "A.A")


class Translations(unittest.TestCase):
    def test_every_language_has_the_catalog_descriptions(self):
        with open(os.path.join(UI, "js", "modules", "hangar.js"), encoding="utf-8") as fh:
            js = fh.read()
        descs = re.findall(r"""^\s*[AML]\('[^']+', '[^']*', '[^']*', '\w+', t\((?:'([^']*)'|"([^"]*)")\)""", js, re.M)
        descs = [a or b for a, b in descs]
        self.assertGreaterEqual(len(descs), 120)
        for lang in ("es", "pt", "it", "fr", "zh", "ja", "ru", "uk", "vi"):
            with open(os.path.join(UI, "i18n", lang, "hangar.json"), encoding="utf-8") as fh:
                d = json.load(fh)
            missing = [x for x in descs if x not in d]
            self.assertEqual(missing, [], lang)


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class QueueToast(unittest.TestCase):
    """The toast when the queue ends tells about that run only: the list keeps earlier runs until Clear the list, and
    a second install of one app said "3 apps installed."; a run where winget found it already installed says so."""
    def test_each_run_reports_only_its_own_installs(self):
        import subprocess
        from tests.test_ui_dialogs import js_function
        with open(os.path.join(UI, "js", "modules", "hangar.js"), encoding="utf-8") as fh:
            src = fh.read()
        js = r"""
          const t = (s, v) => v ? s.replace(/\{(\w+)\}/g, (m, k) => k in v ? v[k] : m) : s, toasts = [], ends = [];
          const SH = { toast: m => toasts.push(m) }, retryFailed = () => {};
          const Q = { list: [], act: null };
          """ + js_function(src, "finishedToast") + js_function(src, "counts") + r"""
          const run = (...sts) => { sts.forEach(st => Q.list.push({ st })); Q.act = { end: r => { ends.push(r.ok); return false; } }; finishedToast(); };
          run('done', 'done'); run('done'); run('skip'); run('fail', 'done');
          Q.list[0].st = 'queued'; Q.list[0].told = false; run(); Q.list[0].st = 'done'; run();  /* a retry: only it */
          process.stdout.write(JSON.stringify({ toasts, ends }));
        """
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = os.path.join(d, "t.js")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(js)
        r = subprocess.run(["node", f], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["toasts"], ["2 apps installed.", "1 app installed.", "1 was already installed.",
                                         "1 app installed. 1 failed.", "1 app installed."])
        self.assertEqual(out["ends"], [True, True, True, True, True])


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class IconBatches(unittest.TestCase):
    """The icons saved on disk come in small batches, the ones in view first (one ~3.6 MB reply held every icon back
    for ~1.4 s): the first screenful alone, then the rest together; each batch is painted as it arrives, every icon is
    asked for once, the missing ones are fetched."""
    def test_in_view_first_then_small_batches(self):
        import subprocess
        from tests.test_ui_dialogs import js_function
        with open(os.path.join(UI, "js", "modules", "hangar.js"), encoding="utf-8") as fh:
            src = fh.read()
        js = r"""
          const ID = 'hangar', REAL = true, S = { icons: {} }, calls = [], painted = [], jobs = [];
          const APPS = Array.from({ length: 130 }, (_, i) => ({ id: 'A.' + i, name: 'App ' + i }));
          const inView = new Set(['A.100', 'A.101', 'A.7']);
          globalThis.innerHeight = 800;
          const $$ = () => APPS.map(a => ({ dataset: { ic: a.id }, offsetParent: {},
            getBoundingClientRect: () => inView.has(a.id) ? { top: 10, bottom: 50 } : { top: 2000, bottom: 2040 } }));
          const SH = { engine: async (mod, fn, ids) => { calls.push(ids); return Object.fromEntries(ids.filter(x => x !== 'A.5').map(x => [x, 'data:' + x])); },
                       job: (mod, fn, args) => { jobs.push(args[0].map(a => a.id)); return Promise.resolve(null); } };
          const applyIcons = (m, quiet) => painted.push([Object.keys(m).length, !!quiet]);
          const iconReq = new Set();
          const ICON_FIRST = 24, ICON_BATCH = 48;
          """ + js_function(src, "idsInView") + js_function(src, "loadIcons") + r"""
          loadIcons(APPS).then(async () => { await loadIcons(APPS);
            process.stdout.write(JSON.stringify({ calls, painted, jobs })); });
        """
        self.assertIn("const ICON_FIRST = 24, ICON_BATCH = 48;", src)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = os.path.join(d, "t.js")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(js)
        r = subprocess.run(["node", f], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual([len(c) for c in out["calls"]], [24, 48, 48, 10])     # asked once: the second call asks nothing
        self.assertEqual(out["calls"][0][:3], ["A.7", "A.100", "A.101"])        # what is in view comes first
        flat = [x for c in out["calls"] for x in c]
        self.assertEqual(sorted(flat), sorted(f"A.{i}" for i in range(130)))
        self.assertEqual(out["painted"], [[23, False], [48, True], [48, True], [10, True]])   # the first screenful pops in
        self.assertEqual(out["jobs"], [["A.5"]])                               # only the missing one is fetched


if __name__ == "__main__":
    unittest.main()
