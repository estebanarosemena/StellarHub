"""Super Optimizer on macOS and Linux (4.3.0): Cleanup and Startup. On those systems the interface's
SH.engine('optimizer', ...) comes here (engine/__init__.py, POSIX_ENGINE); Windows keeps engine/optimizer.py.

The functions have the names and answers of Windows' ones, so optimizer.js draws the same screens. The work is in the
platform layer: cleaner (posix/clean.py with each system's folders) and startitems (launch agents; autostart entries
and the user's systemd services). Cleanup and Startup never ask for the administrator password.

Repair (4.3.0, round 6): platform/<os>/repairs.py lists each system's checks and fixes; the ones that need root run
as fixed commands behind the system's own password window (platform/posix/elevate.py), only when the user starts
them here: a scheduled routine never gets them.

Performance (4.3.0, round 6, Linux only): the power profile of power-profiles-daemon (platform/linux/power.py), no
password; left alone when TLP or auto-cpufreq is in charge."""
import os
import re
import subprocess

from ..i18n import tr
from .. import platform as _platform
from ..platform.posix import clean as P

EXPORTS = {"startup_set", "boot_info", "startup_icons", "open_location", "open_startup_page", "repair_list",
           "power_profile", "power_profile_set"}
JOBS = {"clean_scan", "clean", "startup_list", "repair"}

_DESC_PATHS = 4


def _cl():
    return _platform.get("cleaner")


def _st():
    return _platform.get("startitems")


def _short(p, n=64):
    p = str(p or "")
    h = os.path.expanduser("~")
    if p == h or p.startswith(h + "/"):
        p = "~" + p[len(h):]
    return p if len(p) <= n else "…" + p[-(n - 1):]


def _clean_opts(opts):
    """Options from the interface: days to keep (1/7/30) and folders to always / now skip."""
    opts = opts or {}
    try:
        days = int(opts.get("days", 7))
    except (TypeError, ValueError):
        days = 7
    if days not in (1, 7, 30):
        days = 7
    return days, [str(x) for x in (opts.get("exclude") or []) if str(x).strip()]


def clean_scan(job, opts=None):
    """Measures every category for real, deleting nothing: the rows of Windows' clean_scan."""
    days, exclude = _clean_opts(opts)
    cats = _cl().categories()
    out = []
    job.progress(0, tr("Checking which folders running programs are using…"), force=True)

    def on_item(it):
        c = cats[it["id"]]
        roots = P.expand(c)
        row = {"id": it["id"], "g": it["group"], "label": it["label"], "size": it["size"], "files": it["count"],
               "def": bool(c.get("default")), "admin": False, "needs_admin": False,
               "busy": it["process"] if it["busy"] else "", "desc": it["desc"],
               "paths": [_short(r) for r in roots[:_DESC_PATHS]] or [tr("(not present on this computer)")],
               "temp": bool(c.get("temp"))}
        if it.get("skipped"):
            row["skipped"], row["skipReason"] = True, it["skipReason"]
            row["def"] = False
        if "rows" in it:
            row["rows"] = [{**r, "short": _short(r["path"], 70)} for r in it["rows"]]
            row["keptSize"], row["keptCount"] = it.get("keptSize", 0), it.get("keptCount", 0)
            if it.get("rest"):
                row["rest"] = it["rest"]
        out.append(row)
        job.progress(len(out) / max(1, len(cats)), tr("Measured {done} of {total} categories", done=len(out), total=len(cats)),
                     done=len(out), total=len(cats), force=len(out) == len(cats))

    _cl().scan(days, exclude, on_item)
    order = list(cats)
    out.sort(key=lambda x: order.index(x["id"]))
    return out


def clean(job, ids, opts=None):
    """Cleans the chosen categories with real progress and a real Cancel; a category whose program is open is
    skipped (busyCats), as on Windows."""
    days, exclude = _clean_opts(opts)
    cats = _cl().categories()
    names = {n for n, _ in P.processes()}
    total = {"freed": 0, "deleted": 0, "skipped": 0, "per": {}, "partial": [], "skippedCats": [], "busyCats": [],
             "cancelled": False}
    run = []
    for cid in ids or []:
        c = cats.get(cid)
        if not c:
            continue
        if c.get("refused"):
            total["skippedCats"].append(cid)
        elif P.running(c.get("process"), names):
            total["busyCats"].append(cid)
        else:
            run.append(cid)
    job.progress(0, tr("Checking which folders running programs are using…"), force=True)

    def on_progress(d):
        pct = (d["deleted"] + d["skipped"]) / max(1, d.get("total") or 0) if d.get("total") else 0
        cur = d.get("current") or ""
        data = dict(d, current=_short(cur, 60) if cur.startswith("/") else cur)
        job.progress(min(.99, pct), tr("Deleted {n} of {total} files", n=f"{d['deleted']:,}", total=f"{d.get('total', 0):,}"), **data)

    r = _cl().clean(run, days, exclude, lambda: job.cancelled, on_progress)
    for k in ("freed", "deleted", "skipped", "cancelled", "per", "partial"):
        total[k] = r[k]
    for cid, freed in r["per"].items():
        job.progress(None, tr(cats[cid]["label"]), id=cid, catFreed=freed, partial=cid in total["partial"], force=True)
    return total


