"""Super Optimizer on macOS and Linux (4.3.0): Cleanup and Startup. On those systems the interface's
SH.engine('optimizer', ...) comes here (engine/__init__.py, POSIX_ENGINE); Windows keeps engine/optimizer.py.

The functions have the names and answers of Windows' ones, so optimizer.js draws the same screens. The work is in the
platform layer: cleaner (posix/clean.py with each system's folders) and startitems (launch agents; autostart entries
and the user's systemd services). Nothing here asks for the administrator password."""
import os
import re
import subprocess

from ..i18n import tr
from .. import platform as _platform
from ..platform.posix import clean as P

EXPORTS = {"startup_set", "boot_info", "startup_icons", "open_location", "open_startup_page"}
JOBS = {"clean_scan", "clean", "startup_list"}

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
