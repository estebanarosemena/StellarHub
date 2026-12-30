"""Program Remover on macOS and Linux (4.3.0). On those systems the interface's SH.engine('remover', ...) comes here
(engine/__init__.py, POSIX_ENGINE); Windows keeps engine/remover.py. Same calls and shapes as Windows' in what the
page uses there; the platform layer (platform/<os>/uninstall.py, posix/uninstall.py) lists the apps, removes each
one the way it was installed and says where it keeps its things.

- Uninstall: the app goes the way it came (Homebrew, Flatpak, Snap, the distribution's package manager through the
  system's password window), or to the Trash (an app copied to Applications, an AppImage). A package whose removal
  would take part of the system with it is refused before anything runs.
- Leftovers: only in the user's folder, matched by the app's exact id (checked) or its name (unchecked); its data
  (containers, ~/.var/app, ~/snap) is listed as "Your data", never checked by default. Whatever is chosen goes to
  StellarHub's quarantine and can be put back from there.
- No restore point, no watched installs, no hunter mode, no registry: those are Windows' (caps remover.*)."""
import csv
import json
import os
import re
import threading
import time
import webbrowser

from .. import paths as _app_paths
from .. import platform as _platform
from ..i18n import tr
from ..platform.posix import uninstall as U

EXPORTS = {"init", "programs", "icons", "details", "quarantine_list", "quarantine_delete", "quarantine_empty",
           "history", "clear_history", "set_settings", "traces", "trace_delete", "hunter_file", "open_path",
           "search_web", "export_programs", "forget_scan", "uninstall_wait"}
JOBS = {"background", "scan", "remove", "uninstall", "batch_uninstall", "quarantine_restore"}

MAC = _platform.OS == "macos"
DEFAULTS = {"delete_mode": "quarantine", "quarantine_days": 14, "default_level": "moderate", "exclusions": []}
SCORE = {"high": 95, "medium": 80, "low": 60}
LEVEL_MIN = {"safe": 90, "moderate": 70, "advanced": 50}
PRESELECT = 85
PERSONAL_GROUPS = {"Containers", "App data"}
SOURCE_LABEL = {"cask": "Homebrew", "appstore": "App Store", "app": "Application", "flatpak": "Flatpak",
                "snap": "Snap", "appimage": "AppImage", "package": "Package"}
_progs, _scans = {}, {}
_lock = threading.Lock()
_busy = threading.Lock()


def _plat():
    if MAC:
        from ..platform.macos import uninstall as M
        return M
    from ..platform.linux import uninstall as L
    return L


def _dir():
    d = os.path.join(_app_paths.data_dir(), "remover")
    os.makedirs(d, exist_ok=True)
    return d


def _json_read(name, default):
    try:
        with open(os.path.join(_dir(), name), encoding="utf-8") as fh:
            v = json.load(fh)
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def _json_write(name, value):
    p = os.path.join(_dir(), name)
    with open(p + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(value, fh, ensure_ascii=False)
    os.replace(p + ".tmp", p)


# ============================================================================================ settings, history
def _settings():
    s = dict(DEFAULTS)
    for k, v in _json_read("settings.json", {}).items():
        if k in DEFAULTS and isinstance(v, type(DEFAULTS[k])):
            s[k] = v
    return s


def set_settings(changes):
    s = _settings()
    for k, v in (changes or {}).items():
        if k in DEFAULTS and isinstance(v, type(DEFAULTS[k])) and not isinstance(v, bool):
            s[k] = v
    if s["delete_mode"] not in ("quarantine", "delete"):
        s["delete_mode"] = "quarantine"
    _json_write("settings.json", s)
    return s


def _log(action, title, detail):
    with _lock:
        h = _json_read("history.json", [])
        h.insert(0, {"time": time.time(), "action": action, "title": title, "detail": detail or {}})
        _json_write("history.json", h[:300])


def history():
    return _json_read("history.json", [])


def clear_history():
    _json_write("history.json", [])
    return True


def init():
    s = _settings()
    try:
        purged = U.q_purge(int(s["quarantine_days"]))
    except Exception:  # noqa: BLE001
        purged = 0
    return {"admin": False, "settings": s, "pending_reboot": False, "quarantine": U.q_stats(), "purged": purged,
            "purgeKept": 0}


# ============================================================================================ programs
def _date(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts)) if ts else ""