def startup_list(job):
    """What starts with you: the system's rows (platform startitems), the shape of Windows' startup_list."""
    job.progress(.2, tr("Reading what starts with you…"))
    r = _st().list_items(job)
    job.progress(1, tr("Done"))
    return {"items": r["items"], "measured": bool(r.get("measured")), "admin": False}


def startup_set(ids, enabled):
    """Turns items on or off (reversible); an error leaves the page's switch where it was."""
    r = _st().set_enabled(list(ids or []), bool(enabled))
    if not r.get("ok"):
        raise RuntimeError(r.get("error") or tr("Couldn't change it."))
    return r


def boot_info():
    """Linux: how long the last start took (systemd-analyze); macOS doesn't say."""
    boots = []
    if _platform.OS == "linux":
        try:
            out = subprocess.run(["systemd-analyze", "time"], capture_output=True, text=True, timeout=10,
                                 stdin=subprocess.DEVNULL).stdout
            secs = _total_seconds(out)
            if secs:
                boots = [{"t": None, "s": secs}]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return {"bios": None, "boots": boots, "admin": False}


def _total_seconds(text):
    """The "= 23.456s" / "= 1min 2.345s" total of `systemd-analyze time`, in seconds (None if absent)."""
    m = re.search(r"=\s*((?:\d+min\s*)?[\d.]+m?s)\s*$", (text or "").splitlines()[0] if text else "")
    if not m:
        return None
    t = m.group(1)
    mins = re.match(r"(\d+)min\s*", t)
    s = float(mins.group(1)) * 60 if mins else 0.0
    rest = t[mins.end():] if mins else t
    s += float(rest[:-2]) / 1000 if rest.endswith("ms") else float(rest[:-1])
    return round(s, 1)


def startup_icons(srcs):
    return {}


def open_location(path):
    """Shows the file in Finder / the file manager."""
    p = os.path.expanduser(str(path or ""))
    if not os.path.isabs(p) or not os.path.exists(p):
        return False
    try:
        _platform.get("shell").reveal(p)
        return True
    except Exception:
        return False


def open_startup_page():
    return bool(_st().settings_page())


# ================================================================================================== Repair
def _repairs():
    if _platform.OS == "macos":
        from ..platform.macos import repairs as R
    else:
        from ..platform.linux import repairs as R
    return R


def repair_list():
    """The repairs this computer has ([{id, root, cmd}]) and whether it can show a password window."""
    from ..platform.posix import elevate as E
    return {"items": _repairs().available(), "password": E.available()}


