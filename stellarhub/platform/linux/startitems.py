"""What starts with you on Linux (4.3.0): Super Optimizer > Startup. Nothing here needs the administrator password.

- Autostart (the freedesktop.org Desktop Application Autostart spec): .desktop files in ~/.config/autostart and in
  /etc/xdg/autostart (every user's); a file of the user's with the same name overrides the system's. Turned off with
  Hidden=true, as the spec says: in the user's own file, or, for a system entry, in a copy of it in the user's folder
  (marked X-StellarHub-Override=true, so turning it back on removes the copy and the system's file is never touched).
- The user's systemd services (systemctl --user enable / disable, without --now: a running service is not stopped,
  as turning off a Windows startup app doesn't close it). Listed: the enabled ones, and the ones StellarHub turned off
  (kept in a small state file), so they can be turned back on.
- Entries that are part of the desktop itself (audio, the keyring, input methods, accessibility, the desktop's own
  services) are listed as locked.
Rows have the shape of Windows' optimizer.startup_list items."""
import configparser
import json
import os
import re
import shutil
import subprocess

from ...i18n import tr

_UNIT = re.compile(r"^[A-Za-z0-9@:._\\-]{1,200}\.service$")
_DESKTOP = re.compile(r"^[A-Za-z0-9@+._-]{1,200}\.desktop$")
# the desktop's own pieces: turning them off breaks sound, sign-in, the keyring, typing or accessibility
_CORE = re.compile(r"^(pipewire|wireplumber|pulseaudio|dbus|xdg-|gvfs|at-spi|gnome-|org\.gnome\.|org\.kde\.|plasma|kde|"
                   r"kwallet|evolution|tracker|localsearch|gpg-agent|ssh-agent|p11-kit|systemd-|snapd|obex|filter-chain|"
                   r"speech-dispatcher|ibus|fcitx|polkit|geoclue|xfce|xfsettingsd|lxqt|lxsession|cinnamon|mate-|budgie|"
                   r"nm-applet|blueman|orca|user-dirs|spice-vdagent|vboxclient|xapp|update-notifier|gsd-|"
                   r"print-applet|im-launch|xdg-user-dirs)", re.I)
MARK = "X-StellarHub-Override"


def _xdg(var, default):
    v = os.environ.get(var) or ""
    return v if os.path.isabs(v) else os.path.join(os.path.expanduser("~"), default)


def user_dir():
    return os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "autostart")


