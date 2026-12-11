"""Health over time (3.0.0): a few numbers a day about this PC's health, kept only on this PC, and the plain words
that say whether something is slowly getting worse (spec section 2).

    summary(range="30d"|"1y") -> {days, since, range, rows, notes, alert, enabled}
        rows: [{id, group, icon, title, value, level ('ok'|'info'|'warn'|'bad'), text, note, spark, action}]
        spark: {pts: [[x, v], ...] (x = day of the range, 0 = its first), n (days in the range), a, b (first and last
        value, formatted), unit} or None (fewer than 7 data days, or a single point)
    alert()      -> {id, level, chip, text, action, row} or None   (at most one chip on Home's card; row: the
                    sheet's row that gets "Got it")
    ack(rule_id) -> bool                                       ("Got it")
    clear()      -> bool                                       (Settings > Data > Health history > Clear)
    status()     -> {enabled, days, bytes}
Not exported (the app calls them): feed(sample) for every telemetry sample (O(1), no I/O), tick() every 10 s on the
Scheduled Tasks loop (also while hidden in the tray), headline(days) for the weekly report, attach(**hooks) at start.

How it records (no new process, nothing that loops by itself):
- Live: each telemetry sample adds to the current minute (sums and counts of CPU %, memory %, CPU and GPU
  temperature); a finished minute adds its means to the day's integer histograms. p50 / p95 / max come from those at
  the day's close, so the cost is fixed and a restart carries on with the same histograms (today.json).
- Tray: the sampler sleeps while the window is hidden; every 10 minutes tick() reads the CPU (psutil's CPU times, with
  its own baseline) and the memory, never the GPU (that would wake a sleeping dedicated GPU) or the temperatures.
- Daily snapshot, once per local day, at the first chance 5 minutes after the start, not in the Gaming profile, with
  the CPU under 50 %: disks (Windows' storage WMI, the NVMe health log without administrator mode), free space, the
  startup time (once per boot), the battery's capacity and the System log's errors since the last snapshot (in
  process, engine/wevt.py). On a worker thread, ~100-400 ms.
- Day close: the first tick after local midnight (or the start on a new day) turns the day into one record of
  days.json (at most 400, newest last). A clock moved back never reopens a closed day; one that had jumped more than a
  day ahead and came back re-dates the open day to the real one, and closed days after tomorrow are dropped.
Files (<data>/health, next to settings.json): days.json, today.json, state.json. Written as tmp + os.replace; a file
that does not parse is renamed .bad and recording starts again; a full disk only skips that write. Isolated test
copies never record (config.ISOLATED); a test copy posing as another PC (fakepc) shows a made-up history.

The rules (spec 2.7) say nothing until there are 7 data days; a chip needs its rule to hold on 2 consecutive daily
evaluations, except D1 and ST2 (immediate). The sentences live here, so they are tested and shared with the weekly
report."""
import atexit
import datetime
import hashlib
import json
import math
import os
import sys
import threading
import time

from .. import config, settings
from ..i18n import language, tc, tr

EXPORTS = {"summary", "alert", "ack", "clear", "status"}
JOBS = set()

RANGES = ("30d", "1y")
RANGE_DAYS = {"30d": 30, "1y": 365}
CAP_DAYS = 400
MIN_DAYS = 7               # data days before any sentence or chip
ACTIVE_MIN = 30            # active minutes that make a data day for the temperature and load rules
SNAP_AFTER = 300           # s after the start before the daily snapshot
FLUSH_EVERY = 900          # s between today.json writes
TRAY_EVERY = 600           # s between readings while the window is hidden
FEED_GAP = 120             # s without a telemetry sample: the window is hidden (tray minutes)
SETTING_EVERY = 60         # s between reads of the healthHistory switch
ACK_DAYS = 30
BINS = {"cpu": 101, "ram": 101, "cpuT": 121, "gpuT": 121}
PRIORITY = ("D1", "ST2", "D2", "S1", "D3", "ST3", "BT1", "T1", "ST1", "B1", "ST4")
IMMEDIATE = {"D1", "ST2"}
SNAP_KEYS = ("vol", "dsk", "bat", "err", "boot")
_FILES = ("days.json", "today.json", "state.json")

_hooks = {}
_lock = threading.RLock()
_DIR = None                # tests point it at a temporary folder
_now = time.time           # tests move the clock
_localtime = time.localtime  # tests use a made-up time zone (DST)

_on = False                # recording (attach / the switch); feed() does nothing while False
_loaded = False
_started = 0.0
_today = None              # {"d", "h", "max", "act", "tray", "snap", "x"}
_days = []                 # closed records, oldest first
_state = {}                # {"acks", "boots", "lastSnap", "lastSnapAt", "seen", "ev", "evAt"}
_closing = []              # days closed by feed() (no I/O there): the next tick writes them
_pruned = False            # future days were dropped from _days (a clock that had jumped ahead): days.json to rewrite
_min = None                # the minute being summed
_last_feed = 0.0
_last_flush = 0.0
_last_tray = 0.0
_tray_base = None          # psutil.cpu_times() at the previous tray reading
_setting_at = -1e18
_dirty = False
_snap_busy = False
_ver = 0                   # bumped on every change the alert depends on
_cache = {}


# =============================================================== small helpers
def _day(ts):
    """The local date of an epoch time, 'YYYY-MM-DD'."""
    t = _localtime(ts)
    return f"{t.tm_year:04d}-{t.tm_mon:02d}-{t.tm_mday:02d}"


def _age(d, today):
    """Days from d to today (0 = today)."""
    return (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(d)).days


def _dir():
    if _DIR:
        return _DIR
    app = sys.modules.get("stellarhub.app")
    sp = getattr(app, "SETTINGS", None) or config.SETTINGS
    stem = os.path.splitext(os.path.basename(sp))[0]
    return os.path.join(os.path.dirname(sp), "health" if stem == "settings" else stem + "_health")


def _path(name):
    return os.path.join(_dir(), name)


def _read_json(name, default, ok):
    """The file's content, or default when it is missing or locked; a file that does not parse (or has the wrong
    shape) is kept aside as <name>.bad and recording starts again."""
    p = _path(name)
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        if not ok(data):
            raise ValueError("unexpected shape")
        return data
    except FileNotFoundError:
        return default
    except (ValueError, TypeError, KeyError) as e:   # (UnicodeDecodeError is a ValueError)
        try:
            os.replace(p, p + ".bad")
        except OSError:
            pass
        print(f"health: {name} unreadable, kept as {name}.bad:", e)
        return default
    except OSError:
        return default


def _write_json(name, data):
    """tmp + os.replace; a full disk (or any write error) skips this write and keeps the old file."""
    p = _path(name)
    tmp = p + ".tmp"
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, p)
        return True
    except OSError as e:
        print(f"health: {name} not written:", e)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _slope(pts):
    """Least squares slope of [(x, y)] per unit of x; None for fewer than 2 distinct x."""
    n = len(pts)
    if n < 2:
        return None
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sum((p[0] - mx) ** 2 for p in pts)
    if not sxx:
        return None
    return sum((p[0] - mx) * (p[1] - my) for p in pts) / sxx


def _num(v, d=0):
    """A number as the interface language writes it (a decimal comma in es, pt, it, fr, ru and uk)."""
    s = f"{float(v):.{d}f}" if d else str(int(round(float(v))))
    return s.replace(".", ",") if language() in ("es", "pt", "it", "fr", "ru", "uk", "vi") else s


