"""Junk cleaner for macOS and Linux (4.3.0): the same rules as Windows' (engine/removal/cleaner.py), on POSIX folders.

A closed list of locations per system (platform/macos/cleaner.py, platform/linux/cleaner.py); nothing outside them
is ever deleted. Only the CONTENTS of a category's folders go, never the folder itself. The rules:
- links are never followed nor deleted, and a walk never crosses into another file system (a drive mounted inside
  a cache folder is not part of it);
- big shared cache folders (~/Library/Caches, ~/.cache, /tmp...) are "temp" categories: decided per FIRST-LEVEL entry,
  and an entry is kept whole if anything inside changed within the grace period (1 / 7 / 30 days), if a running
  program uses it (its working folder, its program, a path on its command line, an open file on Linux) or if the user
  excluded it. This is Windows' rule after an incident that deleted ~47 GB of working folders of running tools;
- a category whose program is open is skipped (a running browser's cache can be corrupted);
- in shared folders only what belongs to the user is touched (/tmp holds other people's files);
- the Trash is emptied only when asked (the category starts unticked), and its items count in the totals.

A category: {"label", "group", "roots": [folders whose contents go], "globs": [the same, as glob patterns],
"temp": bool, "mine": bool (only entries the user owns), "trash": bool, "process": [names], "default": bool,
"desc", "skipNames": [first-level names a temp category leaves to another category or to the system]}.
Results have the shape of Windows' cleaner.scan / cleaner.clean, so engine/optimizer_posix.py hands them to the
same screen."""
import glob
import os
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from ...i18n import tr

_uid = getattr(os, "getuid", lambda: None)   # (None on Windows, where the tests also run: nothing is filtered)

TEMP_GRACE_DAYS = 7
GRACE_CHOICES = (1, 7, 30)
WALK_WORKERS = 4
CAT_WORKERS = 3
DELETE_WORKERS = 4
IN_USE_BUDGET = 3.0          # seconds at most reading which files running programs have open (Linux /proc)
ROWS_SENT = 300
LOOSE = "(files directly in this folder)"
LOOSE_TOKEN = "loose:"
# folders that are never a category's root, whatever a definition or a link says
_NEVER = {"/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib64", "/opt", "/proc", "/root", "/run", "/sbin",
          "/srv", "/sys", "/usr", "/var", "/Applications", "/Library", "/System", "/Users", "/Volumes", "/private",
          "/private/var", "/cores"}


def home():
    return os.path.realpath(os.path.expanduser("~"))


def root_problem(path):
    """Why `path` can't be a category's root (None when it can): relative, missing, a link, or a folder that must
    never be emptied (/, the home folder, the system's own)."""
    if not path or not os.path.isabs(path):
        return "not an absolute path"
    if os.path.islink(path):
        return "a link"
    if not os.path.isdir(path):
        return "missing"
    real = os.path.realpath(path)
    if real in _NEVER or real == home() or real == os.path.dirname(home()):
        return "a folder that is never emptied"
    return None


def expand(cat):
    """The category's existing root folders (its roots and globs), links and refused folders left out."""
    out = []
    for r in list(cat.get("roots") or []) + [p for g in cat.get("globs") or [] for p in sorted(glob.glob(g))]:
        r = os.path.normpath(r)
        if r not in out and root_problem(r) is None:
            out.append(r)
    return out


# ---------------------------------------------------------------- walking
def _same_dev(st, dev):
    """Same file system as the walk's root. (Windows, where the tests also run, gives scandir entries st_dev 0:
    unknown counts as the same; macOS and Linux always fill it in.)"""
    return st.st_dev == dev or not st.st_dev or not dev


def _list_dir(cur, dev, now, collect, mine):
    """One folder: (subfolders, files, bytes, [(path, size)] if collect, newest mtime). Links are not walked; a
    folder on another file system (dev) is not entered; with mine only the user's own files count."""
    subs, files, size, found, newest = [], 0, 0, [], 0.0
    uid = _uid() if mine else None
    try:
        it = os.scandir(cur)
    except OSError:
        return subs, files, size, found, newest
    with it:
        for e in it:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                continue
            if uid is not None and st.st_uid != uid:
                continue
            newest = max(newest, st.st_mtime)
            if stat.S_ISDIR(st.st_mode):
                if _same_dev(st, dev):
                    subs.append(e.path)
                continue
            if not stat.S_ISREG(st.st_mode):
                continue        # sockets, pipes, devices: never
            files += 1
            size += st.st_size
            if collect:
                found.append((e.path, st.st_size))
    return subs, files, size, found, newest


