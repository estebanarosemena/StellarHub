"""Scheduled Tasks (Autopilot) on macOS and Linux (4.3.0): what both share. The detectors that differ live in
macos/presence.py and linux/presence.py; engine/autopilot.py asks them through its `if _POSIX:` branches (Windows'
readers stay in the engine).

Every reader answers quickly (a short timeout), never asks for a password, and says "unknown" (None) rather than
guess: a routine that waits for something StellarHub can't see on this desktop is told so in the editor
(unavailable()), instead of firing at random."""
import getpass
import os
import subprocess

import psutil

from . import packages as P

# what "Close an app" never ends: the desktop itself (closing it logs the user out or leaves a black screen)
DESKTOP = {"windowserver", "dock", "finder", "loginwindow", "systemuiserver", "controlcenter", "notificationcenter",
           "gnome-shell", "gnome-session-binary", "plasmashell", "kwin_x11", "kwin_wayland", "ksmserver", "xorg",
           "xwayland", "mutter", "xfwm4", "xfce4-session", "xfce4-panel", "cinnamon", "cinnamon-session", "mate-session",
           "lxqt-session", "budgie-wm", "sway", "hyprland", "systemd", "dbus-daemon", "dbus-broker", "pipewire",
           "wireplumber", "pulseaudio", "sshd", "login", "bash", "zsh", "fish", "sh"}
# folders whose programs belong to the system, not to the user
SYSTEM_DIRS = ("/System/", "/usr/libexec/", "/usr/sbin/", "/sbin/", "/usr/lib/", "/lib/", "/lib64/", "/usr/bin/X",
               "/usr/share/", "/Library/Apple/")


def me():
    try:
        return psutil.Process().username() or getpass.getuser()
    except (psutil.Error, OSError, KeyError):
        try:
            return getpass.getuser()
        except Exception:
            return ""


def closable(pr):
    """Only the user's own apps: not another account's, not the desktop's own processes, not a system program, and
    not StellarHub or what started it."""
    try:
        own = {os.getpid()} | {p.pid for p in psutil.Process().parents()}
        if pr.pid in own:
            return False
        who = me()
        if not who or (pr.username() or "") != who:
            return False
        name = (pr.name() or "").lower()
        exe = pr.exe() or ""
    except (psutil.Error, OSError):
        return False
    if not exe or name in DESKTOP or os.path.basename(exe).lower() in DESKTOP:
        return False
    return not any(exe.startswith(d) for d in SYSTEM_DIRS)


def run_command(cmd, timeout=None):
    """"Run a command" as the user, through the user's shell (sh if none): (exit code, output). No window, no
    password: what the command asks for (sudo) fails, because nothing can answer it."""
    sh = os.environ.get("SHELL") or "/bin/sh"
    if not os.path.isabs(sh) or not os.path.exists(sh):
        sh = "/bin/sh"
    p = subprocess.run([sh, "-c", cmd], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                       start_new_session=True)
    out = (p.stdout or b"") + (p.stderr or b"")
    return p.returncode, out.decode("utf-8", "replace")


def has(tool):
    return bool(P.which(tool))


def ask(cmd, timeout=4):
    """stdout of a short read-only command, or None when it can't be run or fails."""
    try:
        code, out, _e = P.run(cmd, timeout=timeout)
    except Exception:
        return None
    return out if code == 0 else None



def msg(text):
    """Marks a reason Autopilot's editor shows (translated there, in the autopilot area)."""
    return text