def _ui(p):
    prot = p.get("protected") or ""
    src = p.get("source") or ""
    return {"id": p["id"], "name": p["name"], "version": p.get("version") or "", "publisher": p.get("publisher") or "",
            "location": p.get("location") or "", "size": p.get("size") or 0, "date": _date(p.get("date")),
            "kind": src, "kind_label": _kind_label(p), "source": src, "arch": tr(SOURCE_LABEL.get(src, "")) if src else "",
            "user": True, "protected": {"category": "system", "label": prot, "no_force": True, "scan_level_max": "safe"} if prot else None,
            "broken": False, "orphan": False, "no_uninstaller": False, "can_quiet": not prot, "url": "",
            "location_inferred": False, "msi_code": "", "no_remove": bool(prot)}


def _kind_label(p):
    src = p.get("source")
    if src == "cask":
        return tr("Homebrew cask")
    if src == "appstore":
        return tr("Mac App Store")
    if src == "app":
        return tr("Copied to Applications")
    if src == "flatpak":
        return tr("Flatpak ({where})", where=tr("system") if p.get("installation") == "system" else tr("just you"))
    if src == "package":
        return tr("The system's package ({name})", name=p.get("package") or "")
    return tr(SOURCE_LABEL.get(src, "")) if src else ""


def _all():
    with _lock:
        return list(_progs.values())


def _get(pid):
    with _lock:
        p = _progs.get(pid)
    if p is None:
        programs_list()
        with _lock:
            p = _progs.get(pid)
    if p is None:
        raise KeyError(tr("That program is no longer installed"))
    return p


def programs_list(fresh=False):
    progs = _plat().programs()
    with _lock:
        old = dict(_progs)
        _progs.clear()
        for p in progs:
            if not p.get("size") and old.get(p["id"], {}).get("size"):
                p["size"] = old[p["id"]]["size"]
            _progs[p["id"]] = p
    out = []
    for p in sorted(progs, key=lambda x: x["name"].lower()):
        d = _ui(p)
        d["icon"] = _icons_cache().get(p["id"])
        out.append(d)
    return out


def programs(fresh=False):
    return programs_list(fresh)


def count():
    """How many programs the Programs tab lists (Home's count)."""
    try:
        return len(_plat().programs())
    except Exception:  # noqa: BLE001
        return 0


_ICONS = {}


def _icons_cache():
    return _ICONS


def icons(ids):
    out = {}
    for pid in ids or []:
        with _lock:
            p = _progs.get(pid)
        if p:
            ic = _ICONS.get(pid) or _plat().icon(p)
            if ic:
                _ICONS[pid] = out[pid] = ic
    return out


def _measure(p):
    loc = p.get("location") or ""
    if not loc or not os.path.exists(loc):
        return p.get("size") or 0
    if os.path.isfile(loc):
        return os.path.getsize(loc)
    return U.measure(loc)[1]


def background(job):
    """After the list is drawn: icons (macOS) and sizes, in batches (data icons / sizes, store always None)."""
    progs = _all() or [p for p in (_progs.get(x["id"]) for x in programs_list()) if p]
    n = max(1, len(progs))
    icons_, sizes = {}, {}
    for i, p in enumerate(progs):
        job.check()
        try:
            if p["id"] not in _ICONS:
                ic = _plat().icon(p)
                if ic:
                    _ICONS[p["id"]] = icons_[p["id"]] = ic
            if not p.get("size") or p.get("source") in ("app", "cask", "appstore", "flatpak"):
                s = _measure(p)
                if s and s != p.get("size"):
                    p["size"] = sizes[p["id"]] = s
        except Exception:  # noqa: BLE001
            pass
        if len(icons_) + len(sizes) >= 12 or i == len(progs) - 1:
            job.progress((i + 1) / n, p["name"], force=True, icons=icons_, sizes=sizes, store=None)
            icons_, sizes = {}, {}
    return True