def walk(roots, collect=False, cancel=None, mine=False, workers=WALK_WORKERS):
    """[(files, bytes, newest mtime, [(path, size)])] for each root, in order, with one pool of threads for all."""
    roots = list(roots)
    res = [[0, 0, 0.0, []] for _ in roots]
    if not roots:
        return []
    now = time.time()
    work = []
    for i, r in enumerate(roots):
        try:
            st = os.lstat(r)
        except OSError:
            continue
        res[i][2] = st.st_mtime
        if stat.S_ISDIR(st.st_mode):
            work.append((i, r, st.st_dev))
    cond = threading.Condition()
    state = {"pending": len(work)}

    def worker():
        while True:
            with cond:
                while not work and state["pending"]:
                    cond.wait()
                if not work:
                    return
                i, cur, dev = work.pop()
            if cancel and cancel():
                subs, f, s, fl, nw = [], 0, 0, [], 0.0
            else:
                subs, f, s, fl, nw = _list_dir(cur, dev, now, collect, mine)
            with cond:
                r = res[i]
                r[0] += f
                r[1] += s
                r[2] = max(r[2], nw)
                r[3] += fl
                work.extend((i, d, dev) for d in subs)
                state["pending"] += len(subs) - 1
                cond.notify_all()

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(max(1, workers))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return [tuple(r) for r in res]


def remove_empty_dirs(root, remove_root=False):
    """Empty subfolders go (deepest first), never through a link nor onto another file system; the root only if
    remove_root."""
    try:
        dev = os.lstat(root).st_dev
    except OSError:
        return

    def visit(d):
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        for e in entries:
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(st.st_mode) and _same_dev(st, dev):
                visit(e.path)
                try:
                    os.rmdir(e.path)        # only if it ended up empty
                except OSError:
                    pass
    visit(root)
    if remove_root:
        try:
            os.rmdir(root)
        except OSError:
            pass


# ---------------------------------------------------------------- what running programs use
def processes():
    """[(name, pid)] of the running programs (lower-case names), [] when they can't be read."""
    try:
        import psutil
        return [((p.info.get("name") or "").lower(), p.info["pid"]) for p in psutil.process_iter(["name", "pid"])]
    except Exception:
        return []


def running(proc, names=None):
    """Whether a program of `proc` (a name or a list of names) is running."""
    want = [proc] if isinstance(proc, str) else list(proc or [])
    if not want:
        return ""
    names = names if names is not None else {n for n, _ in processes()}
    for w in want:
        if w.lower() in names:
            return w
    return ""


def _proc_fds(pid, out, name, deadline):
    """Linux: the files a process has open (/proc/<pid>/fd: readlink only, it never blocks)."""
    base = f"/proc/{pid}/fd"
    try:
        fds = os.listdir(base)
    except OSError:
        return
    for fd in fds:
        if time.monotonic() > deadline:
            return
        try:
            t = os.readlink(os.path.join(base, fd))
        except OSError:
            continue
        if t.startswith("/"):
            out.setdefault(t, name)


def in_use_paths(budget=IN_USE_BUDGET):
    """{path: program name} of what the user's running programs use: their working folder, their program, absolute
    paths on their command line and, on Linux, the files they have open. Never asks psutil for open files (in
    StellarHub's own process that call could hang, #40 / #46); never longer than `budget` seconds."""
    out = {}
    try:
        import psutil
    except Exception:
        return out
    deadline = time.monotonic() + budget
    me = _uid()
    linux = os.path.isdir("/proc/self/fd")
    try:
        procs = list(psutil.process_iter(["pid", "name", "uids"]))
    except Exception:
        return out
    for p in procs:
        if time.monotonic() > deadline:
            break
        try:
            uids = p.info.get("uids")
            if me is not None and uids is not None and uids.real != me:
                continue
            name = p.info.get("name") or ""
            for get in (p.cwd, p.exe):
                try:
                    v = get()
                    if v and v.startswith("/"):
                        out.setdefault(v, name)
                except Exception:
                    pass
            try:
                for a in p.cmdline()[1:]:
                    if a.startswith("/") and len(a) > 1:
                        out.setdefault(a, name)
            except Exception:
                pass
            if linux:
                _proc_fds(p.info["pid"], out, name, deadline)
        except Exception:
            continue
    return out


