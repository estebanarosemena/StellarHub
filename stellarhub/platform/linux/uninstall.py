"""Linux: the Program Remover's apps (4.3.0), from four places, each removed its own way:
  - Flatpak (user's or system's installation): `flatpak uninstall` (the system's asks for the password itself);
    its data is ~/.var/app/<id>, offered by the leftover scan.
  - Snap: `snap remove` (snapd asks for the password itself); its data is ~/snap/<name>.
  - AppImage (a file in ~/Applications, ~/AppImages, ~/Apps, ~/.local/bin, ~/Downloads): the file and the menu
    entry that points at it go to the Trash.
  - The distribution's packages that put an app in the menu (/usr/share/applications): what removing it would take
    with it is SIMULATED first (apt-get -s, rpm -e --test, pacman -Rp, all without root); a removal that would take
    a protected package (essential, the desktop, a metapackage) is refused; then pkexec runs the removal (the
    system's password window). openSUSE: no simulation without root, so it is not removed from here.
Nothing here runs a shell; package names and ids are checked against their format before any command."""
import os
import re

from ...i18n import tr
from ..posix import apps as A
from ..posix import packages as P
from ..posix import uninstall as U

FLATPAK_ID = re.compile(r"\A[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+){2,}\Z")
SNAP_NAME = re.compile(r"\A[a-z0-9][a-z0-9-]{0,39}\Z")
PKG_NAME = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9+._@-]*\Z")
# runtimes and parts of the system that come as snaps: not apps
SNAP_SKIP = re.compile(r"^(core\d*|bare|snapd|snapd-desktop-integration|gtk-common-themes|gtk2-common-themes|"
                       r"gnome-\d+-\d+|gnome-3-\d+-\d+|kde-frameworks-\d+.*|mesa-\d+.*|.*-themes|firmware-updater|"
                       r"desktop-security-center|prompting-client|snap-store)$")
# never removed from here: the desktop and what holds the system up
CORE = re.compile(r"^(gnome-shell|gnome-session.*|gnome-control-center|gnome-settings-daemon|gdm3?|nautilus|"
                  r"plasma-.*|kwin.*|sddm|lightdm|xfce4-session|xfce4-panel|xfdesktop4|cinnamon.*|mate-session.*|"
                  r"systemd.*|xorg.*|xserver-xorg.*|xwayland|network-manager.*|networkmanager.*|pipewire.*|"
                  r"pulseaudio|polkit.*|policykit.*|dbus.*|sudo|apt|dpkg|dnf|rpm|pacman|zypper|packagekit.*|"
                  r"flatpak|snapd|.*-desktop|.*-desktop-.*|task-.*|ubuntu-.*|linux-.*|kernel.*|grub.*|"
                  r"gnome-terminal|konsole|software-properties-.*|update-manager|update-notifier|yelp|"
                  r"gnome-software|plasma-discover|discover|coreutils|bash|login|passwd|base-files|base-passwd)$")
APPIMAGE_DIRS = ("Applications", "AppImages", "Apps", ".local/bin", "Downloads", "bin")
DATA_DIRS = (".config", ".local/share", ".cache", ".local/state")


def allowed_under():
    h = U.home()
    return [os.path.join(h, d) for d in (".var/app", "snap") + DATA_DIRS]


# ============================================================================================ Flatpak
def parse_flatpak_list(text):
    """[(id, name, version, installation)] from `flatpak list --app --columns=application,name,version,installation`."""
    out = []
    for line in (text or "").splitlines():
        f = [x.strip() for x in line.split("\t")]
        if f and FLATPAK_ID.match(f[0]):
            out.append((f[0], (f[1] if len(f) > 1 else "") or f[0].rsplit(".", 1)[-1],
                        f[2] if len(f) > 2 else "", (f[3] if len(f) > 3 else "") or "user"))
    return out


