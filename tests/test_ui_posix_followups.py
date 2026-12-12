"""4.0.0 (macOS and Linux): the interface's last loose ends there. Windows: nothing changes.

- Settings: loadSettings() asked the engine for optimizer.registry_backups_exist before the capabilities table came,
  and macOS / Linux have no Super Optimizer (a refusal in the log at every first start). It now waits for the table
  outside WebView2 and asks only where the optimizer exists; WebView2 (Windows) waits for nothing, as before.
- The tray panel and the widget get info().caps as the main window does: core.js asks info() at the top level of
  every page that loads it, and both pages load it.
- The command palette only offers what leads somewhere: on macOS / Linux an action's tab must exist there too
  (SH.tabExists: TAB_CAP and a tab's own condition). "Disk health (SMART)" opens Live Monitor > Disks, which exists.
- The component sheet's actions: "Check for updates" (the Program Updater's "windows" tab) is the system's own updates
  there (the System tab), so it is offered, with the system's icon; actions of modules that don't exist are not.
The functions run in Node, taken from the real files; the action lists are read from the files."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from stellarhub.platform import caps

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(ROOT, "stellarhub", "ui")


def read(*p):
    with open(os.path.join(UI, *p), encoding="utf-8") as fh:
        return fh.read()


def block(src, start, end):
    i = src.index(start)
    return src[i:src.index(end, i) + len(end)]


def node(code):
    d = tempfile.mkdtemp()
    try:
        f = os.path.join(d, "t.js")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(code)
        r = subprocess.run(["node", f], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
        return json.loads(r.stdout.strip().splitlines()[-1])
    finally:
        shutil.rmtree(d, True)


CAPS_BLOCK = None


def caps_block():
    return block(read("js", "core.js"), "const CAPS_ALL = ", "t('Not available on this system') : m;")


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class RegistryCleanerQuestion(unittest.TestCase):
    def run_load(self, os_name, webview2):
        core = read("js", "core.js")
        load = block(core, "let settingsRead = false;\nasync function loadSettings() {", "\n}\nfunction setSetting(")[:-len("function setSetting(")]
        table = json.dumps(caps.table(os_name))
        stage = f"""
const emitted = []; const emit = ev => emitted.push(ev); const IN_APP = true; const t = s => s;
const window = {{}}; const WEBVIEW2 = {'true' if webview2 else 'false'}; const localStorage = {{ getItem: () => null }};
const state = {{ settings: {{}} }}; const DEFAULTS = {{ soundVolume: 0.6 }};
const isObj = x => !!x && typeof x === 'object' && !Array.isArray(x); const sanitizeSettings = x => ({{ ...x }});
const calls = [];
const call = async (name, arg) => {{ calls.push(name); return name === 'settings_get' ? {{ soundVolume: 0.5 }} : true; }};
const engine = async (mod, fn) => {{ calls.push(mod + '.' + fn); if (!has(mod)) throw new Error(mod + ': not available on this system'); return true; }};
"""
        script = stage + caps_block() + "\n" + load + f"""
let capsAt = -1;
setTimeout(() => {{ capsAt = calls.length; {'' if webview2 else f'setCaps({table});'} }}, 30);
loadSettings().then(() => console.log(JSON.stringify({{ calls, capsAt, cleaner: state.settings.registryCleaner }})));
"""
        return node(script)

    def test_macos_and_linux_never_ask_the_optimizer(self):
        for os_name in ("linux", "macos"):
            got = self.run_load(os_name, webview2=False)
            self.assertNotIn("optimizer.registry_backups_exist", got["calls"], os_name)
            self.assertFalse(got["cleaner"])
            self.assertIn("settings_set", got["calls"])                 # the answer is saved: it runs once
            self.assertGreaterEqual(got["capsAt"], 0)                     # it waited for the table

    def test_windows_asks_at_once_as_before(self):
        got = self.run_load("windows", webview2=True)
        self.assertEqual(got["calls"][:2], ["settings_get", "optimizer.registry_backups_exist"])
        self.assertTrue(got["cleaner"])
        self.assertEqual(got["capsAt"], -1)                              # done before any table came


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class TrayAndWidgetGetCaps(unittest.TestCase):
    def test_both_pages_load_core_js(self):
        for page in ("tray.html", "widget.html"):
            src = read(page)
            self.assertIn('<script src="js/core.js"></script>', src, page)
            self.assertLess(src.index("js/core.js"), src.index("js/tray-panel.js" if page == "tray.html" else "js/widget.js"))

    def test_core_asks_info_on_every_page(self):
        core = read("js", "core.js")
        start = "call('info').then(i => {"
        self.assertRegex(core, r"\n" + re.escape(start))                # at the top level, not inside a function
        info = block(core, start, "capsDone(caps); });")
        table = json.dumps(caps.table("linux"))
        got = node("""
const emitted = []; const emit = ev => emitted.push(ev); const IN_APP = true; const window = {}; const t = s => s;
const state = {}; const followSystem = () => {};
""" + caps_block() + f"""
const call = async name => name === 'info' ? {{ version: '4.0.0', caps: {table} }} : undefined;
{info}
capsReady.then(c => console.log(JSON.stringify({{ os: c.os, drivers: has('drivers'), monitor: has('monitor'), emitted }})));
""")
        self.assertEqual(got, {"os": "linux", "drivers": False, "monitor": True, "emitted": ["caps"]})


def parse_tabs():
    """{module id: [tab ids]} from core.js' MODS0."""
    core = read("js", "core.js")
    out = {}
    for m in re.finditer(r"\{ id: '(\w+)', name: '[^']*'[^{}]*?tabs: \[(.*?)\] \}", block(core, "const MODS0 = [", "\n];"), re.S):
        out[m.group(1)] = re.findall(r"\['(\w+)', '", m.group(2))
    return out


