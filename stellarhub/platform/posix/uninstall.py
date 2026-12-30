"""macOS and Linux (shared): the Program Remover's rules for leftovers and its quarantine (4.3.0). The two systems'
uninstall modules (platform/macos/uninstall.py, platform/linux/uninstall.py) list the apps and say where each one
keeps its things; this file decides what may be offered, measures it and keeps it restorable.

Leftovers (what an app leaves in the user's folder after it is gone):
- Only inside the user's home, in the folders an app keeps its things in (ALLOWED_UNDER); never the folder itself,
  never a mount point, never through a link (a link found is removed as a link, never followed).
- "high": named by the app's exact id (bundle id, Flatpak / Snap id): checked by default. "low": named like the
  app: listed, unchecked. A name shared by other apps (GENERIC) or by another installed app is never offered.
- Anything outside the home (/Library, /etc, /var) is listed as blocked: it needs the password (round 6).

Quarantine: the chosen leftovers are moved to <data>/remover/quarantine/<session>/ with a manifest, and can be put
back exactly where they were (never over something that is there now). Imports nothing POSIX-only at module level:
the tests run it on Windows too."""
import json
import os
import shutil
import stat
import threading
import time
import uuid

from ... import paths as _app_paths
from . import clean as _clean

GENERIC = {"apple", "google", "microsoft", "mozilla", "adobe", "jetbrains", "oracle", "java", "python", "node",
           "npm", "electron", "chromium", "default", "data", "cache", "caches", "config", "logs", "log", "temp", "tmp",
           "app", "apps", "application", "applications", "share", "local", "state", "user", "users", "common", "shared",
           "updater", "update", "updates", "crashpad", "crashreporter", "sentry", "helper", "helpers", "plugins",
           "extensions", "fonts", "icons", "themes", "autostart", "systemd", "dconf", "gtk-3.0", "gtk-4.0", "pulse",
           "keyrings", "flatpak", "snap", "trash", "recently-used.xbel", "mime", "desktop-directories", "menus",
           "kde", "gnome", "kdeconnect", "org.gnome", "com.apple", "steam", "wine", "fontconfig", "mesa_shader_cache",
           "nvidia", "pip", "yarn", "go", "cargo", "rustup", "gradle", "maven", "m2", "vscode", "code"}
MIN_NAME = 4
_LOCK = threading.Lock()


def home():
    return os.path.realpath(os.path.expanduser("~"))


def norm_name(s):
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def generic(name):
    """A folder name many apps share, or too short to say whose it is."""
    n = (name or "").strip().lower()
    return n in GENERIC or len(norm_name(n)) < MIN_NAME


def inside(path, root):
    path, root = os.path.normpath(path), os.path.normpath(root)
    return path != root and path.startswith(root.rstrip(os.sep) + os.sep)


def offerable(path, allowed_under, hm=None):
    """(ok, reason): may `path` be offered as a leftover? reason "outside" (needs the password: not the user's),
    "root" (one of the folders apps keep things in, itself), "mount", "missing"."""
    hm = hm or home()
    p = os.path.normpath(path)
    if any(p == os.path.normpath(a) for a in allowed_under) or p == hm:
        return False, "root"
    if not inside(p, hm):
        return False, "outside"
    if not any(inside(p, a) for a in allowed_under):
        return False, "outside"
    try:
        os.lstat(p)
    except OSError:
        return False, "missing"
    if os.path.ismount(p):
        return False, "mount"
    return True, ""


def measure(path):
    """(kind, size, files): "link" (0), "file", "folder" (its contents, links never followed, one file system)."""
    try:
        st = os.lstat(path)
    except OSError:
        return "missing", 0, 0
    if stat.S_ISLNK(st.st_mode):
        return "link", 0, 0
    if stat.S_ISDIR(st.st_mode):
        files, size, _newest, _ = _clean.walk([path])[0]
        return "folder", size, files
    return "file", st.st_size, 1


def item(path, conf, reason, group, blocked=None):
    """One leftover in the engine's shape (engine/remover_posix.py turns it into the page's row)."""
    kind, size, files = measure(path)
    return {"path": path, "kind": kind, "size": size, "files": files, "conf": conf, "reason": reason,
            "group": group, "blocked": blocked}


# ============================================================================================ quarantine
def q_root():
    return os.path.join(_app_paths.data_dir(), "remover", "quarantine")


def _manifest(sid):
    return os.path.join(q_root(), sid, "manifest.json")


def _read_manifest(sid):
    try:
        with open(_manifest(sid), encoding="utf-8") as fh:
            m = json.load(fh)
        return m if isinstance(m, dict) else None
    except (OSError, ValueError):
        return None


