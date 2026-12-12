"""What exists on this system: the interface hides what is not there, the engine refuses it (4.0.0).

    caps.current()            -> {"os": "linux", "osName": "Ubuntu 24.04.1 LTS", "modules": {...}, "features": {...}}
    caps.has("monitor.dns")   -> bool (a module id or a feature key)
    caps.module_allowed("drivers") -> bool, for an ENGINE module (stellarhub/engine/<name>.py)

Api.info() sends current() to the page as info().caps (and info().platform = OS); js/core.js keeps it as SH.caps.
On Windows everything is True: the page and the engine behave exactly as before.

Data only, no I/O at import. The values are the phase 1 targets of the plan (multiplataforma/plan.md, 2.3): during
the parallel work packages nobody edits this file; a module or a feature turns True on macOS/Linux at integration,
when its implementation is in and tested."""
from . import OS

# The interface's modules: every id of the dock (js/shell.js DOCK) must be here (tests/test_caps.py checks it).
MODULES = ("home", "monitor", "drivers", "remover", "updater", "hangar", "storage", "optimizer", "privacy",
           "benchmark", "tester", "autopilot")
PORTABLE_MODULES = ("home", "monitor", "storage", "benchmark", "tester")
# Phase 2 modules that have their macOS / Linux implementation (plan.md, phase 2; each one tested in CI on both)
PHASE2_MODULES = ("updater", "hangar", "optimizer", "privacy", "remover", "autopilot")   # 2.1: Program Updater; 4.3.0: App Hangar
#   (platform/<os>/packages.py), Super Optimizer's Cleanup and Startup (platform/<os>/cleaner.py, startitems.py),
#   Privacy & Security's Protection, Network and App permissions (engine/privacy_posix.py), Program Remover
#   (engine/remover_posix.py, platform/<os>/uninstall.py)

# Parts of a module, or of the app, that exist on some systems only. Windows: all True.
FEATURES = {
    # app and window
    "customChrome": "StellarHub draws its own title bar and window buttons (chrome.py); else the system's frame",
    "trayPanel": "the panel that opens beside the tray icon (api/tray_panel.py); else the icon has a menu only",
    "widget": "the floating mini monitor (api/widget.py)",
    "admin": "running as administrator means something to the app (prompts, relaunch elevated, admin hints)",
    "settings.alwaysAdmin": "Settings > Always open as administrator (scheduled task)",
    "autostart": "Settings > open at sign-in, in the tray (autostart.py)",
    "selfUpdate": "StellarHub updates itself (engine/selfupdate.py; macOS: the .app, Linux: AppImage or .deb)",
    "taskbarProgress": "progress on the taskbar button / Dock tile (taskbar.py)",
    "profiles": "Profiles (Gaming / Quiet): power plans, closing apps (engine/profiles.py)",
    "cpuTempOffer": "the offer to install PawnIO to read the CPU temperature (js/cputemp.js, engine/lhm.py)",
    # inside modules
    "monitor.dns": "Live Monitor > Network: change the DNS servers",
    "monitor.batteryReport": "Live Monitor > Battery: the capacity / cycles report",
    "storage.fastScan": "Storage Checker: the NTFS fast scan (engine/ntfs.py)",
    "storage.restore": "Storage Checker: put back what was sent to the bin",
    "health": "Health over time (engine/health.py)",
    "health.restorePoints": "Health / Weekly report: System Restore points",
    "weekly": "the Weekly report (engine/weekly.py)",
    "backups": "registry and service backups (engine/backups.py, js/backups.js)",
    # 3.4.0 pieces the interface asks about (WP-C)
    "settings.tools": "Settings > Windows tools",
    "power": "shut down / restart / sleep at a time and the restart guard (engine/powerctl.py, js/power.js)",
    "trayFree": "Settings > Performance > Free memory in the tray (pagefree.py)",
    "monitor.health": "Live Monitor > Health: Windows' event log and device problems",
    "health.antivirus": "Home's health card: the antivirus row",
    # Program Updater (phase 2.1): Windows' sources; elsewhere the system's package managers (platform/<os>/packages.py)
    "updater.winget": "Program Updater with winget, Windows Update (pause, history), Defender and pinning versions",
    "updater.store": "Program Updater > Store (Microsoft Store apps)",
    # Super Optimizer (4.3.0): Cleanup and Startup exist everywhere; these tabs are Windows' only for now
    "optimizer.services": "Super Optimizer > Services",
    "optimizer.registry": "Super Optimizer > Registry (the registry cleaner)",
    "optimizer.repair": "Super Optimizer > Repair (Windows: SFC, DISM, chkdsk, network; macOS / Linux since 4.3.0: their own checks)",
    "optimizer.performance": "Super Optimizer > Performance (power plan, visual effects, background apps; Linux since "
                             "4.3.0: power-profiles-daemon's profile)",
    "optimizer.debloat": "Super Optimizer > Debloat (engine/debloat.py)",
    # Privacy & Security (4.3.0): Protection, Network and App permissions exist everywhere; these are Windows' only
    "privacy.tracking": "Privacy & Security > Tracking (Windows' telemetry and ads settings)",
    "privacy.persistence": "Privacy & Security > Auto-starts (and Settings' list of trusted auto-starts)",
    "privacy.quickScan": "Privacy & Security > Protection's Microsoft Defender quick scan",
    # Program Remover (4.3.0): Programs, Batch, Quarantine and History exist everywhere; these are Windows' only
    "remover.watch": "Program Remover > Watched install (snapshots of files, registry, services and tasks)",
    "remover.hunter": "Program Remover > Hunter mode (the program behind a window or an .exe)",
    "remover.restorePoint": "Program Remover > a restore point before uninstalling",
    "updater.components": "Program Updater > Components (.NET, Visual C++, WebView2, the BIOS card)",
    "updater.dev": "Program Updater > Development (pip, npm, Git, WSL)",
    # App Hangar (4.3.0): winget's options; elsewhere Homebrew / Flathub install the one way they have
    "hangar.scope": "App Hangar > Install for (just me / everyone), administrator mode and the installer's own window",
    # sensors (plan 2.6)
    "sensors.cpuTemp": "the processor temperature can be read without administrator rights (Windows: ACPI or a "
                       "hardware monitor; Linux: hwmon). macOS: not without root, the interface says so",
}

