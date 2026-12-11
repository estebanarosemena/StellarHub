"""Weekly report (3.0.0): once a week, a short summary of what StellarHub did and how the PC's health is trending, with
one useful tip (spec section 4). It replaces Scheduled Tasks' own weekly notification (autopilot._weekly is silent).

    latest()            -> the last report {id, from, to, at, lines, health, tip, seen} or None
    dismiss(report_id)  -> bool   (the report was seen: its sheet was closed. Turning reports off is the setting weeklyReport)
    preview()           -> this week so far, same shape as latest(), or None when there is nothing to say (tests, sample mode)
Not exported: tick() every 10 s on the Scheduled Tasks loop (app.py registers it, never in an isolated copy), attach(**hooks)
at start, enabled().

When: on the chosen day (Scheduled Tasks' day picker, autopilotNotify.weeklyDay, Sunday by default) from 18:00 local
time, at the first check where the user is at the PC (input in the last 10 minutes), outside quiet hours, with nothing in
full screen and not in the Gaming profile with Calm StellarHub. A PC that was off catches up for 3 more days; after that the
week is skipped, so a long absence brings one report, never several. The id is the ISO week of the day it is due
("2026-W48"): one report per id, and a week never starts before the end of the last one (a clock moved back, the day
changed in between), so nothing is counted twice. The first report waits until 3.0.0 has run for 5 days.

What: only existing histories, read once a week. The activity log (settings.activity, its structured field x that
SH.logActivity stores: {k: 'freed', b} bytes, {k: 'upd'|'drv'|'rm'|'fixed', n}), Scheduled Tasks' log
(autopilot.week_counts: runs, GB, updates and, of those, drivers), health.headline(7) and health.alert() (Health over time;
None until it has data), settings.pending (fresh counts of programs to update and junk), the restore points (WMI in
process, administrator mode only) and the routines. Nothing here starts a process.

Lines are kept as {k, v} and the tip as {k, v}: the interface writes them in the language of the moment, so a report
made in Spanish reads in Russian after a language change. Only the Windows notification is written here (tr()).
State: <data>/weekly/state.json {since, last, lastEnd, lastTip, reports: [the last 8, newest first]}."""
import json
import math
import os
import threading
import time
from datetime import datetime, time as dtime, timedelta

from .. import config, settings
from ..i18n import language, tr

EXPORTS = {"latest", "dismiss", "preview"}
JOBS = set()

DUE_HOUR = 18             # the report is due on its day from this hour, local time
CATCH_UP_DAYS = 3         # a PC that was off on the day catches up for this many days, then the week is skipped
FIRST_WAIT = 5 * 86400    # 3.0.0 runs this long before the first report
ACTIVE_S = 600            # the user touched the PC in the last 10 minutes
KEEP = 8                  # reports kept (only the last one is ever shown)
FRESH_MS = 7 * 86400 * 1000   # a pending count older than this is stale (settings.pending "at" is in ms)
JUNK_GB = 2.0
RESTORE_DAYS = 30
MIN_GB = .05              # "Freed 0.0 GB" says nothing
LEVELS = ("ok", "info", "warn", "bad")
# the tips, in order: the first one that applies, never the same as last week's
TIPS = ("alert", "updates", "junk", "restore", "boot", "routines")
# a tip about this PC's own data may carry a report by itself; standing advice (no recent restore point, no routines)
# only goes with a week that has something else to say ("no report for an empty week")
SOLO_TIPS = {"alert", "updates", "junk", "boot"}

_hooks = {}
_lock = threading.RLock()
_handled = None           # the week already decided in this run: the 10 s check does not read the state file again


def attach(**hooks):
    """Called once by app.py: emit(event, data) to every window, notify(text, title, on_click), is_shown(),
    open_sheet(kind). Isolated test copies never report."""
    _hooks.update(hooks)


def enabled():
    return settings.weekly_report_on(settings.read())


# ---------------------------------------------------------------- state
def _data_dir():
    """Next to settings.json, with the same rule as Scheduled Tasks' folder (a copy of the settings gets its own)."""
    sp = config.SETTINGS
    stem = os.path.splitext(os.path.basename(sp))[0]
    return os.path.join(os.path.dirname(sp), "weekly" if stem == "settings" else stem + "_weekly")


