"""Does StellarHub start? (4.0.0, phase 1: CI on macOS and Linux; it passes on Windows too.)

Starts run.py in an isolated test copy (STELLARHUB_ISOLATED=1, portable, its data in a temp folder, --no-elevate) with
STELLARHUB_SMOKE=1: once the page says it is ready, a script runs in it (the dock, SH.inApp, the engine calls below
made from the page itself) and the app writes what it found to a JSON file and quits (app._smoke_arm). This script
then checks it:

  * the page reached ui_ready within 90 s and reported no errors;
  * the dock is exactly home, monitor, remover, updater, hangar, storage, optimizer, privacy, benchmark, tester on macOS and Linux (Windows: starts with home);
  * the dock is exactly home, monitor, storage, benchmark, tester on macOS and Linux (Windows: starts with home);
  * system.pc_info, system.displays, monitor.processes, storage.drives, benchmark.info and pcfit.assess answer ok;
  * at least 3 telemetry samples with numeric cpu, ram and ramTotal.

--nowindow: the same start without a window (STELLARHUB_SMOKE=nowindow), for a session with no desktop where no web
view can open (a Windows service session, a CI box without a display): the engine calls are made through the same Api
from Python, and the dock and SH.inApp are not checked.

--shot FILE.png: a picture of the screen with the window on it, just before the app quits (macOS: screencapture;
Linux under X11: ImageMagick's import; app._smoke_shot). A missing picture is not a failure.

The app must also quit by itself once it reported: one that has to be killed fails the check.

--exe PROGRAM: the same check on a built StellarHub (phase 3: the AppImage, the .deb's /opt/stellarhub/StellarHub,
StellarHub.app/Contents/MacOS/StellarHub) instead of run.py from the source.

    python tools/smoke_start.py [--nowindow] [--timeout 150] [--keep] [--shot FILE.png] [--exe PROGRAM]

Exit code 0 when everything passed, 1 otherwise; the report and the app's output are printed."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CALLS = [["system", "pc_info", []], ["system", "displays", []], ["monitor", "processes", []],
         ["storage", "drives", []], ["benchmark", "info", []], ["pcfit", "assess", []]]
DOCK_POSIX = ["home", "monitor", "remover", "updater", "hangar", "storage", "optimizer", "privacy", "benchmark", "tester"]
UI_READY_S = 90.0
PAGE_JS = r"""
(async () => {
  const out = { inApp: !!(window.SH && SH.inApp), dock: [], calls: {} };
  try { out.dock = [...document.querySelectorAll('button.dk[data-go]')].map(b => b.dataset.go); }
  catch (e) { out.dockError = String(e); }
  for (const [m, f, a] of __CALLS__) {
    const t0 = Date.now();
    try {
      const r = await window.pywebview.api.engine(m, f, a || []);
      out.calls[m + '.' + f] = { ok: !!(r && r.ok), error: (r && r.error) || null, ms: Date.now() - t0 };
    } catch (e) { out.calls[m + '.' + f] = { ok: false, error: String(e) }; }
  }
  window.pywebview.api.smoke_report(out);
})();
"""


def check(report, nowindow, posix):
    """The problems found in the app's report ([] when the start passed)."""
    bad = []
    if report.get("timeout"):
        bad.append("the app did not finish in time" + ("" if report.get("uiReady") else " (the page never got ready)"))
    if not nowindow:
        page = report.get("page") or {}
        at = report.get("uiReadyAt")
        if not page:
            bad.append("the page sent no findings")
        if not isinstance(at, (int, float)):
            bad.append("the page never said it was ready (ui_ready)")
        elif at > UI_READY_S:
            bad.append(f"slow: ui_ready came {at:.0f} s after the start ({UI_READY_S:.0f} s allowed)")
        if page and page.get("inApp") is not True:
            bad.append("SH.inApp is not true")
        dock = page.get("dock") or []
        if posix and dock != DOCK_POSIX:
            bad.append(f"dock is {dock}, expected {DOCK_POSIX}")
        if not posix and (not dock or dock[0] != "home"):
            bad.append(f"dock is {dock}")
        calls = page.get("calls") or {}
    else:
        calls = report.get("calls") or {}
    for mod, fn, _ in CALLS:
        r = calls.get(f"{mod}.{fn}")
        if not r or not r.get("ok"):
            bad.append(f"{mod}.{fn}: {(r or {}).get('error') or 'no answer'}")
    good = [s for s in report.get("tele") or []
            if all(isinstance(s.get(k), (int, float)) and not isinstance(s.get(k), bool) for k in ("cpu", "ram", "ramTotal"))]
    if len(good) < 3:
        bad.append(f"{len(good)} telemetry samples with cpu/ram/ramTotal (3 needed)")
    errors = report.get("errors") or []
    if errors:
        bad.append(f"the page reported {len(errors)} error(s): " + " | ".join(e[:200] for e in errors[:5]))
    return bad


