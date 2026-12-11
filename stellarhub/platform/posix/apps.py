"""macOS and Linux (shared): where App Hangar finds, checks and installs apps (4.3.0). The two systems' packages
modules (platform/macos/packages.py, platform/linux/packages.py) answer engine/hangar.py with these.

  macOS: Homebrew. Casks (apps) and a few formulae (git, gh, python, node, go, uv, rustup, powershell).
  Linux: Flathub through Flatpak, in the user's own installation (no password, no root); a few developer tools
         from the distribution (PackageKit, or pacman on Arch), where polkit asks for the password.

An app is named by a reference with its source in front, which is also its id in App Hangar when it is not in the
curated catalog:
  cask:<token>                  formula:<name>                 flatpak:<application id>
  native:<binary>:<deb>|<rpm>|<arch>|<suse>   (the package's name in each family; the binary says it is there)

Rules (as the Program Updater's, posix/packages.py):
- Looking is read-only and never asks for a password: brew list / search / info, flatpak list / search / remotes.
- Installing runs only a reference the page sent after the user chose it, checked against its source's own format
  first; no shell ever runs one. Homebrew never runs as root: a cask whose installer is a .pkg needs the password
  (sudo), which StellarHub never handles: such an app is not started here, the row offers Terminal with the command
  (copied, for the user to paste). Flatpak installs in the user's installation; the distribution's packages and
  installing Flatpak itself go through polkit (PackageKit, pkexec), the system's own password window.
- A missing tool is found=False with what to do (setup), never an exception."""
import json
import os
import re
import shlex
import subprocess

from ...i18n import tr
from . import packages as P

# ---------------------------------------------------------------------------------------------------- references
_BREW_TOKEN = re.compile(r"^[a-z0-9][a-z0-9@+._-]{0,127}$")
# Flatpak application ids: at least three parts (org.mozilla.firefox), letters, digits, "_" and "-"
_FLAT_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,}$")
_BIN = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,40}$")
FAMILIES = ("deb", "rpm", "arch", "suse")
FLATHUB_REPO = "https://dl.flathub.org/repo/flathub.flatpakrepo"
FLATHUB_ICON = "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/{}.png"
BREW_INSTALL = '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'


def parse_ref(ref):
    """(kind, value) of a reference, or None when it isn't one App Hangar can use. value: the token / name / app id;
    for native, {"bin": ..., "deb": ..., "rpm": ..., "arch": ..., "suse": ...} ("" where the family has none)."""
    if not isinstance(ref, str) or len(ref) > 300:
        return None
    kind, _, rest = ref.partition(":")
    if kind in ("cask", "formula"):
        return (kind, rest) if _BREW_TOKEN.match(rest) else None
    if kind == "flatpak":
        return (kind, rest) if _FLAT_ID.match(rest) and len(rest) <= 255 else None
    if kind == "native":
        b, _, names = rest.partition(":")
        parts = names.split("|")
        if not _BIN.match(b) or len(parts) != len(FAMILIES):
            return None
        if not all(n == "" or P._PK_NAME.match(n) for n in parts) or not any(parts):
            return None
        return kind, {"bin": b, **dict(zip(FAMILIES, parts))}
    return None


def family(text=None):
    """The Linux family whose package names apply: "deb" | "rpm" | "arch" | "suse" | None, from /etc/os-release's
    ID and ID_LIKE (text: its contents, for tests)."""
    if text is None:
        text = ""
        for p in ("/etc/os-release", "/usr/lib/os-release"):
            try:
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
                break
            except OSError:
                continue
    words = set()
    for ln in text.splitlines():
        k, _, v = ln.partition("=")
        if k.strip() in ("ID", "ID_LIKE"):
            words |= set(v.strip().strip('"').strip("'").lower().split())
    if words & {"arch", "archlinux", "manjaro", "endeavouros"}:
        return "arch"
    if words & {"suse", "opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles"}:
        return "suse"
    if words & {"debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin", "raspbian"}:
        return "deb"
    if words & {"fedora", "rhel", "centos", "rocky", "almalinux", "nobara"}:
        return "rpm"
    return None


def _lines(text):
    return [x.strip() for x in (text or "").splitlines() if x.strip()]


