"""macOS: the Program Remover's apps (4.3.0). An app is a bundle (.app) in /Applications or ~/Applications; where it
came from decides how it goes:
  - Homebrew cask: `brew uninstall --cask <token>` (Homebrew removes what it installed; the app's data is offered by
    the leftover scan, never zapped without asking);
  - App Store or copied by hand: the bundle goes to the Trash (NSFileManager / Finder: Finder asks for the password
    when the bundle belongs to the system's administrator), so it can be put back from there.
Apple's own apps (com.apple.* without an App Store receipt) and StellarHub itself are protected; an app that is open
is not removed ("quit it first"). Never sudo. Leftovers are looked for by the bundle's exact id in ~/Library (and,
unchecked, by the app's name); posix/uninstall.py decides what may be offered."""
import base64
import glob
import hashlib
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile

from ... import paths as _app_paths
from ...i18n import tr
from ..posix import packages as P
from ..posix import uninstall as U

SELF_IDS = ("com.stellarhub.app", "io.github.estebanarosemena.stellarhub")

# (folder under ~/Library, how the bundle id names things there, group)
#   "dir": <id> exactly   "plist": <id>.plist   "prefix": <id>* (files or folders)   "suffix": *.<id> (group containers)
LIB_RULES = (
    ("Application Support", "dir", "Application Support"),
    ("Caches", "dir", "Caches"),
    ("Preferences", "plist", "Preferences"),
    ("Preferences/ByHost", "prefix", "Preferences"),
    ("Containers", "dir", "Containers"),
    ("Group Containers", "suffix", "Containers"),
    ("Logs", "dir", "Logs"),
    ("Saved Application State", "savedState", "Saved state"),
    ("HTTPStorages", "prefix", "Web data"),
    ("WebKit", "dir", "Web data"),
    ("Cookies", "cookies", "Web data"),
    ("LaunchAgents", "prefix", "Starts at sign-in"),
    ("Application Scripts", "dir", "Containers"),
)
NAME_DIRS = ("Application Support", "Caches", "Logs")


def library():
    return os.path.join(U.home(), "Library")


def allowed_under():
    lib = library()
    return [os.path.join(lib, d) for d, _k, _g in LIB_RULES]


def app_dirs():
    return ["/Applications", os.path.join(U.home(), "Applications")]


def find_apps(dirs=None):
    """The .app bundles in the folders and one level of subfolders (/Applications/Utilities, a vendor's folder)."""
    out = []
    for d in dirs or app_dirs():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            p = os.path.join(d, n)
            if n.endswith(".app"):
                out.append(p)
            elif os.path.isdir(p) and not os.path.islink(p):
                try:
                    out += [os.path.join(p, m) for m in sorted(os.listdir(p)) if m.endswith(".app")]
                except OSError:
                    pass
    return out


def read_app(path):
    """{bid, name, version, icon_file} from the bundle's Info.plist, or None."""
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as fh:
            info = plistlib.load(fh)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(info, dict):
        return None
    bid = info.get("CFBundleIdentifier")
    name = info.get("CFBundleDisplayName") or info.get("CFBundleName") or os.path.basename(path)[:-4]
    return {"bid": bid if isinstance(bid, str) else "", "name": str(name),
            "version": str(info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or ""),
            "icon_file": str(info.get("CFBundleIconFile") or info.get("CFBundleIconName") or "")}


def parse_casks(text):
    """{app bundle file name (Foo.app): cask token} from `brew info --json=v2 --installed --cask`."""
    try:
        d = json.loads(text or "")
    except ValueError:
        return {}
    out = {}
    for c in d.get("casks") or []:
        tok = c.get("token")
        for a in c.get("artifacts") or []:
            if isinstance(a, dict):
                for x in a.get("app") or []:
                    if isinstance(x, str) and tok:
                        out[os.path.basename(x)] = tok
                    elif isinstance(x, dict) and x.get("target") and tok:
                        out[os.path.basename(x["target"])] = tok
    return out