def _users_index(in_use):
    """{folder or file: program} for every path used and each of its parent folders."""
    idx = {}
    for path, name in (in_use or {}).items():
        p = os.path.normpath(path)
        while p and p not in idx:
            idx[p] = name
            up = os.path.dirname(p)
            if up == p:
                break
            p = up
    return idx


def _excluded(path, exclude):
    base = os.path.basename(path)
    for x in exclude or ():
        x = str(x).strip()
        if not x or x.startswith(LOOSE_TOKEN):
            continue
        if os.path.isabs(x):
            x = os.path.normpath(x)
            if path == x or path.startswith(x.rstrip("/" + os.sep) + os.sep):
                return True
        elif base == x:
            return True
    return False


def temp_entries(root, days=TEMP_GRACE_DAYS, exclude=(), in_use=None, cancel=None, skip=(), mine=False):
    """First-level view of a shared cache or temp folder, one row each (the shape of Windows' temp_entries).

    status: "clean", "recent" (changed within the grace period), "in_use", "excluded" (the user said no), "link".
    `in_use` is a dict or a function returning it (asked only after the disk was read). `skip`: first-level names
    left out entirely (another category's, or the system's). mine: only entries the user owns are listed."""
    get_in_use = in_use if callable(in_use) else (lambda: in_use or {})
    skip_loose = any(os.path.normpath(str(x)[len(LOOSE_TOKEN):]) == root for x in exclude or ()
                     if str(x).startswith(LOOSE_TOKEN))
    limit = max(0, float(days)) * 86400
    now = time.time()
    uid = _uid()
    rows, dirs, files_ = [], [], []
    loose = {"name": tr(LOOSE), "path": root, "kind": "files", "size": 0, "files": 0, "kept": 0, "keptSize": 0,
             "newest": 0.0, "status": "clean", "reason": "", "items": []}
    try:
        it = list(os.scandir(root))
    except OSError:
        return rows
    try:
        dev = os.lstat(root).st_dev
    except OSError:
        return rows
    for e in it:
        if cancel and cancel():
            return []
        if any(e.name == s or (s.endswith("*") and e.name.startswith(s[:-1])) for s in skip):
            continue
        try:
            st = e.stat(follow_symlinks=False)
        except OSError:
            continue
        if mine and uid is not None and st.st_uid != uid:
            continue
        if stat.S_ISLNK(st.st_mode):
            rows.append({"name": e.name, "path": e.path, "kind": "link", "size": 0, "files": 0, "newest": st.st_mtime,
                         "status": "link", "reason": tr("Link to another folder: never followed")})
        elif stat.S_ISDIR(st.st_mode):
            if _same_dev(st, dev):
                dirs.append((e, st))
        elif stat.S_ISREG(st.st_mode):
            files_.append((e.path, st))
    sizes = walk([e.path for e, _ in dirs], cancel=cancel, mine=mine)
    if cancel and cancel():
        return []           # a folder cut short reads as old and empty: nothing half-measured may look cleanable
    users = _users_index(get_in_use())
    # psutil gives a process's folders resolved (macOS: /private/var/folders/… for $TMPDIR's /var/folders/…, #68), so
    # each entry is also looked up under the folder's real path
    real = os.path.realpath(root)
    used_by = users.get if real == root else (lambda p: users.get(p) or users.get(os.path.join(real, os.path.basename(p))))
    for (e, st), (files, size, newest, _) in zip(dirs, sizes):
        row = {"name": e.name, "path": e.path, "kind": "dir", "size": size, "files": files,
               "newest": max(newest, st.st_mtime)}
        user = used_by(e.path)
        if _excluded(e.path, exclude):
            row.update(status="excluded", reason=tr("You chose to always keep it"))
        elif user:
            row.update(status="in_use", reason=tr("In use by {name}", name=user), process=user)
        elif now - row["newest"] < limit:
            row.update(status="recent", reason=tr("Used recently"))
        else:
            row.update(status="clean", reason="")
        rows.append(row)
    for path, st in files_:
        loose["newest"] = max(loose["newest"], st.st_mtime)
        if skip_loose or _excluded(path, exclude) or used_by(path) or now - st.st_mtime < limit:
            loose["kept"] += 1
            loose["keptSize"] += st.st_size
            continue
        loose["files"] += 1
        loose["size"] += st.st_size
        loose["items"].append((path, st.st_size))
    if loose["files"] or loose["kept"]:
        if skip_loose:
            loose.update(status="excluded", reason=tr("You chose to keep them"), files=loose["kept"],
                         size=loose["keptSize"], kept=0, keptSize=0)
        elif not loose["files"]:
            loose.update(status="recent", reason=tr("All of them are recent or in use"))
        rows.append(loose)
    rows.sort(key=lambda r: (r["status"] != "clean", -r["size"]))
    return rows


