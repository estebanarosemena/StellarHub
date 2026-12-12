"""macOS: Super Optimizer > Repair (4.3.0, round 6). Each a fixed command (investigacion-mac-linux.md 2.3.c):
- "disk": check the startup disk (diskutil verifyVolume /, Disk Utility's First Aid in read-only mode). If macOS
  wants an administrator for it, it asks once with its own window.
- "dns": empty the DNS cache (dscacheutil -flushcache, then killall -HUP mDNSResponder). Password, one window.
Repairing the disk (repairVolume) is left to Disk Utility: on the startup disk it needs Recovery anyway. Nothing here
runs from a scheduled routine (engine/optimizer_posix.repair refuses it)."""
import re

DISKUTIL = "/usr/sbin/diskutil"
_NEEDS_ROOT = re.compile(r"must be run as root|requires root|permission denied|not permitted|-69841|-69877", re.I)
_OK = re.compile(r"appears to be OK|finished verifying.*\bOK\b|is OK\b", re.I)
_BAD = re.compile(r"needs to be repaired|could not be verified|corrupt|invalid|incorrect", re.I)


def available():
    return [{"id": "disk", "root": False, "cmd": "diskutil verifyVolume /"},
            {"id": "dns", "root": True, "cmd": "dscacheutil -flushcache; killall -HUP mDNSResponder"}]


def steps(rid):
    if rid == "dns":
        return [["/usr/bin/dscacheutil", "-flushcache"], ["/usr/bin/killall", "-HUP", "mDNSResponder"]]
    if rid == "disk":
        return [[DISKUTIL, "verifyVolume", "/"]]
    return None


def needs_root(text):
    return bool(_NEEDS_ROOT.search(text or ""))


def disk_verdict(text):
    """"ok" | "bad" | None (couldn't tell) from diskutil verifyVolume's output."""
    if _BAD.search(text or "") and not _OK.search(text or ""):
        return "bad"
    if _OK.search(text or ""):
        return "ok"
    return None