def casks():
    brew = P.which("brew")
    if not brew:
        return {}
    code, out, _e = P.run([brew, "info", "--json=v2", "--installed", "--cask"], timeout=60)
    return parse_casks(out) if code == 0 else {}


def _date(path):
    try:
        st = os.stat(path)
        return getattr(st, "st_birthtime", None) or st.st_mtime
    except OSError:
        return None


def program(path, info, cask=None):
    """One app in the engine's shape (engine/remover_posix.py adds the page's fields)."""
    bid = info["bid"]
    store = os.path.isdir(os.path.join(path, "Contents", "_MASReceipt"))
    protected = ""
    if bid.startswith("com.apple.") and not store:
        protected = tr("Part of macOS")
    elif bid in SELF_IDS or os.path.realpath(sys.executable).startswith(os.path.realpath(path) + os.sep):
        protected = tr("This is StellarHub")
    source = "cask" if cask else "appstore" if store else "app"
    return {"id": "app|" + path, "name": info["name"], "version": info["version"], "publisher": _publisher(bid),
            "location": path, "date": _date(path), "source": source, "cask": cask or "", "bid": bid,
            "protected": protected, "icon_file": info["icon_file"]}


def _publisher(bid):
    """The vendor part of a bundle id (com.spotify.client → spotify), as a hint; "" when there isn't one."""
    parts = (bid or "").split(".")
    return parts[1] if len(parts) >= 3 and parts[0] in ("com", "org", "net", "io", "app", "dev", "us", "de", "co") else ""


def programs():
    cs = casks()
    out = []
    for path in find_apps():
        info = read_app(path)
        if info:
            out.append(program(path, info, cs.get(os.path.basename(path))))
    return out


def running(prog):
    """The name of the running process that comes from the app's bundle, or None."""
    try:
        import psutil
    except Exception:  # noqa: BLE001
        return None
    root = os.path.realpath(prog["location"]) + os.sep
    for p in psutil.process_iter(["name", "exe"]):
        try:
            exe = p.info.get("exe") or ""
            if exe and os.path.realpath(exe).startswith(root):
                return p.info.get("name") or prog["name"]
        except Exception:  # noqa: BLE001
            continue
    return None


# ------------------------------------------------------------------------------------------- leftovers
def candidates(bid, name, lib, others=()):
    """[(path, conf, group, reason)] of what the app may have left in `lib` (~/Library). Matches by the bundle id
    exactly; by the app's name only in NAME_DIRS and only when no other installed app is named alike."""
    out, seen = [], set()

    def add(p, conf, group, reason):
        if p not in seen and os.path.lexists(p):
            seen.add(p)
            out.append((p, conf, group, reason))
    if bid and not U.generic(bid):
        why = tr("Named after the app's id")
        for sub, how, group in LIB_RULES:
            d = os.path.join(lib, sub)
            if how == "dir":
                add(os.path.join(d, bid), "high", group, why)
            elif how == "plist":
                add(os.path.join(d, bid + ".plist"), "high", group, why)
            elif how == "savedState":
                add(os.path.join(d, bid + ".savedState"), "high", group, why)
            elif how == "cookies":
                add(os.path.join(d, bid + ".binarycookies"), "high", group, why)
            elif how in ("prefix", "suffix"):
                try:
                    names = os.listdir(d)
                except OSError:
                    names = []
                for n in names:
                    if how == "prefix" and (n == bid or n.startswith(bid + ".")) or how == "suffix" and n.endswith("." + bid):
                        add(os.path.join(d, n), "high", group, why)
    others_n = {U.norm_name(o) for o in others}
    if name and not U.generic(name) and U.norm_name(name) not in others_n:
        for sub in NAME_DIRS:
            add(os.path.join(lib, sub, name), "low", sub, tr("Named like the app"))
    return out


