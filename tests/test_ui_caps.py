"""4.0.0 (macOS and Linux): the interface shows what this system has (info().caps, stellarhub/platform/caps.py).

- core.js: SH.has(key) is a module id or a feature key of the table; on Windows, before info() answers and in a
  browser (sample mode) everything exists; elsewhere a key the table doesn't list does not. SH.capsList filters the dock
  list without leaving a separator at either end or two in a row. An engine refusal (platform.NotAvailable) reads
  "Not available on this system".
- With Linux's or macOS's table the dock is exactly home, monitor, storage, benchmark, tester; with Windows' it is the
  3.4.0 dock, unchanged.
- Every capability key the interface asks for is a module or a feature of caps.py, or one of the few keys it documents
  as Windows-only for now.
The functions run in Node, taken from the real files."""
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

# keys the interface asks for that caps.py does not list yet: they exist on Windows only (js/core.js says the same)
UI_ONLY = set()   # every key the interface asks about is in caps.py (the 3.4.0 ones were added there)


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


def dock_ids():
    m = re.search(r"const DOCK = (\[[^\]]*\]);", read("js", "shell.js"))
    return json.loads(m.group(1).replace("'", '"'))


STAGE = r"""
const emitted = []; const emit = (ev, d) => emitted.push(ev);
const IN_APP = true; const window = {}; const t = s => 'T:' + s;
"""


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class CapsInCore(unittest.TestCase):
    def run_caps(self, script):
        code = block(read("js", "core.js"), "const CAPS_ALL = ", "t('Not available on this system') : m;")
        return node(STAGE + code + "\nconst DOCK = " + json.dumps(dock_ids()) + ";\n"
                    + "const out = x => console.log(JSON.stringify(x));\n" + script)

    def test_linux_and_macos_dock_is_exactly_the_portable_modules(self):
        """Phase 1's portable modules, plus the phase 2 ones whose macOS / Linux side is in (the Program Updater; App
        Hangar, Super Optimizer, Privacy & Security, Program Remover and Scheduled Tasks since 4.3.0)."""
        for os_name in ("linux", "macos"):
            got = self.run_caps(f"""
              const ok = setCaps({json.dumps(caps.table(os_name))});
              const list = capsList(DOCK);
              out({{ ok, list, ids: list.filter(x => x !== '|'), emitted }});""")
            self.assertTrue(got["ok"])
            self.assertEqual(got["ids"], ["home", "monitor", "remover", "updater", "hangar", "storage", "optimizer", "privacy", "benchmark", "tester", "autopilot"],
                             os_name)
            self.assertEqual(sorted(got["ids"]), sorted(caps.PORTABLE_MODULES + caps.PHASE2_MODULES))
            lst = got["list"]
            self.assertNotEqual(lst[0], "|"); self.assertNotEqual(lst[-1], "|")
            self.assertFalse(any(a == b == "|" for a, b in zip(lst, lst[1:])), lst)
            self.assertEqual(got["emitted"], ["caps"])   # the shell redraws the dock once

    def test_windows_dock_and_keys_are_unchanged(self):
        keys = list(caps.MODULES) + list(caps.FEATURES) + sorted(UI_ONLY) + ["some.new.key"]
        got = self.run_caps(f"""
          const before = {{ list: capsList(DOCK), has: {json.dumps(keys)}.map(has) }};
          setCaps({json.dumps(caps.table("windows"))});
          out({{ before, list: capsList(DOCK), has: {json.dumps(keys)}.map(has), emitted, os: caps.os }});""")
        self.assertEqual(got["before"]["list"], dock_ids())        # before info() answers: everything
        self.assertTrue(all(got["before"]["has"]))
        self.assertEqual(got["list"], dock_ids())                  # Windows: the 3.4.0 dock
        self.assertTrue(all(got["has"]))
        self.assertEqual(got["emitted"], [])                       # nothing to redraw on Windows

    def test_has_follows_the_table_and_unknown_keys_exist_on_windows_only(self):
        lin = caps.table("linux")
        keys = list(caps.MODULES) + list(caps.FEATURES) + sorted(UI_ONLY) + ["some.new.key"]
        got = self.run_caps(f"""setCaps({json.dumps(lin)}); out({json.dumps(keys)}.map(has));""")
        want = [caps.has(k, "linux") for k in keys]
        self.assertEqual(got, want)
        self.assertFalse(any(got[-len(UI_ONLY) - 1:]))

    def test_a_bad_table_is_ignored(self):
        got = self.run_caps("""out([setCaps(null), setCaps({}), setCaps({ os: 3 }), has('drivers'), emitted]);""")
        self.assertEqual(got, [False, False, False, True, []])

    def test_capslist_never_leaves_two_separators(self):
        table = {"os": "linux", "osName": "Linux", "modules": {"a": False, "b": True, "c": False, "d": True}, "features": {}}
        got = self.run_caps(f"""setCaps({json.dumps(table)}); out([capsList(['a', '|', 'b', '|', 'c', '|', '|', 'd', '|']), capsList(['|', 'a', '|']), capsList([])]);""")
        self.assertEqual(got, [["b", "|", "d"], [], []])

    def test_not_available_reads_as_such_and_other_errors_stay(self):
        got = self.run_caps("""out([errText('drivers: not available on this system'), errText('the disk is full'), errText(undefined), errText('')]);""")
        self.assertEqual(got[0], "T:Not available on this system")
        self.assertEqual(got[1], "the disk is full")
        self.assertIsNone(got[2])
        self.assertEqual(got[3], "")

    def test_the_message_matches_the_engine(self):
        from stellarhub.platform import NotAvailable
        msg = str(NotAvailable("drivers"))
        got = self.run_caps(f"""out(errText({json.dumps(msg)}));""")
        self.assertEqual(got, "T:Not available on this system")


