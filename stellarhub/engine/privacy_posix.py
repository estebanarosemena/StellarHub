"""Privacy & Security on macOS and Linux (4.3.0): Protection, Network and App permissions. On those systems the
interface's SH.engine('privacy', ...) comes here (engine/__init__.py, POSIX_ENGINE); Windows keeps engine/privacy.py.

Read-only: nothing here changes a security setting. Every problem found comes with the system's own page to look at
it (System Settings on a Mac; the desktop's settings, firewall or software tool on Linux). What can't be read is
said ("Couldn't check"), never painted green.

Every area result carries "findings" and "passed" in the shape of Windows' ones, so the Overview, its radar and the
score work the same. The last result of each area is kept on disk so reopening the module is instant."""
import glob
import ipaddress
import json
import os
import plistlib
import re
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .. import paths as _app_paths
from .. import platform as _platform
from ..i18n import language, tr

EXPORTS = {"cached", "permissions", "perm_live", "network", "open_uri", "open_location", "icons", "trust_list"}
JOBS = {"protection"}

MAC = _platform.OS == "macos"
_LOCK = threading.Lock()
SEV_ORDER = {"bad": 0, "warn": 1, "info": 2}


# =============================================================== cache
def _cache_file():
    return os.path.join(_app_paths.data_dir(), "privacy", "cache.json")


def _cache_put(area, data):
    with _LOCK:
        p = _cache_file()
        try:
            with open(p, encoding="utf-8") as fh:
                c = json.load(fh)
        except (OSError, ValueError):
            c = {}
        c = c if isinstance(c, dict) else {}
        c[area] = {"t": time.time(), "data": data, "lang": language()}
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(c, fh)
            os.replace(tmp, p)
        except OSError:
            pass


def cached():
    """Last result of every area, {area: {t, data}}; only the ones measured in the interface's language."""
    with _LOCK:
        try:
            with open(_cache_file(), encoding="utf-8") as fh:
                c = json.load(fh)
        except (OSError, ValueError):
            c = {}
    c = {k: v for k, v in (c if isinstance(c, dict) else {}).items() if isinstance(v, dict) and v.get("lang") == language()}
    c["admin"] = False
    return c


# =============================================================== findings (the shape of Windows')
def finding(fid, area, sev, w, title, desc, uri=None):
    f = {"id": fid, "area": area, "sev": sev, "w": w, "title": title, "desc": desc, "tab": area}
    if uri:
        f["uri"] = uri
    return f


def name_list(names, k=3):
    names = [str(n) for n in names]
    head = ", ".join(names[:k])
    return head if len(names) <= k else tr("{list} and {n} more", list=head, n=len(names) - k)


def _run(argv, timeout=8):
    """(exit code, stdout + stderr) of a short command; (None, "") when it is missing or hangs. Some of the system's
    status commands answer "disabled" with a non-zero exit code, so both are kept."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, ""
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _read(path, limit=65536):
    try:
        with open(path, "rb") as fh:
            return fh.read(limit).decode("utf-8", "replace")
    except OSError:
        return None


def _days(ts, now=None):
    return None if not ts else max(0, int(((now or time.time()) - ts) // 86400))


# =============================================================== protection: macOS
MAC_PAGES = {
    "security": "x-apple.systempreferences:com.apple.preference.security",
    "filevault": "x-apple.systempreferences:com.apple.preference.security?FileVault",
    "firewall": "x-apple.systempreferences:com.apple.preference.security?Firewall",
    "updates": "x-apple.systempreferences:com.apple.preferences.softwareupdate",
}


def parse_sip(text):
    """csrutil status: True (on), False (off) or None."""
    m = re.search(r"System Integrity Protection status:\s*(enabled|disabled)", text or "", re.I)
    return None if not m else m.group(1).lower() == "enabled"


def parse_gatekeeper(text):
    """spctl --status: "assessments enabled" / "assessments disabled"."""
    m = re.search(r"assessments\s+(enabled|disabled)", text or "", re.I)
    return None if not m else m.group(1).lower() == "enabled"


def parse_filevault(text):
    """fdesetup status: "on", "off", "busy" (encrypting / decrypting) or None."""
    t = text or ""
    if re.search(r"FileVault is On", t, re.I):
        return "busy" if re.search(r"in progress", t, re.I) else "on"
    if re.search(r"FileVault is Off", t, re.I):
        return "busy" if re.search(r"in progress", t, re.I) else "off"
    return None


def parse_app_firewall(text):
    """socketfilterfw --getglobalstate: "on", "block" (blocks every incoming connection), "off" or None."""
    m = re.search(r"State\s*=\s*(\d)", text or "")
    if m:
        return {"0": "off", "1": "on", "2": "block"}.get(m.group(1))
    if re.search(r"firewall is enabled", text or "", re.I):
        return "on"
    if re.search(r"firewall is disabled", text or "", re.I):
        return "off"
    return None


def _defaults_bool(domain, key):
    code, out = _run(["/usr/bin/defaults", "read", domain, key], timeout=4)
    if code != 0:
        return None
    v = out.strip().lower()
    return True if v in ("1", "true", "yes") else False if v in ("0", "false", "no") else None


def _plist(path):
    try:
        with open(path, "rb") as fh:
            return plistlib.load(fh)
    except Exception:
        return None


def mac_last_update(history):
    """The newest macOS / security update (epoch seconds) in /Library/Receipts/InstallHistory.plist's items."""
    best = None
    for it in history or []:
        if not isinstance(it, dict):
            continue
        name = str(it.get("displayName") or "")
        proc = str(it.get("processName") or "")
        if proc.lower() in ("softwareupdated", "software update", "installer") and re.search(
                r"macOS|Security|Background Task|Rapid Security|XProtect|MRT|Gatekeeper", name, re.I):
            d = it.get("date")
            ts = d.timestamp() if hasattr(d, "timestamp") else None
            if ts and (best is None or ts > best):
                best = ts
    return best