def flatpaks():
    fp = P.which("flatpak")
    if not fp:
        return []
    code, out, _e = P.run([fp, "list", "--app", "--columns=application,name,version,installation"], timeout=60)
    if code != 0:
        return []
    h = U.home()
    res = []
    for app, name, ver, inst in parse_flatpak_list(out):
        user = inst == "user"
        base = os.path.join(h, ".local/share/flatpak/app", app) if user else os.path.join("/var/lib/flatpak/app", app)
        res.append({"id": "flatpak|" + app, "name": name, "version": ver, "publisher": "", "location": base,
                    "date": _mtime(base), "source": "flatpak", "app": app, "installation": "user" if user else "system",
                    "protected": ""})
    return res


# ============================================================================================ Snap
def parse_snap_list(text):
    """[(name, version, publisher)] from `snap list`, without the runtimes and the system's own snaps."""
    out = []
    lines = (text or "").splitlines()
    for line in lines[1:]:
        f = line.split()
        if len(f) < 5 or not SNAP_NAME.match(f[0]) or SNAP_SKIP.match(f[0]):
            continue
        notes = f[5] if len(f) > 5 else ""
        if any(x in notes.split(",") for x in ("base", "core", "snapd", "gadget", "kernel")):
            continue
        out.append((f[0], f[1], f[4].rstrip("*✓").replace("**", "")))
    return out


def snaps():
    sn = P.which("snap")
    if not sn:
        return []
    code, out, _e = P.run([sn, "list"], timeout=60)
    if code != 0:
        return []
    return [{"id": "snap|" + n, "name": n, "version": v, "publisher": pub if pub not in ("-", "") else "",
             "location": os.path.join("/snap", n), "date": _mtime(os.path.join("/snap", n)), "source": "snap",
             "app": n, "protected": ""} for n, v, pub in parse_snap_list(out)]


# ============================================================================================ AppImage
def appimage_name(filename):
    """Obsidian-1.5.3.AppImage → Obsidian; krita-5.2.2-x86_64.appimage → krita."""
    base = re.sub(r"\.appimage$", "", filename, flags=re.I)
    base = re.sub(r"[-_ ]?(x86[_-]64|amd64|aarch64|arm64|i[36]86|armhf)$", "", base, flags=re.I)
    base = re.sub(r"[-_ ]v?\d+(\.\d+)*([-_.]?(alpha|beta|rc|stable)\.?\d*)?$", "", base, flags=re.I)
    return base or filename


def appimages(dirs=None):
    h = U.home()
    out, seen = [], set()
    for d in dirs or [os.path.join(h, x) for x in APPIMAGE_DIRS]:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in sorted(names):
            p = os.path.join(d, n)
            if not n.lower().endswith(".appimage") or p in seen or os.path.islink(p) or not os.path.isfile(p):
                continue
            seen.add(p)
            try:
                size = os.path.getsize(p)
            except OSError:
                size = 0
            out.append({"id": "appimage|" + p, "name": appimage_name(n), "version": "", "publisher": "", "location": p,
                        "date": _mtime(p), "source": "appimage", "size": size, "protected": ""})
    return out


def desktop_entries_for(path, apps_dir=None):
    """The menu entries (~/.local/share/applications/*.desktop) whose Exec or TryExec runs the AppImage at `path`."""
    d = apps_dir or os.path.join(U.home(), ".local/share/applications")
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if not n.endswith(".desktop"):
            continue
        p = os.path.join(d, n)
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                text = fh.read(65536)
        except OSError:
            continue
        for m in re.finditer(r"^(?:Try)?Exec\s*=\s*(.+)$", text, re.M):
            cmd = m.group(1).strip()
            if cmd.startswith(('"' + path + '"', path + " ")) or cmd == path:
                out.append(p)
                break
    return out