_POSIX_FEATURES = {
    "customChrome": False, "trayPanel": False, "widget": True, "admin": False, "settings.alwaysAdmin": False,
    "autostart": True, "selfUpdate": True, "taskbarProgress": False, "profiles": False, "cpuTempOffer": False,
    "monitor.dns": False, "monitor.batteryReport": True, "storage.fastScan": False, "storage.restore": True,
    "health": True, "health.restorePoints": False, "weekly": True, "backups": False,
    "settings.tools": False, "power": False, "trayFree": False, "monitor.health": False, "health.antivirus": False,
    "updater.winget": False, "updater.store": False, "updater.components": False, "updater.dev": False,
    "hangar.scope": False,
    "optimizer.services": False, "optimizer.registry": False, "optimizer.repair": True,
    "optimizer.performance": False, "optimizer.debloat": False,
    "privacy.tracking": False, "privacy.persistence": False, "privacy.quickScan": False,
    "remover.watch": False, "remover.hunter": False, "remover.restorePoint": False,
    "sensors.cpuTemp": False,
}
_TABLE = {
    "windows": ({m: True for m in MODULES}, {f: True for f in FEATURES}),
    "macos": ({m: m in PORTABLE_MODULES or m in PHASE2_MODULES for m in MODULES}, dict(_POSIX_FEATURES)),
    # plan 2.6: hwmon gives the processor's (and the cards', the drives') temperatures without root
    "linux": ({m: m in PORTABLE_MODULES or m in PHASE2_MODULES for m in MODULES},
              dict(_POSIX_FEATURES, **{"sensors.cpuTemp": True, "optimizer.performance": True})),
}

# Every engine module (stellarhub/engine/<name>.py or package) -> what lets the interface call it through
# SH.engine / SH.job: True (always), False (never outside Windows) or a module id / feature key above. On Windows every
# module is allowed whatever this says. tests/test_caps.py checks that every file in stellarhub/engine/ is listed.
ENGINE = {
    "adl": "cpuTempOffer", "appx": False, "authenticode": False, "autopilot": "autopilot", "backups": "backups",
    "benchmark": "benchmark", "debloat": "optimizer.debloat", "drivers": "drivers", "fakepc": True, "hangar": "hangar",
    "health": "health", "jobs": True, "lhm": "cpuTempOffer", "monitor": "monitor", "ntfs": "storage.fastScan",
    "optimizer": "optimizer", "optimizer_posix": "optimizer", "pcfit": True, "powerctl": False, "privacy": "privacy", "privacy_posix": "privacy", "profiles": "profiles", "ps": False,
    "removal": False, "remover": "remover", "remover_posix": "remover", "secstatus": False, "selfupdate": "selfUpdate",
    "sensors": "cpuTempOffer", "startapps": False, "storage": "storage", "system": "home",
    "telemetry": True, "updater": "updater", "weekly": "weekly", "wevt": False, "wingetfail": "updater.winget",
    "wlan": False, "wmi": False,
}

_NAMES = {"windows": "Windows", "macos": "macOS", "linux": "Linux"}


def table(os_name):
    """The capabilities of system `os_name` ("windows" | "macos" | "linux") without its osName: pure data, for tests
    and for current(). A fresh copy each call."""
    mods, feats = _TABLE[os_name]
    return {"os": os_name, "osName": _NAMES[os_name], "modules": dict(mods), "features": dict(feats)}


def _os_name():
    """The system's name for texts ("macOS 15.1", "Ubuntu 24.04.1 LTS"); cheap: no process is started."""
    try:
        if OS == "macos":
            import platform as _std
            v = _std.mac_ver()[0]
            return f"macOS {v}" if v else "macOS"
        if OS == "linux":
            for p in ("/etc/os-release", "/usr/lib/os-release"):
                try:
                    with open(p, encoding="utf-8") as fh:
                        for line in fh:
                            if line.startswith("PRETTY_NAME="):
                                name = line.split("=", 1)[1].strip().strip('"').strip("'")
                                if name:
                                    return name
                except OSError:
                    continue
    except Exception:  # noqa: BLE001  a name for texts: never worth an error
        pass
    return _NAMES[OS]


_current = []


def current():
    """This system's capabilities (computed once): what Api.info() sends as `caps`."""
    if not _current:
        c = table(OS)
        c["osName"] = _os_name()
        _current.append(c)
    return _current[0]


def has(key, os_name=None):
    """True if module id or feature `key` exists on this system (or on `os_name`). Unknown keys: False outside
    Windows, True on Windows (nothing new is ever hidden there)."""
    os_name = os_name or OS
    if os_name == "windows":
        return True
    mods, feats = _TABLE[os_name]
    if key in mods:
        return mods[key]
    return bool(feats.get(key, False))


def module_allowed(name, os_name=None):
    """May the interface call engine module `name` (SH.engine / SH.job)? Always True on Windows. Elsewhere by ENGINE;
    a module not listed there is refused."""
    os_name = os_name or OS
    if os_name == "windows":
        return True
    gate = ENGINE.get(name, False)
    if isinstance(gate, bool):
        return gate
    return has(gate, os_name)