def leftovers(prog, installed=()):
    """[item] (posix/uninstall.item) of the app's leftovers. `installed`: the other apps, which keep theirs."""
    others = [p["name"] for p in installed if p["id"] != prog["id"]]
    others_bid = {p.get("bid") for p in installed if p["id"] != prog["id"]}
    lib, allowed = library(), allowed_under()
    out = []
    for path, conf, group, reason in candidates(prog.get("bid"), prog["name"], lib, others):
        base = os.path.basename(path)
        if any(b and (base == b or base.startswith(b + ".")) and len(b) > len(prog.get("bid") or "") for b in others_bid):
            continue        # com.vendor.app.helper's own things, when com.vendor.app.helper is installed too
        ok, why = U.offerable(path, allowed)
        if ok:
            out.append(U.item(path, conf, reason, group))
    for d in ("/Library/Application Support", "/Library/Caches", "/Library/Preferences", "/Library/LaunchAgents",
              "/Library/LaunchDaemons"):
        bid = prog.get("bid")
        if not bid:
            break
        for p in glob.glob(os.path.join(d, glob.escape(bid) + "*")):
            out.append({"path": p, "kind": "folder" if os.path.isdir(p) else "file", "size": 0, "files": 0,
                        "conf": "high", "reason": tr("Named after the app's id"), "group": "System",
                        "blocked": tr("Needs your password")})
    return out


# ------------------------------------------------------------------------------------------- uninstall
def uninstall(job, prog, on_line=None, trash=None):
    """(state "done" | "fail" | "cancel", message, extra)."""
    if prog.get("protected"):
        return "fail", prog["protected"], {}
    who = running(prog)
    if who:
        return "fail", tr("{name} is open. Quit it first.", name=who), {"running": who}
    if prog.get("cask") and valid_cask(prog["cask"]):
        brew = P.which("brew")
        if brew:
            code, out = P.stream([brew, "uninstall", "--cask", prog["cask"]], job, on_line, timeout=1800)
            if code == 0:
                return "done", None, {"how": "brew"}
            if code is None and getattr(job, "cancelled", False):
                return "cancel", None, {}
            if not os.path.exists(prog["location"]):
                return "done", None, {"how": "brew"}
            return "fail", P.last_line(out) or tr("Failed"), {}
    if trash is None:
        from . import fs as _fs
        trash = _fs.trash
    if trash(prog["location"]):
        return "done", None, {"how": "trash"}
    return "fail", tr("macOS didn't let StellarHub move it to the Trash."), {}


# ------------------------------------------------------------------------------------------- icons
def icon(prog, size=64):
    """A PNG data URI of the app's icon (sips converts its .icns; cached by path and date), or None."""
    path = prog["location"]
    f = prog.get("icon_file") or ""
    res = os.path.join(path, "Contents", "Resources")
    cand = [os.path.join(res, f if f.endswith(".icns") else f + ".icns")] if f else []
    cand += glob.glob(os.path.join(glob.escape(res), "*.icns"))[:1]
    src = next((c for c in cand if os.path.isfile(c)), None)
    if not src:
        return None
    try:
        key = hashlib.sha1(f"{src}|{os.path.getmtime(src)}|{size}".encode()).hexdigest()[:20]
    except OSError:
        return None
    cache = os.path.join(_app_paths.data_dir(), "remover", "icons")
    png = os.path.join(cache, key + ".png")
    if not os.path.isfile(png):
        os.makedirs(cache, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".png", dir=cache)
        os.close(fd)
        try:
            r = subprocess.run(["/usr/bin/sips", "-s", "format", "png", "-Z", str(size), src, "--out", tmp],
                               capture_output=True, timeout=20, stdin=subprocess.DEVNULL)
            if r.returncode != 0 or not os.path.getsize(tmp):
                return None
            os.replace(tmp, png)
        except (OSError, subprocess.SubprocessError):
            return None
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    with open(png, "rb") as fh:
        return "data:image/png;base64," + base64.b64encode(fh.read()).decode("ascii")


_SAFE_TOKEN = re.compile(r"\A[a-z0-9][a-z0-9@._+-]*\Z")


def valid_cask(tok):
    return bool(tok and _SAFE_TOKEN.match(tok))