# ============================================================================================ the distribution's packages
def read_desktop_name(path):
    """(Name, visible) of a .desktop file: hidden when NoDisplay / Hidden or not an Application."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read(65536)
    except OSError:
        return None, False
    sec = re.split(r"^\[(?!Desktop Entry\])", text, maxsplit=1, flags=re.M)[0]
    get = lambda k: (re.search(rf"^{k}\s*=\s*(.*)$", sec, re.M) or [None, None])[1]
    name = get("Name")
    visible = (get("Type") or "Application").strip() == "Application" and \
        (get("NoDisplay") or "").strip().lower() != "true" and (get("Hidden") or "").strip().lower() != "true"
    return (name.strip() if name else None), visible


def parse_owners(text, fam):
    """{desktop file: package} from dpkg -S / rpm -qf --qf / pacman -Qo answers."""
    out = {}
    for line in (text or "").splitlines():
        if fam == "deb":
            m = re.match(r"^([^:]+(?:, [^:]+)*):\s+(/\S.*)$", line)
            if m:
                out[m.group(2).strip()] = m.group(1).split(",")[0].strip().split(":")[0]
        elif fam == "arch":
            m = re.match(r"^(/\S.*) is owned by (\S+) ", line)
            if m:
                out[m.group(1)] = m.group(2)
    return out


def owners(files, fam):
    if not files:
        return {}
    if fam == "deb" and P.which("dpkg"):
        code, out, _e = P.run([P.which("dpkg"), "-S"] + files, timeout=60)
        return parse_owners(out, "deb")
    if fam == "rpm" and P.which("rpm"):
        code, out, _e = P.run([P.which("rpm"), "-qf", "--qf", "%{NAME}\n"] + files, timeout=60)
        names = (out or "").splitlines()
        return {f: n.strip() for f, n in zip(files, names) if n.strip() and " " not in n.strip()}
    if fam == "arch" and P.which("pacman"):
        code, out, _e = P.run([P.which("pacman"), "-Qo"] + files, timeout=60)
        return parse_owners(out, "arch")
    return {}


def parse_dpkg_query(text):
    """{package: (version, protected, size bytes)} from dpkg-query --show -f='${Package}\t${Version}\t${Essential}\t
    ${Priority}\t${Installed-Size}\n'."""
    out = {}
    for line in (text or "").splitlines():
        f = line.split("\t")
        if len(f) >= 5:
            prot = f[2].strip() == "yes" or f[3].strip() in ("required", "important")
            out[f[0]] = (f[1], prot, int(f[4]) * 1024 if f[4].strip().isdigit() else 0)
    return out


def package_info(pkgs, fam):
    pkgs = sorted({p for p in pkgs if PKG_NAME.match(p)})
    if not pkgs:
        return {}
    if fam == "deb" and P.which("dpkg-query"):
        code, out, _e = P.run([P.which("dpkg-query"), "--show", "-f=${Package}\t${Version}\t${Essential}\t${Priority}\t"
                                                            "${Installed-Size}\n"] + pkgs, timeout=60)
        return parse_dpkg_query(out)
    if fam == "rpm" and P.which("rpm"):
        code, out, _e = P.run([P.which("rpm"), "-q", "--qf", "%{NAME}\t%{VERSION}-%{RELEASE}\t%{SIZE}\n"] + pkgs, timeout=60)
        res = {}
        for line in (out or "").splitlines():
            f = line.split("\t")
            if len(f) == 3:
                res[f[0]] = (f[1], False, int(f[2]) if f[2].isdigit() else 0)
        return res
    if fam == "arch" and P.which("pacman"):
        code, out, _e = P.run([P.which("pacman"), "-Q"] + pkgs, timeout=60)
        return {f[0]: (f[1], False, 0) for f in (l.split() for l in (out or "").splitlines()) if len(f) == 2}
    return {}


def natives(fam=None):
    fam = fam or A.family()
    if fam not in ("deb", "rpm", "arch"):
        return []
    files, names = [], {}
    for d in ("/usr/share/applications", "/usr/local/share/applications"):
        try:
            ls = sorted(os.listdir(d))
        except OSError:
            continue
        for n in ls:
            if n.endswith(".desktop"):
                p = os.path.join(d, n)
                name, visible = read_desktop_name(p)
                if visible and name:
                    files.append(p)
                    names[p] = name
    own = owners(files, fam)
    by_pkg = {}
    for f, pkg in own.items():
        by_pkg.setdefault(pkg, []).append(names.get(f) or pkg)
    info = package_info(list(by_pkg), fam)
    out = []
    for pkg, labels in by_pkg.items():
        if pkg not in info:
            continue
        ver, prot, size = info[pkg]
        out.append({"id": "pkg|" + pkg, "name": sorted(labels, key=len)[0], "version": ver, "publisher": "",
                    "location": "", "date": None, "source": "package", "package": pkg, "family": fam,
                    "size": size or None, "also": sorted(set(labels))[:6],
                    "protected": tr("Part of the system") if prot or CORE.match(pkg) else ""})
    return out