def _cancelled(job):
    return job is not None and getattr(job, "cancelled", False)


# ---------------------------------------------------------------------------------------------------- macOS: Homebrew
def parse_cask_info(text):
    """`brew info --json=v2 --cask <tokens>` -> {token: {"name", "desc", "version", "apps": [".app names"],
    "pkg": the installer is a .pkg (it asks for the password)}}."""
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {}
    out = {}
    for c in data.get("casks") or []:
        tok = c.get("token") if isinstance(c, dict) else None
        if not isinstance(tok, str) or not _BREW_TOKEN.match(tok):
            continue
        apps, pkg = [], False
        for art in c.get("artifacts") or []:
            if not isinstance(art, dict):
                continue
            if "pkg" in art:
                pkg = True
            for a in art.get("app") or []:
                if isinstance(a, str) and a.endswith(".app") and "/" not in a:
                    apps.append(a)
        names = c.get("name") if isinstance(c.get("name"), list) else []
        ver = c.get("version")
        out[tok] = {"name": str(names[0]) if names else tok, "desc": str(c.get("desc") or ""),
                    "version": "" if ver in (None, "latest") else str(ver).split(",")[0], "apps": apps, "pkg": pkg}
    return out


def _app_dirs():
    return ("/Applications", os.path.expanduser("~/Applications"))


def brew_installed(job=None, refs=()):
    """(the references installed, error or None): what Homebrew installed, plus the catalog's casks whose app is
    already in /Applications or ~/Applications (put there by hand or by the app's own installer)."""
    brew = P.which("brew")
    if not brew:
        return set(), None
    got, err = set(), None
    for kind in ("cask", "formula"):
        code, out, e = P.run([brew, "list", f"--{kind}", "-1"], timeout=90)
        if code is None or code != 0:
            err = P.last_line(e, out) or "brew"
            continue
        got |= {f"{kind}:{t}" for t in _lines(out) if _BREW_TOKEN.match(t)}
    if _cancelled(job):
        return got, err
    want = [r.split(":", 1)[1] for r in refs if isinstance(r, str) and r.startswith("cask:") and r not in got
            and parse_ref(r)]
    if want:
        code, out, _e = P.run([brew, "info", "--json=v2", "--cask", *want], timeout=120)
        if code == 0:
            for tok, inf in parse_cask_info(out).items():
                if any(os.path.isdir(os.path.join(d, a)) for a in inf["apps"] for d in _app_dirs()):
                    got.add(f"cask:{tok}")
    return got, err


def clean_query(q):
    """The words searched for: at most 60 characters, no "/" (brew reads /.../ as a regular expression) and no
    leading "-" (an option)."""
    q = re.sub(r"\s+", " ", str(q or "").replace("/", " ")).strip().lstrip("-").strip()
    return q[:60]


def brew_search(job, query, limit=40):
    """{"q", "items": [{id, name, version, source, desc}], "more"}: Homebrew's casks whose name matches."""
    brew, q = P.which("brew"), clean_query(query)
    if not brew or len(q) < 2:
        return {"q": q, "items": [], "more": 0}
    code, out, err = P.run([brew, "search", "--cask", q], timeout=90)
    toks = [t for t in _lines(out) if _BREW_TOKEN.match(t)]
    if code not in (0, 1) and not toks:
        raise RuntimeError(P.last_line(err, out) or "brew search")
    if _cancelled(job) or not toks:
        return {"q": q, "items": [], "more": 0}
    info = {}
    c, o, _e = P.run([brew, "info", "--json=v2", "--cask", *toks[:limit]], timeout=90)
    if c == 0:
        info = parse_cask_info(o)
    items = []
    for t in toks[:limit]:
        i = info.get(t) or {}
        items.append({"id": f"cask:{t}", "name": i.get("name") or t, "version": i.get("version") or "",
                      "source": "brew", "desc": i.get("desc") or "", "pw": bool(i.get("pkg"))})
    return {"q": q, "items": items, "more": max(0, len(toks) - limit)}


_SUDO = re.compile(r"sudo: (a terminal is required|a password is required|no tty present)|"
                   r"sudo: \d+ incorrect password|askpass", re.I)
_ALREADY_APP = re.compile(r"already an? (App|Binary|Font|Pkg) at|is already installed", re.I)