_PCT_SP = {"es": " ", "fr": " ", "ru": " "}


def _pct(v):
    """Like SH.fmtPct: 18% in English, 18 % in Spanish and Russian, 18 % in French."""
    return _num(v) + _PCT_SP.get(language(), "") + "%"


def _gb(v):
    return _num(v, 1 if 0 < abs(v) < 10 else 0)


def _hist_pct(h, p):
    """The p-th percentile (0-1) of an integer histogram (the lowest bin that holds it), or None when it is empty."""
    total = sum(h)
    if not total:
        return None
    need = max(1, math.ceil(total * p - 1e-9))
    acc = 0
    for i, c in enumerate(h):
        acc += c
        if acc >= need:
            return i
    return len(h) - 1


def _new_today(d):
    return {"d": d, "h": {k: [0] * n for k, n in BINS.items()}, "max": {}, "act": 0, "tray": 0, "snap": False, "x": {}}


def _valid_today(t):
    if not isinstance(t, dict) or not isinstance(t.get("d"), str) or not isinstance(t.get("h"), dict):
        return False
    datetime.date.fromisoformat(t["d"])
    for k, n in BINS.items():
        h = t["h"].get(k)
        if not isinstance(h, list) or len(h) != n or not all(isinstance(c, int) and c >= 0 for c in h):
            return False
    t.setdefault("max", {})
    t.setdefault("x", {})
    return isinstance(t["max"], dict) and isinstance(t["x"], dict)


def _valid_days(x):
    if not isinstance(x, list):
        return False
    for r in x:
        if not isinstance(r, dict) or not isinstance(r.get("d"), str):
            return False
        datetime.date.fromisoformat(r["d"])
    return True


# =============================================================== the switch and the files
def _setting_on():
    return settings.health_history_on(settings.read())


def _refresh_on(force=False):
    """Records only once attach() ran (the app at start; never a test that just imports this), never in an isolated
    copy, and only while the healthHistory switch is on (read again every minute)."""
    global _on, _setting_at
    now = _now()
    if force or now - _setting_at >= SETTING_EVERY:
        _setting_at = now
        _on = bool(_started) and not config.ISOLATED and _setting_on()
    return _on


def _load():
    """Reads the three files (at attach). A today.json of an earlier day is closed at the next tick."""
    global _loaded, _today, _days, _state
    with _lock:
        _days = _read_json("days.json", [], _valid_days)
        _days.sort(key=lambda r: r["d"])
        _drop_future(_day(_now()))
        _state = _read_json("state.json", {}, lambda s: isinstance(s, dict))
        _today = _read_json("today.json", None, _valid_today)
        _loaded = True
        _day_for(_day(_now()))


def _ensure():
    if not _loaded:
        _load()