def mac_checks():
    sip = parse_sip(_run(["/usr/bin/csrutil", "status"])[1])
    gk = parse_gatekeeper(_run(["/usr/sbin/spctl", "--status"])[1])
    fv = parse_filevault(_run(["/usr/bin/fdesetup", "status"])[1])
    fwbin = "/usr/libexec/ApplicationFirewall/socketfilterfw"
    fw = parse_app_firewall(_run([fwbin, "--getglobalstate"])[1])
    stealth = re.search(r"stealth mode (enabled|is on)", _run([fwbin, "--getstealthmode"])[1], re.I) is not None
    su = "/Library/Preferences/com.apple.SoftwareUpdate"
    auto_check = _defaults_bool(su, "AutomaticCheckEnabled")
    critical = _defaults_bool(su, "CriticalUpdateInstall")
    xp = _plist("/Library/Apple/System/Library/CoreServices/XProtect.bundle/Contents/Info.plist") or {}
    try:
        xp_t = os.path.getmtime("/Library/Apple/System/Library/CoreServices/XProtect.bundle/Contents/Info.plist")
    except OSError:
        xp_t = None
    last = mac_last_update(_plist("/Library/Receipts/InstallHistory.plist"))
    return mac_rows(sip, gk, fv, fw, stealth, auto_check, critical, xp.get("CFBundleShortVersionString"), xp_t, last)


def mac_rows(sip, gk, fv, fw, stealth, auto_check, critical, xp_ver, xp_t, last, now=None):
    """The Protection rows of a Mac, from what was read (pure: the tests give it every case)."""
    now = now or time.time()
    rows = []
    P = MAC_PAGES
    rows.append(_row("sip", tr("System Integrity Protection"), _yes(sip, "bad"),
                     tr("Keeps apps, even with your password, from changing macOS's own files.") if sip is not False else
                     tr("It's off: apps can change macOS's own files. It's turned back on from Recovery (csrutil enable)."),
                     None, w=20, bad=tr("System Integrity Protection is off")))
    rows.append(_row("gatekeeper", tr("Gatekeeper"), _yes(gk, "bad"),
                     tr("Only lets apps from the App Store and identified developers open without asking.") if gk is not False else
                     tr("Any app opens without the check macOS makes of where it comes from."),
                     P["security"], w=15, bad=tr("Gatekeeper is off")))
    fv_state = {"on": "ok", "busy": "ok", "off": "warn"}.get(fv, "unknown")
    rows.append(_row("filevault", tr("FileVault disk encryption"), fv_state,
                     tr("Encrypting the disk now.") if fv == "busy" else
                     tr("Your files can't be read without your password, even if the Mac is stolen.") if fv == "on" else
                     tr("Anyone with the Mac in their hands could read your files.") if fv == "off" else
                     tr("Couldn't check."),
                     P["filevault"], w=8, bad=tr("FileVault is off")))
    fw_state = "ok" if fw in ("on", "block") else "warn" if fw == "off" else "unknown"
    rows.append(_row("firewall", tr("Firewall"), fw_state,
                     (tr("Blocks every incoming connection.") if fw == "block" else tr("On.")) +
                     (" " + tr("Stealth mode on.") if stealth and fw in ("on", "block") else "") if fw in ("on", "block") else
                     tr("Off: apps that accept connections can be reached from the network you're on.") if fw == "off" else
                     tr("Couldn't check."),
                     P["firewall"], w=6, bad=tr("The firewall is off")))
    off = auto_check is False or critical is False
    rows.append(_row("updates", tr("Automatic security updates"), "warn" if off else "ok",
                     tr("macOS doesn't check for updates or install security responses by itself.") if off else
                     tr("macOS checks for updates and installs security responses by itself."),
                     P["updates"], w=8, bad=tr("Automatic security updates are off")))
    d = _days(last, now)
    rows.append(_row("patch", tr("Last system update"), "unknown" if d is None else "warn" if d > 90 else "ok",
                     tr("Couldn't check.") if d is None else tr("{n} days ago", n=d) if d != 1 else tr("1 day ago"),
                     P["updates"], w=6, bad=tr("No system update in {n} days", n=d or 0)))
    xd = _days(xp_t, now)
    rows.append(_row("xprotect", "XProtect", "unknown" if xd is None else "warn" if xd > 120 else "ok",
                     tr("Couldn't check.") if xd is None else
                     tr("Version {v}, updated {n} days ago", v=xp_ver or "?", n=xd),
                     P["updates"], w=4, bad=tr("XProtect hasn't been updated in {n} days", n=xd or 0)))
    return rows


