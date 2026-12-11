"""Linux: what the Program Updater checks and updates (base.packages):

  - apps: Flatpak, the user's and the system's installations (flatpak remote-ls --updates; flatpak update -y
    --user|--system <app>//<branch>: the system one asks polkit itself), and snaps (snap refresh --list; updating is
    root's: pkexec snap refresh <names>);
  - the system: PackageKit (pkgcli list-updates / pkgcli update <names> since PackageKit 1.3.4, pkcon get-updates /
    pkcon update <package ids> before: it covers apt, dnf and zypper, and polkit asks for the password), or on Arch and its family, where pacman is, checkupdates to list and pkexec pacman -Syu
    --noconfirm to update. On Arch a partial update can leave the system broken, so its rows are "whole": the page
    only offers all of them at once, after a question that says so, and sends confirmed=True.

The shared code (finding the tools, running them, the parsers) is posix/packages.py."""
import re

from ..posix import packages as _p

NATIVE = False
_UPGRADE = {"packagekit": _p.packagekit_upgrade, "flatpak": _p.flatpak_upgrade, "snap": _p.snap_upgrade,
            "pacman": _p.pacman_upgrade}


def _arch():
    return bool(_p.which("pacman"))


def managers():
    """[{id, name, found, scope ("apps" | "system"), install (the package to install to have it, "" when it is
    there)}]. The system's manager is pacman on Arch, else PackageKit."""
    fp, sn = bool(_p.which("flatpak")), bool(_p.which("snap"))
    out = [{"id": "flatpak", "name": "Flatpak", "found": fp, "scope": "apps", "install": "" if fp else "flatpak"},
           {"id": "snap", "name": "Snap", "found": sn, "scope": "apps", "install": "" if sn else "snapd"}]
    if _arch():
        ck = bool(_p.which("checkupdates"))
        out.append({"id": "pacman", "name": "pacman", "found": ck, "scope": "system",
                    "install": "" if ck else "pacman-contrib"})
    else:
        pk = bool(_p.packagekit_client()[0])
        out.append({"id": "packagekit", "name": "PackageKit", "found": pk, "scope": "system",
                    "install": "" if pk else "packagekit"})
    return out


def outdated(job=None):
    (fp_rows, fp_err), (sn_rows, sn_err) = _p.gather(lambda: _p.flatpak_outdated(job), lambda: _p.snap_outdated(job))
    errors = {k: v for k, v in (("flatpak", fp_err), ("snap", sn_err)) if v}
    return {"items": fp_rows + sn_rows, "pins": {}, "errors": errors, "managers": managers()}


def system_updates(job=None):
    if _arch():
        rows, err, missing = _p.checkupdates(job)
        return {"tool": None if missing else "pacman", "items": rows, "error": err, "missing": missing,
                "manual": False, "whole": True, "reboot": False}
    if not _p.packagekit_client()[0]:
        return {"tool": None, "items": [], "error": None, "missing": "packagekit", "manual": False,
                "whole": False, "reboot": False}
    rows, err = _p.packagekit_updates(job)
    return {"tool": "packagekit", "items": rows, "error": err, "missing": None, "manual": False, "whole": False,
            "reboot": _p.reboot_required()}


def upgrade(job, item, on_line=None):
    f = _UPGRADE.get((item or {}).get("mgr"))
    if f is None:
        return "fail", _p.tr("Not a package StellarHub can update."), False
    return f(job, item, on_line)


def open_system_updates():
    return _p.open_linux_updates()


# ---------------------------------------------------------------------------------------------------- App Hangar (4.3.0)
# Flathub in the user's installation, and a few developer tools from the distribution (posix/apps.py).
# References: flatpak:<app id>, native:<binary>:<deb>|<rpm>|<arch>|<suse>.
from ..posix import apps as _a  # noqa: E402


def hangar_status():
    """{"tool": "flatpak", "found": bool, "remote": "user" | "system" | None (where Flathub is), "setup": "flatpak"
    (to install, polkit asks) | "flathub" (only the remote, no password) | None, "family": deb | rpm | arch | suse |
    None, "native": the distribution's installer can be used}."""
    fp = _p.which("flatpak")
    remote = _a.flathub(fp) if fp else None
    fam = _a.family()
    native = bool(_p.which("pacman") and _p.which("pkexec")) if fam == "arch" else bool(_p.packagekit_client()[0])
    return {"tool": "flatpak", "found": bool(fp), "remote": remote, "family": fam, "native": native,
            "setup": "flatpak" if not fp else (None if remote else "flathub")}


def _mine(ref):
    p = _a.parse_ref(ref)
    return p if p and p[0] in ("flatpak", "native") else None


def hangar_installed(job, refs):
    refs = [r for r in refs or [] if _mine(r)]
    got, err = set(), None
    fp = _p.which("flatpak")
    if fp:
        code, out, e = _p.run([fp, "list", "--app", "--columns=application"], timeout=60)
        if code == 0:
            got |= {f"flatpak:{a}" for a in _a.parse_flatpak_apps(out)}
        else:
            err = _p.last_line(e, out) or "flatpak"
    got |= _a.native_installed(refs)
    return {"installed": sorted(r for r in refs if r in got), "all": sorted(got), "error": err}


def hangar_search(job, query, limit=40):
    return _a.flatpak_search(job, query, limit)


def hangar_install(job, ref, on_line=None):
    p = _mine(ref)
    if not p:
        return "fail", _p.tr("This app isn't available on this system."), {}
    if p[0] == "flatpak":
        return _a.flatpak_install(job, p[1], on_line)
    return _a.native_install(job, p[1], on_line)


def hangar_setup(job, what, on_line=None):
    """"flatpak": installs Flatpak from the distribution (polkit asks) and adds Flathub for the user; "flathub":
    only adds Flathub for the user (no password). (state, message, extra)."""
    if what not in ("flatpak", "flathub"):
        return "fail", _p.tr("Not something StellarHub can set up here."), {}
    fp = _p.which("flatpak")
    if what == "flatpak" and not fp:
        argv, why = _a.native_command("flatpak")
        if not argv:
            return "fail", why, {}
        code, out = _p.stream(argv, job, on_line, timeout=1800)
        if code is None and job is not None and getattr(job, "cancelled", False):
            return "cancel", None, {}
        fp = _p.which("flatpak")
        if code not in (0, 5) or not fp:
            if code in (126, 127) or re.search(r"not authori[sz]ed|authentication|authoriz", out or "", re.I):
                return "fail", _p.tr("You didn't give permission, so nothing was installed."), {}
            return "fail", _p.last_line(out) or _p.tr("Failed"), {}
    if not fp:
        return "fail", _p.tr("Flatpak isn't installed."), {}
    ok, msg = _a.add_flathub(fp, on_line)
    return ("done", None, {"relogin": what == "flatpak"}) if ok else ("fail", msg, {})


def hangar_terminal(ref):
    return None