def _write_manifest(sid, m):
    p = _manifest(sid)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(m, fh, ensure_ascii=False)
    os.replace(tmp, p)


def _gone(path):
    try:
        os.lstat(path)
        return False
    except OSError:
        return True


def _remove_now(path):
    st = os.lstat(path)
    if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def put_away(program, items, mode="quarantine", trash=None, progress=None):
    """Move each item {path, size, ...} out of its place: to a quarantine session (mode "quarantine"), to the system's
    bin (mode "recycle", trash(path) -> bool) or delete it (mode "delete"). {ok, failed: [{path, error}], freed,
    session (or None)}. An item already gone counts as done."""
    ok, failed, freed = [], [], 0
    sid = None
    entries = []
    if mode == "quarantine" and items:
        sid = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        os.makedirs(os.path.join(q_root(), sid, "files"), exist_ok=True)
    n = len(items)
    for i, it in enumerate(items):
        path = it["path"]
        if progress:
            progress(i / max(1, n), os.path.basename(path))
        if _gone(path):
            ok.append(path)
            continue
        try:
            if mode == "quarantine":
                dest = os.path.join(q_root(), sid, "files", str(i))
                shutil.move(path, dest)
                entries.append({"n": str(i), "path": path, "size": it.get("size") or 0, "kind": it.get("kind") or ""})
            elif mode == "recycle":
                if not (trash and trash(path)):
                    raise OSError("the bin didn't take it")
            else:
                _remove_now(path)
            ok.append(path)
            freed += it.get("size") or 0
        except Exception as e:  # noqa: BLE001
            failed.append({"path": path, "error": str(e)[:200]})
    if sid:
        if entries:
            _write_manifest(sid, {"id": sid, "program": program, "t": time.time(), "items": entries})
        else:
            shutil.rmtree(os.path.join(q_root(), sid), ignore_errors=True)
            sid = None
    return {"ok": ok, "failed": failed, "freed": freed, "session": sid}


def q_sessions():
    """[{id, program, t, size, count, items: [{n, path, size, kind}]}], newest first."""
    out = []
    try:
        names = os.listdir(q_root())
    except OSError:
        return out
    for sid in names:
        m = _read_manifest(sid)
        if not m or not m.get("items"):
            continue
        items = m["items"]
        out.append({"id": sid, "program": m.get("program") or "?", "t": m.get("t") or 0,
                    "size": sum(x.get("size") or 0 for x in items), "count": len(items), "items": items})
    out.sort(key=lambda s: -s["t"])
    return out


def _valid_sid(sid):
    return isinstance(sid, str) and sid and os.sep not in sid and "/" not in sid and sid not in (".", "..")


def q_restore(sid, only=None):
    """Put a session's items back (all, or the paths in `only`). {restored: [path], failed: [{path, error}]}; an
    item whose place is taken now stays in the quarantine ("exists")."""
    if not _valid_sid(sid):
        raise ValueError("bad session")
    with _LOCK:
        m = _read_manifest(sid)
        if not m:
            raise KeyError(sid)
        want = None if only is None else set(only)
        restored, failed, keep = [], [], []
        for e in m.get("items") or []:
            if want is not None and e["path"] not in want:
                keep.append(e)
                continue
            src = os.path.join(q_root(), sid, "files", e["n"])
            if not _gone(e["path"]):
                failed.append({"path": e["path"], "error": "exists"})
                keep.append(e)
                continue
            try:
                os.makedirs(os.path.dirname(e["path"]), exist_ok=True)
                shutil.move(src, e["path"])
                restored.append(e["path"])
            except Exception as ex:  # noqa: BLE001
                failed.append({"path": e["path"], "error": str(ex)[:200]})
                keep.append(e)
        if keep:
            m["items"] = keep
            _write_manifest(sid, m)
        else:
            shutil.rmtree(os.path.join(q_root(), sid), ignore_errors=True)
    return {"restored": restored, "failed": failed}


def q_delete(sid):
    if not _valid_sid(sid):
        raise ValueError("bad session")
    d = os.path.join(q_root(), sid)
    if not os.path.isdir(d):
        return False
    shutil.rmtree(d, ignore_errors=True)
    return not os.path.exists(d)


def q_empty():
    n = 0
    for s in q_sessions():
        n += bool(q_delete(s["id"]))
    return n


def q_purge(days):
    """Delete the sessions older than `days` days (0: never). The number deleted."""
    if not days or days <= 0:
        return 0
    limit = time.time() - days * 86400
    return sum(bool(q_delete(s["id"])) for s in q_sessions() if s["t"] < limit)


def q_stats():
    ss = q_sessions()
    return {"sessions": len(ss), "size": sum(s["size"] for s in ss), "count": sum(s["count"] for s in ss)}
