"""What starts with you on macOS (4.3.0): Super Optimizer > Startup.

- ~/Library/LaunchAgents: the user's own launch agents (apps put them there to start at sign-in). Turned off and on
  the way launchd keeps it, reversibly: `launchctl disable gui/<uid>/<label>` (stays off at the next sign-in) and
  `bootout` (stops it now); back on: `enable` and `bootstrap`. The .plist itself is never edited or deleted.
- /Library/LaunchAgents and /Library/LaunchDaemons: the ones for every user, from installed apps. Listed, but changing
  them needs the administrator password, which StellarHub doesn't handle: their app's own settings do it.
- Apple's own (com.apple.*) are not listed. Login Items (System Settings > General > Login Items) can't be read
  without the Automation permission; Startup has a button that opens that page.
Rows have the shape of Windows' optimizer.startup_list items."""
import os
import plistlib
import re
import subprocess

from ...i18n import tr

LOGIN_ITEMS = "x-apple.systempreferences:com.apple.LoginItems-Settings.extension"
_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")


def _launchctl(*args, timeout=15):
    try:
        r = subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, "", str(e)


def parse_disabled(text):
    """{label: True if disabled} from `launchctl print-disabled gui/<uid>` ("label" => disabled / true / enabled)."""
    out = {}
    for m in re.finditer(r'"([^"]+)"\s*=>\s*(\w+)', text or ""):
        out[m.group(1)] = m.group(2).lower() in ("disabled", "true")
    return out


def _app_name(path):
    """"Foo" for a program inside /Applications/Foo.app/..., else the program's file name."""
    m = re.search(r"/([^/]+)\.app/", path or "")
    return m.group(1) if m else os.path.basename(path or "")


def read_plist(path):
    """{label, program, runs} of one launch agent, None when it isn't readable or has no usable label."""
    try:
        with open(path, "rb") as fh:
            d = plistlib.load(fh)
    except Exception:
        return None
    if not isinstance(d, dict):
        return None
    label = str(d.get("Label") or "")
    if not _LABEL.match(label):
        return None
    args = d.get("ProgramArguments") if isinstance(d.get("ProgramArguments"), list) else []
    prog = str(d.get("Program") or (args[0] if args else ""))
    return {"label": label, "program": prog, "args": [str(a) for a in args],
            "atLoad": bool(d.get("RunAtLoad")) or bool(d.get("KeepAlive")), "off": bool(d.get("Disabled"))}


def _folders():
    home = os.path.expanduser("~")
    return [(os.path.join(home, "Library", "LaunchAgents"), "user"),
            ("/Library/LaunchAgents", "all"), ("/Library/LaunchDaemons", "system")]


def list_items(job=None):
    uid = os.getuid()
    _, out, _ = _launchctl("print-disabled", f"gui/{uid}")
    disabled = parse_disabled(out)
    items = []
    for folder, scope in _folders():
        try:
            names = sorted(n for n in os.listdir(folder) if n.endswith(".plist"))
        except OSError:
            continue
        for n in names:
            path = os.path.join(folder, n)
            p = read_plist(path)
            if not p or p["label"].startswith("com.apple."):
                continue
            on = not disabled.get(p["label"], p["off"])
            name = _app_name(p["program"]) or p["label"]
            it = {"id": f"launchd|{scope}|{p['label']}", "name": name, "pub": p["label"], "on": on,
                  "impact": "none" if not on else "unmeasured", "origin": "launchd",
                  "path": path, "target": p["program"], "hklm": False, "missing": bool(p["program"]) and not os.path.exists(p["program"]),
                  "children": [], "count": 0, "isrc": "", "icon": None}
            it["ids"] = [it["id"]]
            it["onIds"] = [it["id"]] if on else []
            if scope != "user":
                it["locked"] = True
                it["lockText"] = tr("Starts for every user of this Mac: changing it needs the administrator password. Use the app's own settings.")
            elif not p["atLoad"]:
                it["note"] = tr("Starts only when something asks for it, not at every sign-in.")
            items.append(it)
    return {"items": items, "measured": False}


def _plist_of(label):
    for folder, scope in _folders():
        if scope != "user":
            continue
        try:
            for n in os.listdir(folder):
                if n.endswith(".plist"):
                    p = read_plist(os.path.join(folder, n))
                    if p and p["label"] == label:
                        return os.path.join(folder, n)
        except OSError:
            pass
    return None


def set_enabled(ids, enabled):
    """Turns the user's own launch agents on or off (reversible). The ones for every user are refused before anything
    changes. {"ok", "changed"} or {"ok": False, "error"}."""
    labels = []
    for i in ids:
        parts = str(i).split("|", 2)
        if len(parts) != 3 or parts[0] != "launchd" or not _LABEL.match(parts[2]):
            return {"ok": False, "error": tr("This item can't be changed from here.")}
        if parts[1] != "user":
            return {"ok": False, "error": tr("Starts for every user of this Mac: changing it needs the administrator password. Use the app's own settings.")}
        labels.append((i, parts[2]))
    uid = os.getuid()
    done = []
    for i, label in labels:
        code, _, err = _launchctl("enable" if enabled else "disable", f"gui/{uid}/{label}")
        if code != 0:
            return {"ok": False, "error": err.strip() or tr("Couldn't change it."), "changed": done}
        plist = _plist_of(label)
        # turning it off doesn't stop it now (as on Windows and Linux): it no longer starts at the next sign-in.
        # Turned back on, it is loaded again (already loaded: an error that changes nothing)
        if enabled and plist:
            _launchctl("bootstrap", f"gui/{uid}", plist)
        done.append(i)
    return {"ok": True, "changed": done}


def settings_page():
    """Opens System Settings > General > Login Items (the apps macOS opens at sign-in)."""
    try:
        subprocess.Popen(["/usr/bin/open", LOGIN_ITEMS], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False