def brew_install(job, kind, tok, on_line=None):
    """(state, message, extra) for `brew install --cask|--formula <tok>`. A cask with a .pkg installer is not
    started (its sudo would fail without a terminal, after the download): extra {"terminal": True}."""
    brew = P.which("brew")
    if not brew:
        return "fail", tr("Homebrew isn't installed."), {}
    age = P._brew_lists_age(brew)
    if age is None or age > P.BREW_FRESH:
        P.run([brew, "update", "--quiet"], timeout=90)
    if _cancelled(job):
        return "cancel", None, {}
    if kind == "cask":
        c, o, _e = P.run([brew, "info", "--json=v2", "--cask", tok], timeout=60)
        inf = parse_cask_info(o).get(tok) if c == 0 else None
        if inf and inf["pkg"]:
            return "fail", tr("This app's installer asks for your password."), {"terminal": True}
    code, out = P.stream([brew, "install", f"--{kind}", tok], job, on_line, timeout=3600)
    if code == 0:
        return "done", None, {}
    if code is None and _cancelled(job):
        return "cancel", None, {}
    if _SUDO.search(out or ""):
        return "fail", tr("This app's installer asks for your password."), {"terminal": True}
    if _ALREADY_APP.search(out or ""):
        return "skip", tr("Already installed"), {}
    return "fail", P.last_line(out) or tr("Failed"), {}


