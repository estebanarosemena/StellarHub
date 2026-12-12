"""Linux: Super Optimizer > Repair (4.3.0, round 6). A short list of checks and fixes, each a fixed command
(investigacion-mac-linux.md 2.3.c):
- "pkgs": check the installed packages' files against what the packages installed (dpkg --verify, rpm -Va,
  pacman -Qkk): the real counterpart of Windows' SFC. Read-only, no password; files only root can read are counted
  apart, never guessed. Changed settings files (/etc) are normal and told apart.
- "dpkg": finish package installs that were interrupted (dpkg --configure -a). Debian/Ubuntu family; password.
- "dns": empty the DNS cache of systemd-resolved (resolvectl flush-caches). Password.
- "logs": shrink the system's journal to its last two weeks (journalctl --vacuum-time=2weeks). Password.
- "pkgcache": empty the package manager's cache of downloaded packages (apt-get clean, dnf clean packages,
  pacman -Sc: only what isn't installed any more). Installed programs are never touched. Password.
These two are here and not in Cleanup on purpose: Cleanup never asks for a password.
Nothing here runs from a scheduled routine (engine/optimizer_posix.repair refuses it) and nothing reinstalls a
package on its own: the check lists the packages, Program Updater / the terminal fixes them."""
import os
import re

from ..posix import apps as A
from ..posix import packages as P

# dpkg --verify / rpm -Va: "??5??????   /usr/bin/x", "S.5....T.  c /etc/x", "missing     /usr/share/x"
_VERIFY = re.compile(r"^(?P<flags>[?.\w]{8,9}|missing)\s+(?:(?P<kind>[cdglr])\s+)?(?P<path>/.+?)\s*$")
# pacman -Qkk: "warning: bash: /etc/bash.bashrc (Modification time mismatch)", "backup file: pkg: /etc/x (…)"
_PACMAN = re.compile(r"^(?P<what>warning|backup file):\s+(?P<pkg>[^:\s]+):\s+(?P<path>/\S.*?)\s+\((?P<why>[^)]*)\)\s*$")
_UNREADABLE = re.compile(r"permission denied|unable to read|cannot open", re.I)


def _family():
    return A.family()


def parse_verify(text):
    """dpkg --verify / rpm -Va output -> {"changed": [paths], "config": [paths], "missing": [paths],
    "unreadable": n}. Only lines in the tools' own format count; the rest (warnings about files root can read)
    goes to "unreadable" when it says so."""
    out = {"changed": [], "config": [], "missing": [], "unreadable": 0}
    for ln in (text or "").splitlines():
        m = _VERIFY.match(ln.strip())
        if not m:
            if _UNREADABLE.search(ln):
                out["unreadable"] += 1
            continue
        path, kind, flags = m.group("path"), m.group("kind"), m.group("flags")
        if kind == "c":
            out["config"].append(path)
        elif flags == "missing":
            out["missing"].append(path)
        elif "5" in flags or "S" in flags:           # content or size changed (not only the date or the owner)
            out["changed"].append(path)
        elif flags.startswith("?") and set(flags) <= {"?", "."}:
            out["unreadable"] += 1
    return out


def parse_pacman(text):
    out = {"changed": [], "config": [], "missing": [], "unreadable": 0}
    for ln in (text or "").splitlines():
        m = _PACMAN.match(ln.strip())
        if not m:
            continue
        why, path = m.group("why").lower(), m.group("path")
        if m.group("what") == "backup file":
            out["config"].append(path)
        elif "permission denied" in why:
            out["unreadable"] += 1
        elif "no such file" in why:
            out["missing"].append(path)
        elif "checksum" in why or "size mismatch" in why:
            out["changed"].append(path)
    return out


def _verify_cmd(fam):
    if fam == "deb" and P.which("dpkg"):
        return [P.which("dpkg"), "--verify"], parse_verify
    if fam == "rpm" and P.which("rpm"):
        return [P.which("rpm"), "-Va", "--nomtime"], parse_verify
    if fam == "arch" and P.which("pacman"):
        return [P.which("pacman"), "-Qkk"], parse_pacman
    return None, None


def _resolved():
    return bool(P.which("resolvectl")) and os.path.isdir("/run/systemd/resolve")


PKG_CACHE = {"deb": ("/var/cache/apt/archives",), "rpm": ("/var/cache/libdnf5", "/var/cache/dnf"),
             "arch": ("/var/cache/pacman/pkg",)}


def _journal():
    return bool(P.which("journalctl")) and os.path.isdir("/var/log/journal")


def _pkgclean(fam):
    if fam == "deb" and P.which("apt-get"):
        return [P.which("apt-get"), "clean"], "apt-get clean"
    if fam == "rpm" and P.which("dnf"):
        return [P.which("dnf"), "clean", "packages"], "dnf clean packages"
    if fam == "arch" and P.which("pacman"):
        return [P.which("pacman"), "-Sc", "--noconfirm"], "pacman -Sc"
    return None, None


def cache_size(fam=None):
    """Bytes the package cache takes (what can be read without root; the folders are readable on the usual systems)."""
    total = 0
    for root in PKG_CACHE.get(fam or _family(), ()):
        for dp, _dn, fns in os.walk(root, onerror=lambda e: None):
            for f in fns:
                try:
                    st = os.lstat(os.path.join(dp, f))
                except OSError:
                    continue
                total += st.st_size
    return total


def available():
    """The repairs this computer has: [{id, root, cmd}] (cmd: what the page shows in its console line)."""
    fam = _family()
    out = []
    cmd, _ = _verify_cmd(fam)
    if cmd:
        out.append({"id": "pkgs", "root": False, "cmd": " ".join([os.path.basename(cmd[0])] + cmd[1:])})
    if fam == "deb" and P.which("dpkg"):
        out.append({"id": "dpkg", "root": True, "cmd": "dpkg --configure -a"})
    if _resolved():
        out.append({"id": "dns", "root": True, "cmd": "resolvectl flush-caches"})
    if _journal():
        out.append({"id": "logs", "root": True, "cmd": "journalctl --vacuum-time=2weeks"})
    if _pkgclean(fam)[0]:
        out.append({"id": "pkgcache", "root": True, "cmd": _pkgclean(fam)[1]})
    return out


def steps(rid):
    """The fixed commands of a repair that runs as root."""
    if rid == "dpkg" and P.which("dpkg"):
        return [[P.which("dpkg"), "--configure", "-a"]]
    if rid == "dns" and _resolved():
        return [[P.which("resolvectl"), "flush-caches"]]
    if rid == "logs" and _journal():
        return [[P.which("journalctl"), "--vacuum-time=2weeks"]]
    if rid == "pkgcache":
        cmd = _pkgclean(_family())[0]
        return [cmd] if cmd else None
    return None


def verify(job, on_line=None):
    """Runs the package check (no password). (result dict | None, text): None when the tool isn't here."""
    cmd, parse = _verify_cmd(_family())
    if not cmd:
        return None, ""
    code, text = P.stream(cmd, job, None, timeout=3600)
    if code is None:
        return None, text
    r = parse(text)
    if on_line:
        for p in r["changed"][:40]:
            on_line(p)
    return r, text