# =============================================================== protection: Linux
SECUREBOOT_VAR = "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-e98c8b9e4f8c"


def secure_boot_linux():
    """True / False, or None (no UEFI, or the variable can't be read)."""
    if not os.path.isdir("/sys/firmware/efi"):
        return None
    try:
        with open(SECUREBOOT_VAR, "rb") as fh:
            b = fh.read()
        if len(b) >= 5:
            return b[4] == 1
    except OSError:
        pass
    code, out = _run(["mokutil", "--sb-state"], timeout=5)
    m = re.search(r"SecureBoot\s+(enabled|disabled)", out or "", re.I)
    return None if not m else m.group(1).lower() == "enabled"


def root_encrypted(lsblk_json):
    """Is the disk holding / on an encrypted volume (LUKS)? From `lsblk -J -o NAME,TYPE,FSTYPE,MOUNTPOINT(S)`; None
    when / isn't found there."""
    try:
        d = json.loads(lsblk_json or "")
    except ValueError:
        return None

    def mounts(n):
        v = n.get("mountpoints", n.get("mountpoint"))
        return v if isinstance(v, list) else [v]

    def walk(nodes, crypt):
        for n in nodes or []:
            here = crypt or n.get("type") == "crypt" or n.get("fstype") == "crypto_LUKS"
            if "/" in mounts(n):
                return here
            r = walk(n.get("children"), here)
            if r is not None:
                return r
        return None
    return walk(d.get("blockdevices"), False)


def firewall_linux():
    """("on" | "off" | "none", which). firewalld answers without root; ufw by its own configuration file."""
    code, out = _run(["firewall-cmd", "--state"], timeout=5)
    if code is not None:
        return ("on" if code == 0 and "running" in out and "not" not in out else "off"), "firewalld"
    conf = _read("/etc/ufw/ufw.conf")
    if conf is not None:
        return ("on" if re.search(r"^\s*ENABLED\s*=\s*yes", conf, re.M | re.I) else "off"), "ufw"
    return "none", ""


def lsm_linux():
    """("apparmor" | "selinux" | "", on): the security module that confines programs."""
    if (_read("/sys/module/apparmor/parameters/enabled") or "").strip().upper().startswith("Y"):
        return "apparmor", True
    enf = _read("/sys/fs/selinux/enforce")
    if enf is not None:
        return "selinux", enf.strip() == "1"
    return "", False


def last_package_change():
    """When packages last changed on this system (apt / dnf / pacman / zypper logs), epoch seconds or None."""
    best = None
    for p in ("/var/log/dpkg.log", "/var/log/apt/history.log", "/var/lib/dnf/history.sqlite", "/var/log/dnf.rpm.log",
              "/var/log/pacman.log", "/var/log/zypp/history"):
        try:
            t = os.path.getmtime(p)
        except OSError:
            continue
        best = t if best is None or t > best else best
    return best


def tpm_linux():
    if not os.path.isdir("/sys/class/tpm/tpm0"):
        return None
    v = (_read("/sys/class/tpm/tpm0/tpm_version_major") or "").strip()
    return v or "?"


LINUX_PAGES = {"updates": "linux:updates", "firewall": "linux:firewall", "privacy": "linux:privacy",
               "flatseal": "linux:flatseal"}


def linux_checks():
    code, lj = _run(["lsblk", "-J", "-o", "NAME,TYPE,FSTYPE,MOUNTPOINTS"], timeout=6)
    if code != 0:
        code, lj = _run(["lsblk", "-J", "-o", "NAME,TYPE,FSTYPE,MOUNTPOINT"], timeout=6)
    reboot = any(os.path.exists(p) for p in ("/run/reboot-required", "/var/run/reboot-required"))
    return linux_rows(secure_boot_linux(), root_encrypted(lj) if code == 0 else None, firewall_linux(), lsm_linux(),
                      last_package_change(), reboot, tpm_linux())