def kill_tree(proc):
    try:
        import psutil
        p = psutil.Process(proc.pid)
        kids = p.children(recursive=True)
        for k in kids + [p]:
            try:
                k.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(kids + [p], timeout=5)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except OSError:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--nowindow", action="store_true", help="start without a window (no desktop)")
    ap.add_argument("--timeout", type=float, default=150.0, help="seconds before the start counts as failed")
    ap.add_argument("--keep", action="store_true", help="keep the temp folder (data, report, log)")
    ap.add_argument("--shot", help="a PNG of the screen with the window, taken just before the app quits")
    ap.add_argument("--exe", help="start this built program (an AppImage, StellarHub.app/Contents/MacOS/StellarHub, "
                                  "/opt/stellarhub/StellarHub) instead of run.py from the source")
    a = ap.parse_args(argv)

    work = tempfile.mkdtemp(prefix="stellarhub_smoke_")
    out, js = os.path.join(work, "report.json"), os.path.join(work, "smoke.js")
    with open(js, "w", encoding="utf-8") as fh:
        fh.write(PAGE_JS.replace("__CALLS__", json.dumps(CALLS)))
    env = dict(os.environ, STELLARHUB_ISOLATED="1", STELLARHUB_PORTABLE="1", STELLARHUB_PORTABLE_DATA=work,
               STELLARHUB_NO_DIALOGS="1", STELLARHUB_NO_SPLASH="1", STELLARHUB_SMOKE="nowindow" if a.nowindow else "1",
               STELLARHUB_SMOKE_OUT=out, STELLARHUB_SMOKE_JS=js, STELLARHUB_SMOKE_CALLS=json.dumps(CALLS),
               STELLARHUB_SMOKE_TIMEOUT=str(a.timeout),
               PYTHONUNBUFFERED="1")
    if a.shot and not a.nowindow:
        a.shot = os.path.abspath(a.shot)
        os.makedirs(os.path.dirname(a.shot), exist_ok=True)
        env["STELLARHUB_SMOKE_SHOT"] = a.shot
    cmd = [os.path.abspath(a.exe) if a.exe else sys.executable] + ([] if a.exe else [os.path.join(ROOT, "run.py")])
    cmd.append("--no-elevate")
    print("[smoke]", " ".join(cmd), "(nowindow)" if a.nowindow else "", flush=True)
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, cwd=work if a.exe else ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL)
    killed = False
    try:
        log, _ = proc.communicate(timeout=a.timeout + 30)
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        killed = True
        log, _ = proc.communicate()
        log = (log or b"") + b"\n[smoke] killed after the timeout\n"
    took = time.monotonic() - t0
    text = (log or b"").decode("utf-8", "replace")
    print(text[-12000:], flush=True)

    report = None
    try:
        with open(out, encoding="utf-8") as fh:
            report = json.load(fh)
    except (OSError, ValueError):
        pass
    if report is None:
        bad = [f"no report from the app (exit code {proc.returncode}, {took:.0f} s)"]
    else:
        bad = check(report, a.nowindow, posix=sys.platform != "win32")
        print("[smoke] report:", json.dumps(report, indent=1, default=str)[:6000], flush=True)
    if killed:
        bad.append(f"the app did not quit by itself (killed after {took:.0f} s)")
    if a.shot and not a.nowindow:
        print("[smoke] picture:", a.shot if os.path.isfile(a.shot) else "none", flush=True)
    # the app's own log files of this start (what did not reach its output): whole on a failure, else only what it
    # said about its window (on Linux: whether Chromium's sandbox is on, which the CI checks)
    for folder, _, files in os.walk(work):
        for f in files:
            if f.endswith(".log"):
                try:
                    with open(os.path.join(folder, f), encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                except OSError:
                    continue
                if bad:
                    print(f"[smoke] --- {f} ---\n" + text[-8000:], flush=True)
                else:
                    for line in text.splitlines():
                        if line.startswith("[window]"):
                            print(line, flush=True)
    if not a.keep:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print("[smoke] kept", work)
    if bad:
        print("[smoke] FAILED:\n  - " + "\n  - ".join(bad), flush=True)
        return 1
    print(f"[smoke] passed in {took:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
