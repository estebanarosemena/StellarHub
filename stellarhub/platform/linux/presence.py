"""Scheduled Tasks (Autopilot) on Linux (4.3.0): what a routine can see and do here, without a password. Each reader
depends on the desktop, so each says "unknown" (None) where this one doesn't tell, and unavailable() lists it.

- Idle time: GNOME's IdleMonitor over D-Bus (gdbus), else xprintidle on an X11 session.
- Screen locked: logind's LockedHint for this session (busctl; GNOME, KDE and most lock screens set it).
- Power saver: power-profiles-daemon's active profile (powerprofilesctl get == "power-saver").
- Full screen: the active window's _NET_WM_STATE on X11 (xprop); Wayland has no standard way.
- A call in progress: an app recording from a microphone (pactl, PulseAudio / PipeWire) or a camera (/dev/video*)
  that one of the user's own programs has open.
- Wi-Fi name and metered connection: NetworkManager (nmcli), else iwgetid for the name.
- Sleep now: systemctl suspend (logind lets the user at the screen do it)."""
import os
import posixpath
import re

from ..posix import presence as _p
from ..posix import packages as P

closable, run_command, me = _p.closable, _p.run_command, _p.me
_m = _p.msg   # the reasons are shown through tc('autopilot', ...) (engine/autopilot.py _caps)

APP_PROCS = {
    "steam": ["steam"], "epic games": ["heroic", "legendary"], "brave": ["brave", "brave-browser"],
    "discord": ["discord", "vesktop"], "obs studio": ["obs"], "spotify": ["spotify"], "zoom": ["zoom"],
    "slack": ["slack"], "chrome": ["chrome", "google-chrome"], "firefox": ["firefox", "firefox-bin"],
}


def _wayland():
    return os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))


def _x11():
    return bool(os.environ.get("DISPLAY")) and not _wayland()


# ------------------------------------------------------------------------------------------------ idle
def parse_gdbus_uint(text):
    """The number in gdbus' answer "(uint64 1234,)", or None."""
    m = re.search(r"\(u?int\d*\s+(\d+),?\)", text or "")
    return int(m.group(1)) if m else None


def idle_seconds():
    if _p.has("gdbus"):
        out = _p.ask(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path",
                      "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"], 3)
        ms = parse_gdbus_uint(out)
        if ms is not None:
            return ms / 1000.0
    if _x11() and _p.has("xprintidle"):
        out = _p.ask(["xprintidle"], 3)
        if out and out.strip().isdigit():
            return int(out.strip()) / 1000.0
    return None


# ---------------------------------------------------------------------------------------------- locked
def parse_busctl_bool(text):
    """busctl get-property's "b true" / "b false", or None."""
    m = re.match(r"\s*b\s+(true|false)", text or "")
    return (m.group(1) == "true") if m else None


