"""What differs between Windows, macOS and Linux, behind small interfaces (4.0.0).

    from stellarhub import platform
    platform.OS                      # "windows" | "macos" | "linux"
    platform.get("paths").data_dir() # the implementation of an interface for this system, imported the first time

Each interface is one module per system: stellarhub/platform/<os>/<interface>.py, with the functions that
stellarhub/platform/base.py describes (names, arguments, what they return, what "not available" looks like).
macOS and Linux share code in stellarhub/platform/posix/. The Windows modules only hand the call to the code
StellarHub already has: on Windows nothing behaves differently.

This package imports nothing heavy (the start is measured): an interface is imported when it is first asked for, and
`caps` (what exists on this system, for the engine and the interface) is its own small module.

Outside stellarhub/platform/ nobody asks sys.platform: they ask platform.OS (only run.py, app.py and caps may) or,
better, an interface or a capability.

Not to be confused with the standard library's `platform` module: this one is `stellarhub.platform`, always imported
by that full name (or relatively, `from .. import platform`)."""
import importlib
import sys

OS = "windows" if sys.platform == "win32" else "macos" if sys.platform == "darwin" else "linux"
POSIX = OS != "windows"

# The interfaces of phase 1, the Program Updater's packages of phase 2.1 and selfupdate of phase 3 (base.py documents each one) and the
# ones planned for later phases (their names are taken now so no package invents another; their modules do not exist yet).
INTERFACES = ("paths", "instance", "shell", "window", "tray", "autostart", "hwinfo", "sensors", "fs", "benchio",
              "packages", "selfupdate", "cleaner", "startitems")
LATER = ("elevate", "notify")


class NotAvailable(PermissionError):
    """Something that does not exist on this system (a hidden module, a Windows-only call). A PermissionError, so the
    API answers it the way it answers a function outside EXPORTS: {"ok": False, "error": <the message>}."""

    def __init__(self, what=""):
        super().__init__(f"{what}: not available on this system" if what else "Not available on this system")
        self.what = what


_cache = {}


def get(name):
    """The module that implements interface `name` on this system (stellarhub.platform.<OS>.<name>), imported once.
    ValueError for a name that is not an interface; ImportError if this system's module is missing."""
    m = _cache.get(name)
    if m is None:
        if name not in INTERFACES and name not in LATER:
            raise ValueError(f"unknown platform interface: {name!r}")
        m = _cache[name] = importlib.import_module(f"{__name__}.{OS}.{name}")
    return m