def _size(b):
    for unit, n in (("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if b >= n:
            return f"{b / n:.1f} {unit}"
    return f"{int(b)} B"


def _as_root(job, steps, done_msg):
    from ..platform.posix import elevate as E
    from ..platform.posix import packages as PK
    job.log("> " + " && ".join(" ".join(st) for st in steps))
    try:
        state, text = E.run(job, steps, job.log)
    except E.Refused:
        raise PermissionError(tr("This repair asks for your password, so it only runs when you start it yourself."))
    if state == "done":
        return {"code": 0, "msg": done_msg}
    if state == "denied":
        return {"error": tr("You didn't give permission, so nothing was changed.")}
    if state == "cancel":
        return {"error": tr("Cancelled.")}
    if state == "missing":
        return {"error": tr("This system can't ask for your password here (pkexec isn't installed).")}
    return {"error": PK.last_line(text) or tr("Failed")}


def _verify_packages(job, R):
    job.progress(.05, tr("Checking the installed packages' files…"))
    job.log("> " + next((r["cmd"] for r in R.available() if r["id"] == "pkgs"), ""))
    r, text = R.verify(job, job.log)
    if job.cancelled:
        return {"error": tr("Cancelled.")}
    if r is None:
        return {"error": tr("The package check couldn't run.")}
    bad = len(r["changed"]) + len(r["missing"])
    msgs = []
    if bad == 1:
        msgs.append(tr("1 system file differs from what its package installed. Reinstalling that package puts it back."))
    elif bad:
        msgs.append(tr("{n} system files differ from what their packages installed. Reinstalling the package they "
                       "belong to puts them back.", n=bad))
    else:
        msgs.append(tr("No system file differs from what its package installed."))
    if r["config"]:
        msgs.append(tr("{n} settings files were changed after installing (that's normal).", n=len(r["config"])))
    if r["unreadable"]:
        msgs.append(tr("{n} files only the administrator can read weren't checked.", n=r["unreadable"]))
    return {"code": 0, "msg": " ".join(msgs), "warn": bool(bad), "changed": r["changed"][:200],
            "missing": r["missing"][:200]}


def _verify_disk(job, R):
    """diskutil verifyVolume / as the user; only if macOS answers that it wants an administrator, once more behind its
    password window."""
    from ..platform.posix import elevate as E
    from ..platform.posix import packages as PK
    job.progress(.05, tr("Checking the startup disk…"))
    cmd = R.steps("disk")[0]
    job.log("> " + " ".join(cmd))
    code, text = PK.stream(cmd, job, job.log, timeout=3600)
    if code is None and job.cancelled:
        return {"error": tr("Cancelled.")}
    if code != 0 and R.needs_root(text):
        try:
            state, text = E.run(job, [cmd], job.log, timeout=3600)
        except E.Refused:
            raise PermissionError(tr("This repair asks for your password, so it only runs when you start it yourself."))
        if state == "denied":
            return {"error": tr("You didn't give permission, so nothing was changed.")}
        if state == "cancel":
            return {"error": tr("Cancelled.")}
        code = 0 if state == "done" else 1
    v = R.disk_verdict(text)
    if v == "bad":
        return {"code": 0, "warn": True, "msg": tr("The disk needs a repair: open Disk Utility and run First Aid.")}
    if code != 0:
        return {"error": PK.last_line(text) or tr("Failed")}
    return {"code": 0, "msg": tr("The startup disk looks fine.")}


def repair(job, rid, unattended=False):
    """One repair the user started on the Repair tab: {code, msg[, warn]} or {error}."""
    R = _repairs()
    have = {r["id"]: r for r in R.available()}
    if rid not in have:
        raise ValueError(rid)
    if have[rid]["root"] and (unattended or getattr(job, "parent", None) is not None):
        raise PermissionError(tr("This repair asks for your password, so it only runs when you start it yourself."))
    if rid == "pkgs":
        res = _verify_packages(job, R)
    elif rid == "disk":
        res = _verify_disk(job, R)
    elif rid == "dpkg":
        job.progress(.1, tr("Finishing interrupted installs…"))
        res = _as_root(job, R.steps(rid), tr("Interrupted package installs are finished."))
    elif rid == "dns":
        job.progress(.1, tr("Emptying the DNS cache…"))
        res = _as_root(job, R.steps(rid), tr("DNS cache emptied."))
    elif rid == "logs":
        job.progress(.1, tr("Shrinking the system logs…"))
        res = _as_root(job, R.steps(rid), tr("System logs older than two weeks deleted."))
    elif rid == "pkgcache":
        job.progress(.1, tr("Emptying the package cache…"))
        before = R.cache_size()
        res = _as_root(job, R.steps(rid), "")
        if "error" not in res:
            freed = max(0, before - R.cache_size())
            res["msg"] = tr("Package cache emptied ({size} freed).", size=_size(freed))
            res["freed"] = freed
    else:
        raise ValueError(rid)
    job.progress(1, tr("Done"))
    return res


# ============================================================================================= Performance
def power_profile():
    """Linux: {tool, profiles, active, other} (platform/linux/power.py); elsewhere nothing to choose."""
    if _platform.OS != "linux":
        return {"tool": None, "profiles": [], "active": None, "other": None}
    from ..platform.linux import power
    return power.read()


def power_profile_set(name):
    """Changes the power profile and answers the new state; an error leaves the page's control where it was."""
    if _platform.OS != "linux":
        raise RuntimeError(tr("Couldn't change it."))
    from ..platform.linux import power
    ok, err = power.set_profile(str(name or ""))
    if not ok:
        raise RuntimeError(tr("{tool} manages power on this computer, so StellarHub leaves it alone.", tool=err)
                           if err in ("TLP", "auto-cpufreq") else tr("The power profile didn't change: {error}", error=err))
    return power.read()