def locked():
    if not _p.has("busctl"):
        return None
    out = _p.ask(["busctl", "get-property", "org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                  "org.freedesktop.login1.Session", "LockedHint"], 3)
    return parse_busctl_bool(out)


def battery_saver():
    out = _p.ask(["powerprofilesctl", "get"], 3) if _p.has("powerprofilesctl") else None
    return (out or "").strip() == "power-saver"


# ------------------------------------------------------------------------------------------- full screen
def parse_active_window(text):
    m = re.search(r"window id # (0x[0-9a-fA-F]+)", text or "")
    return m.group(1) if m and int(m.group(1), 16) else None


def fullscreen():
    """2 when the window in front fills the screen (X11), else 0."""
    if not (_x11() and _p.has("xprop")):
        return 0
    win = parse_active_window(_p.ask(["xprop", "-root", "_NET_ACTIVE_WINDOW"], 3))
    if not win:
        return 0
    return 2 if "_NET_WM_STATE_FULLSCREEN" in (_p.ask(["xprop", "-id", win, "_NET_WM_STATE"], 3) or "") else 0


# ---------------------------------------------------------------------------------------------- in a call
def camera_in_use(proc_root="/proc", uid=None):
    """True when a program of this user has a camera (/dev/video*) open."""
    uid = os.getuid() if uid is None else uid
    try:
        pids = [d for d in os.listdir(proc_root) if d.isdigit()]
    except OSError:
        return False
    for pid in pids:
        fd = os.path.join(proc_root, pid, "fd")
        try:
            if os.stat(os.path.join(proc_root, pid)).st_uid != uid:
                continue
            for f in os.listdir(fd):
                if os.readlink(os.path.join(fd, f)).startswith("/dev/video"):
                    return True
        except OSError:
            continue
    return False


def in_call():
    mic = None
    if _p.has("pactl"):
        out = _p.ask(["pactl", "list", "short", "source-outputs"], 3)
        mic = bool(out and out.strip()) if out is not None else None
    if mic:
        return True
    if camera_in_use():
        return True
    return False if mic is not None else None


# ------------------------------------------------------------------------------------------------- network
def parse_nmcli_wifi(text):
    """The active network's name from `nmcli -t -f ACTIVE,SSID dev wifi` (":" inside a name comes as "\\:")."""
    for line in (text or "").splitlines():
        if line.startswith("yes:"):
            return line[4:].replace("\\:", ":") or None
    return None


def wifi_ssid():
    if _p.has("nmcli"):
        name = parse_nmcli_wifi(_p.ask(["nmcli", "-t", "-f", "ACTIVE,SSID", "dev", "wifi"], 5))
        if name:
            return name
    if _p.has("iwgetid"):
        out = _p.ask(["iwgetid", "-r"], 3)
        if out and out.strip():
            return out.strip()
    return None


def parse_nmcli_devices(text):
    """Connected devices from `nmcli -t -f DEVICE,STATE dev`."""
    return [ln.split(":", 1)[0] for ln in (text or "").splitlines() if ln.endswith(":connected")]


def parse_metered(text):
    v = (text or "").strip().lower()
    if v.startswith("yes"):
        return True
    if v.startswith("no"):
        return False
    return None


def metered():
    if not _p.has("nmcli"):
        return None
    devs = parse_nmcli_devices(_p.ask(["nmcli", "-t", "-f", "DEVICE,STATE", "dev"], 5))
    seen = None
    for d in devs:
        v = parse_metered(_p.ask(["nmcli", "-g", "GENERAL.METERED", "dev", "show", d], 5))
        if v:
            return True
        if v is False:
            seen = False
    return seen


# ------------------------------------------------------------------------------------------------ folders
def parse_user_dirs(text, home):
    m = re.search(r'^XDG_DOWNLOAD_DIR="([^"]*)"', text or "", re.M)
    if not m:
        return None
    v = m.group(1).replace("$HOME", home)
    return v if v.startswith("/") and posixpath.normpath(v) != posixpath.normpath(home) else None


def downloads_dir():
    home = os.path.expanduser("~")
    try:
        cfg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
        with open(os.path.join(cfg, "user-dirs.dirs"), encoding="utf-8") as fh:
            d = parse_user_dirs(fh.read(), home)
        if d:
            return d
    except OSError:
        pass
    return os.path.join(home, "Downloads")


def open_path(path):
    from . import shell
    shell.open_path(path)


def sleep():
    code, _o, err = P.run(["systemctl", "suspend"], timeout=20)
    return code == 0, (err or "").strip() or None


def unavailable():
    """What a routine can't wait for on this desktop: {"t": {trigger: reason}, "c": {condition: reason}, "a": {}}."""
    t, c = {}, {}
    if idle_seconds() is None:
        t["idle"] = c["idle"] = _m("This desktop doesn't say how long the computer has been idle.")
    if locked() is None:
        t["lock"] = t["unlock"] = _m("This desktop doesn't say when the screen is locked.")
    if not (_x11() and _p.has("xprop")):
        c["noFull"] = _m("This desktop doesn't tell apps when something is in full screen.")
    if not _p.has("pactl"):
        c["noMeeting"] = _m("StellarHub can't see the microphone here (PulseAudio or PipeWire is needed).")
    if not (_p.has("nmcli") or _p.has("iwgetid")):
        t["wifi"] = c["onWifi"] = _m("StellarHub can't read the Wi-Fi name here (NetworkManager is needed).")
    if not _p.has("nmcli"):
        c["unmetered"] = _m("StellarHub can't tell a metered connection here (NetworkManager is needed).")
    return {"t": t, "c": c, "a": {}}