def linux_rows(sb, enc, fw, lsm, last, reboot, tpm, now=None):
    """The Protection rows of a Linux system, from what was read (pure)."""
    now = now or time.time()
    P = LINUX_PAGES
    rows = []
    rows.append(_row("secureboot", tr("Secure Boot"), _yes(sb, "warn"),
                     tr("Only signed software can start the system.") if sb else
                     tr("It's off: something could load before Linux starts. It's turned on in the firmware settings.") if sb is False else
                     tr("This PC starts without UEFI or doesn't say."),
                     None, w=6, bad=tr("Secure Boot is off")))
    rows.append(_row("encryption", tr("Disk encryption"), _yes(enc, "warn"),
                     tr("The system's disk is encrypted (LUKS).") if enc else
                     tr("Anyone with the computer in their hands could read your files. Encryption is chosen when installing.") if enc is False else
                     tr("Couldn't check."),
                     None, w=6, bad=tr("The system's disk isn't encrypted")))
    st, which = fw
    rows.append(_row("firewall", tr("Firewall"), {"on": "ok", "off": "warn", "none": "warn"}[st],
                     tr("{name} is on.", name=which) if st == "on" else
                     tr("{name} is installed but off.", name=which) if st == "off" else
                     tr("No firewall was found (firewalld or ufw)."),
                     P["firewall"], w=6 if st == "off" else 4, bad=tr("The firewall is off") if st == "off" else tr("No firewall found")))
    name, on = lsm
    rows.append(_row("lsm", tr("App confinement"), "ok" if name and on else "warn",
                     tr("AppArmor is on.") if name == "apparmor" else
                     tr("SELinux is enforcing.") if name == "selinux" and on else
                     tr("SELinux is only logging (permissive), not blocking.") if name == "selinux" else
                     tr("Neither AppArmor nor SELinux is on."),
                     None, w=4, bad=tr("Programs aren't confined (AppArmor / SELinux)")))
    d = _days(last, now)
    rows.append(_row("patch", tr("Last system update"), "unknown" if d is None else "warn" if d > 60 else "ok",
                     tr("Couldn't check.") if d is None else tr("{n} days ago", n=d) if d != 1 else tr("1 day ago"),
                     P["updates"], w=8, bad=tr("No system update in {n} days", n=d or 0)))
    rows.append(_row("reboot", tr("Restart pending"), "warn" if reboot else "ok",
                     tr("Updates are waiting for a restart to take effect.") if reboot else tr("Nothing is waiting for a restart."),
                     None, w=4, bad=tr("Restart to finish installing updates")))
    rows.append(_row("tpm", tr("TPM security chip"), "ok" if tpm else "info",
                     tr("TPM {v}", v=tpm) if tpm and tpm != "?" else tr("Present") if tpm else tr("Not found"),
                     None, w=0))
    return rows


def _yes(v, worse):
    return "unknown" if v is None else "ok" if v else worse


def _row(cid, title, state, detail, uri, w=0, bad=None):
    r = {"id": cid, "title": title, "state": state, "detail": detail, "w": w, "bad": bad or title}
    if uri:
        r["uri"] = uri
    return r


def checks_findings(rows):
    F, ok = [], []
    for r in rows:
        if r["state"] in ("bad", "warn") and r["w"]:
            F.append(finding(r["id"], "protection", r["state"], r["w"], r["bad"], r["detail"], uri=r.get("uri")))
        elif r["state"] == "ok":
            ok.append(r["title"] + ": " + r["detail"])
    return F, ok


def protection(job):
    job.progress(.1, tr("Reading how your system protects you…"))
    rows = mac_checks() if MAC else linux_checks()
    res = {"admin": False, "os": _platform.OS, "checks": rows}
    res["findings"], res["passed"] = checks_findings(rows)
    job.progress(1, tr("Done"))
    _cache_put("protection", res)
    return res


# =============================================================== network
RISKY_PORTS = {21: "FTP", 22: "SSH", 23: "Telnet", 445: "SMB", 548: "AFP", 3389: "Remote Desktop", 5900: "VNC"}
KNOWN_DOMAINS = ("microsoft.com", "google.com", "googleapis.com", "gstatic.com", "youtube.com", "facebook.com",
                 "instagram.com", "whatsapp.com", "apple.com", "icloud.com", "amazon.com", "paypal.com", "github.com",
                 "steampowered.com", "discord.com", "twitter.com", "x.com", "netflix.com", "outlook.com",
                 "mozilla.org", "ubuntu.com", "debian.org", "fedoraproject.org", "archlinux.org", "flathub.org",
                 "brew.sh", "brave.com", "opera.com")
SECURITY_HINTS = ("swscan.apple.com", "swcdn.apple.com", "xp.apple.com", "mesu.apple.com", "security.ubuntu.com",
                  "security.debian.org", "updates.fedoraproject", "mirrors.", "flathub", "clamav", "virustotal",
                  "malwarebytes")
_SINK = ("0.0.0.0", "127.0.0.1", "::1", "::")


def ip_scope(ip):
    if ip in ("0.0.0.0", "::", "", "*"):
        return "all"
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return "all"
    return "local" if a.is_loopback else "lan"


def _public(ip):
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return True
    return not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast)


def parse_hosts(text):
    out = []
    for n, line in enumerate((text or "").splitlines(), 1):
        parts = line.split("#", 1)[0].split()
        if len(parts) < 2:
            continue
        for h in parts[1:]:
            out.append({"line": n, "ip": parts[0], "host": h.lower().rstrip(".")})
    return out


