"""Remove-and-clean flows end to end (round 10, part A): the interface against the engine's real answers.

- Program Remover's quarantine: a session that waited for a restart is restorable once the PC restarted. The engine
  says so in `waitingRestart` (read from the disk each time); `pendingRestart` counts the items that once needed a
  restart and never goes back to 0, so the session kept "Restart pending" and no Restore button for good.
- Restoring from the quarantine: what the engine could not put back is not called "put back in place". Nothing
  restored leaves the session as it was with its button; a part of it reads the list again from the engine.
- Program Remover > Batch: an uninstaller that failed keeps its warning (not a green leftover count), and the list
  refreshed after the batch no longer throws on the Uninstall button that Review replaced.
- Super Optimizer > Services: "Windows defaults" undoes the changes made in this session from their backups. It
  compared each service with its start type at the last read, which after Apply is the new one: it never undid
  anything in the app ("There were no changes to undo.").
- Super Optimizer > Optimize everything: Undo changes undoes that run only, not what an earlier run changed.
- Super Optimizer > Debloat, Services and Registry: what Windows did not take back on an undo is said, not called undone
  (the engine answers ok: false there, it does not throw).

The pieces are taken from the real files and run in Node against the small DOM of test_ui_dialogs."""
import os
import re
import shutil
import unittest

from tests import test_ui_dialogs as ui
from tests.test_ui_dialogs import js_function, js_line


def read(*p):
    return ui.read(*p)


class Node(unittest.TestCase):
    run_js = ui.Dialogs.run_js


def js_object(src, start):
    """The source of `start ... { ... };` (an object literal), by matching braces."""
    i = src.index(start)
    j = src.index("{", i)
    depth = 0
    for k in range(j, len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1] + ";"
    raise AssertionError(start)