def public_rows(rows, limit=ROWS_SENT):
    return [{k: v for k, v in r.items() if k != "items"} for r in rows[:limit]]


def rows_rest(rows, limit=ROWS_SENT):
    more = [r for r in rows[limit:] if r["status"] == "clean"]
    if not more:
        return None
    return {"size": sum(r["size"] for r in more), "files": sum(r.get("files") or 0 for r in more), "count": len(more)}


# ---------------------------------------------------------------- measuring
def measure(c, days=TEMP_GRACE_DAYS, exclude=(), in_use=None):
    """(bytes, files, rows or None) of one category: temp categories count only what would really go."""
    roots = expand(c)
    if c.get("temp"):
        rows = []
        for d in roots:
            for r in temp_entries(d, days, exclude, in_use, skip=c.get("skipNames") or (), mine=c.get("mine")):
                r["root"] = d
                rows.append(r)
        rows.sort(key=lambda r: (r["status"] != "clean", -r["size"]))
        clean = [r for r in rows if r["status"] == "clean"]
        return sum(r["size"] for r in clean), sum(r["files"] for r in clean), rows
    got = walk(roots, mine=c.get("mine"))
    return sum(g[1] for g in got), sum(g[0] for g in got), None


def scan(cats, days=TEMP_GRACE_DAYS, exclude=(), on_item=None):
    """Measures every category at once (read-only); on_item(item) as each one is done. Items have the shape of
    Windows' cleaner.scan."""
    names = {n for n, _ in processes()}
    order = {k: i for i, k in enumerate(cats)}
    out = []
    iu_ex = ThreadPoolExecutor(max_workers=1)
    iu = iu_ex.submit(in_use_paths) if any(c.get("temp") for c in cats.values()) else None
    in_use = iu.result if iu else {}
    with ThreadPoolExecutor(max_workers=CAT_WORKERS) as ex:
        futs = {ex.submit(measure, c, days, exclude, in_use): k for k, c in cats.items()}
        for fut in as_completed(futs):
            k = futs[fut]
            c = cats[k]
            try:
                size, count, rows = fut.result()
            except Exception:
                size, count, rows = 0, 0, None
            busy = running(c.get("process"), names)
            item = {"id": k, "label": tr(c["label"]), "group": tr(c["group"]), "desc": tr(c["desc"]) if c.get("desc") else "",
                    "size": size, "count": count, "default": bool(c.get("default")) and size > 0, "needs_admin": False,
                    "busy": bool(busy), "process": busy}
            if c.get("refused"):
                item["skipped"] = True
                item["skipReason"] = item["desc"] = tr(c["refused"])
            if rows is not None:
                item["rows"] = public_rows(rows)
                rest = rows_rest(rows)
                if rest:
                    item["rest"] = rest
                kept = [r for r in rows if r["status"] != "clean"]
                item["keptSize"] = sum(r["size"] for r in kept) + sum(r.get("keptSize", 0) for r in rows)
                item["keptCount"] = len(kept)
            out.append(item)
            if on_item:
                on_item(item)
    iu_ex.shutdown(wait=False)
    out.sort(key=lambda i: order[i["id"]])
    return out


