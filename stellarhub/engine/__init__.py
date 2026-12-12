"""StellarHub engine: the part that actually touches Windows. No UI.

Each module is a file stellarhub/engine/<name>.py that declares:
    EXPORTS = {"function", ...}  functions the UI can call that answer quickly (< ~2 s)
    JOBS = {"function", ...}     long functions: they run as a task, get `job` as their first argument
                                 and report progress with job.progress(...) / job.log(...)
The UI calls them with SH.engine('<module>', '<function>', ...args) or SH.job('<module>', '<function>', args, options).
Everything they return must be JSON-serializable.

On macOS and Linux a module that does not exist there (stellarhub/platform/caps.py, ENGINE) is refused before it is
imported: NotAvailable, a PermissionError, so the API answers {"ok": False, "error": ...}. On Windows every module is
allowed, as always.
"""
import importlib

_cache = {}
# 4.3.0: an engine module that is Windows code through and through has a file of its own for macOS and Linux, with the
# same functions; the interface keeps calling it by its usual name
POSIX_ENGINE = {"optimizer": "optimizer_posix", "privacy": "privacy_posix", "remover": "remover_posix"}


def module(name):
    if not isinstance(name, str) or not name.isidentifier() or name.startswith("_"):
        raise ValueError(f"invalid module: {name!r}")
    if name not in _cache:
        from ..platform import NotAvailable, caps
        if not caps.module_allowed(name):
            raise NotAvailable(name)
        real = POSIX_ENGINE.get(name, name) if caps.OS != "windows" else name
        _cache[name] = importlib.import_module(f"{__name__}.{real}")
    return _cache[name]


def resolve(mod, fn, kind):
    m = module(mod)
    allowed = getattr(m, "JOBS" if kind == "job" else "EXPORTS", set())
    if fn not in allowed:
        raise PermissionError(f"{mod}.{fn} is not allowed as a {kind}")
    return getattr(m, fn)
