"""macOS: what the Program Updater checks and updates (base.packages):

  - apps: Homebrew (formulae and casks, auto-updating casks too: brew outdated --json=v2 --greedy-auto-updates;
    brew upgrade --formula|--cask <name>) and the Mac App Store through mas when it is installed (mas outdated,
    mas upgrade <id>; as root through macOS' own password prompt when mas wants it);
  - the system: softwareupdate -l, listed only. Installing macOS updates needs an administrator and usually a restart,
    so the page opens System Settings > General > Software Update for it (open_system_updates).

The shared code (finding the tools, running them, the parsers) is posix/packages.py."""
from ..posix import packages as _p

NATIVE = False
_UPGRADE = {"brew": _p.brew_upgrade, "mas": _p.mas_upgrade}


def managers():
    """[{id, name, found, scope ("apps" | "system"), install (what to install to have it, "" when it is there)}]."""
    brew, mas = bool(_p.which("brew")), bool(_p.which("mas"))
    return [
        {"id": "brew", "name": "Homebrew", "found": brew, "scope": "apps", "install": "" if brew else "https://brew.sh"},
        {"id": "mas", "name": "Mac App Store (mas)", "found": mas, "scope": "apps",
         "install": "" if mas else "brew install mas"},
        {"id": "softwareupdate", "name": "Software Update", "found": True, "scope": "system", "install": ""},
    ]


def outdated(job=None):
    (brew_rows, pins, brew_err), (mas_rows, mas_err) = _p.gather(lambda: _p.brew_outdated(job),
                                                                 lambda: _p.mas_outdated(job))
    errors = {k: v for k, v in (("brew", brew_err), ("mas", mas_err)) if v}
    return {"items": brew_rows + mas_rows, "pins": pins, "errors": errors, "managers": managers()}


def system_updates(job=None):
    rows, err = _p.softwareupdate_list(job)
    return {"tool": "softwareupdate", "items": rows, "error": err, "missing": None, "manual": True, "whole": False,
            "reboot": False}


def upgrade(job, item, on_line=None):
    mgr = (item or {}).get("mgr")
    if mgr == "softwareupdate":   # macOS' own updates are never installed here
        return "fail", _p.tr("Install it from System Settings > General > Software Update."), False
    f = _UPGRADE.get(mgr)
    if f is None:
        return "fail", _p.tr("Not a package StellarHub can update."), False
    return f(job, item, on_line)


def open_system_updates():
    return _p.open_macos_updates()


# ---------------------------------------------------------------------------------------------------- App Hangar (4.3.0)
# Homebrew: casks and a few formulae (posix/apps.py). References: cask:<token>, formula:<name>.
from ..posix import apps as _a  # noqa: E402


def hangar_status():
    """{"tool": "brew", "found": bool, "setup": "brew" when it is missing (the page offers Terminal with the official
    command), "family": None}."""
    found = bool(_p.which("brew"))
    return {"tool": "brew", "found": found, "setup": None if found else "brew", "family": None, "remote": None}


def _mine(ref):
    p = _a.parse_ref(ref)
    return p if p and p[0] in ("cask", "formula") else None


def hangar_installed(job, refs):
    got, err = _a.brew_installed(job, [r for r in refs or [] if _mine(r)])
    return {"installed": sorted(r for r in refs or [] if r in got), "all": sorted(got), "error": err}


def hangar_search(job, query, limit=40):
    return _a.brew_search(job, query, limit)


def hangar_install(job, ref, on_line=None):
    p = _mine(ref)
    if not p:
        return "fail", _p.tr("This app isn't available on this system."), {}
    return _a.brew_install(job, p[0], p[1], on_line)


def hangar_setup(job, what, on_line=None):
    """Homebrew is never installed here: its official command is copied and Terminal opened (the page says so)."""
    if what != "brew":
        return "fail", _p.tr("Not something StellarHub can set up here."), {}
    r = _a.open_terminal(_a.BREW_INSTALL)
    return ("done" if r["ok"] else "fail"), None if r["ok"] else _p.tr("Couldn't open Terminal."), r


def hangar_terminal(ref):
    """Copies `brew install ...` for that app and opens Terminal: {"ok", "cmd", "copied"}, or None for a reference
    that isn't Homebrew's."""
    p = _mine(ref)
    return _a.open_terminal(_a.brew_command(p[0], p[1])) if p else None