# ---------------------------------------------------------------- deleting
class _Counter:
    def __init__(self):
        self.lock = threading.Lock()
        self.total = self.total_bytes = self.deleted = self.freed = self.skipped = 0
        self.current = ""


def _delete(found, counter, cancel=None, label=""):
    """(path, size) pairs deleted with a few threads; a file that can't go is skipped once. Stops at cancel()."""
    if not found:
        return
    n = 1 if len(found) < 200 else DELETE_WORKERS

    def work(chunk):
        for fp, s in chunk:
            if cancel and cancel():
                return
            try:
                if stat.S_ISLNK(os.lstat(fp).st_mode):    # it became a link since it was listed: never through it
                    raise OSError
                os.remove(fp)
                with counter.lock:
                    counter.freed += s
                    counter.deleted += 1
                    counter.current = label or os.path.dirname(fp)
            except OSError:
                with counter.lock:
                    counter.skipped += 1
    with ThreadPoolExecutor(max_workers=n) as ex:
        list(ex.map(work, [found[i::n] for i in range(n)]))


def _report(counter, on_progress, t0, extra=None):
    if not on_progress:
        return
    with counter.lock:
        el = max(0.001, time.monotonic() - t0)
        rate = counter.deleted / el
        left = max(0, counter.total - counter.deleted - counter.skipped)
        d = {"deleted": counter.deleted, "total": counter.total, "freed": counter.freed,
             "totalBytes": counter.total_bytes, "skipped": counter.skipped, "current": counter.current,
             "rate": round(rate), "eta": round(left / rate) if rate > 1 else None}
    if extra:
        d.update(extra)
    on_progress(d)


def clean(cats, ids, days=TEMP_GRACE_DAYS, exclude=(), cancel=None, on_progress=None, in_use=None):
    """Cleans the chosen categories: {"freed", "deleted", "skipped", "cancelled", "per": {id: bytes}, "partial"}.
    Everything is listed again first with the same rules as the scan (nothing is deleted from an old list)."""
    t0 = time.monotonic()
    plans = []
    counter = _Counter()
    if in_use is None and any(cats.get(k, {}).get("temp") for k in ids):
        in_use = in_use_paths()
    for k in ids:
        c = cats.get(k)
        if not c or c.get("refused"):
            continue
        found, tidy = [], []
        roots = expand(c)
        if c.get("temp"):
            for d in roots:
                go = []
                for r in temp_entries(d, days, exclude, in_use, cancel=cancel, skip=c.get("skipNames") or (),
                                      mine=c.get("mine")):
                    if r["status"] != "clean":
                        continue
                    if r["kind"] == "files":
                        found += r["items"]
                    else:
                        go.append(r["path"])
                        tidy.append((r["path"], True))
                for g in walk(go, collect=True, cancel=cancel, mine=c.get("mine")):
                    found += g[3]
        else:
            for g in walk(roots, collect=True, cancel=cancel, mine=c.get("mine")):
                found += g[3]
            tidy += [(d, False) for d in roots]
        counter.total += len(found)
        counter.total_bytes += sum(s for _, s in found)
        plans.append((k, found, tidy))
    per, partial = {}, []
    stop = threading.Event()

    def ticker():
        while not stop.wait(0.2):
            _report(counter, on_progress, t0)
    threading.Thread(target=ticker, daemon=True).start()
    cancelled = False
    try:
        for k, found, tidy in plans:
            if cancel and cancel():
                cancelled = True
                break
            c = cats[k]
            before = counter.freed
            with counter.lock:
                went = counter.deleted + counter.skipped
            _delete(found, counter, cancel, label="" if c.get("temp") else tr(c["label"]))
            for folder, remove_root in tidy:
                remove_empty_dirs(folder, remove_root=remove_root)
            per[k] = counter.freed - before
            with counter.lock:
                cut = counter.deleted + counter.skipped - went < len(found)
            extra = {"id": k, "catFreed": per[k]}
            if cut and cancel and cancel():
                partial.append(k)
                extra["partial"] = True
            _report(counter, on_progress, t0, extra)
        if cancel and cancel():
            cancelled = True
    finally:
        stop.set()
    _report(counter, on_progress, t0)
    return {"freed": counter.freed, "deleted": counter.deleted, "skipped": counter.skipped,
            "cancelled": cancelled, "per": per, "partial": partial}