def open_terminal(command):
    """Copy `command` (a shell line) and open Terminal for the user to paste it (Terminal can't be handed a line to
    type without running it, short of Accessibility permissions). {"ok": bool, "cmd": command, "copied": bool}."""
    copied = False
    try:
        copied = subprocess.run(["/usr/bin/pbcopy"], input=command.encode("utf-8"), timeout=10,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        ok = subprocess.run(["/usr/bin/open", "-a", "Terminal"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    return {"ok": ok, "cmd": command, "copied": copied}


def brew_command(kind, tok):
    brew = P.which("brew") or "brew"
    return " ".join(shlex.quote(a) for a in (brew, "install", f"--{kind}", tok))


# ---------------------------------------------------------------------------------------------------- Linux: Flatpak
def parse_remotes(text):
    """`flatpak remotes --columns=name,options` -> {name: "user" | "system"} (the user's wins when both)."""
    out = {}
    for ln in _lines(text):
        c = [x.strip() for x in ln.split("\t")]
        if not c[0] or c[0].lower() == "name":
            continue
        opts = c[1].lower() if len(c) > 1 else ""
        scope = "user" if "user" in opts else "system"
        if out.get(c[0]) != "user":
            out[c[0]] = scope
    return out


def flathub(fp=None):
    """"user" | "system" | None: where the remote called flathub is."""
    fp = fp or P.which("flatpak")
    if not fp:
        return None
    code, out, _e = P.run([fp, "remotes", "--columns=name,options"], timeout=30)
    return parse_remotes(out).get("flathub") if code == 0 else None


def parse_flatpak_apps(text):
    """`flatpak list --app --columns=application` (or with more columns) -> {app ids}."""
    out = set()
    for ln in _lines(text):
        a = ln.split("\t")[0].strip()
        if _FLAT_ID.match(a):
            out.add(a)
    return out


def parse_flatpak_search(text):
    """`flatpak search --columns=application,name,description,version,remotes <q>` -> rows from Flathub."""
    rows, seen = [], set()
    for ln in _lines(text):
        c = [x.strip() for x in ln.split("\t")] + [""] * 5
        app, name, desc, ver, remotes = c[:5]
        if not _FLAT_ID.match(app) or app in seen or app.lower() == "application id":
            continue
        if remotes and "flathub" not in [r.strip() for r in remotes.split(",")]:
            continue
        seen.add(app)
        rows.append({"id": f"flatpak:{app}", "name": name or app, "version": ver, "source": "flathub", "desc": desc})
    return rows


def flatpak_search(job, query, limit=40):
    fp, q = P.which("flatpak"), clean_query(query)
    if not fp or len(q) < 2:
        return {"q": q, "items": [], "more": 0}
    code, out, err = P.run([fp, "search", "--columns=application,name,description,version,remotes", q], timeout=90)
    if code is None or (code != 0 and not out.strip()):
        if code is not None and re.search(r"no matches", (err or "") + (out or ""), re.I):
            return {"q": q, "items": [], "more": 0}
        raise RuntimeError(P.last_line(err, out) or "flatpak search")
    rows = parse_flatpak_search(out)
    return {"q": q, "items": rows[:limit], "more": max(0, len(rows) - limit)}


def add_flathub(fp, on_line=None):
    """Adds Flathub to the user's installation (no root) and fetches its app list for searching. (ok, message)."""
    code, out = P.stream([fp, "remote-add", "--user", "--if-not-exists", "flathub", FLATHUB_REPO], None, on_line,
                         timeout=180)
    if code != 0:
        return False, P.last_line(out) or tr("Couldn't add Flathub.")
    P.stream([fp, "update", "--appstream", "--user", "flathub"], None, on_line, timeout=300)
    return True, None


def flatpak_install(job, app, on_line=None):
    fp = P.which("flatpak")
    if not fp:
        return "fail", tr("Flatpak isn't installed."), {}
    code, out, _e = P.run([fp, "list", "--app", "--columns=application"], timeout=60)
    if code == 0 and app in parse_flatpak_apps(out):
        return "skip", tr("Already installed"), {}
    rems = {}
    c, o, _e = P.run([fp, "remotes", "--columns=name,options"], timeout=30)
    if c == 0:
        rems = parse_remotes(o)
    if rems.get("flathub") != "user":
        ok, msg = add_flathub(fp, on_line)
        if not ok:
            return "fail", msg, {}
    if _cancelled(job):
        return "cancel", None, {}
    code, out = P.stream([fp, "install", "--user", "-y", "--noninteractive", "flathub", app], job, on_line,
                         timeout=7200)
    if code == 0:
        return "done", None, {}
    if code is None and _cancelled(job):
        return "cancel", None, {}
    if re.search(r"already installed", out or "", re.I):
        return "skip", tr("Already installed"), {}
    if re.search(r"no remote refs found|nothing matches|not found", out or "", re.I):
        return "fail", tr("Flathub doesn't have this app."), {}
    return "fail", P.last_line(out) or tr("Failed"), {}


# ---------------------------------------------------------------------------------------------------- Linux: the distribution
def native_command(name, fam=None):
    """argv that installs distribution package `name` (polkit / pkexec ask for the password), or (None, reason)."""
    fam = fam or family()
    if fam == "arch":
        pacman, pkexec = P.which("pacman"), P.which("pkexec")
        if not pacman:
            return None, tr("pacman isn't installed.")
        if not pkexec:
            return None, tr("pkexec isn't installed, so StellarHub can't ask for permission.")
        return [pkexec, pacman, "-S", "--needed", "--noconfirm", name], None
    cli_name, cli = P.packagekit_client()
    if cli_name == "pkgcli":
        return [cli, "--yes", "--no-color", "install", name], None
    if cli_name == "pkcon":
        return [cli, "--plain", "--noninteractive", "install", name], None
    return None, tr("PackageKit isn't installed.")


def native_install(job, spec, on_line=None, fam=None):
    fam = fam or family()
    name = spec.get(fam) if fam else ""
    if not name:
        return "fail", tr("This app isn't available for this Linux."), {}
    if P.which(spec["bin"]):
        return "skip", tr("Already installed"), {}
    argv, why = native_command(name, fam)
    if not argv:
        return "fail", why, {}
    code, out = P.stream(argv, job, on_line, timeout=3600)
    if code == 0:
        return "done", None, {}
    if code == 5 and argv[-2] == "install" and "pkcon" in os.path.basename(argv[0]):
        return "skip", tr("Already installed"), {}   # pkcon: nothing to do
    if code is None and _cancelled(job):
        return "cancel", None, {}
    if code in (126, 127) or re.search(r"not authori[sz]ed|authentication|authoriz|permission denied", out or "", re.I):
        return "fail", tr("You didn't give permission, so nothing was installed."), {}
    return "fail", P.last_line(out) or tr("Failed"), {}


def native_installed(refs):
    out = set()
    for r in refs:
        p = parse_ref(r)
        if p and p[0] == "native" and P.which(p[1]["bin"]):
            out.add(r)
    return out