def _state_file():
    return os.path.join(_data_dir(), "state.json")


def _load():
    try:
        with open(_state_file(), encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _save(st):
    """settings.write_json: its own temp file and a replace retried while an antivirus or indexer holds the file for a
    moment (a lost write could let the same week be announced again at the next start)."""
    try:
        settings.write_json(_state_file(), st)
    except OSError as e:  # a full disk: nothing breaks
        print("[weekly] state:", e)


def _reports(st):
    return [r for r in (st.get("reports") or []) if isinstance(r, dict) and r.get("id")]


# ---------------------------------------------------------------- when
def _local(ts, tz):
    """Local wall-clock time (naive) of an epoch time. tz None: Windows' own zone, with its summer time."""
    return datetime.fromtimestamp(ts, tz).replace(tzinfo=None) if tz else datetime.fromtimestamp(ts)


def _epoch(naive, tz):
    return naive.replace(tzinfo=tz).timestamp() if tz else naive.timestamp()


def slot(now, day=6, tz=None):
    """The week whose report is due at or before now (epoch s): {id, day (its date), due, start, until}: due is the chosen
    weekday at 18:00 local time, start a week of wall-clock time before it (167 or 169 h across a summer-time change) and
    until the end of the catch-up days. tz: a tzinfo for tests; None is the PC's zone."""
    loc = _local(now, tz)
    d = loc.date() - timedelta(days=(loc.weekday() - int(day)) % 7)
    due = datetime.combine(d, dtime(DUE_HOUR))
    if due > loc:
        d -= timedelta(days=7)
        due = datetime.combine(d, dtime(DUE_HOUR))
    y, w, _ = d.isocalendar()
    return {"id": f"{y}-W{w:02d}", "day": d, "due": _epoch(due, tz), "start": _epoch(due - timedelta(days=7), tz),
            "until": _epoch(datetime.combine(d + timedelta(days=CATCH_UP_DAYS + 1), dtime(0)), tz)}


def _calm_moment(s):
    """The user is at the PC and free: input in the last 10 minutes, no quiet hours, nothing in full screen, no profile
    with Calm StellarHub on."""
    from . import autopilot
    try:
        if autopilot.idle_seconds() >= ACTIVE_S:
            return False
        if autopilot._quiet_now(s.get("autopilotNotify") if isinstance(s.get("autopilotNotify"), dict) else {}):
            return False
        if autopilot.fullscreen_state():
            return False
    except Exception as e:  # noqa: BLE001  unknown: the next check looks again
        print("[weekly] moment:", e)
        return False
    try:
        from . import profiles
        if profiles.calm():        # a profile with Calm StellarHub on (Gaming by default; Quiet if the user chose it)
            return False
    except Exception:  # noqa: BLE001  Profiles missing or broken: no profile
        pass
    return True


# ---------------------------------------------------------------- what
def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) and v > 0 else 0.0


def activity_counts(activity, start, end):
    """What the interface logged between start and end (epoch s): bytes freed, apps and drivers updated, programs removed,
    problems fixed. Only entries with the structured field x count (older ones are text only)."""
    out = {"b": 0.0, "upd": 0, "drv": 0, "rm": 0, "fixed": 0}
    for e in activity if isinstance(activity, list) else []:
        if not isinstance(e, dict) or not isinstance(e.get("x"), dict):
            continue
        if not start <= _num(e.get("at")) / 1000 < end:
            continue
        x = e["x"]
        k = x.get("k")
        if k == "freed":
            out["b"] += _num(x.get("b"))
        elif k in ("upd", "drv", "rm", "fixed"):
            out[k] += int(_num(x.get("n")))
    return out


def _task_counts(start, end):
    from . import autopilot
    try:
        return autopilot.week_counts(start, end)
    except Exception as e:  # noqa: BLE001
        print("[weekly] scheduled tasks:", e)
        return {"runs": 0, "gb": 0.0, "upd": 0, "drv": 0, "bad": 0}