STUBS = r"""
  const T = t, TC = t, fmt1 = n => n.toFixed(1), REAL = () => true, TODAY = new Date('2026-11-17');
  const toasts = [], acts = [], jobs = [];
  let realInfo = { purgeKept: 0 }, ensured = 0;
  const PROGRAMS = [], history = [], refreshers = new Set(), refresh = () => refreshers.forEach(f => f());
  const pi = () => '<span class="pi"></span>', iconByName = () => null, fmtDate = () => 'Nov 27', daysSince = () => 1;
  const stagger = noop, flip = (c, f) => f(), segHTML = () => '<div class="seg"></div>', wireSeg = noop;
  const hueOf = () => 1, iniOf = () => 'AA', typeOf = it => it.kind === 'regkey' ? 'reg' : 'folder';
  const jobErr = e => (e && e.message) || 'Something went wrong';
  const TYPES = { folder: ['Folders', 'folder'], reg: ['Registry', 'reg'] };
  const ensureReal = () => { ensured++; return Promise.resolve(); };
  Object.assign(SH, { toast: (m, o = {}) => toasts.push([m, o.kind || '']), logActivity: m => acts.push(m), placeSeg: noop,
    /* the column headers (SH.sortable, core.js): the usual order */
    sortable: () => ({ th: (c, l) => '<span>' + l + '</span>', sort: a => a, set() { return this; }, next() { return this; }, paint() {}, active: false, state: null }),
    emptyState: o => '<div class="empty">' + o.title + '</div>' });
  /* the batch's question away from its tab (#27): ELSEWHERE = the user is in another module; winHidden = in the tray */
  let winHidden = false; const calls2 = [];
  SH.activity = Object.assign({}, SH.activity, { here: () => !globalThis.ELSEWHERE });
  SH.call = (...a) => { calls2.push(a); return Promise.resolve(true); }; SH.go = (...a) => calls2.push(['go', ...a]); if (!SH.tc) SH.tc = (c, s) => s;
"""


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class RemoverQuarantine(Node):
    def code(self):
        src = read("js", "modules", "remover.js")
        return "\n".join([js_line(src, "const HOST = "), js_line(src, "const POSIX = "), js_line(src, "const baseName = "), js_line(src, "const PL = "), js_line(src, "const SMODE = "), js_line(src, "const wait = "),
                          js_line(src, "const fmtMB = "), "let qDays = 14; const sessions = [];",
                          js_object(src, "const API = {"), js_function(src, "loadRealSessions"),
                          js_function(src, "renderQuarantine")])

    def quarantine(self, scenario):
        return self.run_js(STUBS + r"""
          const now = Date.now() / 1000;
          let list = [];
          const sess = (id, o = {}) => ({ id, program: 'App ' + id, publisher: 'X', created: now - 86400, mode: 'quarantine',
            restorable: true, pendingRestart: 0, waitingRestart: false, ...o,
            items: [{ idx: 0, kind: 'folder', display: 'C:\\P\\' + id, status: 'done', target: 'C:\\P\\' + id, size: 1048576, restorable: true },
                    { idx: 1, kind: 'regkey', display: 'HKCU\\Software\\' + id, status: 'done', target: 'HKCU\\Software\\' + id, size: 0, restorable: true }] });
          let answer = null;
          Object.assign(SH, {
            engine: async (m, fn) => fn === 'quarantine_list' ? list : fn === 'init' ? { settings: { quarantine_days: 14 }, purgeKept: 0 } : null,
            job: async (m, fn, args) => { jobs.push([fn, ...args]); if (answer.ok && !answer.failed) list = []; return answer; } });   /* all back: the engine lists it no more */
          """ + self.code() + scenario)

    def test_a_session_that_waited_for_the_restart_is_restorable_after_it(self):
        out = self.quarantine(r"""
          list = [sess('after', { pendingRestart: 1, waitingRestart: false }), sess('before', { pendingRestart: 1, waitingRestart: true })];
          const el = document.body.appendChild(new El('section'));
          renderQuarantine(el); await tick(10);
          const row = id => $('.qs[data-s="' + id + '"]', el);
          out({ after: { all: !!$('[data-a="all"]', row('after')), one: $$('[data-a="one"]', row('after')).length, chip: row('after').textContent.includes('Restart pending') },
                before: { all: !!$('[data-a="all"]', row('before')), one: $$('[data-a="one"]', row('before')).length, chip: row('before').textContent.includes('Restart pending') } });
        """)
        self.assertEqual(out["after"], {"all": True, "one": 2, "chip": False})
        self.assertEqual(out["before"], {"all": False, "one": 0, "chip": True})

    def restore_all(self, answer):
        return self.quarantine(r"""
          list = [sess('a')];
          answer = """ + answer + r""";
          const el = document.body.appendChild(new El('section'));
          renderQuarantine(el); await tick(10);
          $('[data-a="all"]', $('.qs[data-s="a"]', el)).click(); await tick(30);
          const b = $('[data-a="all"]', $('.qs[data-s="a"]', el) || el);
          out({ toasts, acts, jobs, sessions: sessions.map(s => [s.id, s.items.length]), button: b ? [b.disabled, b.className.includes('rv-busy')] : null, ensured });
        """)

    def test_nothing_restored_is_not_put_back_in_place(self):
        out = self.restore_all("{ ok: 0, failed: 2, errors: ['C:\\\\P\\\\a: Something already exists at the original path'] }")
        self.assertEqual(out["jobs"], [["quarantine_restore", "a", None]])
        self.assertEqual(out["toasts"], [["Could not restore 2 items: C:\\P\\a: Something already exists at the original path", "error"]])
        self.assertEqual(out["acts"], [])                       # no "put back in place" in the activity log
        self.assertEqual(out["sessions"], [["a", 2]])           # still in the quarantine, as the engine says
        self.assertEqual(out["button"], [False, False])         # its button is back, ready for another try

    def test_a_partial_restore_says_what_stayed(self):
        out = self.restore_all("{ ok: 1, failed: 1, errors: ['HKCU\\\\Software\\\\a: denied'] }")
        self.assertEqual(out["toasts"], [["Could not restore 1 item: HKCU\\Software\\a: denied", "error"]])
        self.assertEqual(len(out["acts"]), 1)                   # what came back is logged
        self.assertGreaterEqual(out["ensured"], 1)              # and the list is read again from the engine

    def test_a_full_restore(self):
        out = self.restore_all("{ ok: 2, failed: 0, errors: [] }")
        self.assertEqual(out["toasts"], [["App a: everything put back in place.", ""]])
        self.assertEqual(out["sessions"], [])


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class OptimizerUndo(Node):
    def services(self, scenario, bids):
        src = read("js", "modules", "optimizer.js")
        code = "\n".join([js_line(src, "const svcBids = "), js_line(src, "const dropBid = "), js_line(src, "const START_N = "),
                          js_function(src, "renderServices")])
        return self.run_js(r"""
          const tc = t, REAL = true, state = { admin: true }, toasts = [], calls = [];
          const last = { svcBackup: null, regBackup: null, prevAc: null, startupChanged: [] };
          const DB = { services: [{ id: 'fax', name: 'Fax', desc: '', svc: ['Fax'], run: false, start: 'disabled', orig: 'disabled', cur: 'disabled', bal: 'disabled' }] };
          const busyBtn = (b, txt) => { b.disabled = true; b.textContent = txt; }, freeBtn = b => { b.disabled = false; };
          const refresh = noop, rendered = {}, wait = tick;
          let undoAnswer = { ok: true, restored: 1, failed: [] };
          const engJob = async (fn, args) => { calls.push([fn, ...args]); return undoAnswer; };
          const eng = async (fn, ...a) => { calls.push([fn, ...a]); return { ok: true, backup: 'new' }; };
          const load = async () => { calls.push(['load']); };
          const opts = [];
          Object.assign(SH, { toast: (m, o = {}) => { toasts.push(m); opts.push(o); }, requireAdmin: () => true, placeSeg: noop, logActivity: noop, sound: noop,
            sortable: () => ({ th: (c, l) => '<span>' + l + '</span>', sort: a => a, set() { return this; }, next() { return this; }, paint() {}, active: false, state: null }),
            emptyState: o => '<div class="empty">' + o.title + '</div>' });
          globalThis.requestAnimationFrame = f => f();
          """ + code + r"""
          svcBids.push(...""" + bids + r""");
          const el = document.body.appendChild(new El('section'));
          renderServices(el);
          """ + scenario)

    def test_windows_defaults_undoes_this_sessions_changes_newest_first(self):
        out = self.services(r"""
          $('#svReset', el).click(); await tick(20);
          out({ calls, toasts, left: svcBids });
        """, "['b1', 'b2']")
        self.assertEqual(out["calls"], [["services_undo_job", "b2"], ["services_undo_job", "b1"], ["load"]])
        self.assertEqual(out["toasts"], ["Services are back to how they were when StellarHub opened."])
        self.assertEqual(out["left"], [])

    def test_a_service_windows_did_not_put_back_is_named(self):
        out = self.services(r"""
          DB.services[0].start = DB.services[0].orig = DB.services[0].cur = 'manual';
          renderServices(el);                                   /* drawn again with the service as it is */
          $('.toggle', $('.sv-it[data-id="fax"]', el)).click();  /* manual -> disabled */
          $('#svApply', el).click(); await tick(20);
          const undo = opts.find(o => o.action).action; toasts.length = 0;
          undoAnswer = { ok: false, restored: 0, failed: ['Fax'] };
          await undo.run(); await tick(5);
          out({ toasts, left: svcBids, calls });
        """, "[]")
        self.assertEqual(out["toasts"][-1], "Undone, except: Fax.")
        self.assertNotIn("Services restored.", out["toasts"])
        self.assertEqual(out["left"], ["new"])                  # its backup is still there for Windows defaults

    def test_registry_entries_windows_did_not_take_back_are_said(self):
        # registry_undo_job answers { ok: false } (not thrown) when an entry was not imported again: it said
        # "Registry restored from the backup." and dropped the button to try again
        src = read("js", "modules", "optimizer.js")
        self.assertRegex(src, r"const part = r && r\.ok === false;\s*if \(!part && last\.regBackup === bid\) last\.regBackup = null;\s*"
                              r"say\(t\('Checking again…'\)\); await rescan\(\);\s*"
                              r"if \(part\) throw new Error\(t\('It did not work: \{msg\}', \{ msg: t\('Windows did not accept some of them\.'\) \}\)\);")

    def test_a_startup_switch_sends_one_change_at_a_time(self):
        # two clicks before Windows answered sent startup_set twice (s.on only flips when it answers)
        src = js_function(read("js", "modules", "optimizer.js"), "renderStartup")
        self.assertIn("const flipping = new Set();", src)
        self.assertRegex(src, r"const flip = async want => \{\s*if \(flipping\.has\(s\.id\)\) return false; flipping\.add\(s\.id\);\s*"
                              r"try \{ if \(REAL\) \{ try \{ await startupSet\(s, want\); \}.*?\}\s*"
                              r"finally \{ flipping\.delete\(s\.id\); \}")

    def test_a_startup_group_turned_back_on_leaves_off_what_the_user_had_off(self):
        """A row groups the entries of one program (here a Run value that is on and a Startup-folder shortcut the user
        turned off in Task Manager). Off then on (the switch, its Undo, Optimize everything's Undo) turned the
        shortcut on too: every id of the group was sent back on."""
        src = read("js", "modules", "optimizer.js")
        out = self.run_js(r"""
          const calls = [];
          const eng = async (fn, ...a) => { calls.push([fn, ...a]); return { ok: true }; };
          """ + js_function(src, "startupSet") + r"""
          const row = { id: 'grp|app.exe', ids: ['run|HKCU|0|App', 'folder|HKCU|0|App.lnk'], onIds: ['run|HKCU|0|App'], on: true };
          await startupSet(row, false); await startupSet(row, true);
          await startupSet(row, false); await startupSet(row, true);
          const off = { id: 'grp|b.exe', ids: ['run|HKCU|0|B', 'run|HKCU|0|B2'], onIds: [], on: false };
          await startupSet(off, true);                        /* all off: the user turns the app on */
          const pkg = { id: 'pkg|x|y', on: true };            /* a Store app's row: one id, no group */
          await startupSet(pkg, false); await startupSet(pkg, true);
          out(calls);
        """)
        self.assertEqual(out, [["startup_set", ["run|HKCU|0|App"], False], ["startup_set", ["run|HKCU|0|App"], True],
                               ["startup_set", ["run|HKCU|0|App"], False], ["startup_set", ["run|HKCU|0|App"], True],
                               ["startup_set", ["run|HKCU|0|B", "run|HKCU|0|B2"], True],
                               ["startup_set", ["pkg|x|y"], False], ["startup_set", ["pkg|x|y"], True]])

    def test_windows_defaults_with_nothing_changed(self):
        out = self.services(r"""
          $('#svReset', el).click(); await tick(20);
          out({ calls, toasts });
        """, "[]")
        self.assertEqual(out["calls"], [])
        self.assertEqual(out["toasts"], ["There were no changes to undo."])

    def test_optimize_everything_undoes_its_own_run(self):
        run = js_function(read("js", "modules", "optimizer.js"), "runPlan")
        # what an earlier run changed is forgotten before this one starts, so its Undo only puts back what it did
        self.assertRegex(run, r"let freed = 0; const log = \[\];\s*/\*[^*]*\*/\s*last\.startupChanged = \[\]; last\.svcBackup = null; last\.prevAc = null;\s*for \(const s of steps\)")


    def test_a_debloat_setting_windows_did_not_take_back_is_not_called_undone(self):
        # tweak_undo answers { ok: false, errors } (it does not throw) when a value could not be put back: the row's
        # Undo said "{name}: back as it was." and the run's Undo "Changes undone." for it
        src = read("js", "modules", "optimizer.js")
        self.assertIn("r = await engD('tweak_undo', x.id);", src)
        self.assertRegex(src, r"if \(r && r\.ok === false\) \{ SH\.toast\(t\(\"Windows didn't accept the change: \{error\}\", "
                              r"\{ error: \(r\.errors \|\| \[\]\)\[0\] \|\| '' \}\), \{ kind: 'error' \}\); return; \}\s*"
                              r"SH\.toast\(t\('\{name\}: back as it was\.'")
        self.assertIn("const r = await engD('tweak_undo', id); if (!r || r.ok === false) errs.push(x.t);", src)


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class RemoverBatch(Node):
    def test_a_batch_tab_drawn_again_leaves_one_refresher(self):
        src = read("js", "modules", "remover.js")
        code = "\n".join([js_line(src, "const HOST = "), js_line(src, "const POSIX = "), js_line(src, "const baseName = "), js_line(src, "const PL = "), js_line(src, "const wait = "), js_line(src, "const fmtMB = "),
                          js_line(src, "const CHK = "), js_line(src, "const ALLCHK = "), js_function(src, "setTri"),
                          js_line(src, "const triKeys = "), js_line(src, "const QUEUE_EMPTY = "), js_object(src, "const API = {"),
                          js_line(src, "let unRuns = "), js_line(src, "const unBusy = "), js_line(src, "const unBusySay = "),
                          js_function(src, "renderBatch")])
        out = self.run_js(STUBS.replace("REAL = () => true", "REAL = () => false") + r"""
          const sessions = [], qDays = 14, rnd = () => .5, leftoversFor = () => [], openFlow = noop;
          El.prototype.insertAdjacentHTML = function (pos, h) { const tmp = new El('div'); tmp.innerHTML = h;
            for (const k of tmp.children.slice()) { if (pos === 'afterbegin') { k.parentElement = this; this.children.unshift(k); } else this.appendChild(k); } };
          PROGRAMS.push({ id: 'p1', name: 'One', pub: 'A', mb: 10, prot: false, silent: true }, { id: 'p2', name: 'Two', pub: 'B', mb: 20, prot: false, silent: true });
          const el = document.body.appendChild(new El('section'));
          """ + code + r"""
          renderBatch(el); renderBatch(el);                         /* drawn again, as after a batch */
          $('.pr[data-p="p1"]', el).click();
          $('#rbGo', el).click(); await tick(5);                    /* the new batch runs (its restore point) */
          refresh();
          out({ refreshers: refreshers.size, n: $('#rbN', el).textContent });
        """)
        self.assertEqual(out, {"refreshers": 1, "n": "1"})


    def test_a_failed_uninstaller_in_a_batch_keeps_its_warning(self):
        src = read("js", "modules", "remover.js")
        code = "\n".join([js_line(src, "const HOST = "), js_line(src, "const POSIX = "), js_line(src, "const baseName = "), js_line(src, "const PL = "), js_line(src, "const wait = "), js_line(src, "const fmtMB = "),
                          js_line(src, "const mmss = "), js_line(src, "const CHK = "), js_line(src, "const ALLCHK = "),
                          js_function(src, "setTri"), js_line(src, "const triKeys = "), js_line(src, "const QUEUE_EMPTY = "),
                          src[src.index("const mapItem = "):src.index("});", src.index("const mapItem = ")) + 3],
                          js_line(src, "let unRuns = "), js_line(src, "const unBusy = "), js_line(src, "const unBusySay = "),
                          js_function(src, "renderBatch")])
        out = self.run_js(STUBS + r"""
          const byEid = new Map(), openFlow = noop;
          El.prototype.insertAdjacentHTML = function (pos, h) { const tmp = new El('div'); tmp.innerHTML = h; for (const k of tmp.children.slice()) this.appendChild(k); };
          El.prototype.replaceWith = function (n) { const p = this.parentElement; const i = p.children.indexOf(this); n.parentElement = p; p.children[i] = n; this.parentElement = null; };
          PROGRAMS.push({ id: 'r1', eid: 'E1', name: 'One', pub: 'A', mb: 10, silent: true }, { id: 'r2', eid: 'E2', name: 'Two', pub: 'B', mb: 20, silent: true });
          PROGRAMS.forEach(p => byEid.set(p.eid, p));
          SH.job = async () => ({ results: [
            { program: { id: 'E1', name: 'One' }, uninstall: { ok: true }, scan: { key: 'E1', items: [{ id: 'a', kind: 'folder', target: 'C:/x', score: 90 }] } },
            { program: { id: 'E2', name: 'Two' }, uninstall: { ok: false, cancelled: true, still_registered: true }, scan: { key: 'E2', items: [] } }] });
          const el = document.body.appendChild(new El('section'));
          """ + code + r"""
          renderBatch(el); await tick(5);
          $('.pr[data-p="r1"]', el).click(); $('.pr[data-p="r2"]', el).click();
          $('#rbGo', el).click(); await tick(20);
          const chip = id => { const c = $('.qi[data-p="' + id + '"] .chip', el); return [c.textContent, c.className]; };
          out({ one: chip('r1'), two: chip('r2'), toasts });
        """)
        self.assertEqual(out["one"], ["1 leftover", "chip ok"])
        self.assertEqual(out["two"], ["With warnings", "chip warn"])
        self.assertEqual(out["toasts"], [["The program is still registered: maybe you cancelled the uninstaller. Review the leftovers carefully.", "warning"]])

    def test_a_second_batch_waits_for_the_first(self):
        """#28: one uninstall at a time. While a batch runs, a batch started from the tab drawn again is refused with
        a message (the engine would refuse it too), and once the first ends one can start."""
        src = read("js", "modules", "remover.js")
        code = "\n".join([js_line(src, "const HOST = "), js_line(src, "const POSIX = "), js_line(src, "const baseName = "), js_line(src, "const PL = "), js_line(src, "const wait = "), js_line(src, "const fmtMB = "),
                          js_line(src, "const mmss = "), js_line(src, "const CHK = "), js_line(src, "const ALLCHK = "),
                          js_function(src, "setTri"), js_line(src, "const triKeys = "), js_line(src, "const QUEUE_EMPTY = "),
                          src[src.index("const mapItem = "):src.index("});", src.index("const mapItem = ")) + 3],
                          js_line(src, "let unRuns = "), js_line(src, "const unBusy = "), js_line(src, "const unBusySay = "),
                          js_function(src, "renderBatch")])
        out = self.run_js(STUBS + r"""
          const byEid = new Map(), openFlow = noop;
          El.prototype.insertAdjacentHTML = function (pos, h) { const tmp = new El('div'); tmp.innerHTML = h; for (const k of tmp.children.slice()) this.appendChild(k); };
          El.prototype.replaceWith = function (n) { const p = this.parentElement; const i = p.children.indexOf(this); n.parentElement = p; p.children[i] = n; this.parentElement = null; };
          PROGRAMS.push({ id: 'r1', eid: 'E1', name: 'One', pub: 'A', mb: 10, silent: true }, { id: 'r2', eid: 'E2', name: 'Two', pub: 'B', mb: 20, silent: true });
          PROGRAMS.forEach(p => byEid.set(p.eid, p));
          let calls = 0, finish = null;
          SH.job = () => { calls++; return new Promise(r => { finish = () => r({ results: [] }); }); };
          """ + code + r"""
          const a = document.body.appendChild(new El('section')), b = document.body.appendChild(new El('section'));
          renderBatch(a); renderBatch(b); await tick(5);
          $('.pr[data-p="r1"]', a).click(); $('#rbGo', a).click(); await tick(5);
          const r = { first: calls };
          $('.pr[data-p="r2"]', b).click(); $('#rbGo', b).click(); await tick(5);
          r.second = calls; r.said = toasts.slice();
          finish(); await tick(20);
          $('#rbGo', b).click(); await tick(5); r.after = calls;
          out(r);
        """)
        self.assertEqual((out["first"], out["second"], out["after"]), (1, 1, 2))
        self.assertTrue(any("Another uninstall is running" in str(t) for t in out["said"]), out["said"])

    def test_a_batch_says_each_step_and_asks_when_an_uninstaller_stalls(self):
        """3.1: the queue says Looking for leftovers once the uninstaller is done (Foxit's long search read as stuck),
        an uninstaller with no activity gets Show window / Retry with windows / Stop waiting, the long restore point
        sentence goes to a line above the button (it spilled out of the pill), and a process the uninstaller left open
        is named."""
        src = read("js", "modules", "remover.js")
        code = "\n".join([js_line(src, "const HOST = "), js_line(src, "const POSIX = "), js_line(src, "const baseName = "), js_line(src, "const PL = "), js_line(src, "const wait = "), js_line(src, "const fmtMB = "),
                          js_line(src, "const mmss = "), js_line(src, "const durTxt = "), js_line(src, "const CHK = "),
                          js_line(src, "const ALLCHK = "), js_function(src, "setTri"), js_line(src, "const triKeys = "),
                          js_line(src, "const QUEUE_EMPTY = "),
                          src[src.index("const mapItem = "):src.index("});", src.index("const mapItem = ")) + 3],
                          js_line(src, "let unRuns = "), js_line(src, "const unBusy = "), js_line(src, "const unBusySay = "),
                          js_function(src, "renderBatch")])
        out = self.run_js(STUBS + r"""
          const byEid = new Map(), openFlow = noop, calls = [];
          El.prototype.insertAdjacentHTML = function (pos, h) { const tmp = new El('div'); tmp.innerHTML = h; for (const k of tmp.children.slice()) this.appendChild(k); };
          El.prototype.replaceWith = function (n) { const p = this.parentElement; const i = p.children.indexOf(this); n.parentElement = p; p.children[i] = n; this.parentElement = null; };
          PROGRAMS.push({ id: 'r1', eid: 'E1', name: 'Foxit PDF Editor', pub: 'Foxit', mb: 2300, silent: true });
          PROGRAMS.forEach(p => byEid.set(p.eid, p));
          SH.engine = async (...a) => { calls.push(a.slice(1)); return a[3] === 'show' ? 0 : true; };
          let send, finish; const snap = {};
          SH.job = (m, fn, args, o) => new Promise(res => { send = d => o.onProgress({ kind: 'progress', data: d }); finish = res; });
          const el = document.body.appendChild(new El('section'));
          """ + code + r"""
          renderBatch(el); await tick(5);
          $('.pr[data-p="r1"]', el).click(); $('#rbGo', el).click(); await tick(5);
          const chip = () => $('.qi[data-p="r1"] .chip', el).textContent, go = () => $('#rbGo .bl', el).textContent;
          send({ step: 'restore', status: 'running' });
          snap.rp = [go(), $('#rbSay', el).textContent, $('#rbSay', el).hidden];
          send({ step: 'restore', status: 'done', pid: 'E1', stage: 'uninstall', status: 'running', stalled: 0 });
          snap.un = [chip(), go(), $('#rbSay', el).hidden, $('#rbStall', el).hidden !== false];
          send({ pid: 'E1', stage: 'uninstall', status: 'running', stalled: 160, retry: true });
          snap.stall = [$('#rbStall', el).hidden, $$('#rbStall [data-w]', el).map(b => b.dataset.w), $('#rbStall p span', el).textContent];
          $('#rbStall [data-w="show"]', el).click(); await tick(5);
          snap.shown = [toasts.slice(-1)[0][0], $('#rbStall', el).hidden];
          $('#rbStall [data-w="stop"]', el).click(); await tick(5);
          snap.stopped = [$('#rbStall', el).hidden];
          /* a run that already shows its windows (or was retried): no Retry with windows (the engine says data.retry) */
          send({ pid: 'E1', stage: 'uninstall', status: 'running', stalled: 200, retry: false });
          snap.noretry = $$('#rbStall [data-w]', el).map(b => b.dataset.w);
          send({ pid: 'E1', stage: 'uninstall', status: 'running', stalled: 0 });
          send({ pid: 'E1', stage: 'scan', status: 'running', stalled: 0 });
          snap.scan = [chip(), go()];
          send({ pid: 'E1', stage: 'end', status: 'done', stalled: 0 });
          finish({ results: [{ program: { id: 'E1', name: 'Foxit PDF Editor' }, uninstall: { ok: true, lingering: ['brave.exe'] }, scan: { key: 'E1', items: [] } }] });
          await tick(10);
          /* the ellipsis as three dots: Node's output is read in the console's code page */
          out(JSON.parse(JSON.stringify({ snap, calls, chip: chip(), toasts: toasts.map(t => t[0]) }).replace(/…/g, '...')));
        """)
        s = out["snap"]
        self.assertEqual(s["rp"], ["Creating the restore point...", "Creating the restore point (0:00). This can take a few minutes.", False])
        self.assertEqual(s["un"], ["Uninstalling", "Uninstalling Foxit PDF Editor...", True, True])
        self.assertEqual(s["stall"][0:2], [False, ["show", "windows", "stop"]])
        self.assertIn("Foxit PDF Editor has shown no activity for 2 min 40 s.", s["stall"][2])
        self.assertEqual(s["shown"], ["The uninstaller has no window to show.", False])
        self.assertEqual(s["stopped"], [True])
        self.assertEqual(s["noretry"], ["show", "stop"])
        self.assertEqual(s["scan"], ["Looking for leftovers", "Looking for leftovers: Foxit PDF Editor"])
        self.assertEqual(out["calls"], [["uninstall_wait", "E1", "show"], ["uninstall_wait", "E1", "stop"]])
        self.assertEqual(out["chip"], "0 leftovers")
        self.assertIn("Foxit PDF Editor: its uninstaller left brave.exe open. StellarHub did not wait for it; close it when you like.", out["toasts"])

    def test_the_batch_can_be_stopped_and_its_question_reaches_you_elsewhere(self):
        """#27: an uninstaller with no activity while the user is in another module gets a toast whose View comes back
        to the batch; with the window in the tray, a Windows notification. Stop the batch cancels the job; the
        programs not started say so."""
        src = read("js", "modules", "remover.js")
        code = "\n".join([js_line(src, "const HOST = "), js_line(src, "const POSIX = "), js_line(src, "const baseName = "), js_line(src, "const PL = "), js_line(src, "const wait = "), js_line(src, "const fmtMB = "),
                          js_line(src, "const mmss = "), js_line(src, "const durTxt = "), js_line(src, "const CHK = "),
                          js_line(src, "const ALLCHK = "), js_function(src, "setTri"), js_line(src, "const triKeys = "),
                          js_line(src, "const QUEUE_EMPTY = "),
                          src[src.index("const mapItem = "):src.index("});", src.index("const mapItem = ")) + 3],
                          js_line(src, "let unRuns = "), js_line(src, "const unBusy = "), js_line(src, "const unBusySay = "),
                          js_function(src, "renderBatch")])
        out = self.run_js(STUBS + r"""
          const byEid = new Map(), openFlow = noop; const toastOpts = [];
          const toast0 = SH.toast; SH.toast = (m, o = {}) => { toastOpts.push(o); return toast0(m, o); };
          El.prototype.insertAdjacentHTML = function (pos, h) { const tmp = new El('div'); tmp.innerHTML = h; for (const k of tmp.children.slice()) this.appendChild(k); };
          El.prototype.replaceWith = function (n) { const p = this.parentElement; const i = p.children.indexOf(this); n.parentElement = p; p.children[i] = n; this.parentElement = null; };
          PROGRAMS.push({ id: 'r1', eid: 'E1', name: 'One', pub: 'A', mb: 10, silent: true }, { id: 'r2', eid: 'E2', name: 'Two', pub: 'B', mb: 20, silent: true });
          PROGRAMS.forEach(p => byEid.set(p.eid, p));
          let send, finish, cancelled = 0; const snap = {};
          SH.job = (m, fn, args, o) => { const p = new Promise(res => { send = d => o.onProgress({ kind: 'progress', data: d }); finish = res; }); p.cancel = () => { cancelled++; }; return p; };
          const el = document.body.appendChild(new El('section'));
          """ + code + r"""
          renderBatch(el); await tick(5);
          snap.idle = $('#rbStop', el).hidden !== false;   /* the stand-in DOM reads the attribute as undefined */
          $('.pr[data-p="r1"]', el).click(); $('.pr[data-p="r2"]', el).click(); $('#rbGo', el).click(); await tick(5);
          snap.running = $('#rbStop', el).hidden;
          globalThis.ELSEWHERE = true;
          send({ pid: 'E1', stage: 'uninstall', status: 'running', stalled: 160, retry: false });
          snap.toast = toasts.slice(-1)[0]; toastOpts.slice(-1)[0].action.run();
          send({ pid: 'E1', stage: 'uninstall', status: 'running', stalled: 0 });
          winHidden = true;
          send({ pid: 'E1', stage: 'uninstall', status: 'running', stalled: 200, retry: false });
          winHidden = false; globalThis.ELSEWHERE = false;
          $('#rbStop', el).click(); await tick(5);
          snap.stopping = [cancelled, $('#rbStop', el).disabled];
          finish({ cancelled: true, results: [{ program: { id: 'E1', name: 'One' }, cancelled: true, uninstall: { ok: false, cancelled: true } },
                                              { program: { id: 'E2', name: 'Two' }, skipped: true }] });
          await tick(20);
          const chip = id => $('.qi[data-p="' + id + '"] .chip', el).textContent;
          out(JSON.parse(JSON.stringify({ snap, calls2, chips: [chip('r1'), chip('r2')], toasts: toasts.map(t => t[0]), acts }).replace(/…/g, '...')));
        """)
        s = out["snap"]
        self.assertEqual((s["idle"], s["running"]), (True, False))
        self.assertIn("One has shown no activity for 2 min 40 s.", s["toast"][0])
        self.assertEqual(s["toast"][1], "warning")
        self.assertIn(["go", "remover", {"tab": "batch"}], out["calls2"])
        note = [c for c in out["calls2"] if c[0] == "notify_activity"]
        self.assertEqual(len(note), 1)
        self.assertEqual(note[0][2:], ["remover", "batch"])
        self.assertIn("One has shown no activity for 3 min 20 s.", note[0][1])
        self.assertEqual(s["stopping"], [1, True])
        self.assertEqual(out["chips"], ["Not waited for", "Not started"])
        self.assertIn("Batch stopped. The uninstaller that was running stays open; the programs not started are still installed.", out["toasts"])
        self.assertEqual(out["acts"], [])                       # nothing was uninstalled: no "0 programs" line


if __name__ == "__main__":
    unittest.main()