def classify_host(e):
    host, ip = e["host"], e["ip"]
    if (host in ("localhost", "localhost.localdomain", "local", "broadcasthost", "ip6-localhost", "ip6-loopback",
                 "ip6-localnet", "ip6-mcastprefix", "ip6-allnodes", "ip6-allrouters")
            or host.endswith((".local", ".localhost", ".test", ".lan", ".localdomain"))):
        return "local", "info"
    if ip.startswith("127.0.1.") or ip in ("ff02::1", "ff02::2", "fe00::0", "ff00::0"):
        return "local", "info"       # Debian / Ubuntu put the computer's own name on 127.0.1.1
    sink = ip in _SINK or ip.startswith("127.")
    known = any(host == d or host.endswith("." + d) for d in KNOWN_DOMAINS)
    sec = any(s in host for s in SECURITY_HINTS)
    if sink:
        return "block", ("warn" if sec else "info")
    return "redirect", ("bad" if known or sec else "info")


def hosts_summary(text, path="/etc/hosts"):
    if text is None:
        return {"path": path, "readable": False, "total": 0, "entries": [], "blocks": 0, "flagged": 0}
    rows, blocks, flagged, total = [], 0, 0, 0
    for e in parse_hosts(text):
        kind, lvl = classify_host(e)
        if kind == "local":
            continue
        total += 1
        blocks += kind == "block"
        if lvl != "info":
            flagged += 1
        if lvl != "info" or len(rows) < 40:
            rows.append({**e, "kind": kind, "level": lvl})
    rows.sort(key=lambda r: ({"bad": 0, "warn": 1}.get(r["level"], 2), r["line"]))
    return {"path": path, "readable": True, "total": total, "blocks": blocks, "flagged": flagged, "entries": rows[:80]}


_SYS_NAMES = {"launchd", "mdnsresponder", "rapportd", "controlcenter", "sharingd", "systemd", "systemd-resolved",
              "systemd-resolve", "avahi-daemon", "cupsd", "sshd", "chronyd", "dnsmasq", "networkmanager", "kdeconnectd",
              "remoted", "identityservicesd", "airplayxpchelper", "netbiosd", "smbd", "nmbd", "rpcbind", "postfix",
              "master", "exim4", "dhclient", "dhcpcd", "systemd-networkd", "systemd-timesyncd", "cups-browsed"}


def parse_netstat_listen(text):
    """[(proto, ip, port)] of the listening sockets in `netstat -an` (macOS: "tcp4 0 0 *.5000 *.* LISTEN")."""
    out = []
    for line in (text or "").splitlines():
        f = line.split()
        if len(f) < 4 or not f[0].lower().startswith(("tcp", "udp")):
            continue
        proto = "TCP" if f[0].lower().startswith("tcp") else "UDP"
        if proto == "TCP" and (len(f) < 6 or f[5] != "LISTEN"):
            continue
        if proto == "UDP" and (len(f) < 5 or f[4] not in ("*.*", "*:*")):
            continue
        ip, _, port = f[3].rpartition(".")         # macOS writes the port after the last dot: *.5000, ::1.631
        if not port.isdigit():
            continue
        out.append((proto, "0.0.0.0" if ip in ("*", "") else ip, int(port)))
    return out


def _connections():
    """[(proto, laddr ip, laddr port, raddr ip, raddr port, status, pid)]: every socket psutil can see. On a Mac the
    whole-system list needs root: the user's own processes one by one, plus netstat for the listening ports of the
    rest (without their program)."""
    import psutil
    out = []
    try:
        for c in psutil.net_connections(kind="inet"):
            if c.laddr:
                out.append(("TCP" if c.type == 1 else "UDP", c.laddr.ip, c.laddr.port, c.raddr.ip if c.raddr else None,
                            c.raddr.port if c.raddr else None, c.status, c.pid))
        return out, False
    except (psutil.AccessDenied, PermissionError, OSError):
        pass
    me = os.getuid() if hasattr(os, "getuid") else None
    for p in psutil.process_iter(["pid", "uids"]):
        try:
            if me is not None and p.info.get("uids") and p.info["uids"].real != me:
                continue
            conns = p.net_connections(kind="inet") if hasattr(p, "net_connections") else p.connections(kind="inet")
            for c in conns:
                if c.laddr:
                    out.append(("TCP" if c.type == 1 else "UDP", c.laddr.ip, c.laddr.port, c.raddr.ip if c.raddr else None,
                                c.raddr.port if c.raddr else None, c.status, p.pid))
        except Exception:
            continue
    code, ns = _run(["/usr/sbin/netstat", "-an"], timeout=6) if os.path.exists("/usr/sbin/netstat") else (None, "")
    for proto, ip, port in parse_netstat_listen(ns):
        out.append((proto, ip, port, None, None, "LISTEN" if proto == "TCP" else "NONE", None))
    return out, True