def lines_for(activity, tasks):
    """The report's lines, in their order, each only when it is not zero. Scheduled Tasks' updates are programs except
    the drivers its steps installed."""
    gb = activity["b"] / 1024 ** 3 + _num(tasks.get("gb"))
    t_upd, t_drv = int(_num(tasks.get("upd"))), int(_num(tasks.get("drv")))
    apps = activity["upd"] + max(0, t_upd - t_drv)
    drv = activity["drv"] + min(t_drv, t_upd)
    out = []
    if gb >= MIN_GB:
        out.append({"k": "freed", "v": max(.1, round(gb, 1))})
    if apps or drv:
        out.append({"k": "upd", "v": {"apps": apps, "drv": drv}})
    if activity["rm"]:
        out.append({"k": "rm", "v": activity["rm"]})
    if activity["fixed"]:
        out.append({"k": "fixed", "v": activity["fixed"]})
    runs = int(_num(tasks.get("runs")))
    if runs:
        out.append({"k": "runs", "v": runs})
    return out


def _health_headline():
    """health.headline(7) as {level, text} (text: what Health over time says, or None), or None while it has no data."""
    try:
        from . import health
        h = health.headline(7)
    except Exception as e:  # noqa: BLE001  Health over time missing or broken: no health line
        print("[weekly] health:", e)
        return None
    if not isinstance(h, dict) or h.get("level") not in LEVELS:
        return None
    text = h.get("text")
    if not (isinstance(text, str) and text.strip()) and not (isinstance(text, dict) and isinstance(text.get("t"), str)):
        text = None
    return {"level": h["level"], "text": text}


def _tip_alert(s, now):
    from . import health
    a = health.alert()
    if isinstance(a, dict) and a.get("level") in ("warn", "bad"):
        return {"k": "alert", "v": {x: a[x] for x in ("id", "level", "chip", "text") if isinstance(a.get(x), str)}}
    return None


def _pending(s, key, now):
    p = s.get("pending") if isinstance(s.get("pending"), dict) else {}
    e = p.get(key)
    if not isinstance(e, dict) or now * 1000 - _num(e.get("at")) > FRESH_MS:
        return 0.0
    return _num(e.get("n"))


def _has(module):
    """4.0.0: a tip opens a module; where this system does not have it (caps.py), the tip is never given. Windows:
    always True."""
    from ..platform import caps
    return caps.has(module)


def _tip_updates(s, now):
    n = int(_pending(s, "apps", now))
    return {"k": "updates", "v": n} if n > 0 else None


def _tip_junk(s, now):
    if not _has("optimizer"):       # the tip opens Optimizer > Clean up
        return None
    gb = _pending(s, "junk", now)
    return {"k": "junk", "v": round(gb, 1)} if gb >= JUNK_GB else None


def _restore_age(s, now):
    """Days since the newest restore point; None when it cannot be known (Windows only shows them to administrators).
    A point created from StellarHub (in the activity log) counts in any mode."""
    for e in s.get("activity") or []:
        if isinstance(e, dict) and isinstance(e.get("k"), list) and e["k"][:1] == ["Restore point created"]:
            return max(0.0, now - _num(e.get("at")) / 1000) / 86400
    from .. import platform
    if platform.POSIX:      # no System Restore on macOS / Linux (caps health.restorePoints)
        return None
    if not config.is_admin():
        return None
    from . import wmi
    try:
        pts = wmi.query(r"root\default", "SystemRestore", ["SequenceNumber", "CreationTime"])
    except wmi.WmiError:
        return None
    newest = None
    for p in pts or []:
        when = wmi.cim_datetime(p.get("CreationTime"))
        if when is not None:
            newest = when.timestamp() if newest is None else max(newest, when.timestamp())
    return float("inf") if newest is None else max(0.0, now - newest) / 86400


def _tip_restore(s, now):
    age = _restore_age(s, now)
    return {"k": "restore"} if age is not None and age > RESTORE_DAYS else None