def system_dirs():
    dirs = [d for d in (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if os.path.isabs(d)]
    return [os.path.join(d, "autostart") for d in dirs]


def _state_file():
    return os.path.join(_xdg("XDG_STATE_HOME", ".local/state"), "stellarhub", "startitems.json")


def _state():
    try:
        with open(_state_file(), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(d):
    p = _state_file()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
        os.replace(tmp, p)
    except OSError:
        pass


def read_desktop(path):
    """The [Desktop Entry] keys of a .desktop file ({} when unreadable)."""
    cp = configparser.RawConfigParser(strict=False, interpolation=None)
    cp.optionxform = str
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            cp.read_file(fh)
        return dict(cp["Desktop Entry"]) if cp.has_section("Desktop Entry") else {}
    except (OSError, configparser.Error):
        return {}


def _false(v):
    return str(v or "").strip().lower() in ("false", "0", "no")


def _true(v):
    return str(v or "").strip().lower() in ("true", "1", "yes")


def _for_this_desktop(d):
    cur = {x.lower() for x in (os.environ.get("XDG_CURRENT_DESKTOP") or "").split(":") if x}
    only = {x.lower() for x in (d.get("OnlyShowIn") or "").split(";") if x}
    nots = {x.lower() for x in (d.get("NotShowIn") or "").split(";") if x}
    if only and cur and not (only & cur):
        return False
    return not (nots and cur & nots)


def _core_entry(name, e):
    """An autostart entry that is part of the desktop (by its file name, or a system entry by its program)."""
    return bool(_CORE.match(name) or (e["system"] and _CORE.match(_program(e["d"]).rsplit("/", 1)[-1])))


def _program(d):
    parts = (d.get("Exec") or "").split()
    return parts[0] if parts else ""


def autostart_entries():
    """{file name: {"d": the effective entry, "path", "system": the system file or None, "override": ours}}."""
    out = {}
    for folder in reversed(system_dirs()):
        try:
            for n in os.listdir(folder):
                if _DESKTOP.match(n):
                    p = os.path.join(folder, n)
                    out[n] = {"d": read_desktop(p), "path": p, "system": p, "override": False}
        except OSError:
            pass
    u = user_dir()
    try:
        for n in os.listdir(u):
            if _DESKTOP.match(n):
                p = os.path.join(u, n)
                d = read_desktop(p)
                sysp = out.get(n, {}).get("system")
                out[n] = {"d": d, "path": p, "system": sysp, "override": _true(d.get(MARK))}
    except OSError:
        pass
    return out


def _units():
    """{unit: state} of the user's systemd services (enabled / disabled / ...); {} without systemd."""
    try:
        r = subprocess.run(["systemctl", "--user", "list-unit-files", "--type=service", "--no-legend", "--no-pager"],
                           capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    out = {}
    for line in r.stdout.splitlines():
        f = line.split()
        if len(f) >= 2 and _UNIT.match(f[0]):
            out[f[0]] = f[1]
    return out


def list_items(job=None):
    items = []
    for n, e in sorted(autostart_entries().items()):
        d = e["d"]
        if not d or not _for_this_desktop(d):
            continue
        on = not _true(d.get("Hidden")) and not _false(d.get("X-GNOME-Autostart-enabled"))
        prog = _program(d)
        it = {"id": f"xdg|{n}", "name": d.get("Name") or n[:-8], "pub": d.get("Comment") or "", "on": on,
              "impact": "none" if not on else "unmeasured", "origin": "autostart", "path": e["path"],
              "target": prog, "hklm": False, "missing": False, "children": [], "count": 0, "isrc": "", "icon": None}
        if prog and "/" not in prog:
            it["missing"] = shutil.which(prog) is None
        elif prog:
            it["missing"] = not os.path.exists(prog)
        if _core_entry(n, e):
            it["locked"] = True
            it["lockText"] = tr("Part of your desktop: turning it off could break sound, sign-in or typing.")
        items.append(it)
    mine = _state().get("units") or []
    for unit, st in sorted(_units().items()):
        if st not in ("enabled", "disabled") or (st == "disabled" and unit not in mine):
            continue
        on = st == "enabled"
        it = {"id": f"unit|{unit}", "name": unit[:-8], "pub": "", "on": on, "impact": "none" if not on else "unmeasured",
              "origin": "unit", "path": f"systemctl --user {unit}", "target": "", "hklm": False, "missing": False,
              "children": [], "count": 0, "isrc": "", "icon": None,
              "note": tr("A service of your account: it starts by itself when you sign in.")}
        if _CORE.match(unit):
            it["locked"] = True
            it["lockText"] = tr("Part of your desktop: turning it off could break sound, sign-in or typing.")
        items.append(it)
    for it in items:
        it["ids"] = [it["id"]]
        it["onIds"] = [it["id"]] if it["on"] else []
    return {"items": items, "measured": False}


def _write_desktop(path, d):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("[Desktop Entry]\n")
        for k, v in d.items():
            fh.write(f"{k}={v}\n")
    os.replace(tmp, path)


def _set_autostart(name, enabled):
    e = autostart_entries().get(name)
    if not e or _core_entry(name, e):
        raise ValueError(tr("This item can't be changed from here."))
    u = os.path.join(user_dir(), name)
    if enabled:
        if e["override"] and e["system"]:
            os.remove(u)                         # our copy goes: the system's entry is back as it was
            return
        d = dict(e["d"])
        d.pop("Hidden", None)
        if _false(d.get("X-GNOME-Autostart-enabled")):
            d["X-GNOME-Autostart-enabled"] = "true"
        _write_desktop(u, d)
        return
    d = dict(e["d"])
    d["Hidden"] = "true"
    if e["path"] != u:                           # a system entry: a copy of the user's, marked ours
        d[MARK] = "true"
    os.makedirs(user_dir(), exist_ok=True)
    _write_desktop(u, d)


def _set_unit(unit, enabled):
    r = subprocess.run(["systemctl", "--user", "enable" if enabled else "disable", unit], capture_output=True,
                       text=True, timeout=30, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or tr("Couldn't change it."))
    st = _state()
    mine = set(st.get("units") or [])
    if enabled:
        mine.discard(unit)
    else:
        mine.add(unit)
    st["units"] = sorted(mine)
    _save_state(st)


def set_enabled(ids, enabled):
    """Turns autostart entries and the user's services on or off (reversible). Every id is checked before anything
    changes. {"ok", "changed"} or {"ok": False, "error", "changed"}."""
    todo = []
    for i in ids:
        kind, _, name = str(i).partition("|")
        if kind == "xdg" and _DESKTOP.match(name) and not _CORE.match(name):
            todo.append((i, _set_autostart, name))
        elif kind == "unit" and _UNIT.match(name) and not _CORE.match(name):
            todo.append((i, _set_unit, name))
        else:
            return {"ok": False, "error": tr("This item can't be changed from here."), "changed": []}
    done = []
    for i, fn, name in todo:
        try:
            fn(name, bool(enabled))
        except Exception as ex:
            return {"ok": False, "error": str(ex), "changed": done}
        done.append(i)
    return {"ok": True, "changed": done}


def settings_page():
    """Opens the user's autostart folder in the file manager (desktops show it in their own settings too)."""
    d = user_dir()
    try:
        os.makedirs(d, exist_ok=True)
        subprocess.Popen(["xdg-open", d], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False