def network():
    import psutil
    names = {}
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            names[p.info["pid"]] = (p.info.get("name") or "", p.info.get("exe") or "")
        except Exception:
            continue
    conns, partial = _connections()
    listen, apps, tmp_udp = {}, {}, 0
    rank = {"local": 0, "lan": 1, "all": 2}
    for proto, ip, port, rip, rport, status, pid in conns:
        if (proto == "TCP" and status == "LISTEN") or (proto == "UDP" and rip is None):
            if proto == "UDP" and port >= 49152:
                tmp_udp += 1
                continue
            if pid:
                name, path = names.get(pid, (f"PID {pid}", ""))
            else:
                name, path = tr("The system or another user"), ""
            sc = ip_scope(ip)
            k = (proto, port, pid if pid else name)
            if k in listen and rank[listen[k]["scope"]] >= rank[sc]:
                continue
            if not pid and any(x["proto"] == proto and x["port"] == port and x["pid"] for x in listen.values()):
                continue
            listen[k] = {"proto": proto, "port": port, "addr": ip, "scope": sc, "pid": pid or 0, "name": name,
                         "path": path, "svc": [], "known": RISKY_PORTS.get(port),
                         "system": not pid or name.lower() in _SYS_NAMES}
        elif proto == "TCP" and status == "ESTABLISHED" and rip and ip_scope(rip) != "local":
            name, path = names.get(pid, (f"PID {pid}" if pid else "?", ""))
            a = apps.setdefault(name.lower(), {"name": name, "path": path, "pids": set(), "n": 0, "remotes": [], "public": 0})
            if pid:
                a["pids"].add(pid)
            a["n"] += 1
            pub = _public(rip)
            a["public"] += pub
            if len(a["remotes"]) < 8 and not any(r["ip"] == rip and r["port"] == rport for r in a["remotes"]):
                a["remotes"].append({"ip": rip, "port": rport, "public": pub})
    # (pid-less listeners first seen by netstat drop out above when psutil named the same port)
    lst = sorted(listen.values(), key=lambda x: ({"all": 0, "lan": 1, "local": 2}[x["scope"]], x["system"], x["port"]))
    apl = sorted(({**a, "pids": sorted(a["pids"])} for a in apps.values()), key=lambda a: -a["n"])
    res = {"listen": lst, "apps": apl, "tmpUdp": tmp_udp, "hosts": hosts_summary(_read("/etc/hosts", 4 * 1024 * 1024)),
           "wifi": None, "admin": False, "partial": partial, "t": time.time()}
    res["findings"], res["passed"] = network_findings(res)
    _cache_put("network", res)
    return res


def network_findings(n):
    F, ok = [], []
    exposed = [x for x in n.get("listen") or [] if x["scope"] != "local" and x["proto"] == "TCP"]
    third = [x for x in exposed if not x["system"]]
    risky = [x for x in exposed if x.get("known")]
    page = MAC_PAGES["security"] if MAC else None
    if risky:
        r = risky[0]
        F.append(finding("port-" + str(r["port"]), "network", "warn", 6, tr("{svc} is open to the network", svc=r["known"]),
                         tr("{name} accepts connections on port {port}. If you don't use it, turn it off in the app or in the system's sharing settings.",
                            name=r["name"], port=r["port"]),
                         uri="x-apple.systempreferences:com.apple.Sharing-Settings.extension" if MAC else None))
    if third:
        names = sorted({x["name"] for x in third})
        F.append(finding("listen", "network", "info", min(6, 2 * len(names)),
                         tr("{n} apps accept connections from other devices", n=len(names)) if len(names) != 1 else
                         tr("1 app accepts connections from other devices"),
                         name_list(names) + ". " + tr("Normal for games, sync and remote-access apps; check you know them."), uri=page))
    else:
        ok.append(tr("No apps of your own are open to the network"))
    h = n.get("hosts") or {}
    bad = [e for e in h.get("entries") or [] if e["level"] == "bad"]
    warn = [e for e in h.get("entries") or [] if e["level"] == "warn"]
    if bad:
        F.append(finding("hosts-redirect", "network", "bad", 15, tr("The hosts file redirects {host}", host=bad[0]["host"]),
                         tr("Visiting it takes you to {ip} instead of the real site. Malware does this to steal logins; remove the line if you didn't add it.",
                            ip=bad[0]["ip"])))
    if warn:
        F.append(finding("hosts-block", "network", "warn", 5, tr("The hosts file blocks {host}", host=warn[0]["host"]),
                         tr("Updates or your antivirus may not be able to reach their servers. Check that you added it on purpose.")))
    if not bad and not warn:
        ok.append(tr("Hosts file without suspicious redirects"))
    return F, ok