def _tip_boot(s, now):
    if not _has("optimizer"):       # the tip opens Optimizer > Startup
        return None
    from . import health
    for r in (health.summary("30d") or {}).get("rows") or []:
        if isinstance(r, dict) and str(r.get("id") or "").lower() in ("boot", "startup") and r.get("level") in ("info", "warn", "bad"):
            return {"k": "boot"}
    return None


def _tip_routines(s, now):
    if not _has("autopilot"):       # the tip opens Scheduled Tasks, which macOS / Linux do not have yet
        return None
    rs =[r for r in (s.get("autopilotRoutines") or []) if isinstance(r, dict) and r.get("on", True) and r.get("acts")]
    return None if rs else {"k": "routines"}


_TIP_RULES = {"alert": _tip_alert, "updates": _tip_updates, "junk": _tip_junk, "restore": _tip_restore, "boot": _tip_boot,
              "routines": _tip_routines}


def pick_tip(s, now, last=None):
    """The first tip that applies, skipping last week's."""
    for k in TIPS:
        if k == last:
            continue
        try:
            t = _TIP_RULES[k](s, now)
        except Exception as e:  # noqa: BLE001  one source failing never stops the report
            print(f"[weekly] tip {k}:", e)
            t = None
        if t:
            return t
    return None


def build(s, start, end, now, last_tip=None, ident=None, day=None, first=None):
    """The report for [start, end), or None when the week has nothing worth saying: no line, no health worth a look and
    no tip about this PC's own data."""
    lines = lines_for(activity_counts(s.get("activity"), start, end), _task_counts(start, end))
    health = _health_headline()
    tip = pick_tip(s, now, last_tip)
    if not lines and not (health and health["level"] in ("warn", "bad")) and not (tip and tip["k"] in SOLO_TIPS):
        return None
    to = day or datetime.fromtimestamp(end).date()
    frm = first or (to - timedelta(days=6))
    y, w, _ = to.isocalendar()
    return {"id": ident or f"{y}-W{w:02d}", "from": frm.isoformat(), "to": to.isoformat(), "at": int(now),
            "lines": lines, "health": health, "tip": tip, "seen": False}


# ---------------------------------------------------------------- the notification
def _n1(x):
    s = f"{float(x):.1f}"
    return s.replace(".", ",") if language() in ("es", "pt", "it", "fr", "ru", "uk", "vi") else s


def _sep():
    return {"zh": "，", "ja": "、"}.get(language(), ", ")


def note_text(rep):
    """"4.2 GB freed, 6 apps updated, health steady.": at most 3 parts plus the health word."""
    parts = []
    for ln in rep.get("lines") or []:
        k, v = ln.get("k"), ln.get("v")
        if k == "freed":
            parts.append(tr("{gb} GB freed", gb=_n1(v)))
        elif k == "upd":
            a, d = int((v or {}).get("apps") or 0), int((v or {}).get("drv") or 0)
            if a:
                parts.append(tr("1 app updated") if a == 1 else tr("{n} apps updated", n=a))
            if d:
                parts.append(tr("1 driver updated") if d == 1 else tr("{n} drivers updated", n=d))
        elif k == "rm":
            parts.append(tr("1 program removed") if v == 1 else tr("{n} programs removed", n=v))
        elif k == "fixed":
            parts.append(tr("1 problem fixed") if v == 1 else tr("{n} problems fixed", n=v))
        elif k == "runs":
            parts.append(tr("1 scheduled task run") if v == 1 else tr("{n} scheduled task runs", n=v))
    parts = parts[:3]
    h = rep.get("health")
    if h:
        parts.append(tr("health steady") if h.get("level") in ("ok", "info") else tr("health: one thing to look at"))
    if not parts:
        return tr("Weekly report ready")
    return _sep().join(parts) + ("。" if language() in ("zh", "ja") else ".")


