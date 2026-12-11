"""Windows: the Program Updater keeps its own engine, unchanged (engine/updater.py: winget, Windows Update, Defender,
pip and npm). NATIVE says so, and the functions below answer "nothing here" if anyone asks (base.packages)."""
from .. import NotAvailable

NATIVE = True


def managers():
    return []


def outdated(job=None):
    return {"items": [], "pins": {}, "errors": {}, "managers": []}


def system_updates(job=None):
    return {"tool": None, "items": [], "error": None, "missing": None, "manual": False, "whole": False, "reboot": False}


def upgrade(job, item, on_line=None):
    raise NotAvailable("packages.upgrade")


def open_system_updates():
    return False


# App Hangar keeps winget on Windows (engine/hangar.py): these are macOS' and Linux' (4.3.0)
def hangar_status():
    return None


def hangar_installed(job, refs):
    raise NotAvailable("packages.hangar_installed")


def hangar_search(job, query, limit=40):
    raise NotAvailable("packages.hangar_search")


def hangar_install(job, ref, on_line=None):
    raise NotAvailable("packages.hangar_install")


def hangar_setup(job, what, on_line=None):
    raise NotAvailable("packages.hangar_setup")


def hangar_terminal(ref):
    return None