# =============================================================== app permissions
# (id, TCC service, System Settings anchor, name): the ids are Windows' where the meaning is the same (icons, order)
MAC_CAPS = (
    ("webcam", "kTCCServiceCamera", "Privacy_Camera", "Camera"),
    ("microphone", "kTCCServiceMicrophone", "Privacy_Microphone", "Microphone"),
    ("graphicsCaptureProgrammatic", "kTCCServiceScreenCapture", "Privacy_ScreenCapture", "Screen recording"),
    ("broadFileSystemAccess", "kTCCServiceSystemPolicyAllFiles", "Privacy_AllFiles", "Full Disk Access"),
    ("accessibility", "kTCCServiceAccessibility", "Privacy_Accessibility", "Accessibility"),
    ("inputMonitoring", "kTCCServiceListenEvent", "Privacy_ListenEvent", "Input monitoring"),
    ("location", None, "Privacy_LocationServices", "Location"),
    ("contacts", "kTCCServiceAddressBook", "Privacy_Contacts", "Contacts"),
    ("appointments", "kTCCServiceCalendar", "Privacy_Calendars", "Calendars"),
    ("picturesLibrary", "kTCCServicePhotos", "Privacy_Photos", "Photos"),
    ("automation", "kTCCServiceAppleEvents", "Privacy_Automation", "Automation"),
)
PRIMARY = ("webcam", "microphone", "graphicsCaptureProgrammatic", "broadFileSystemAccess", "location")
_APPS = {"t": 0, "map": {}}


def _bundle_names():
    """{bundle id: (name, .app path)} of the apps in the usual folders (cached for a minute)."""
    if time.time() - _APPS["t"] < 60:
        return _APPS["map"]
    m = {}
    for d in ("/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
              os.path.expanduser("~/Applications")):
        for app in glob.glob(os.path.join(d, "*.app")):
            info = _plist(os.path.join(app, "Contents", "Info.plist")) or {}
            bid = info.get("CFBundleIdentifier")
            if isinstance(bid, str):
                m.setdefault(bid, (str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or
                                       os.path.basename(app)[:-4]), app))
    _APPS.update(t=time.time(), map=m)
    return m


def read_tcc(paths):
    """[(service, client, client_type, auth_value, last_modified)] from the TCC databases, or None when macOS doesn't
    let StellarHub read them (Full Disk Access not given). Opened read-only."""
    rows, any_ok = [], False
    for p in paths:
        if not os.path.exists(p):
            continue
        try:
            con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=2)
            try:
                rows += con.execute("SELECT service, client, client_type, auth_value, last_modified FROM access").fetchall()
                any_ok = True
            finally:
                con.close()
        except sqlite3.Error:
            continue
    return rows if any_ok else None


def mac_permissions(rows, names, now=None):
    """caps in the shape of Windows' permissions(), from TCC rows (None: not readable)."""
    out = []
    for cid, svc, anchor, name in MAC_CAPS:
        apps = []
        for s, client, ctype, auth, mod in rows or []:
            if s != svc:
                continue
            nm, path = names.get(client, (None, ""))
            if not nm:
                nm = os.path.basename(client) if ctype == 1 or client.startswith("/") else client.rsplit(".", 1)[-1]
                path = client if client.startswith("/") else ""
            val = {0: "Deny", 2: "Allow", 3: "Allow"}.get(auth, "Prompt")
            apps.append({"key": client, "id": client, "kind": "mac", "name": nm, "icon": None, "path": path, "pub": "",
                         "gone": bool(path) and not os.path.exists(path), "active": False, "start": None, "stop": None,
                         "value": val, "granted": mod})
        apps.sort(key=lambda a: (a["value"] != "Allow", a["name"].lower()))
        out.append({"id": cid, "name": tr(name), "page": "x-apple.systempreferences:com.apple.preference.security?" + anchor,
                    "apps": apps, "user": "Allow", "device": "Allow", "desktop": None, "primary": cid in PRIMARY,
                    "readable": svc is not None and rows is not None})
    return out


# Flatpak permissions → the same ids
FLATPAK_CAPS = (
    ("webcam", "Camera and other devices"),
    ("microphone", "Sound and microphone"),
    ("broadFileSystemAccess", "All your files"),
    ("homeFolder", "Your home folder"),
    ("network", "Network"),
)


def parse_flatpak_permissions(text):
    """{context key: [values]} of `flatpak info --show-permissions` ([Context] shared=, sockets=, devices=,
    filesystems=)."""
    out, sec = {}, ""
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            sec = s[1:-1]
            continue
        if sec == "Context" and "=" in s:
            k, v = s.split("=", 1)
            out[k.strip()] = [x for x in v.strip().split(";") if x]
    return out


def flatpak_caps_of(ctx):
    """The FLATPAK_CAPS ids an app has from its context."""
    dev = ctx.get("devices") or []
    fs = [f.split(":", 1)[0] for f in ctx.get("filesystems") or [] if not f.startswith("!")]
    has = set()
    if "all" in dev:
        has.add("webcam")
    if "pulseaudio" in (ctx.get("sockets") or []):
        has.add("microphone")
    if "host" in fs or "host-os" in fs:
        has.add("broadFileSystemAccess")
    elif "home" in fs or "~" in fs:
        has.add("homeFolder")
    if "network" in (ctx.get("shared") or []):
        has.add("network")
    return has


