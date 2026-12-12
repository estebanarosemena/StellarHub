"""Scheduled Tasks (Autopilot) on macOS (4.3.0): what a routine can see and do here, without a password.

- Idle time: HIDIdleTime from the I/O Registry (ioreg -c IOHIDSystem), nanoseconds since the last input.
- Screen locked: CGSSessionScreenIsLocked in the console user's session (ioreg -n Root -d1 -k IOConsoleUsers).
- Low Power Mode: pmset -g ("lowpowermode 1"), macOS 12+.
- Sleep now: pmset sleepnow (no password for the user at the console).
- Not here: full screen, a call in progress (camera / microphone in use), the Wi-Fi name (macOS 14+ hides it from
  apps without Location access) and a metered connection have no public way to be read: unavailable() says so."""
import os
import re

from ..posix import presence as _p
from ..posix import packages as P

closable, run_command, me = _p.closable, _p.run_command, _p.me
_m = _p.msg   # the reasons are shown through tc('autopilot', ...) (engine/autopilot.py _caps)

# apps the editor offers, by their process names on a Mac
APP_PROCS = {
    "steam": ["steam_osx", "steam"], "epic games": ["epicgameslauncher"], "brave": ["brave browser"],
    "discord": ["discord"], "obs studio": ["obs"], "spotify": ["spotify"], "onedrive": ["onedrive"],
    "zoom": ["zoom.us"], "slack": ["slack"], "chrome": ["google chrome"], "firefox": ["firefox"],
}


def parse_idle(text):
    """Seconds from `ioreg -c IOHIDSystem` output (the first "HIDIdleTime" = <nanoseconds>), or None."""
    m = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', text or "")
    return int(m.group(1)) / 1e9 if m else None


def idle_seconds():
    out = _p.ask(["/usr/sbin/ioreg", "-c", "IOHIDSystem", "-r", "-d", "1"], timeout=4)
    return parse_idle(out) if out else None


def parse_locked(text):
    """True / False from `ioreg -n Root -d1 -k IOConsoleUsers`, None when it says nothing about the screen."""
    if not text or "IOConsoleUsers" not in text:
        return None
    m = re.search(r'"CGSSessionScreenIsLocked"\s*=\s*(Yes|No)', text)
    return (m.group(1) == "Yes") if m else False     # the key is only there while the screen is locked


def locked():
    out = _p.ask(["/usr/sbin/ioreg", "-n", "Root", "-d1", "-k", "IOConsoleUsers"], timeout=4)
    return parse_locked(out)


def parse_low_power(text):
    m = re.search(r"^\s*lowpowermode\s+(\d)", text or "", re.M)
    return bool(m and m.group(1) == "1")


def battery_saver():
    out = _p.ask(["/usr/bin/pmset", "-g"], timeout=4)
    return parse_low_power(out)


def fullscreen():
    return 0


def in_call():
    return None


def wifi_ssid():
    return None


def metered():
    return None


def downloads_dir():
    return os.path.join(os.path.expanduser("~"), "Downloads")


def open_path(path):
    from . import shell
    shell.open_path(path)


def sleep():
    """(ok, error): the Mac goes to sleep now."""
    code, _o, err = P.run(["/usr/bin/pmset", "sleepnow"], timeout=15)
    return code == 0, (err or "").strip() or None


def unavailable():
    """What a routine can't wait for on a Mac: {"t": {trigger: reason}, "c": {condition: reason}, "a": {}}."""
    wifi = _m("macOS doesn't let apps read the Wi-Fi name.")
    out = {"t": {"wifi": wifi}, "c": {"onWifi": wifi,
                                       "noFull": _m("macOS doesn't tell apps when something is in full screen."),
                                       "noMeeting": _m("macOS doesn't tell apps when the camera or microphone is in use."),
                                       "unmetered": _m("macOS doesn't tell apps when a connection is metered.")}, "a": {}}
    if idle_seconds() is None:
        out["t"]["idle"] = out["c"]["idle"] = _m("macOS didn't say how long the computer has been idle.")
    if locked() is None:
        out["t"]["lock"] = out["t"]["unlock"] = _m("macOS didn't say when the screen is locked.")
    return out
