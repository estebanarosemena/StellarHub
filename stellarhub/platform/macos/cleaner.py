"""macOS junk cleaner (4.3.0): the closed list of folders; the rules and the work are platform/posix/clean.py.

Sources for the list: Apple's own folder layout (~/Library/Caches and ~/Library/Logs are the user's caches and logs),
each browser's cache folders, and Mole's rules (github.com/tw93/Mole, GPLv3: caches, logs, Trash; skip what can't be
proven safe), used as a reference only. Nothing here asks for the administrator password. Apple's own caches
(com.apple.*) are left to macOS; the Trash needs Full Disk Access to be read (TCC), and says so when it hasn't."""
import os

from ..posix import clean as _c

TEMP_GRACE_DAYS, GRACE_CHOICES = _c.TEMP_GRACE_DAYS, _c.GRACE_CHOICES

# first-level names of ~/Library/Caches that another category cleans (browsers, apps) or that macOS keeps itself
_TAKEN = ("Google", "com.google.Chrome", "Microsoft Edge", "com.microsoft.edgemac", "BraveSoftware",
          "com.brave.Browser", "Firefox", "org.mozilla.firefox", "com.operasoftware.Opera", "com.spotify.client",
          "com.hnc.Discord", "com.valvesoftware.steam", "com.apple.*", "CloudKit", "FamilyCircle", "GeoServices",
          "familycircled", "com.stellarhub.*", "StellarHub")
_CHROMIUM_SUBS = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache",
                  "GrShaderCache", "ShaderCache", "Service Worker/CacheStorage", "Service Worker/ScriptCache")


def _chromium(label, caches, support, proc):
    lib = os.path.join(os.path.expanduser("~"), "Library")
    globs = [os.path.join(lib, "Application Support", support, prof, s)
             for prof in ("Default", "Profile *", "Guest Profile", "System Profile") for s in _CHROMIUM_SUBS]
    return {"label": label, "group": "Browsers", "process": proc, "default": True,
            "roots": [os.path.join(lib, "Caches", caches)], "globs": globs,
            "desc": "Page, code and GPU cache. Doesn't touch passwords, history or tabs."}


def categories():
    lib = os.path.join(os.path.expanduser("~"), "Library")
    sup = os.path.join(lib, "Application Support")
    c = {
        "user_caches": {"label": "App caches", "group": "System", "temp": True, "default": True,
                        "roots": [os.path.join(lib, "Caches")], "skipNames": _TAKEN,
                        "desc": "What apps keep in Library > Caches to start faster. Folders used recently or by an open app are kept."},
        "logs": {"label": "App logs", "group": "System", "temp": True, "default": True,
                 "roots": [os.path.join(lib, "Logs")], "skipNames": ("DiagnosticReports",),
                 "desc": "Records apps write as they work. Only old ones go."},
        "crash": {"label": "Crash reports", "group": "System", "default": True,
                  "roots": [os.path.join(lib, "Logs", "DiagnosticReports")],
                  "desc": "Reports of apps that crashed. Only useful for debugging."},
        "chrome": _chromium("Google Chrome", os.path.join("Google", "Chrome"), os.path.join("Google", "Chrome"), ["Google Chrome"]),
        "edge": _chromium("Microsoft Edge", "Microsoft Edge", "Microsoft Edge", ["Microsoft Edge"]),
        "brave": _chromium("Brave", os.path.join("BraveSoftware", "Brave-Browser"), os.path.join("BraveSoftware", "Brave-Browser"), ["Brave Browser"]),
        "firefox": {"label": "Firefox", "group": "Browsers", "process": ["firefox"], "default": True,
                    "globs": [os.path.join(lib, "Caches", "Firefox", "Profiles", "*", "cache2"),
                              os.path.join(lib, "Caches", "Firefox", "Profiles", "*", "startupCache")],
                    "desc": "Page and startup cache."},
        "opera": {"label": "Opera", "group": "Browsers", "process": ["Opera"], "default": True,
                  "roots": [os.path.join(lib, "Caches", "com.operasoftware.Opera")], "desc": "Page cache."},
        "discord": {"label": "Discord", "group": "Apps", "process": ["Discord"], "default": True,
                    "roots": [os.path.join(sup, "discord", s) for s in ("Cache", "Code Cache", "GPUCache")],
                    "desc": "Images and videos you've already seen."},
        "spotify": {"label": "Spotify", "group": "Apps", "process": ["Spotify"], "default": False,
                    "roots": [os.path.join(lib, "Caches", "com.spotify.client")],
                    "desc": "Cached songs that aren't downloaded for offline listening."},
        "steam_web": {"label": "Steam (built-in browser)", "group": "Apps", "process": ["steam_osx", "Steam Helper"],
                      "default": True, "roots": [os.path.join(sup, "Steam", "config", "htmlcache")],
                      "desc": "Store and community cache."},
        "xcode": {"label": "Xcode build files", "group": "Developer", "process": ["Xcode"], "default": False,
                  "roots": [os.path.join(lib, "Developer", "Xcode", "DerivedData")],
                  "desc": "Xcode builds them again; the next build of each project takes longer."},
        "trash": {"label": "Trash", "group": "System", "trash": True, "default": False,
                  "roots": [os.path.join(os.path.expanduser("~"), ".Trash")],
                  "desc": "Things you deleted. Once emptied, they can't be recovered."},
    }
    trash = c["trash"]["roots"][0]
    if os.path.isdir(trash):
        try:
            os.listdir(trash)
        except PermissionError:       # TCC: without Full Disk Access the Trash can't even be listed
            c["trash"]["refused"] = "macOS lets StellarHub see the Trash only with Full Disk Access (System Settings > Privacy & Security)."
    for k, v in c.items():
        v["id"] = k
        v.setdefault("desc", "")
    return c


def scan(days=TEMP_GRACE_DAYS, exclude=(), on_item=None):
    return _c.scan(categories(), days, exclude, on_item)


def clean(ids, days=TEMP_GRACE_DAYS, exclude=(), cancel=None, on_progress=None):
    return _c.clean(categories(), ids, days, exclude, cancel, on_progress)