class KeysTheInterfaceAsksFor(unittest.TestCase):
    """Every key in SH.has('...'), an action's cap: '...' and the shell's SEC_CAP / TAB_CAP maps exists in caps.py, or
    is one of the documented Windows-only keys (a typo would hide something on macOS/Linux for good)."""

    def keys(self):
        found = set()
        for d, _, files in os.walk(os.path.join(UI, "js")):
            for f in files:
                if not f.endswith(".js"):
                    continue
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    src = fh.read()
                found |= {(f, k) for k in re.findall(r"SH\.has\('([\w.]+)'\)", src)}
                found |= {(f, k) for k in re.findall(r"\bcap: '([\w.]+)'", src)}
        shell = read("js", "shell.js")
        sec = re.search(r"const SEC_CAP = \{([^}]*)\}", shell).group(1)
        found |= {("shell.js", k) for k in re.findall(r":\s*'([\w.]+)'", sec)}
        tab = re.search(r"const TAB_CAP = \{(.*?)\};", shell).group(1)
        found |= {("shell.js", k) for k in re.findall(r":\s*'([\w.]+)'", tab)}
        return found

    def test_every_key_is_known(self):
        known = set(caps.MODULES) | set(caps.FEATURES) | UI_ONLY
        found = self.keys()
        self.assertGreater(len(found), 20)
        self.assertEqual(sorted(x for x in found if x[1] not in known), [])

    def test_the_windows_only_keys_are_documented_in_core(self):
        core = read("js", "core.js")
        for k in UI_ONLY:
            self.assertIn(k, core)

    def test_the_dock_lists_only_modules_of_caps(self):
        self.assertEqual(sorted(x for x in dock_ids() if x != "|"), sorted(caps.MODULES))


class ShellReadsTheTable(unittest.TestCase):
    """Where the shell applies it (read from the code: the page itself is checked in a browser, tools/ui_shots)."""

    def test_ctrl_digits_follow_the_dock_shown(self):
        src = read("js", "shell.js")
        self.assertIn("const id = dockIds[+k - 1]", src)
        self.assertNotIn("const ORDER = DOCK", src)

    def test_the_boot_takes_the_table_before_drawing(self):
        src = read("js", "shell.js")
        boot = block(src, "SH.boot = async () => {", "SH.emit('boot');")
        self.assertLess(boot.index("SH.setCaps(info.caps)"), boot.index("forEach(buildModule)"))
        self.assertIn("SH.has(m.id)).forEach(buildModule)", boot)

    def test_modules_files_of_hidden_modules_are_not_loaded(self):
        src = read("js", "shell.js")
        ready = block(src, "SH.modulesReady = () =>", "}));")
        self.assertIn("SH.has(id)", ready)

    def test_window_buttons_need_custom_chrome(self):
        src = read("js", "window.js")
        self.assertIn("!SH.has('customChrome')", src)


if __name__ == "__main__":
    unittest.main()