def programs():
    out = []
    for f in (flatpaks, snaps, appimages, natives):
        try:
            out += f()
        except Exception:  # noqa: BLE001
            continue
    return out


def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return None


# ============================================================================================ simulation
def parse_apt_sim(text):
    return re.findall(r"^Remv (\S+)", text or "", re.M)


def parse_rpm_test(text):
    """The packages that need the one being removed, from `rpm -e --test` ("x is needed by (installed) y-1.2")."""
    return sorted({re.sub(r"-[^-]+-[^-]+$", "", m) for m in re.findall(r"is needed by \(installed\) (\S+)", text or "")})


def parse_pacman_print(text):
    out = []
    for line in (text or "").splitlines():
        s = line.strip()
        if s and not s.startswith(("::", "error", "warning", "checking")):
            out.append(re.sub(r"-[^-]+-[^-]+$", "", s.rsplit("/", 1)[-1]))
    return out


def simulate(prog, fam=None):
    """What removing a package takes with it: {ok, removes: [packages], protected: [packages], needed_by: [..],
    reason}. Read-only, no password."""
    fam = fam or prog.get("family") or A.family()
    pkg = prog.get("package") or ""
    if not PKG_NAME.match(pkg):
        return {"ok": False, "removes": [], "protected": [], "needed_by": [], "reason": tr("Not a valid package name")}
    removes, needed = [], []
    if fam == "deb" and P.which("apt-get"):
        code, out, err = P.run([P.which("apt-get"), "-s", "remove", pkg], timeout=120, env={"LC_ALL": "C"})
        if code != 0:
            return {"ok": False, "removes": [], "protected": [], "needed_by": [], "reason": P.last_line(err, out)}
        removes = parse_apt_sim(out)
    elif fam == "rpm" and P.which("rpm"):
        code, out, err = P.run([P.which("rpm"), "--erase", "--test", pkg], timeout=120, env={"LC_ALL": "C"})
        needed = parse_rpm_test((out or "") + (err or ""))
        removes = [pkg]
    elif fam == "arch" and P.which("pacman"):
        code, out, err = P.run([P.which("pacman"), "-Rp", pkg], timeout=120, env={"LC_ALL": "C"})
        if code != 0:
            needed = sorted(set(re.findall(r"required by (\S+)", (out or "") + (err or ""))))
            if not needed:
                return {"ok": False, "removes": [], "protected": [], "needed_by": [], "reason": P.last_line(err, out)}
        removes = parse_pacman_print(out) or [pkg]
    else:
        return {"ok": False, "removes": [], "protected": [], "needed_by": [],
                "reason": tr("Remove it with your system's software center.")}
    prot = [r for r in removes if CORE.match(r)]
    ess = package_info(removes, fam) if fam == "deb" else {}
    prot += [r for r, (_v, p, _s) in ess.items() if p and r not in prot]
    ok = not prot and not needed
    reason = "" if ok else tr("Other programs need it: {list}", list=", ".join(needed[:6])) if needed else \
        tr("It would also remove part of the system: {list}", list=", ".join(prot[:6]))
    return {"ok": ok, "removes": removes, "protected": prot, "needed_by": needed, "reason": reason}


def _elevate():
    """The password window's command (pkexec); tests on the CI runners use sudo -n through STELLARHUB_TEST_SUDO."""
    if os.environ.get("STELLARHUB_TEST_SUDO") == "1" and P.which("sudo"):
        return [P.which("sudo"), "-n"]
    pk = P.which("pkexec")
    return [pk] if pk else None


