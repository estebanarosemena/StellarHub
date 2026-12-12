"""Linux: Super Optimizer > Performance's power profile (4.3.0, round 6; investigacion-mac-linux.md 2.3.d).

power-profiles-daemon (or tuned-ppd, which answers the same way) is what GNOME's and KDE's power mode switch use:
powerprofilesctl list / set, no password for the user at the screen. TLP and auto-cpufreq manage power their own way
and fight with it: when one of them is running, StellarHub only says so and changes nothing. No sysfs, no governors,
no sysctl."""
import re

from ..posix import packages as P

PROFILES = ("power-saver", "balanced", "performance")
_PROFILE = re.compile(r"^(\*)?\s*([a-z][a-z-]*):\s*$")
OTHERS = (("tlp.service", "TLP"), ("auto-cpufreq.service", "auto-cpufreq"))


def parse_profiles(text):
    """powerprofilesctl list -> ([profile names, in its order], the active one or None)."""
    names, active = [], None
    for ln in (text or "").splitlines():
        m = _PROFILE.match(ln.strip())
        if m:
            names.append(m.group(2))
            if m.group(1):
                active = m.group(2)
    return names, active


def _other():
    sc = P.which("systemctl")
    if not sc:
        return None
    for unit, name in OTHERS:
        code, out, _e = P.run([sc, "is-active", unit], timeout=5)
        if code == 0 and out.strip() == "active":
            return name
    return None


def read():
    """{"tool": "ppd" | None, "profiles": [...], "active": str | None, "other": "TLP" | "auto-cpufreq" | None}"""
    out = {"tool": None, "profiles": [], "active": None, "other": _other()}
    ppc = P.which("powerprofilesctl")
    if not ppc:
        return out
    code, text, _e = P.run([ppc, "list"], timeout=8)
    names, active = parse_profiles(text) if code == 0 else ([], None)
    names = [n for n in names if n in PROFILES]
    if names:
        out.update(tool="ppd", profiles=names, active=active)
    return out


def set_profile(name):
    """(ok, error text). Only a profile the daemon itself listed, and never while TLP / auto-cpufreq are in charge."""
    cur = read()
    if cur["other"]:
        return False, cur["other"]
    if cur["tool"] != "ppd" or name not in cur["profiles"]:
        return False, "unknown profile"
    code, out, err = P.run([P.which("powerprofilesctl"), "set", name], timeout=10)
    if code == 0:
        return True, ""
    return False, P.last_line(err, out) or "powerprofilesctl"