def tab_cap():
    src = read("js", "shell.js")
    raw = re.search(r"const TAB_CAP = (\{.*?\});\n", src).group(1)
    return json.loads(re.sub(r"(\w+):", r'"\1":', raw).replace("'", '"'))


def tab_there(os_name, mod, tab, tabs, tcap):
    return (caps.has(mod, os_name) and tab in tabs.get(mod, [])
            and (tab not in tcap.get(mod, {}) or caps.has(tcap[mod][tab], os_name)))


def palette_actions():
    """[(file, text, go, tab, cap, os)] of every palette action with a module to go to."""
    out = []
    for d, _, files in os.walk(os.path.join(UI, "js")):
        for f in files:
            if not f.endswith(".js"):
                continue
            with open(os.path.join(d, f), encoding="utf-8") as fh:
                src = fh.read()
            ident = re.search(r"^const ID = '(\w+)';", src, re.M)
            for m in re.finditer(r"\{ t: (?:SH\.t|_t|t)\('([^']+)'[^{}]*?\bgo: (ID|'(\w+)')[^{}]*\}", src):
                obj = m.group(0)
                go = m.group(3) or (ident.group(1) if ident else None)
                g = lambda k: (re.search(rf"\b{k}: '([\w.]+)'", obj) or [None, None])[1]
                out.append((f, m.group(1), go, g("tab"), g("cap"), g("os")))
    return out


class PaletteLeadsSomewhere(unittest.TestCase):
    def test_every_action_shown_on_macos_and_linux_has_its_tab(self):
        tabs, tcap = parse_tabs(), tab_cap()
        acts = palette_actions()
        self.assertGreater(len(acts), 40)
        for os_name in ("linux", "macos"):
            shown = [a for a in acts if a[2] not in ("settings", "admin") and (not a[4] or caps.has(a[4], os_name))
                     and a[5] != "windows" and caps.has(a[2], os_name)]
            self.assertTrue(shown)
            for f, text, go, tab, cap, _ in shown:
                if tab:
                    # what the module and cap rules alone would show must lead to a tab that exists, or the palette's
                    # tab rule (SH.tabExists) hides it: either way nothing shown leads nowhere
                    self.assertTrue(tab_there(os_name, go, tab, tabs, tcap) or tab in tcap.get(go, {}),
                                    f"{f}: {text!r} -> {go}/{tab} on {os_name}")

    def test_disk_health_opens_the_disks_tab(self):
        tabs, tcap = parse_tabs(), tab_cap()
        acts = {a[1]: a for a in palette_actions()}
        f, _, go, tab, cap, osn = acts["Disk health (SMART)"]
        self.assertEqual((go, tab, cap, osn), ("monitor", "disks", None, None))
        for os_name in ("linux", "macos"):
            self.assertTrue(tab_there(os_name, go, tab, tabs, tcap))

    def test_the_palette_checks_the_tab_outside_windows(self):
        shell = read("js", "shell.js")
        cap_ok = block(shell, "const capOk = a =>", ";\n")
        self.assertIn("SH.caps.os === 'windows' ||", cap_ok)
        self.assertIn("SH.tabExists(a.go, a.tab)", cap_ok)
        self.assertIn("SH.tabExists = (mid, tab) =>", shell)


class ComponentSheetActions(unittest.TestCase):
    def actions(self):
        src = read("js", "component-sheet.js")
        return re.findall(r"\[t\('([^']+)'\), '(\w+)', '(\w+)', '(\w+)'\]", src)

    def test_check_for_updates_leads_to_the_system_tab(self):
        tabs, tcap = parse_tabs(), tab_cap()
        acts = self.actions()
        self.assertIn(("Check for updates", "updater", "windows", "windows"), acts)
        for os_name in ("linux", "macos"):
            shown = [(label, m, tab) for label, m, tab, _ in acts if tab_there(os_name, m, tab, tabs, tcap)]
            self.assertIn(("Check for updates", "updater", "windows"), shown, os_name)
            # (4.3.0: the Optimizer is there with Cleanup, Startup and Repair, the system's own checks)
            self.assertTrue(all(tab in ("overview", "clean", "startup", "repair") for _, m, tab in shown if m == "optimizer"), shown)
            self.assertNotIn("drivers", [m for _, m, _ in shown])
            for label, m, tab in shown:
                self.assertIn(tab, tabs[m], (label, m, tab))
        # Windows: every action, as before
        self.assertTrue(all(tab_there("windows", m, tab, tabs, tcap) for _, m, tab, _ in acts))

    def test_the_filter_and_the_icon(self):
        src = read("js", "component-sheet.js")
        self.assertIn(".filter(([, m, tab]) => SH.caps.os === 'windows' || actionThere(m, tab))", src)
        self.assertIn("const actionThere = (m, tab) => (SH.tabExists ? SH.tabExists(m, tab) : SH.has(m));", src)
        self.assertIn("const actIcon = i => i === 'windows' && SH.caps.os !== 'windows'", src)
        self.assertNotIn("tab !== 'windows'", src)


if __name__ == "__main__":
    unittest.main()