def _announce(rep):
    """On screen: the page shows its toast. Hidden in the tray or minimized: a Windows notification whose click opens the
    window and the sheet. Either way every window hears of it (Home > Recently gets its row)."""
    shown = False
    try:
        shown = bool(_hooks.get("is_shown") and _hooks["is_shown"]())
    except Exception:  # noqa: BLE001
        pass
    if not shown and _hooks.get("notify"):
        open_sheet = _hooks.get("open_sheet")
        try:
            _hooks["notify"](note_text(rep), tr("Your week with StellarHub"),
                             on_click=(lambda: open_sheet("weekly")) if open_sheet else None)
        except Exception as e:  # noqa: BLE001
            print("[weekly] notify:", e)
    if _hooks.get("emit"):
        try:
            _hooks["emit"]("weekly", {"kind": "ready", "id": rep["id"], "toast": shown})
        except Exception as e:  # noqa: BLE001
            print("[weekly] emit:", e)


# ---------------------------------------------------------------- the check
def _last_end(st, now):
    """The due time of the last week decided, or 0 when it lies more than CLOCK_AHEAD_MAX ahead of now: it was decided
    while the clock was set far ahead (a wrong year, a BIOS battery). Taken as it is, every week until that date
    counted as already done (no report) and the preview started in the future (round 6, #25). Up to a week ahead it
    is still taken as it is: the clock set back a week after a report must not tell that week twice."""
    v = _num(st.get("lastEnd"))
    return 0.0 if v > now + CLOCK_AHEAD_MAX else v


CLOCK_AHEAD_MAX = 8 * 86400


def tick(now=None, tz=None):
    """Every 10 s on the Scheduled Tasks thread: is a report due? Returns the report it made, or None."""
    global _handled
    if config.ISOLATED:
        return None
    s = settings.read()
    if not settings.weekly_report_on(s):
        return None
    now = time.time() if now is None else float(now)
    sl = slot(now, settings.weekly_day(s), tz)
    key = (sl["id"], sl["due"])    # (the id alone: a report day moved within the same ISO week shares it)
    if _handled == key:
        return None
    with _lock:
        st = _load()
        if not isinstance(st.get("since"), (int, float)):
            st["since"] = now
            _save(st)
        last_end = _last_end(st, now)
        # done or skipped: lastEnd is the due time of the last week decided. (Not the id: the report day moved from
        # Monday to the Sunday of the same ISO week gives that Sunday the Monday's id, and its week was skipped,
        # report and data.)
        if now >= sl["until"] or last_end >= sl["due"]:
            _handled = key             # done, skipped, or missed for good: nothing more until next week
            return None
        if now - st["since"] < FIRST_WAIT or not _calm_moment(s):
            return None                # not yet: the next check looks again
        # a second report in one ISO week (the day was moved) gets an id of its own
        ident = sl["id"] if st.get("last") != sl["id"] else f"{sl['id']}-{sl['day'].isoweekday()}"
        rep = build(s, max(sl["start"], last_end), sl["due"], now, st.get("lastTip"), ident, sl["day"])
        st["last"], st["lastEnd"] = ident, sl["due"]
        if rep:
            st["lastTip"] = (rep.get("tip") or {}).get("k")
            st["reports"] = ([rep] + [r for r in _reports(st) if r["id"] != rep["id"]])[:KEEP]
        _save(st)
        _handled = key
    if rep:
        _announce(rep)
    return rep


# ---------------------------------------------------------------- for the interface
def latest():
    with _lock:
        r = _reports(_load())
    return r[0] if r else None


def dismiss(report_id=None):
    """The report was seen (its sheet closed). False: no such report."""
    with _lock:
        st = _load()
        rs = _reports(st)
        hit = next((r for r in rs if report_id is None or r["id"] == report_id), None)
        if hit is None:
            return False
        if not hit.get("seen"):
            hit["seen"] = True
            st["reports"] = rs
            _save(st)
        return True


def preview(now=None, tz=None):
    """This week so far (since the last report was due), built like the real one; None when it has nothing to say."""
    s = settings.read()
    now = time.time() if now is None else float(now)
    sl = slot(now, settings.weekly_day(s), tz)
    with _lock:
        st = _load()
    start = max(sl["due"], _last_end(st, now))
    return build(s, start, now, now, st.get("lastTip"), "preview", _local(now, tz).date(), _local(start, tz).date())
