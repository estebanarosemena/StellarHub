"""Linux junk cleaner (4.3.0): the closed list of folders; the rules and the work are platform/posix/clean.py.

Sources for the list: the XDG base directories (the user's cache in $XDG_CACHE_HOME, ~/.cache by default; the Trash
in $XDG_DATA_HOME/Trash per the freedesktop.org Trash spec; thumbnails in ~/.cache/thumbnails per the thumbnail spec),
each browser's cache folders, Flatpak apps' own caches (~/.var/app/<id>/cache), and BleachBit's / Mole's cleaners as a
reference only. Nothing here asks for the administrator password: what root owns (the journal, the package caches)
is not touched. In /tmp and /var/tmp only the user's own entries are listed."""
import os

from ..posix import clean as _c

TEMP_GRACE_DAYS, GRACE_CHOICES = _c.TEMP_GRACE_DAYS, _c.GRACE_CHOICES

_CHROMIUM_SUBS = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache",
                  "GrShaderCache", "ShaderCache", "Service Worker/CacheStorage", "Service Worker/ScriptCache")


def _xdg(var, default):
    v = os.environ.get(var) or ""
    return v if os.path.isabs(v) else os.path.join(os.path.expanduser("~"), default)


def _chromium(label, cache, config, proc, flatpak=None):
    cfg, cch = _xdg("XDG_CONFIG_HOME", ".config"), _xdg("XDG_CACHE_HOME", ".cache")
    globs = [os.path.join(cfg, config, prof, s)
             for prof in ("Default", "Profile *", "Guest Profile", "System Profile") for s in _CHROMIUM_SUBS]
    roots = [os.path.join(cch, cache)]
    if flatpak:   # the same browser from Flathub keeps its cache inside its own folder
        roots.append(os.path.join(os.path.expanduser("~"), ".var", "app", flatpak, "cache", cache))
    return {"label": label, "group": "Browsers", "process": proc, "default": True, "roots": roots, "globs": globs,
            "desc": "Page, code and GPU cache. Doesn't touch passwords, history or tabs."}


def categories():
    home = os.path.expanduser("~")
    cch, data, cfg = _xdg("XDG_CACHE_HOME", ".cache"), _xdg("XDG_DATA_HOME", ".local/share"), _xdg("XDG_CONFIG_HOME", ".config")
    taken = ("thumbnails", "google-chrome", "chromium", "BraveSoftware", "microsoft-edge", "mozilla", "opera",
             "spotify", "stellarhub", "StellarHub", "fontconfig", "flatpak")
    c = {
        "user_caches": {"label": "App caches", "group": "System", "temp": True, "default": True,
                        "roots": [cch], "skipNames": taken,
                        "desc": "What apps keep in ~/.cache to start faster. Folders used recently or by an open app are kept."},
        "thumbs": {"label": "Thumbnail cache", "group": "System", "default": True,
                   "roots": [os.path.join(cch, "thumbnails")],
                   "desc": "Your file manager makes them again when you open folders."},
        "tmp": {"label": "Temporary files", "group": "System", "temp": True, "mine": True, "default": True,
                "roots": ["/tmp", "/var/tmp"],
                "desc": "Your own files in /tmp and /var/tmp. Folders used recently or by an open program are kept."},
        "flatpak_caches": {"label": "Flatpak app caches", "group": "Apps", "temp": True, "default": True,
                           "globs": [os.path.join(home, ".var", "app", "*", "cache")],
                           "skipNames": ("google-chrome", "chromium", "BraveSoftware", "microsoft-edge", "mozilla"),
                           "desc": "The caches of apps installed from Flathub. Folders used recently or by an open app are kept."},
        "chrome": _chromium("Google Chrome", "google-chrome", "google-chrome", ["chrome"], "com.google.Chrome"),
        "chromium": _chromium("Chromium", "chromium", "chromium", ["chromium", "chromium-browser"], "org.chromium.Chromium"),
        "edge": _chromium("Microsoft Edge", "microsoft-edge", "microsoft-edge", ["msedge"], "com.microsoft.Edge"),
        "brave": _chromium("Brave", os.path.join("BraveSoftware", "Brave-Browser"), os.path.join("BraveSoftware", "Brave-Browser"),
                           ["brave"], "com.brave.Browser"),
        "firefox": {"label": "Firefox", "group": "Browsers", "process": ["firefox", "firefox-bin"], "default": True,
                    "globs": [os.path.join(cch, "mozilla", "firefox", "*", "cache2"),
                              os.path.join(cch, "mozilla", "firefox", "*", "startupCache"),
                              os.path.join(home, ".var", "app", "org.mozilla.firefox", "cache", "mozilla", "firefox", "*", "cache2")],
                    "desc": "Page and startup cache."},
        "discord": {"label": "Discord", "group": "Apps", "process": ["Discord", "discord"], "default": True,
                    "roots": [os.path.join(cfg, "discord", s) for s in ("Cache", "Code Cache", "GPUCache")] +
                             [os.path.join(home, ".var", "app", "com.discordapp.Discord", "config", "discord", s)
                              for s in ("Cache", "Code Cache", "GPUCache")],
                    "desc": "Images and videos you've already seen."},
        "spotify": {"label": "Spotify", "group": "Apps", "process": ["spotify"], "default": False,
                    "roots": [os.path.join(cch, "spotify")],
                    "desc": "Cached songs that aren't downloaded for offline listening."},
        "steam_web": {"label": "Steam (built-in browser)", "group": "Apps", "process": ["steam", "steamwebhelper"],
                      "default": True, "roots": [os.path.join(data, "Steam", "config", "htmlcache")],
                      "desc": "Store and community cache."},
        "trash": {"label": "Trash", "group": "System", "trash": True, "default": False,
                  "roots": [os.path.join(data, "Trash", "files"), os.path.join(data, "Trash", "info"),
                            os.path.join(data, "Trash", "expunged")],
                  "desc": "Things you deleted. Once emptied, they can't be recovered."},
    }
    for k, v in c.items():
        v["id"] = k
        v.setdefault("desc", "")
    return c


def scan(days=TEMP_GRACE_DAYS, exclude=(), on_item=None):
    return _c.scan(categories(), days, exclude, on_item)


def clean(ids, days=TEMP_GRACE_DAYS, exclude=(), cancel=None, on_progress=None):
    return _c.clean(categories(), ids, days, exclude, cancel, on_progress)