# =============================================================== live part
def feed(sample):
    """One telemetry sample (the dict the UI gets): adds to the current minute. O(1), no I/O, never raises."""
    global _min, _last_feed
    if not _on or not isinstance(sample, dict):
        return None
    try:
        now = _now()
        m = int(now // 60)
        with _lock:
            if _min is not None and _min["m"] != m:
                _close_minute(_min)
                _min = None
            if _min is None:
                _min = {"m": m, "n": 0, "s": {k: [0.0, 0] for k in BINS}, "mx": {}}
            s = _min["s"]
            vals = {"cpu": sample.get("cpu"), "cpuT": sample.get("cpuTemp"), "gpuT": sample.get("gpuTemp")}
            ram, tot = sample.get("ram"), sample.get("ramTotal")
            if isinstance(ram, (int, float)) and isinstance(tot, (int, float)) and tot > 0:
                vals["ram"] = ram / tot * 100
            for k, v in vals.items():
                if not isinstance(v, (int, float)) or isinstance(v, bool) or v != v:
                    continue
                if k in ("cpuT", "gpuT"):
                    if not 1 <= v <= 125:
                        continue
                    if v > _min["mx"].get(k, -1):
                        _min["mx"][k] = v
                s[k][0] += v
                s[k][1] += 1
            _min["n"] += 1
            _last_feed = now
    except Exception:
        pass
    return None


AHEAD_DAYS = 1             # an open day this far ahead of the clock is a clock that had jumped forward (#42)


def _ahead(d, today):
    """Days that date d is ahead of today (0 or less = not ahead); 0 for a date that does not parse."""
    try:
        return (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(today)).days
    except (TypeError, ValueError):
        return 0


def _drop_future(today):
    """Closed days dated after tomorrow can only come from a clock that had jumped ahead: they are dropped (they would
    hold the place of real days and never be reached). True when some were."""
    global _pruned, _ver
    keep = [r for r in _days if _ahead(r["d"], today) <= AHEAD_DAYS]
    if len(keep) == len(_days):
        return False
    print("[health] dropped", len(_days) - len(keep), "day(s) dated after tomorrow (the clock had jumped ahead)")
    _days[:] = keep
    _pruned = True
    _ver += 1
    return True


def _day_for(d):
    """The accumulator for local date d. A later date closes the current day (in memory: the next tick writes it);
    an earlier one (the clock moved back) keeps adding to the current day: a closed day never reopens. When the current
    day is more than a day ahead of d, the clock had jumped forward and came back (#42): the open day is re-dated to d
    (what it holds was measured now, not on that future date) and closed days after tomorrow are dropped; otherwise
    it would keep adding to that future day until the calendar reached it."""
    global _today
    if _today is None:
        _today = _new_today(d)
    elif d > _today["d"]:
        _closing.append(_today)
        _today = _new_today(d)
    elif _ahead(_today["d"], d) > AHEAD_DAYS:
        print("[health] the clock came back from", _today["d"], "to", d, ": the open day is re-dated")
        _today["d"] = d
        _closing[:] = [t for t in _closing if _ahead(t["d"], d) <= AHEAD_DAYS]
        _drop_future(d)
    return _today


def _close_minute(m):
    """A finished minute's means into its day's histograms (one active minute)."""
    global _dirty
    if not m["n"]:
        return
    t = _day_for(_day(m["m"] * 60 + 30))
    for k, (tot, n) in m["s"].items():
        if n:
            t["h"][k][max(0, min(BINS[k] - 1, int(round(tot / n))))] += 1
    for k, v in m["mx"].items():
        t["max"][k] = max(t["max"].get(k, 0), int(round(v)))
    t["act"] += 1
    _dirty = True


def _tray_reading(now, cpu_times=None, mem=None):
    """Every 10 minutes while hidden: CPU % since the previous reading (psutil's CPU times with our own baseline, so
    another caller of cpu_percent() never shifts it) and memory %, counted as 10 tray minutes. No GPU, no sensors."""
    global _tray_base, _last_tray, _dirty
    import psutil
    _last_tray = now
    cur = cpu_times if cpu_times is not None else psutil.cpu_times()
    base, _tray_base = _tray_base, cur
    if base is None:
        return False
    tot = sum(cur) - sum(base)
    if tot <= 0:
        return False
    cpu = max(0.0, min(100.0, 100 * (1 - (cur.idle - base.idle) / tot)))
    ram = mem if mem is not None else psutil.virtual_memory().percent
    t = _day_for(_day(now))
    t["h"]["cpu"][int(round(cpu))] += 10
    t["h"]["ram"][max(0, min(100, int(round(ram))))] += 10
    t["tray"] += 10
    _dirty = True
    return True


# =============================================================== day record
def _record(t):
    """A day's record from its accumulator: p50/p95 (and the peak for temperatures), minutes, the snapshot."""
    r = {"d": t["d"], "v": 1, "act": int(t.get("act", 0)), "tray": int(t.get("tray", 0))}
    for k in ("cpu", "ram"):
        h = t["h"][k]
        if sum(h):
            r[k] = [_hist_pct(h, .5), _hist_pct(h, .95)]
    for k in ("cpuT", "gpuT"):
        h = t["h"][k]
        if sum(h):
            r[k] = [_hist_pct(h, .5), _hist_pct(h, .95), max(t["max"].get(k, 0), _hist_pct(h, 1))]
    for k, v in (t.get("x") or {}).items():
        if k in SNAP_KEYS and v not in (None, {}, []):
            r[k] = v
    return r


def _has_data(r):
    return bool(r.get("act") or r.get("tray") or any(k in r for k in SNAP_KEYS))


def _store_day(t):
    """A closed day into days.json (merged into a record of the same date, if the clock brought one back)."""
    r = _record(t)
    if not _has_data(r):
        return False
    for i, old in enumerate(_days):
        if old["d"] == r["d"]:
            m = dict(old)
            for k, v in r.items():
                if k in ("act", "tray"):
                    m[k] = old.get(k, 0) + v
                elif k == "boot":
                    m[k] = (old.get("boot") or []) + [b for b in v if b not in (old.get("boot") or [])]
                elif k not in m or k in SNAP_KEYS:
                    m[k] = v
            _days[i] = m
            break
    else:
        _days.append(r)
        _days.sort(key=lambda x: x["d"])
    if len(_days) > CAP_DAYS:
        del _days[:len(_days) - CAP_DAYS]
    return True


def _flush(force=False):
    """Writes what changed: closed days (days.json, then the day's evaluation), today.json every 15 minutes."""
    global _dirty, _last_flush, _ver, _pruned
    with _lock:
        now = _now()
        closed = False
        while _closing:
            closed = _store_day(_closing.pop(0)) or closed
        if _pruned:
            _pruned = False
            closed = True
        if closed:
            _write_json("days.json", _days)
            _evaluate(now)
            _ver += 1
        if _today is not None and (closed or force or (_dirty and now - _last_flush >= FLUSH_EVERY)):
            if _write_json("today.json", _today):
                _dirty = False
            _last_flush = now


# =============================================================== tick (Scheduled Tasks loop, every 10 s)
def tick():
    """Every 10 s on the Scheduled Tasks thread: a stale minute, tray minutes, the day close, the daily snapshot."""
    global _min
    if not _refresh_on():
        return None
    _ensure()
    now = _now()
    with _lock:
        if _min is not None and int(now // 60) != _min["m"] and now - _last_feed > 60:
            _close_minute(_min)
            _min = None
        _day_for(_day(now))
        if now - _last_feed > FEED_GAP and now - _last_tray >= TRAY_EVERY:
            try:
                _tray_reading(now)
            except Exception as e:
                print("health tray:", e)
    _flush()
    if _snap_due(now):
        _start_snapshot()
    return None


def _cpu_now():
    m = _min
    if m and m["s"]["cpu"][1]:
        return m["s"]["cpu"][0] / m["s"]["cpu"][1]
    return None


def _gaming():
    """The daily snapshot waits in the Gaming profile, and in any profile with Calm StellarHub on."""
    try:
        from . import profiles
        return profiles.active() == "gaming" or bool(profiles.calm())
    except Exception:
        return False


def _snap_due(now):
    if _snap_busy or _today is None or _today.get("snap"):
        return False
    if now - _started < SNAP_AFTER or _state.get("lastSnap") == _today["d"]:
        return False
    cpu = _cpu_now()
    return not (cpu is not None and cpu >= 50) and not _gaming()


def _start_snapshot():
    global _snap_busy
    _snap_busy = True
    threading.Thread(target=_snapshot_thread, name="health-snapshot", daemon=True).start()


def _snapshot_thread():
    global _snap_busy
    try:
        take_snapshot(_now())
    except Exception as e:
        print("health snapshot:", e)
    finally:
        _snap_busy = False


def take_snapshot(now, x=None):
    """Reads the day's snapshot (x: given by the tests) and keeps it in today's record."""
    global _dirty, _ver
    x = snapshot(now) if x is None else x
    with _lock:
        t = _day_for(_day(now))
        t["x"].update({k: v for k, v in x.items() if k in SNAP_KEYS})
        t["snap"] = True
        _state["lastSnap"] = t["d"]
        _state["lastSnapAt"] = now
        if "_boot" in x:
            _state["boots"] = ((_state.get("boots") or []) + [x["_boot"]])[-40:]
        seen = _state.setdefault("seen", {})
        for k in (x.get("dsk") or {}):
            seen[k] = t["d"]
        _dirty = True
        _flush(force=True)
        _evaluate(now)
        _ver += 1


# =============================================================== the snapshot's parts
def disk_id(serial, model, size):
    """Stable across drive letters and ports: sha1 of the serial (or model + size), 10 hex digits."""
    s = str(serial or "").strip().strip(".").strip()
    key = s if s else f"{str(model or '').strip()}|{int(size or 0)}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


_BUS = {17: "NVMe", 11: "SATA", 7: "USB", 10: "SAS", 8: "RAID", 3: "ATA", 1: "SCSI", 6: "Fibre", 9: "iSCSI", 12: "SD",
        13: "MMC", 15: "File", 14: "Virtual", 16: "Spaces"}
_HEALTH = {0: "Healthy", 1: "Warning", 2: "Unhealthy", 5: "Unknown"}
_SMART_BUS = ("NVMe", "SATA", "SAS", "ATA", "RAID")


def _posix():
    from .. import platform
    return platform.POSIX


def _os_family():
    """"macOS" / "Linux" for the sentences that say "Windows" on Windows."""
    from .. import platform
    return {"macos": "macOS", "linux": "Linux"}.get(platform.OS, "Windows")


def _admin():
    if _posix():
        return hasattr(os, "geteuid") and os.geteuid() == 0
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _read_disks_posix():
    """read_disks() on macOS / Linux: the disks the platform layer lists, with SMART's verdict, wear and hours where
    they can be read without root (hwinfo.disk_health: Linux's smartctl when allowed, or UDisks); else no wear."""
    from .. import platform
    hw = platform.get("hwinfo")
    rows = hw.disks() if hasattr(hw, "disks") else (hw.query().get("disks") or [])
    try:
        smart = hw.disk_health([str(r.get("id")) for r in rows or []]) if hasattr(hw, "disk_health") else {}
    except Exception:  # noqa: BLE001
        smart = {}
    out = {}
    for r in rows or []:
        name = str(r.get("name") or "").strip() or str(r.get("id") or "")
        s = smart.get(str(r.get("id"))) or {}
        d = {"n": name, "bus": str(r.get("bus") or ""), "h": str(s.get("health") or r.get("health") or "Unknown"),
             "w": s.get("wear"), "adm": _admin()}
        for k, key in (("temp", "t"), ("hours", "poh"), ("mediaErr", "me"), ("spare", "sp")):
            if isinstance(s.get(k), int):
                d[key] = s[k]
        out[disk_id(None, name, r.get("size"))] = d
    return out


def read_disks(rows=None, nvme=None, admin=None, counters=None, ata=None):
    """{diskId: {n, bus, h, w, sp, spm, t, me, poh, cr, adm}} from Windows' storage WMI (no administrator needed) and,
    for NVMe, the drive's own health log (monitor._with_nvme, integer % used), for SATA SSDs their Device Statistics
    (monitor._with_ata). Other drives get their wear only when elevated (reliability counters); otherwise w is None
    and the rules keep the last known wear."""
    if rows is None and _posix():
        return _read_disks_posix()
    from . import monitor
    if rows is None:
        from . import wmi
        rows = wmi.query(r"root\Microsoft\Windows\Storage", "MSFT_PhysicalDisk",
                         ["DeviceId", "FriendlyName", "BusType", "MediaType", "Size", "HealthStatus", "SerialNumber"])
    admin = _admin() if admin is None else admin
    if counters is None and admin:
        try:
            from . import wmi
            counters = {str(c.get("DeviceId")): c for c in wmi.query(
                r"root\Microsoft\Windows\Storage", "MSFT_StorageReliabilityCounter", ["DeviceId", "Wear", "Temperature", "PowerOnHours"])}
        except Exception:
            counters = {}
    out = {}
    for r in rows or []:
        bus = _BUS.get(r.get("BusType"), str(r.get("BusType") or ""))
        did = str(r.get("DeviceId") or "")
        d = {"n": str(r.get("FriendlyName") or "").strip() or "Disk " + did, "bus": bus,
             "h": _HEALTH.get(r.get("HealthStatus"), str(r.get("HealthStatus") or "Unknown")), "w": None, "adm": bool(admin)}
        if bus == "NVMe":
            x = monitor._with_nvme({"bus": "NVMe", "id": did, "health": "Healthy"}, query=nvme)
            if x.get("src") == "nvme":
                d.update({"w": int(x["wear"]), "sp": int(x["spare"]), "spm": int(x["spareMin"]), "t": x.get("temp"),
                          "me": int(x["mediaErr"]), "poh": int(x["hours"]), "cr": int(x["crit"])})
            use_counters = False
        elif bus in ("SATA", "ATA") and r.get("MediaType") != 3:
            # a SATA SSD's own Device Statistics (monitor._with_ata, issue #45): the wear it reports, without
            # administrator mode; Windows' counter below only when the drive's log has none
            x = monitor._with_ata({"bus": bus, "id": did, "health": "Healthy", "media": "SSD"}, query=ata, admin=False)
            if x.get("wear") is not None:
                d["w"] = int(x["wear"])
                if isinstance(x.get("temp"), int):
                    d["t"] = x["temp"]
                if isinstance(x.get("hours"), int) and x["hours"]:
                    d["poh"] = x["hours"]
            use_counters = d["w"] is None
        else:
            use_counters = True
        if use_counters and counters and did in counters:
            c = counters[did]
            w, poh = c.get("Wear"), c.get("PowerOnHours")
            if isinstance(w, int) and (w or poh):      # a 0 without any hours is no reading (monitor._tidy_smart)
                d["w"] = w
            if isinstance(c.get("Temperature"), int) and c["Temperature"] > 0:
                d["t"] = c["Temperature"]
            if isinstance(poh, int) and poh:
                d["poh"] = poh
        out[disk_id(r.get("SerialNumber"), r.get("FriendlyName"), r.get("Size"))] = d
    return out


def read_volumes(parts=None, usage=None):
    """{"C:": [total GB, free GB]} for the fixed drives (macOS / Linux: {"/": ...}, the mounted drives that are
    not removable)."""
    import psutil
    out = {}
    if parts is None and _posix():
        from .. import platform
        for d in platform.get("fs").drives():
            if not d.get("removable") and d.get("total"):
                out[d["root"]] = [round(d["total"] / 1e9, 1), round((d.get("free") or 0) / 1e9, 1)]
        return out
    for p in (psutil.disk_partitions(all=False) if parts is None else parts):
        if "fixed" not in (p.opts or "") or not p.device:
            continue
        try:
            u = (usage or psutil.disk_usage)(p.mountpoint)
        except OSError:
            continue
        out[p.device.rstrip("\\")[:2].upper()] = [round(u.total / 1e9, 1), round(u.free / 1e9, 1)]
    return out


def explorer_estimate(boot, explorer, sihost=None):
    """Seconds from the boot to the user's Explorer, or None: kept only when 0 < s < 600 and Explorer was not
    restarted (it started more than a minute after the logon's shell host, sihost.exe)."""
    if not boot or not explorer:
        return None
    s = explorer - boot
    if not 0 < s < 600:
        return None
    if sihost and explorer - sihost > 60:
        return None
    return round(s, 1)


def _explorer_boot(boot):
    import getpass
    import psutil
    me = getpass.getuser().lower()
    ex, sh = [], []
    for p in psutil.process_iter(["name", "create_time", "username"]):
        n = (p.info.get("name") or "").lower()
        if n not in ("explorer.exe", "sihost.exe"):
            continue
        u = (p.info.get("username") or "").split("\\")[-1].lower()
        if u and u != me:
            continue
        (ex if n == "explorer.exe" else sh).append(p.info.get("create_time") or 0)
    return explorer_estimate(boot, min(ex) if ex else None, min(sh) if sh else None)


def _reg(name):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Power") as k:
            return winreg.QueryValueEx(k, name)[0]
    except (OSError, ImportError):
        return None


def read_boot(boot_time, admin=None):
    """This boot's startup: Windows' own measure (Diagnostics-Performance event 100, administrator only) or the
    Explorer estimate, the firmware time (FwPOSTTime) and whether Fast startup is on. None: nothing usable. (The
    PowerShell of optimizer.boot_info is never used in the background.)
    macOS / Linux: None (no startup measure there yet)."""
    if _posix():
        return None
    admin = _admin() if admin is None else admin
    rec = {"at": int(boot_time)}
    if admin:
        try:
            import calendar
            from . import wevt
            xml = wevt.first_xml("Microsoft-Windows-Diagnostics-Performance/Operational", "*[System[EventID=100]]")
            ms, when = wevt.data(xml, "MainPathBootTime"), wevt._TIME.search(xml or "")
            if ms and when and int(ms) > 0 and calendar.timegm(tuple(int(v) for v in when.groups()) + (0, 0, 0)) >= boot_time:
                rec.update(s=round(int(ms) / 1000, 1), src="event")
        except Exception:
            pass
    if "s" not in rec:
        try:
            s = _explorer_boot(boot_time)
        except Exception:
            s = None
        if s is None:
            return None
        rec.update(s=s, src="explorer")
    fw = _reg("FwPOSTTime")
    if isinstance(fw, int) and 0 < fw < 600000:
        rec["fw"] = round(fw / 1000, 1)
    rec["fast"] = _reg("HiberbootEnabled") == 1
    return rec


def read_battery():
    """{dw, fw, cy, h}: design and full-charge capacity (Wh), cycles and health %, or None (no battery). The same
    IOCTL helper as the telemetry sampler (macOS / Linux: the platform layer's sensors)."""
    if _posix():
        from .. import platform
        r = platform.get("sensors").read() or {}
        d, f = r.get("batteryDesignWh"), r.get("batteryFullWh")
        if not d or not f:
            return None
        return {"dw": d, "fw": f, "cy": r.get("batteryCycles") or None, "h": round(min(100, f / d * 100))}
    from . import telemetry
    for p in telemetry._battery_paths():
        r = telemetry._battery_read(p)
        if r and r.get("design") and r.get("full"):
            return {"dw": round(r["design"] / 1000, 1), "fw": round(r["full"] / 1000, 1), "cy": r.get("cycles") or None,
                    "h": round(min(100, r["full"] / r["design"] * 100))}
    return None


_ERR_Q = {
    "sys": "(Level=1 or Level=2)",
    "kp41": "Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=41",
    "bsod": "Provider[@Name='Microsoft-Windows-WER-SystemErrorReporting'] and EventID=1001",
    "whea": "Provider[@Name='Microsoft-Windows-WHEA-Logger'] and (EventID=17 or EventID=19 or EventID=47)",
    "disk": "((Provider[@Name='disk'] and (EventID=7 or EventID=153)) or "
            "((Provider[@Name='Ntfs'] or Provider[@Name='Microsoft-Windows-Ntfs']) and EventID=55))",
}


def read_errors(span_h):
    """Counts in the System log over the last span_h hours (at most 7 days), and the devices with a problem.
    macOS / Linux: no System log to count (every count None, as when Windows' log cannot be read)."""
    span_h = max(1, min(168, int(round(span_h))))
    out = {"span": span_h}
    if _posix():
        out.update({k: None for k in _ERR_Q}, dev=None)
        return out
    from . import wevt
    for k, cond in _ERR_Q.items():
        try:
            out[k] = wevt.count("System", f"*[System[{cond} and {wevt.since_ms(span_h * 3600e3)}]]")
        except OSError:
            out[k] = None
    try:
        from . import drivers
        out["dev"] = len(drivers.device_problems())
    except Exception:
        out["dev"] = None
    return out


def snapshot(now):
    """The day's snapshot (worker thread): each part on its own, a failure leaves only that part out."""
    import psutil
    x = {}
    try:
        x["dsk"] = read_disks()
    except Exception as e:
        print("health disks:", e)
    try:
        x["vol"] = read_volumes()
    except Exception as e:
        print("health volumes:", e)
    try:
        bt = psutil.boot_time()
        if not any(abs(b - bt) < 30 for b in (_state.get("boots") or [])):   # once per boot
            x["_boot"] = int(bt)
            b = read_boot(bt)
            if b:
                x["boot"] = [b]
    except Exception as e:
        print("health boot:", e)
    try:
        bat = read_battery()
        if bat:
            x["bat"] = bat
    except Exception as e:
        print("health battery:", e)
    try:
        last = _state.get("lastSnapAt")
        x["err"] = read_errors((now - last) / 3600 if isinstance(last, (int, float)) and now > last else 24)
    except Exception as e:
        print("health errors:", e)
    return x


# =============================================================== the history the rules read
def _fake_days():
    try:
        from . import fakepc
        return fakepc.health_days(_day(_now())) if fakepc.active() else None
    except Exception:
        return None


def _records():
    """Closed days plus today so far, oldest first."""
    fake = _fake_days()
    if fake is not None:
        return fake
    with _lock:
        recs = list(_days) + [_record(t) for t in _closing]
        if _today is not None:
            r = _record(_today)
            if recs and recs[-1]["d"] == r["d"]:
                recs[-1] = {**recs[-1], **{k: v for k, v in r.items() if k not in ("act", "tray")}}
            else:
                recs.append(r)
    return [r for r in recs if _has_data(r)]


def _data_day(r):
    return any(k in r for k in ("vol", "dsk", "bat", "err")) or r.get("act", 0) >= ACTIVE_MIN


def _active(r):
    return r.get("act", 0) >= ACTIVE_MIN


# =============================================================== rules and sentences
def _spark(series, today, rng, fmt, unit, enough):
    """[(date, v)] -> the sheet's sparkline in the range (None before 7 data days or with fewer than 2 points)."""
    if not enough:
        return None
    n = RANGE_DAYS[rng]
    pts = [[n - 1 - _age(d, today), v] for d, v in series if v is not None and 0 <= _age(d, today) < n]
    if len(pts) < 2:
        return None
    return {"pts": pts, "n": n, "a": fmt(pts[0][1]), "b": fmt(pts[-1][1]), "unit": unit}


def _trend_ok(pts, today, span=14, n=8):
    """A trend needs at least n points and span days between its first and last point."""
    if len(pts) < n:
        return False
    ages = [_age(d, today) for d, _ in pts]
    return max(ages) - min(ages) >= span


def _xy(pts, today):
    return [(-_age(d, today), v) for d, v in pts]


def _action(kind):
    if kind == "space":
        return {"go": "storage", "tab": "map", "label": tr("See what takes up space")}
    if kind == "startup":
        return {"go": "optimizer", "tab": "startup", "label": tr("See startup apps")}
    return {"go": "monitor", "tab": kind, "label": tr("Check it in Live Monitor")}


def _fire(fired, rid, level, v, chip, text, action, row):
    """Keeps a rule's worst case (several disks or drives can fire the same one)."""
    old = fired.get(rid)
    if old is None or (v < old["v"] if rid in ("S1", "BT1") else v > old["v"]):
        fired[rid] = {"id": rid, "level": level, "v": v, "chip": chip, "text": text, "action": action, "row": row}


def _rows_disks(recs, today, rng, enough, fired, ctx):
    latest, wear, me = {}, {}, {}
    for r in recs:
        for k, v in (r.get("dsk") or {}).items():
            if not isinstance(v, dict):
                continue
            prev = latest.get(k, (None, {}))[1]
            cur = dict(v)
            if cur.get("w") is None and prev.get("w") is not None:   # wear unreadable today: the last known one
                cur["w"] = prev["w"]
            latest[k] = (r["d"], cur)
            if isinstance(v.get("w"), (int, float)):
                wear.setdefault(k, []).append((r["d"], v["w"]))
            if isinstance(v.get("me"), int):
                me.setdefault(k, []).append((r["d"], v["me"]))
    ids = [k for k, (d, _) in latest.items() if _age(d, today) <= 30]     # a replaced disk goes after 30 days
    ids.sort(key=lambda k: (latest[k][1].get("bus") != "NVMe", latest[k][1].get("n", "")))
    rows = []
    for k in ids[:3]:
        _, v = latest[k]
        name, w = v.get("n") or "Disk", v.get("w")
        level, text, action = "ok", None, None
        mon = _action("disks")
        # D1: the drive says something is wrong with itself (immediate)
        mes = [x for dd, x in me.get(k, []) if _age(dd, today) <= 30]
        bad = (str(v.get("h") or "Healthy") not in ("Healthy", "Unknown") or bool(v.get("cr"))
               or (bool(v.get("spm")) and isinstance(v.get("sp"), int) and v["sp"] < v["spm"])
               or (len(mes) >= 2 and mes[-1] > min(mes)))
        if bad:
            level, action = "bad", mon
            text = tr("{disk} reports a problem with itself. Back up your files and check it in Live Monitor.", disk=name)
            _fire(fired, "D1", "bad", (mes[-1] if mes else 0) + 1, tr("Disk problem"), text, mon, "disk:" + k)
        if w is not None and w >= 90:
            t2 = tr("{disk} has used {n}% of its rated life. Keep a backup of anything important.", disk=name, n=_num(w))
            _fire(fired, "D2", "warn", w, tr("Disk wear high"), t2, mon, "disk:" + k)
            if level == "ok":
                level, text, action = "warn", t2, mon
        # D3: wearing fast: least squares over the last 30-90 days (8 points, 2 distinct values at least)
        ws = [p for p in wear.get(k, []) if _age(p[0], today) <= 90]
        slope = _slope(_xy(ws, today)) if _trend_ok(ws, today, 30) and len({x for _, x in ws}) >= 2 else None
        if slope is not None and w is not None and slope > 0:
            per30 = slope * 30
            months = (100 - w) / per30
            if per30 >= 3 or months <= 12:
                t3 = tr("{disk} is wearing faster than usual: {n}% this month. At this pace it reaches its rated life in about {months} months.",
                        disk=name, n=_num(max(1, per30)), months=_num(max(1, months)))
                _fire(fired, "D3", "warn", w, tr("Disk wear rising"), t3, mon, "disk:" + k)
                if level == "ok":
                    level, text, action = "warn", t3, mon
        month = [x for dd, x in ws if _age(dd, today) <= 30]
        month = month[-1] - month[0] if len(month) >= 2 else 0
        if text is None and w is None and v.get("bus") in _SMART_BUS and not v.get("adm"):
            if enough and not ctx.get("admin_said"):      # said once in the sheet, not once per disk
                text, ctx["admin_said"] = (tr("Disk wear can only be read with administrator rights on {os}.", os=_os_family())
                                           if _posix() else tr("Wear is only readable in administrator mode for this disk.")), True
        elif text is None and w is None:
            text = (tr("{disk} has no health counters {os} can read.", disk=name, os=_os_family()) if _posix()
                    else tr("{disk} has no health counters Windows can read.", disk=name))
        elif text is None and enough:
            text = (tr("{disk} lost {n}% of its life this month. That’s normal.", disk=name, n=_num(month)) if month >= 1
                    else tr("{disk} lost less than 1% of its life this month.", disk=name))
        rows.append({"id": "disk:" + k, "group": "disks", "icon": "ssd", "title": name,
                     "value": _pct(w) if w is not None else "", "level": level, "text": text, "note": None,
                     "spark": _spark(wear.get(k, []), today, rng, _pct, "%", enough), "action": action})
    return rows


def _rows_space(recs, today, rng, enough, fired, ctx):
    series = {}
    for r in recs:
        for letter, tv in (r.get("vol") or {}).items():
            if isinstance(tv, list) and len(tv) == 2 and all(isinstance(x, (int, float)) for x in tv):
                series.setdefault(letter, []).append((r["d"], tv[0], tv[1]))
    letters = [k for k, s in series.items() if _age(s[-1][0], today) <= 30]
    letters.sort(key=lambda k: (k not in ("C:", "/"), k))     # the system drive first ("/" on macOS / Linux)
    rows = []
    for k in letters[:3]:
        s = series[k]
        _, total, free = s[-1]
        level, text, action = "ok", None, None
        pts30 = [(d, f) for d, _, f in s if _age(d, today) <= 30]
        low = free < 0.10 * total or free < 15
        slope = _slope(_xy(pts30, today)) if _trend_ok(pts30, today, 14) else None
        if low and slope is not None and slope < -0.5 and free / -slope < 30:
            days = max(1, int(round(free / -slope)))
            text = tr("At this pace, {drive} fills up in about {n} days.", drive=k, n=_num(days))
            level, action = "warn", _action("space")
            _fire(fired, "S1", "warn", days, tr("{drive} filling up", drive=k), text, action, "vol:" + k)
        elif enough and low:
            level = "info"
            text = tr("{drive} has little free space left: {free} GB.", drive=k, free=_gb(free))
        elif enough:
            change = pts30[-1][1] - pts30[0][1] if len(pts30) >= 2 else 0
            if abs(change) < 2:
                text = tr("{drive} has {free} GB free, about the same as a month ago.", drive=k, free=_gb(free))
            elif change < 0:
                text = tr("{drive} lost {gb} GB of free space this month.", drive=k, gb=_gb(-change))
            else:
                text = tr("{drive} gained {gb} GB of free space this month.", drive=k, gb=_gb(change))
        rows.append({"id": "vol:" + k, "group": "space", "icon": "storage", "title": k, "value": _gb(free) + " GB",
                     "level": level, "text": text, "note": None,
                     "spark": _spark([(d, f) for d, _, f in s], today, rng, lambda v: _gb(v) + " GB", "GB", enough),
                     "action": action})
    return rows


def _rows_temps(recs, today, rng, enough, fired, ctx):
    rows = []
    act = [r for r in recs if _active(r)]
    for key, rid, lim in (("cpuT", "cpu", 85), ("gpuT", "gpu", 83)):
        pts = [(r["d"], r[key]) for r in recs if isinstance(r.get(key), list) and len(r[key]) >= 2]
        if not pts:
            continue
        cpu = key == "cpuT"
        good = [(r["d"], r[key]) for r in act if isinstance(r.get(key), list) and len(r[key]) >= 2]
        recent = [(d, v) for d, v in good if _age(d, today) <= 6]
        base = [(d, v) for d, v in good if 15 <= _age(d, today) <= 60]
        typ = _median([v[0] for _, v in (recent or pts[-7:])])
        level, text, action, note = "ok", None, None, None
        if len(recent) >= 5 and len(base) >= 5:
            delta = _median([v[0] for _, v in recent]) - _median([v[0] for _, v in base])
            if delta >= 8 and sum(1 for _, v in recent if v[1] >= lim) >= 3:
                n = int(round(delta))
                text = (tr("The processor runs about {n} °C warmer than last month. Dust in the fans is the usual cause.", n=_num(n)) if cpu
                        else tr("The graphics card runs about {n} °C warmer than last month.", n=_num(n)))
                level, action = "warn", _action("cpu" if cpu else "gpu")
                _fire(fired, "T1", "warn", n, tr("Running warmer"), text, action, "temp:" + rid)
        if text is None and enough:
            text = (tr("Typical processor temperature: {t} °C, steady.", t=_num(typ)) if cpu
                    else tr("Typical graphics temperature: {t} °C, steady.", t=_num(typ)))
        if enough and (_median([r.get("act", 0) for r in recs[-7:]]) or 0) < 120:   # the app is rarely open
            note = tr("Measured while StellarHub was open.")
        rows.append({"id": "temp:" + rid, "group": "temps", "icon": "temp", "title": tr("Processor") if cpu else tr("Graphics"),
                     "value": _num(pts[-1][1][0]) + " °C", "level": level, "text": text, "note": note,
                     "spark": _spark([(d, v[0]) for d, v in pts], today, rng, lambda v: _num(v) + " °C", "°C", enough),
                     "action": action})
    if not rows and act:
        rows.append({"id": "temp:none", "group": "temps", "icon": "temp", "title": tr("Temperatures"), "value": "",
                     "level": "ok", "text": (tr("{os} doesn’t report the temperatures on this computer.", os=_os_family()) if _posix()
                              else tr("Windows doesn’t report the temperatures on this PC.")), "note": None,
                     "spark": None, "action": None})
    return rows


def _rows_startup(recs, today, rng, enough, fired, ctx):
    boots, seen = [], set()
    for r in recs:
        for b in r.get("boot") or []:
            if isinstance(b, dict) and isinstance(b.get("s"), (int, float)) and b.get("at") not in seen:
                seen.add(b.get("at"))
                boots.append((r["d"], b))
    if not boots:
        return []
    boots.sort(key=lambda x: x[1].get("at", 0))
    med = _median([b["s"] for _, b in boots[-5:]])
    base = [b["s"] for d, b in boots if 30 <= _age(d, today) <= 90]
    level, text, action = "ok", None, None
    if not any(_age(d, today) <= 30 for d, _ in boots):
        text = tr("No restarts this month.") if enough else None
    elif len(base) >= 5:
        bm = _median(base)
        diff = med - bm
        if med >= 1.5 * bm and diff >= 10:
            n = int(round(diff))
            text = tr("Startup is {s} s slower than last month. Apps that start with Windows are the usual cause.", s=_num(n))
            level, action = "warn", _action("startup")
            _fire(fired, "B1", "warn", n, tr("Slower startup"), text, action, "boot")
        elif enough and diff <= -3:
            text = tr("Startup is {s} s faster than last month.", s=_num(-diff))
        elif enough and diff < 3:
            text = tr("Windows takes about {s} s to start, the same as last month.", s=_num(med))
    if text is None and enough:
        text = tr("Windows takes about {s} s to start.", s=_num(med))
    return [{"id": "boot", "group": "boot", "icon": "power", "title": tc("health", "Startup"), "value": _num(med) + " s",
             "level": level, "text": text, "note": None,
             "spark": _spark([(d, b["s"]) for d, b in boots], today, rng, lambda v: _num(v) + " s", "s", enough),
             "action": action}]


def _rows_battery(recs, today, rng, enough, fired, ctx):
    pts = [(r["d"], r["bat"]) for r in recs if isinstance(r.get("bat"), dict) and isinstance(r["bat"].get("h"), (int, float))]
    if not pts:
        return []                                           # a desktop: no battery row
    dw = pts[-1][1].get("dw")
    if dw:  # a new battery (another design capacity): its series starts again
        keep = []
        for d, b in reversed(pts):
            if b.get("dw") and abs(b["dw"] - dw) > max(0.5, dw * .01):
                break
            keep.append((d, b))
        pts = keep[::-1]
    h = pts[-1][1]["h"]
    level, text, action = "ok", None, None
    win = [(d, b["h"]) for d, b in pts if _age(d, today) <= 60]
    drop = max(v for _, v in win) - h if win else 0
    span = max(_age(d, today) for d, _ in win) - min(_age(d, today) for d, _ in win) if win else 0
    if h < 60:
        text = tr("The battery holds less than {pct}% of its original charge. Expect shorter time on battery.", pct=_num(60))
    elif drop >= 5 and span >= 30:
        text = tr("The battery is wearing faster than usual: {n}% in the last two months.", n=_num(drop))
    if text:
        level, action = "warn", _action("battery")
        _fire(fired, "BT1", "warn", h, tr("Battery wearing fast"), text, action, "bat")
    elif enough:
        text = tr("The battery holds {pct}% of its original charge. That’s normal wear.", pct=_num(h))
    return [{"id": "bat", "group": "bat", "icon": "battery", "title": tr("Battery"), "value": _pct(h), "level": level,
             "text": text, "note": None, "spark": _spark([(d, b["h"]) for d, b in pts], today, rng, _pct, "%", enough),
             "action": action}]


def _rows_stability(recs, today, rng, enough, fired, ctx):
    errs = [(r["d"], r["err"]) for r in recs if isinstance(r.get("err"), dict)]
    if _posix():
        # macOS / Linux keep no System log StellarHub counts (read_errors: every count None): a day without one count
        # says nothing, and with none at all there is no Stability row (it used to say "No unexpected shutdowns")
        errs = [(d, e) for d, e in errs if any(isinstance(e.get(k), int) for k in (*_ERR_Q, "dev"))]
    if not errs:
        return []
    n = lambda e, k: e.get(k) if isinstance(e.get(k), int) else 0  # noqa: E731
    within = lambda days: [e for d, e in errs if _age(d, today) < days]  # noqa: E731
    kp7 = sum(n(e, "kp41") for e in within(7))
    bsod14 = sum(n(e, "bsod") for e in within(14))
    disk_days = sum(1 for e in within(14) if n(e, "disk") > 0)
    whea_days = sum(1 for e in within(7) if n(e, "whea") >= 10)
    sys30 = sum(n(e, "sys") for e in within(30))
    mon = _action("health")
    hits = []
    if bsod14 >= 2:
        hits.append(("ST2", "bad", bsod14, tr("Blue screens"), tr("Windows stopped with an error (blue screen) {n} times in two weeks.", n=_num(bsod14)), mon))
    if disk_days >= 3:
        hits.append(("ST3", "warn", disk_days, tr("Disk errors"), tr("The disk reported read errors on {n} days.", n=_num(disk_days)), _action("disks")))
    if kp7 >= 3:
        hits.append(("ST1", "warn", kp7, tr("Unexpected shutdowns"), tr("{n} unexpected shutdowns in the last week.", n=_num(kp7)), mon))
    if whea_days >= 3:
        hits.append(("ST4", "warn", whea_days, tr("Hardware warnings"),
                     tr("Windows corrected hardware errors on {n} days. Only a concern if it keeps happening.", n=_num(whea_days)), mon))
    for rid, lv, v, chip, txt, act in hits:
        _fire(fired, rid, lv, v, chip, txt, act, "stab")
    level, text, action = "ok", None, None
    if hits:
        _, level, _, _, text, action = hits[0]
    elif enough:
        if kp7 == 1:
            text, level = tr("1 unexpected shutdown in the last week."), "info"
        elif kp7 == 2:
            text, level = tr("{n} unexpected shutdowns in the last week.", n=_num(kp7)), "info"
        elif sys30 == 0 and bsod14 == 0:
            text = tr("No unexpected shutdowns or errors this month.")
        else:
            text = tr("{n} errors in the system log this month, about the usual.", n=_num(sys30))
    return [{"id": "stab", "group": "stab", "icon": "shield", "title": tr("Stability"), "value": "", "level": level,
             "text": text, "note": None,
             "spark": _spark([(d, n(e, "sys")) for d, e in errs], today, rng, _num, "", enough), "action": action}]


_PARTS = (_rows_disks, _rows_space, _rows_temps, _rows_startup, _rows_battery, _rows_stability)


def analyze(recs, today, rng="30d"):
    """{rows, fired, notes, days} from the records (oldest first) as of the local date today. Before 7 data days
    nothing fires and the rows carry today's values only (no sentence about a trend, no sparkline)."""
    days = sum(1 for r in recs if _data_day(r))
    enough = days >= MIN_DAYS
    fired, rows, ctx = {}, [], {}
    for fn in _PARTS:
        try:
            rows += fn(recs, today, rng, enough, fired, ctx)
        except Exception as e:  # one broken part never hides the others
            print(f"health {fn.__name__}:", e)
    notes = []
    act = [r for r in recs if _active(r)][-7:]
    if enough and sum(1 for r in act if isinstance(r.get("ram"), list) and len(r["ram"]) > 1 and r["ram"][1] >= 90) >= 5:
        notes.append(tr("Memory was nearly full on most days this week. Closing apps you don’t use, or more memory, would help."))  # R1
    return {"rows": rows, "fired": fired if enough else {}, "notes": notes, "days": days}


def _evaluate(now):
    """Once a day (the day close, the snapshot): which rules hold, and for how many consecutive evaluations."""
    today = _day(now)
    fired = analyze(_records(), today)["fired"]
    ev = _state.setdefault("ev", {})
    last = _state.get("evAt")
    for rid, f in fired.items():
        e = ev.get(rid)
        if e and e.get("d") == today:
            e["v"] = f["v"]
        elif e and e.get("d") == last:
            ev[rid] = {"n": e.get("n", 1) + 1, "d": today, "v": f["v"]}
        else:
            ev[rid] = {"n": 1, "d": today, "v": f["v"]}
    for rid in list(ev):
        if rid not in fired:
            del ev[rid]
    _state["evAt"] = today
    if not config.ISOLATED:
        _write_json("state.json", _state)


def _worse(rid, old, new):
    """One step worse than when Got it was pressed."""
    if not isinstance(old, (int, float)) or not isinstance(new, (int, float)):
        return False
    if rid in ("D2", "D3"):
        return new >= old + 5          # wear +5 points
    if rid == "S1":
        return new <= old / 2          # days to full halved
    if rid == "T1":
        return new >= old + 4          # +4 °C
    if rid == "B1":
        return new >= old + 5          # +5 s
    if rid == "BT1":
        return new <= old - 5          # battery -5 points
    return new >= old + 1              # D1 and the stability rules: one more event


def _acked(rid, v, today):
    a = (_state.get("acks") or {}).get(rid)
    if not isinstance(a, dict) or not isinstance(a.get("at"), str):
        return False
    try:
        if _age(a["at"], today) >= ACK_DAYS:
            return False
    except ValueError:
        return False
    return not _worse(rid, a.get("v"), v)


def _pick(fired, today):
    ev = _state.get("ev") or {}
    for rid in PRIORITY:
        f = fired.get(rid)
        if not f:
            continue
        e = ev.get(rid)
        if rid not in IMMEDIATE and not (e and e.get("n", 0) >= 2):
            continue
        if _acked(rid, f["v"], today):
            continue
        return f
    return None


# =============================================================== the UI's calls
def _readable():
    """There is a history to show: the files were read (not in an isolated copy), or a fake PC's made-up one."""
    if _fake_days() is not None:
        return True
    if config.ISOLATED:
        return False
    _ensure()
    return True


def _enabled():
    return (not config.ISOLATED or _fake_days() is not None) and _setting_on()


def summary(range="30d"):  # noqa: A002  (the UI's name for it)
    """The history sheet, and the weekly report's health part."""
    rng = range if range in RANGES else "30d"
    recs = _records() if _readable() else []
    out = {"days": 0, "since": None, "range": rng, "rows": [], "notes": [], "alert": None, "enabled": _enabled()}
    if not recs:
        return out
    a = analyze(recs, _day(_now()), rng)
    out.update(days=a["days"], since=recs[0]["d"], rows=a["rows"], notes=a["notes"], alert=alert())
    return out


def alert():
    """The one trend worth a chip on Home's card ({id, level, chip, text, action, row}), or None. Cached per day."""
    if not _enabled() or not _readable():
        return None
    today = _day(_now())
    key = (today, _ver, language(), _fake_days() is not None)
    if _cache.get("k") == key:
        return _cache.get("v")
    a = analyze(_records(), today)
    f = _pick(a["fired"], today) if a["days"] >= MIN_DAYS else None
    v = {k: f[k] for k in ("id", "level", "chip", "text", "action", "row")} if f else None
    _cache.update(k=key, v=v)
    return v


def ack(rule_id=None):
    """Got it: hides that rule's chip until it worsens one step, or for 30 days. False: no such alert."""
    global _ver
    if not isinstance(rule_id, str) or rule_id not in PRIORITY or not _readable():
        return False
    today = _day(_now())
    f = analyze(_records(), today)["fired"].get(rule_id)
    if not f:
        return False
    with _lock:
        _state.setdefault("acks", {})[rule_id] = {"at": today, "v": f["v"]}
        if not config.ISOLATED:
            _write_json("state.json", _state)
        _ver += 1
    return True


def clear():
    """Deletes the recorded history (the folder <data>/health) and starts again. True when nothing is left."""
    global _today, _days, _state, _min, _dirty, _ver, _tray_base
    with _lock:
        _days, _state, _min, _tray_base = [], {}, None, None
        del _closing[:]
        _today = _new_today(_day(_now()))
        _dirty = False
        _ver += 1
        _cache.clear()
        d = _dir()
        if os.path.isdir(d):
            for name in os.listdir(d):  # only our own files (and their .tmp / .bad): nothing else is ever deleted
                if name.split(".")[0] + ".json" in _FILES and name.endswith((".json", ".tmp", ".bad")):
                    try:
                        os.remove(os.path.join(d, name))
                    except OSError:
                        pass
            try:
                os.rmdir(d)
            except OSError:
                pass
        return not any(os.path.exists(_path(n)) for n in _FILES)


def status():
    """For Settings > Data: whether it records and how much it keeps. Also re-reads the switch at once."""
    _refresh_on(force=True)
    size = 0
    for n in _FILES:
        try:
            size += os.path.getsize(_path(n))
        except OSError:
            pass
    days = sum(1 for r in (_records() if _readable() else []) if _data_day(r))
    return {"enabled": _enabled(), "days": days, "bytes": size if not config.ISOLATED else 0}


def headline(days=7):
    """{level, text} for the weekly report: "Health: steady." or "Health: one thing to look at. {what}"; None while
    there are fewer than 7 data days (or the history is off)."""
    try:
        if not _enabled():
            return None
        s = summary("30d")
    except Exception:
        return None
    if s["days"] < MIN_DAYS:
        return None
    a = s.get("alert")
    if a:
        return {"level": a["level"], "text": tr("Health: one thing to look at. {what}", what=a["text"]), "id": a["id"],
                "action": a.get("action")}
    return {"level": "ok", "text": tr("Health: steady.")}


def attach(**hooks):
    """Called once by app.py: emit(event, data) to every window, notify(text, title, on_click), is_shown(),
    open_sheet(kind). Isolated test copies never record (config.ISOLATED)."""
    global _started
    _hooks.update(hooks)
    _started = _now()
    if config.ISOLATED:
        return
    try:
        _load()
        _refresh_on(force=True)
        atexit.register(_quit_flush)   # (a plain exit; StellarHub ends with os._exit: see quit_flush)
    except Exception as e:
        print("health attach:", e)


def quit_flush():
    """Called by Api.quit and at a Windows sign-out or shutdown (startup.session_ending): StellarHub ends with
    os._exit, which runs no atexit handler, so without this every quit lost the minute being summed and up to
    FLUSH_EVERY (15 min) of today's active minutes and histograms. Never raises; nothing to do when the recorder was
    never attached (the module is not even imported then)."""
    try:
        _quit_flush()
    except Exception as e:  # noqa: BLE001
        print("health quit flush:", e)


def _quit_flush():
    """At quit: the minute being summed and today's histograms are kept (the next start carries on)."""
    global _min
    if not (_on and _loaded):
        return
    with _lock:
        if _min is not None:
            _close_minute(_min)
            _min = None
    _flush(force=True)


def _reset():
    """Tests: forget everything in memory (the files stay)."""
    global _on, _loaded, _started, _today, _days, _state, _min, _last_feed, _last_flush, _last_tray, _tray_base
    global _setting_at, _dirty, _snap_busy, _ver, _pruned
    with _lock:
        _on = _loaded = _dirty = _snap_busy = _pruned = False
        _started = _last_feed = _last_flush = _last_tray = 0.0
        _setting_at = -1e18
        _today, _days, _state, _min, _tray_base = None, [], {}, None, None
        del _closing[:]
        _ver += 1
        _cache.clear()