def remove_command(pkg, fam):
    el = _elevate()
    if not el:
        return None
    if fam == "deb" and P.which("apt-get"):
        return el + [P.which("apt-get"), "remove", "-y", pkg]
    if fam == "rpm" and P.which("dnf"):
        return el + [P.which("dnf"), "remove", "-y", pkg]
    if fam == "arch" and P.which("pacman"):
        return el + [P.which("pacman"), "-R", "--noconfirm", pkg]
    return None


# ============================================================================================ uninstall
def _denied(code, out):
    return code in (126, 127) or bool(re.search(r"not authori[sz]ed|authentication|access denied|permission denied",
                                                out or "", re.I))


def uninstall(job, prog, on_line=None, trash=None):
    """(state "done" | "fail" | "cancel", message, extra)."""
    if prog.get("protected"):
        return "fail", prog["protected"], {}
    src = prog["source"]
    if src == "flatpak":
        fp, app = P.which("flatpak"), prog.get("app") or ""
        if not fp or not FLATPAK_ID.match(app):
            return "fail", tr("Flatpak isn't installed."), {}
        argv = [fp, "uninstall", "--" + ("system" if prog.get("installation") == "system" else "user"), "-y",
                "--noninteractive", app]
    elif src == "snap":
        sn, name = P.which("snap"), prog.get("app") or ""
        if not sn or not SNAP_NAME.match(name):
            return "fail", tr("Snap isn't installed."), {}
        argv = [sn, "remove", name]
    elif src == "appimage":
        if trash is None:
            from . import fs as _fs
            trash = _fs.trash
        path = prog["location"]
        if not trash(path):
            return "fail", tr("Couldn't move it to the Trash."), {}
        for d in desktop_entries_for(path):
            trash(d)
        return "done", None, {"how": "trash"}
    elif src == "package":
        sim = simulate(prog)
        if not sim["ok"]:
            return "fail", sim["reason"] or tr("Failed"), {"simulation": sim}
        argv = remove_command(prog["package"], prog.get("family") or A.family())
        if not argv:
            return "fail", tr("pkexec isn't installed, so StellarHub can't ask for permission."), {}
    else:
        return "fail", tr("Failed"), {}
    code, out = P.stream(argv, job, on_line, timeout=3600)
    if code == 0:
        return "done", None, {}
    if code is None and getattr(job, "cancelled", False):
        return "cancel", None, {}
    if _denied(code, out):
        return "fail", tr("You didn't give permission, so nothing was removed."), {}
    return "fail", P.last_line(out) or tr("Failed"), {}


# ============================================================================================ leftovers
def leftovers(prog, installed=()):
    h = U.home()
    allowed = allowed_under()
    others = {U.norm_name(p["name"]) for p in installed if p["id"] != prog["id"]} | \
             {U.norm_name(p.get("app") or p.get("package") or "") for p in installed if p["id"] != prog["id"]}
    cands = []
    src = prog["source"]
    if src == "flatpak":
        cands.append((os.path.join(h, ".var/app", prog["app"]), "high", "App data", tr("Named after the app's id")))
    elif src == "snap":
        cands.append((os.path.join(h, "snap", prog["app"]), "high", "App data", tr("Named after the app's id")))
    names = []
    for n in (prog.get("package"), prog["name"], prog.get("app") if src == "snap" else None):
        if n and not U.generic(n) and U.norm_name(n) not in others and n not in names:
            names.append(n)
    for d in DATA_DIRS:
        root = os.path.join(h, d)
        try:
            ls = os.listdir(root)
        except OSError:
            continue
        for n in names:
            for e in ls:
                if e == n or e.lower() == n.lower():
                    conf = "medium" if prog.get("package") and e == prog["package"] else "low"
                    cands.append((os.path.join(root, e), conf, d, tr("Named like the app")))
    out, seen = [], set()
    for path, conf, group, reason in cands:
        if path in seen:
            continue
        seen.add(path)
        ok, _why = U.offerable(path, allowed)
        if ok:
            out.append(U.item(path, conf, reason, group))
    return out


def icon(prog, size=64):
    return None