def linux_permissions():
    code, out = _run(["flatpak", "list", "--app", "--columns=application,name"], timeout=15)
    apps = []
    if code == 0:
        for line in out.splitlines():
            f = line.split("\t")
            if f and re.match(r"^[A-Za-z0-9_.-]+\.[A-Za-z0-9_-]+$", f[0].strip()):
                apps.append((f[0].strip(), (f[1].strip() if len(f) > 1 else "") or f[0].strip().rsplit(".", 1)[-1]))

    def perms(app):
        c, o = _run(["flatpak", "info", "--show-permissions", app[0]], timeout=10)
        return app, parse_flatpak_permissions(o) if c == 0 else {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        got = list(ex.map(perms, apps))
    caps = []
    page = LINUX_PAGES["flatseal"]
    for cid, name in FLATPAK_CAPS:
        rows = [{"key": a[0], "id": a[0], "kind": "flatpak", "name": a[1], "icon": None, "path": "", "pub": a[0],
                 "gone": False, "active": False, "start": None, "stop": None, "value": "Allow"}
                for a, ctx in got if cid in flatpak_caps_of(ctx)]
        rows.sort(key=lambda a: a["name"].lower())
        caps.append({"id": cid, "name": tr(name), "page": page, "apps": rows, "user": "Allow", "device": "Allow",
                     "desktop": None, "primary": cid in ("webcam", "microphone", "broadFileSystemAccess"), "readable": code == 0})
    return caps, code == 0, len(apps)


def perm_findings_posix(caps, readable):
    F, ok = [], []
    if MAC and not readable:
        F.append(finding("tcc-unreadable", "permissions", "info", 0, tr("Give StellarHub Full Disk Access to see which apps have each permission"),
                         tr("macOS keeps that list where only apps with Full Disk Access can read it. Without it, each permission opens its page in System Settings."),
                         uri=MAC_PAGES["security"] + "?Privacy_AllFiles"))
        return F, ok
    for c in caps:
        allowed = [a for a in c["apps"] if a.get("value") == "Allow"]
        if c["id"] in ("broadFileSystemAccess", "graphicsCaptureProgrammatic", "accessibility", "inputMonitoring") and allowed:
            F.append(finding("perm-" + c["id"], "permissions", "info", 0,
                             tr("{n} apps have: {cap}", n=len(allowed), cap=c["name"]) if len(allowed) != 1 else
                             tr("1 app has: {cap}", cap=c["name"]),
                             name_list([a["name"] for a in allowed]) + ". " + tr("Check you know them: this permission sees a lot."),
                             uri=c["page"]))
    if not F:
        ok.append(tr("No app has the broadest permissions"))
    return F, ok


def permissions():
    if MAC:
        home = os.path.expanduser("~")
        rows = read_tcc([os.path.join(home, "Library/Application Support/com.apple.TCC/TCC.db"),
                         "/Library/Application Support/com.apple.TCC/TCC.db"])
        caps = mac_permissions(rows, _bundle_names() if rows is not None else {})
        readable, n = rows is not None, None
    else:
        caps, readable, n = linux_permissions()
    res = {"caps": caps, "missing": [], "now": time.time(), "readable": readable, "flatpaks": n, "os": _platform.OS}
    res["findings"], res["passed"] = perm_findings_posix(caps, readable)
    _cache_put("permissions", res)
    return res


def perm_live():
    """No live "in use now" reading on macOS / Linux yet: nothing is ever marked active."""
    return {"active": [], "now": time.time()}


def icons(paths):
    return {}


def trust_list():
    return []


# =============================================================== opening the system's pages
_LINUX_OPEN = {
    "linux:updates": (["gnome-software", "--mode=updates"], ["plasma-discover", "--mode", "update"],
                      ["mintupdate"], ["software-properties-gtk"], ["pamac-manager", "--updates"]),
    "linux:firewall": (["firewall-config"], ["gufw"], ["systemsettings", "kcm_firewall"]),
    "linux:privacy": (["gnome-control-center", "privacy"], ["systemsettings", "kcm_access"]),
    "linux:flatseal": (["flatpak", "run", "com.github.tchx84.Flatseal"],),
}


def open_uri(uri):
    """Opens a system page from a closed list: System Settings panes on a Mac, the desktop's tools on Linux."""
    if not isinstance(uri, str):
        return False
    if MAC and uri.startswith(("x-apple.systempreferences:", "https://")):
        return subprocess.run(["/usr/bin/open", uri], capture_output=True, timeout=10).returncode == 0
    if not MAC and uri.startswith("https://"):
        try:
            _platform.get("shell").open_url(uri)
            return True
        except Exception:
            return False
    for argv in _LINUX_OPEN.get(uri, ()):
        if argv[0] == "flatpak":
            if _run(["flatpak", "info", "com.github.tchx84.Flatseal"], timeout=8)[0] != 0:
                continue
        try:
            from ..platform.posix import shell as P
            if P.which(argv[0]):
                P.spawn(argv)
                return True
        except OSError:
            continue
    return False


def open_location(path):
    p = os.path.expanduser(str(path or ""))
    if not os.path.isabs(p) or not os.path.exists(p):
        return False
    try:
        _platform.get("shell").reveal(p)
        return True
    except Exception:
        return False