def details(pid):
    p = _get(pid)
    procs = []
    run = getattr(_plat(), "running", None)
    if run:
        who = run(p)
        if who:
            procs = [{"pid": 0, "name": who, "path": ""}]
    return {**_ui(p), "processes": procs, "command": _command_text(p), "uninstall_string": _command_text(p),
            "quiet_string": "", "package": p.get("package", ""), "key_display": "", "pending_reboot": False,
            "admin": False, "has_uninstaller": True}


def _command_text(p):
    src = p.get("source")
    if src == "cask":
        return f"brew uninstall --cask {p.get('cask')}"
    if src == "flatpak":
        return f"flatpak uninstall --{p.get('installation') or 'user'} {p.get('app')}"
    if src == "snap":
        return f"snap remove {p.get('app')}"
    if src == "package":
        tool = {"deb": "apt-get remove", "rpm": "dnf remove", "arch": "pacman -R"}.get(p.get("family"), "remove")
        return f"pkexec {tool} {p.get('package')}"
    return tr("Moved to the Trash")


# ============================================================================================ leftovers
def _display(path):
    h = U.home()
    return "~" + path[len(h):] if path == h or path.startswith(h + os.sep) else path


def _to_item(i, it):
    personal = it.get("group") in PERSONAL_GROUPS
    score = SCORE.get(it.get("conf"), 60)
    blocked = it.get("blocked")
    return {"id": f"i{i}", "kind": "folder" if it["kind"] == "folder" else "file", "target": it["path"],
            "display": _display(it["path"]), "score": score, "reasons": [it.get("reason") or ""],
            "blocked": blocked, "personal": personal,
            "selected": not blocked and not personal and score >= PRESELECT,
            "size": 0 if blocked else it.get("size") or 0, "level": "safe" if score >= 90 else "moderate" if score >= 70 else "advanced",
            "group": it.get("group") or "", "path": it["path"]}


def _scan_into(key, p, level, job, base=0.0, span=1.0):
    level = level if level in LEVEL_MIN else _settings()["default_level"]
    if p.get("protected"):
        level = "safe"
    job.progress(base, tr("Files and folders"), force=True, step="scan", label="Files and folders")
    raw = _plat().leftovers(p, _all())
    job.progress(base + span * .6, tr("Shortcuts"), force=True, step="scan", label="Shortcuts")
    excl = [os.path.normpath(os.path.expanduser(x)) for x in _settings().get("exclusions") or [] if isinstance(x, str)]
    items = []
    for it in raw:
        if any(it["path"] == e or U.inside(it["path"], e) for e in excl):
            continue
        if SCORE.get(it.get("conf"), 60) < LEVEL_MIN[level]:
            continue
        items.append(_to_item(len(items), it))
    items.sort(key=lambda x: (bool(x["blocked"]), -x["score"]))
    _scans[key] = {"program": p, "items": items}
    return {"key": key, "items": items, "level": level, "program": _ui(p), "still_installed": False,
            "total_size": sum(x["size"] for x in items), "elapsed": 0}


def scan(job, pid, level="moderate"):
    return _scan_into(pid, _get(pid), level, job)


def forget_scan(key):
    _scans.pop(key, None)
    return True


def remove(job, scan_key, item_ids):
    sc = _scans.get(scan_key)
    if not sc:
        raise KeyError(tr("The scan has expired; scan again"))
    want = set(item_ids or [])
    items = [i for i in sc["items"] if i["id"] in want and not i.get("blocked")]
    s = _settings()
    mode = "delete" if s["delete_mode"] == "delete" else "quarantine"
    res = U.put_away(sc["program"]["name"], [{"path": i["target"], "size": i["size"], "kind": i["kind"]} for i in items],
                     mode=mode, progress=lambda f, l="": job.progress(f, _display(l) if l else ""))
    _log("remove", sc["program"]["name"], {"ok": len(res["ok"]), "failed": len(res["failed"]), "freed": res["freed"],
                                           "session": res["session"], "mode": mode})
    _scans.pop(scan_key, None)
    return {"ok": len(res["ok"]), "failed": len(res["failed"]), "skipped": 0, "reboot": 0, "reboot_unrestorable": 0,
            "freed": res["freed"], "errors": [f"{_display(x['path'])}: {x['error']}" for x in res["failed"]],
            "session": res["session"], "restart_required": False}


