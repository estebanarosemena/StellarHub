"""macOS and Linux: running fixed system commands as root after the system's own password window (4.3.0, round 6).

Rules (investigacion-mac-linux.md 3.1):
- Only what the user starts by hand: a job wrapped by Scheduled Tasks (it has a `parent`) or unattended=True is refused
  before any window opens. Nothing as root ever runs on its own.
- Only fixed commands: every step is a list whose first item is an absolute path to a system program (from which());
  the other items are constants of the caller, never text read from a file, a package or the page. Several steps go
  in one window (one shell line built with shlex.quote, run by /bin/sh as root).
- Linux: pkexec (polkit's window). macOS: osascript "do shell script … with administrator privileges" (macOS' window).
  The CI runners have sudo without a password: STELLARHUB_TEST_SUDO=1 puts `sudo -n` in place of the window.
- Cancelled or refused is told apart from failed: pkexec exits 126 (window closed) or 127 (not authorized); osascript
  prints -128 (User canceled); sudo -n says a password is required."""
import os
import re
import shlex
import sys

from . import packages as P

MAC = sys.platform == "darwin"

_DENIED = re.compile(r"not authori[sz]ed|authentication (?:failed|is needed)|a password is required|"
                     r"user cancel+ed|\(-128\)|request dismissed", re.I)


class Refused(Exception):
    """A step that is not a fixed system command, or a run nobody is watching."""


def _check(steps):
    if not steps:
        raise Refused("no steps")
    for st in steps:
        if not st or not isinstance(st, (list, tuple)) or not all(isinstance(a, str) for a in st):
            raise Refused("bad step")
        if not st[0].startswith("/") or any("\x00" in a or "\n" in a for a in st):
            raise Refused("not a fixed command")


def _line(steps):
    return " && ".join(" ".join(shlex.quote(a) for a in st) for st in steps)


def test_sudo():
    """sudo -n in place of the password window (the CI runners only)."""
    return P.which("sudo") if os.environ.get("STELLARHUB_TEST_SUDO") == "1" else None


def available():
    """Whether this computer can show a password window at all (Linux: pkexec and a polkit agent's service)."""
    if test_sudo() or MAC:
        return True
    return bool(P.which("pkexec"))


def command(steps):
    """The argv that runs `steps` (one or more fixed commands) as root behind one password window; None when there is
    no way to ask (no pkexec)."""
    _check(steps)
    sudo = test_sudo()
    if sudo:
        return [sudo, "-n"] + list(steps[0]) if len(steps) == 1 else [sudo, "-n", "/bin/sh", "-c", _line(steps)]
    if MAC:
        script = 'do shell script "' + _line(steps).replace("\\", "\\\\").replace('"', '\\"') + \
                 '" with administrator privileges'
        return ["/usr/bin/osascript", "-e", script]
    pk = P.which("pkexec")
    if not pk:
        return None
    return [pk] + list(steps[0]) if len(steps) == 1 else [pk, "/bin/sh", "-c", _line(steps)]


def denied(code, text):
    return code in (126, 127) and not MAC or bool(_DENIED.search(text or ""))


def run(job, steps, on_line=None, timeout=1800, unattended=False):
    """(state, text): state "done" | "fail" | "denied" (the window was closed or the password refused) | "cancel" |
    "missing" (no way to ask for the password here). Raises Refused for an unattended run or a step that isn't a
    fixed command."""
    if unattended or getattr(job, "parent", None) is not None:
        raise Refused("unattended")
    argv = command(steps)
    if not argv:
        return "missing", ""
    code, text = P.stream(argv, job, on_line, timeout=timeout)
    if code == 0:
        return "done", text
    if code is None and job is not None and getattr(job, "cancelled", False):
        return "cancel", text
    if code is not None and denied(code, text):
        return "denied", text
    return "fail", text