# ============================================================================================ uninstall
def _step(job, step, status, detail=""):
    job.progress(None, detail or status, force=True, step=step, status=status, detail=detail)


_BUNDLE_ID = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9.-]{0,254}\Z")


def _close(job, p):
    """macOS: ask the app to quit (as Cmd-Q would), wait for it. [names closed]; raises if it stays open."""
    run = getattr(_plat(), "running", None)
    who = run(p) if run else None
    if not who:
        return []
    if MAC and _BUNDLE_ID.match(p.get("bid") or ""):      # it goes inside an AppleScript: only a real bundle id
        import subprocess
        try:
            subprocess.run(["/usr/bin/osascript", "-e", f'tell application id "{p["bid"]}" to quit'],
                           capture_output=True, timeout=20, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
        for _ in range(40):
            if not run(p):
                return [who]
            job.check()
            time.sleep(.25)
    raise RuntimeError(tr("{name} is open. Quit it first.", name=who))


def _still_there(p):
    loc = p.get("location") or ""
    if p.get("source") == "package":
        try:
            return any(x["id"] == p["id"] for x in _plat().natives())
        except Exception:  # noqa: BLE001
            return False
    return bool(loc) and os.path.lexists(loc)


def _one(job, p, level, lines):
    """Uninstall one program and scan what it left. The entry of the result (shape of Windows')."""
    if p.get("protected"):
        raise PermissionError(p["protected"])
    _step(job, "close", "running")
    closed = _close(job, p)
    _step(job, "close", "done", ", ".join(closed))
    _step(job, "uninstall", "running")
    t0 = time.time()
    state, msg, extra = _plat().uninstall(job, p, on_line=lambda l: lines.append(l))
    secs = round(time.time() - t0, 1)
    if state == "cancel":
        _step(job, "uninstall", "warn", tr("Cancelled"))
        return {"program": _ui(p), "cancelled": True, "closed": closed}
    if state != "done":
        _step(job, "uninstall", "warn", msg or "")
        raise RuntimeError(msg or tr("Failed"))
    still = _still_there(p)
    _step(job, "uninstall", "warn" if still else "done", "")
    _log("uninstall", p["name"], {"ok": not still, "seconds": secs, "mode": "quiet"})
    with _lock:
        if not still:
            _progs.pop(p["id"], None)
    _step(job, "scan", "running")
    res = _scan_into(p["id"], p, level, job)
    _step(job, "scan", "done", tr("{n} items", n=len(res["items"])))
    return {"program": _ui(p), "mode": "quiet", "closed": closed, "still_registered": still,
            "uninstall": {"ok": not still, "exit_code": 0, "seconds": secs, "processes": 0, "cancelled": False,
                          "timeout": False, "abandoned": False, "lingering": [], "retried": False,
                          "still_registered": still, "command": _command_text(p), "quiet": True},
            "scan": res}


def uninstall(job, pid, opts=None):
    if not _busy.acquire(blocking=False):
        raise RuntimeError(tr("Another uninstall is running. Wait for it to finish."))
    try:
        return _one(job, _get(pid), (opts or {}).get("level") or _settings()["default_level"], [])
    finally:
        _busy.release()


def batch_uninstall(job, pids, opts=None):
    if not _busy.acquire(blocking=False):
        raise RuntimeError(tr("Another uninstall is running. Wait for it to finish."))
    try:
        level = (opts or {}).get("level") or "safe"
        results, total = [], len(pids or [])
        for i, pid in enumerate(pids or []):
            base = {"index": i, "total": total, "pid": pid}
            if job.cancelled:
                results.append({"program": _ui_or_id(pid), "skipped": True})
                continue
            job.progress(i / max(1, total), "", force=True, status="running", stage="uninstall", stalled=0, **base)
            try:
                p = _get(pid)
                r = _one(_Sub(job, base), p, level, [])
                if r.get("cancelled"):
                    results.append(r)
                    job.progress(None, "", force=True, status="warn", stage="end", stalled=0, **base)
                    continue
                results.append(r)
                job.progress(None, "", force=True, status="warn" if r["still_registered"] else "done", stage="end",
                             stalled=0, **base)
            except Exception as e:  # noqa: BLE001
                results.append({"program": _ui_or_id(pid), "error": str(e)})
                job.progress(None, "", force=True, status="error", stage="end", stalled=0, **base)
        return {"results": results, "cancelled": bool(job.cancelled)}
    finally:
        _busy.release()


class _Sub:
    """A batch's job as one program's uninstall sees it: its steps become the batch's stage ("scan" once it looks for
    leftovers); the step names stay out of the batch's data."""

    def __init__(self, job, base):
        self.job, self.base = job, base

    @property
    def cancelled(self):
        return self.job.cancelled

    def check(self):
        self.job.check()

    def progress(self, pct, text=None, force=False, **data):
        if data.get("step") == "scan" and data.get("status") == "running":
            self.job.progress(None, text, force=True, status="running", stage="scan", stalled=0, **self.base)


def _ui_or_id(pid):
    with _lock:
        p = _progs.get(pid)
    return _ui(p) if p else {"id": pid, "name": pid}


def uninstall_wait(pid, action):
    """No uninstaller windows on macOS / Linux: nothing to show or retry."""
    return 0 if action == "show" else False


# ============================================================================================ quarantine
def _q_session(s):
    items = [{"idx": int(e["n"]), "kind": e.get("kind") or "file", "target": e["path"], "display": _display(e["path"]),
              "size": e.get("size") or 0, "restorable": True, "status": "done"} for e in s["items"]]
    return {"id": s["id"], "program": s["program"], "publisher": "", "created": s["t"], "mode": "quarantine",
            "restorable": True, "waitingRestart": False, "pendingRestart": 0, "count": s["count"], "size": s["size"],
            "restored": 0, "unrestorableFiles": 0, "items": items}


def quarantine_list():
    return [_q_session(s) for s in U.q_sessions()]


def quarantine_restore(job, sid, only=None):
    s = next((x for x in U.q_sessions() if x["id"] == sid), None)
    if not s:
        raise KeyError(tr("That uninstall is no longer in the quarantine"))
    paths = None
    if only is not None:
        want = {int(i) for i in only}
        paths = [e["path"] for e in s["items"] if int(e["n"]) in want]
    job.progress(.1, tr("Restoring…"))
    r = U.q_restore(sid, paths)
    errs = [f"{_display(x['path'])}: " + (tr("something else is there now") if x["error"] == "exists" else x["error"])
            for x in r["failed"]]
    _log("restore", sid, {"ok": len(r["restored"]), "failed": len(r["failed"]), "partial": only is not None})
    return {"ok": len(r["restored"]), "failed": len(r["failed"]), "errors": errs, "needs_reboot": False}


def quarantine_delete(sid):
    ok = U.q_delete(sid)
    if ok:
        _log("delete_session", sid, {})
    return ok


def quarantine_empty():
    n = sum(s["count"] for s in U.q_sessions())
    U.q_empty()
    _log("empty", "", {"items": n, "kept": 0})
    return n


# ============================================================================================ the rest
def traces():
    return []


def trace_delete(mid):
    return False


def hunter_file():
    return None


def open_path(path):
    p = str(path or "")
    if not p or not os.path.isabs(p) or not os.path.exists(p):
        return False
    try:
        _platform.get("shell").reveal(p)
        return True
    except Exception:  # noqa: BLE001
        return False


def search_web(name):
    import urllib.parse
    url = "https://www.google.com/search?q=" + urllib.parse.quote(tr("{name} uninstall", name=str(name or "")[:120]))
    try:
        _platform.get("shell").open_url(url)
    except Exception:  # noqa: BLE001
        webbrowser.open(url)
    return True


def export_programs():
    """The list as a CSV in Downloads (or the home folder). Its path."""
    progs = programs_list()
    d = os.path.join(U.home(), "Downloads")
    d = d if os.path.isdir(d) else U.home()
    path = os.path.join(d, time.strftime("StellarHub-programs-%Y%m%d-%H%M%S.csv"))
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow([tr("Name"), tr("Version"), tr("Publisher"), tr("Size (MB)"), tr("Installed"), tr("Type"), tr("Folder")])
        for p in progs:
            w.writerow([p["name"], p["version"], p["publisher"], round((p["size"] or 0) / 1048576, 1) or "", p["date"],
                        p["kind_label"], p["location"]])
    return path
