"""Real Storage Checker: scan of a drive or folder (like WinDirStat), map, types, largest, duplicates,
comparison with the previous scan, show in Explorer and send to the Recycle Bin (with restore).

The full tree stays here (in memory); the UI only gets aggregated levels through view(id, depth)
and subtrees are requested when zooming. Each folder's small files are grouped into a single
"small files" block so the tree can hold millions of files without using hundreds of MB.
"""
import ctypes
import hashlib
import heapq
import json
import os
import string
import struct
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import paths as _app_paths
from .. import platform as _platform
from ..i18n import tr

# macOS and Linux (4.0.0): the drives, the folder listing and the bin come from the platform layer (base.fs); the
# Windows code below is unchanged and runs only on Windows (the MFT read, the batched listing, the Recycle Bin).
_POSIX = _platform.POSIX

EXPORTS = {"drives", "pick_folder", "view", "info", "published", "last_scan", "types", "largest", "compare", "reveal", "trash",
           "trash_copy", "restore", "can_delete"}
JOBS = {"scan", "duplicates"}

FILE_MIN = 1024 * 1024         # smaller files are grouped per folder (saves memory with millions of them)
BIG_KEEP = 400                 # the N largest files of the whole scan
NO_WINDOW = 0x08000000
REPARSE = 0x400
# The snapshots of the last scans (Compare, "Last scan" on the Map). Per user, in the profile: in ProgramData a scan
# run as administrator (or by an elevated routine) left a file the same user's normal runs could no longer replace,
# so "Last scan" and Compare stopped moving. The old folder is still read once per target (_snap_file).
# A test copy (STELLARHUB_ISOLATED=1) keeps its own snapshots, so its scans never move the user's "Last scan".
DATA = (_app_paths.isolated_cache("storage")
        or (os.path.join(_app_paths.local_dir(), "storage") if _POSIX else None)
        or os.path.join(os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local"),
                        "StellarHub", "storage"))
_LEGACY = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "StellarHub", "storage")

# ---------------- types (same keys as the UI) ----------------
EXT_TYPE = {}
for t, exts in {
    "game": "vpk pak bin bank pck upk uasset ubulk forge bundle assets resource rpf arc",
    "exe": "exe dll sys mui pyd ocx drv efi so node",
    "video": "mp4 mkv mov avi wmv webm m4v flv ts mts",
    "vm": "vdi vhd vhdx vmdk iso img qcow2 wim esd",
    "audio": "wav flac mp3 ogg m4a aac aif aiff ncw nki nkx nicnt mid wma opus",
    "ai": "gguf safetensors ckpt pt pth onnx bin.gguf",
    "cache": "tmp cache db dat log ldb etl evtx temp jrs chk old bak dmp lock",
    "plugin": "vst3 clap aax component vst",
    "inst": "msi cab msu msp msix appx appxbundle msixbundle",
    "archive": "zip 7z rar tar gz xz bz2 zst tgz",
    "image": "jpg jpeg png psd gif webp bmp tif tiff heic raw cr2 nef svg ico",
    "doc": "pdf docx doc xlsx xls pptx ppt md txt rtf odt csv epub",
    "code": "py js ts json pyc manifest html css cpp h c cs java go rs lua xml yml yaml ini cfg toml map jar class",
}.items():
    for e in exts.split():
        EXT_TYPE[e] = t
SYS_NAMES = {"pagefile.sys", "hiberfil.sys", "swapfile.sys", "dumpstack.log.tmp"}
# Types (types()) counts by extension, except these files: each is kept under its own name as "system", the type the
# map and the largest files give them (ftype). By extension they counted as "sys", Programs and libraries: tens of GB
# there on a usual PC, and System files never shown in Types.


def ftype(name, ext):
    if name.lower() in SYS_NAMES:
        return "system"
    return EXT_TYPE.get(ext, "cache" if not ext else "other")


# ---------------- in-memory structure ----------------
_ids = [0]


def _nid():
    _ids[0] += 1
    return _ids[0]


class D:
    __slots__ = ("id", "name", "parent", "kids", "files", "small", "size", "fc", "dirs", "mtime", "cats", "err")

    def __init__(self, name, parent):
        self.id = _nid()
        self.name = name
        self.parent = parent
        self.kids = []
        self.files = []          # [id, name, size, mtime, ext] of files >= FILE_MIN
        self.small = None        # [size, count, {type: size}] of the small ones
        self.size = 0
        self.fc = 0
        self.dirs = 0
        self.mtime = 0
        self.cats = None
        self.err = False


class Scan:
    def __init__(self, target):
        self.target = target
        self.root = None
        self.index = {}          # id -> D
        self.fidx = {}           # file id -> (D, entry)
        self.big = []            # heap (size, id)
        self.exts = {}           # ext -> [size, count, type]
        self.files = 0
        self.bytes = 0
        self.errors = 0
        self.when = 0
        self.secs = 0
        self.disk = None
        self.method = "folders"  # "mft" (file table read directly) or "folders" (folder walker)
        self.alloc = 0           # bytes actually used on disk (only measured by the MFT read)
        self.fast_off = False    # the MFT read was tried on an NTFS drive and refused: the slower walker ran instead
        self.forgot = {}         # path (normcase) -> (folder id, entry) of files sent to the Recycle Bin (for Undo)


_cur = {"scan": None}
_lock = threading.Lock()         # guards the published scan (_cur)
_scan_lock = threading.Lock()    # one scan at a time: the folder ids and the memory use are shared


def _path(d):
    parts = []
    while d is not None:
        parts.append(d.name)
        d = d.parent
    parts.reverse()
    p = parts[0]
    if p.endswith(":"):
        p += "\\"          # "C:" + "Users" has to give "C:\Users", not "C:Users"
    for x in parts[1:]:
        p = os.path.join(p, x)
    return p


# ---------------- drives and folder ----------------
def drives():
    if _POSIX:
        return _platform.get("fs").drives()
    out = []
    k32 = ctypes.windll.kernel32
    mask = k32.GetLogicalDrives()
    for i, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << i):
            continue
        root = f"{letter}:\\"
        kind = k32.GetDriveTypeW(root)
        if kind not in (2, 3):      # removable or fixed
            continue
        free, total = ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not k32.GetDiskFreeSpaceExW(root, None, ctypes.byref(total), ctypes.byref(free)):
            continue
        label = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        k32.GetVolumeInformationW(root, label, 261, None, None, None, fs, 261)
        out.append({"root": root, "letter": f"{letter}:", "label": label.value, "fs": fs.value, "total": total.value,
                    "free": free.value, "used": total.value - free.value, "removable": kind == 2,
                    "system": root.lower() == (os.environ.get("SystemDrive", "C:") + "\\").lower()})
    return out


def pick_folder():
    """Windows dialog to pick a folder (on top of the app)."""
    if _POSIX:
        return _pick_folder_posix(tr("Choose the folder you want to scan"))
    title = tr("Choose the folder you want to scan").replace("'", "''")   # inside a single-quoted PowerShell string
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $o=New-Object System.Windows.Forms.Form -Property @{TopMost=$true;ShowInTaskbar=$false};"
          f"$f=New-Object System.Windows.Forms.FolderBrowserDialog; $f.Description='{title}';"
          "$f.UseDescriptionForTitle=$true; if($f.ShowDialog($o) -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8; $f.SelectedPath}")
    r = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-Command", ps], capture_output=True, creationflags=NO_WINDOW)
    p = r.stdout.decode("utf-8", "replace").strip()
    return p if p and os.path.isdir(p) else None


def _pick_folder_posix(title):
    """macOS: the system's folder chooser (osascript); Linux: zenity or kdialog when one is installed. None when
    nothing was picked or there is no chooser."""
    import shutil
    cmds = []
    if shutil.which("osascript"):
        esc = title.replace("\\", "\\\\").replace('"', '\\"')
        # the script goes on stdin (no -e switch: test_av_behaviour keeps such switches out of every command line)
        cmds.append((["osascript"], f'POSIX path of (choose folder with prompt "{esc}")'))
    if shutil.which("zenity"):
        cmds.append((["zenity", "--file-selection", "--directory", f"--title={title}"], None))
    if shutil.which("kdialog"):
        cmds.append((["kdialog", "--getexistingdirectory", os.path.expanduser("~"), "--title", title], None))
    for cmd, script in cmds[:1]:
        try:
            r = (subprocess.run(cmd, capture_output=True, input=script.encode("utf-8")) if script else
                 subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL))
        except OSError:
            continue
        p = r.stdout.decode("utf-8", "replace").strip()
        if p and os.path.isdir(p):
            return p.rstrip("/") or "/"
    return None


def _disk_of(target):
    if _POSIX:
        root = _platform.get("fs").mount_of(target)[0]
        try:
            import psutil
            du = psutil.disk_usage(root)
            return {"root": root, "total": du.total, "free": du.free, "used": du.total - du.free}
        except OSError:
            return {"root": root, "total": 0, "free": 0, "used": 0}
    root = os.path.splitdrive(os.path.abspath(target))[0] + "\\"
    free, total = ctypes.c_ulonglong(), ctypes.c_ulonglong()
    if ctypes.windll.kernel32.GetDiskFreeSpaceExW(root, None, ctypes.byref(total), ctypes.byref(free)):
        return {"root": root, "total": total.value, "free": free.value, "used": total.value - free.value}
    return {"root": root, "total": 0, "free": 0, "used": 0}


# ---------------- scan ----------------
FA_CLOUD = 0x1000 | 0x40000 | 0x400000   # offline / recall on open / recall on data access: OneDrive placeholders
FA_DIR = 0x10
LINK_TAGS = (0xA0000003, 0xA000000C)   # junction / mount point, symbolic link


def scan(job, target="C:\\", threads=8):
    """Scan a whole drive or a folder and publish it: the Storage Checker views show it from now on.

    The previous scan stays published until this one is complete (then they are swapped), so a scan that is still
    running, fails or is cancelled never leaves the views without data."""
    s = scan_private(job, target, threads)
    with _lock:
        _cur["scan"] = s
        old, _spill["file"], _spill["forget"] = _spill["file"], None, []   # the one resting on the disk is replaced
        _changed()
        _touch()
    if old:
        _spill_remove(old)
    return {"root": view(s.root.id, 3), "info": info()}


def scan_private(job, target="C:\\", threads=8):
    """The same scan, returned instead of published (Autopilot uses it: it must not replace the scan the UI shows).
    Scans run one at a time.

    Details of the scan:

    Whole NTFS drives with administrator rights: the MFT is read directly (ntfs.py), like WizTree; anything
    else (folders, no admin, FAT/exFAT, network) uses the parallel folder walker. Sizes are logical file sizes
    (what Explorer shows as "Size"); the MFT mode also measures the space actually used on disk."""
    target = os.path.abspath(target)
    if len(target) == 2 and target[1] == ":":
        target += "\\"
    if not os.path.isdir(target):
        raise ValueError(tr("The folder {target} doesn't exist", target=target))
    while not _scan_lock.acquire(timeout=.5):     # another scan is running: wait (a cancel still works)
        if getattr(job, "cancelled", False):
            job.stop()
    try:
        return _scan_locked(job, target, threads)
    finally:
        _scan_lock.release()


def _scan_locked(job, target, threads):
    s = Scan(target)
    s.disk = _disk_of(target)
    whole_drive = os.path.normcase(target) == os.path.normcase(s.disk["root"])
    if _POSIX:      # "/" stays "/", "/home/me/" is "/home/me": _path() joins the rest below it
        root = D(target.rstrip("/") or "/", None)
    else:
        root = D(target.rstrip("\\") if not whole_drive else target[:2], None)
    s.root = root
    s.index[root.id] = root
    t0 = time.monotonic()
    s.method = "folders"
    if _POSIX:
        _scan_folders_posix(job, s, target, whole_drive, threads, t0)
        job.progress(.995, tr("Sorting…"), force=True, files=s.files, bytes=s.bytes, method=s.method)
        _finish(s)
        s.secs = round(time.monotonic() - t0, 1)
        s.when = time.time()
        _save_snapshot(s)
        return s
    if whole_drive and ctypes.windll.shell32.IsUserAnAdmin():
        try:
            if _scan_mft(job, s, t0):
                s.method = "mft"
        except Exception as e:   # anything unexpected: the folder walker still gives a correct result
            if getattr(job, "cancelled", False):
                raise
            print("[storage] MFT read not used (fast mode off, reading folder by folder):", repr(e))
            s.fast_off = True
            s.index = {root.id: root}
            root.kids, root.files, root.small, root.size, root.fc = [], [], None, 0, 0
            s.files = s.bytes = s.alloc = 0
            s.exts, s.big, s.fidx = {}, [], {}
    if s.method != "mft":
        if s.fast_off:      # the UI says why this scan is slower (one line under the speed); the walker starts at 0
            job.progress(0, force=True, fast_off=True)
        _scan_folders(job, s, target, whole_drive, threads, t0)
    job.progress(.995, tr("Sorting…"), force=True, files=s.files, bytes=s.bytes, method=s.method)
    _finish(s)
    s.secs = round(time.monotonic() - t0, 1)
    s.when = time.time()
    _save_snapshot(s)
    return s


def _scan_mft(job, s, t0):
    """Fill the tree from the MFT. Returns False if the MFT can't be used here (then the walker runs)."""
    from . import ntfs
    expect = s.disk["used"]

    def prog(frac, recs):
        el = time.monotonic() - t0
        job.progress(min(.9, frac * .9), tr("Reading the file table"), files=recs, bytes=int(expect * frac),
                     rate=round(recs / max(.1, el)), secs=round(el, 1), exact=True, method="mft", unit="entries")

    try:
        m = ntfs.read(s.target[:2], progress=prog, cancelled=lambda: job.cancelled)
    except ntfs.NotAvailable as e:
        if isinstance(e, ntfs.NotNtfs):     # FAT32, exFAT...: the walker is the normal way there, nothing to tell
            print("[storage] not NTFS, reading folder by folder:", e)
        else:
            print("[storage] MFT not available (fast mode off, reading folder by folder):", e)
            s.fast_off = True
        return False
    if m is None:
        job.stop()
    if m.get("mft_pieces", 1) > 1:
        print(f"[storage] MFT read through its attribute list: its runs are in {m['mft_pieces']} pieces")
    job.progress(.92, tr("Building the folder tree"), force=True, method="mft", unit="entries")
    n, fl, par, size, alloc, mt, ex = m["n"], m["flags"], m["parent"], m["size"], m["alloc"], m["mtime"], m["ext"]
    names, exts = m["names"], m["exts"]
    used_named_dir = ntfs.F_USED | ntfs.F_NAMED | ntfs.F_DIR
    root = s.root
    dmap = {ntfs.ROOT: root}
    for r, nm in names.items():                       # every folder kept its name
        f = fl[r]
        if f & used_named_dir == used_named_dir and r != ntfs.ROOT and not ntfs.is_link(f):
            dmap[r] = D(nm, None)
    for r, d in dmap.items():
        if r == ntfs.ROOT:
            continue
        p = dmap.get(par[r])
        if p is not None and p is not d:
            d.parent = p
            p.kids.append(d)
    # only folders reachable from the root count (orphans of a live volume are left out)
    stack = [root]
    reach = set()
    while stack:
        d = stack.pop()
        if d in reach:
            continue
        reach.add(d)
        s.index[d.id] = d
        stack.extend(d.kids)
    if len(reach) != len(dmap):
        dmap = {k: v for k, v in dmap.items() if v in reach}
    ext_type = [EXT_TYPE.get(e, "cache" if not e else "other") for e in exts]
    ext_acc = [[0, 0] for _ in exts]
    big = []
    files = nbytes = nalloc = 0
    used_named = ntfs.F_USED | ntfs.F_NAMED
    skip = ntfs.F_DIR | ntfs.F_CLOUD
    get_dir = dmap.get
    get_name = names.get
    # the records whose name makes them system files ($MFT & co., pagefile.sys...): a set looked up only for small
    # files, instead of a name lookup and two string tests for every file
    sys_recs = {r for r, nm in names.items() if nm[0] == "$" or nm.lower() in SYS_NAMES}
    for r, f, p in zip(range(n), fl, par):
        if f & used_named != used_named or f & skip:
            continue
        d = get_dir(p)
        if d is None:
            continue
        sz = size[r]
        xi = ex[r]
        files += 1
        nbytes += sz
        nalloc += alloc[r]
        acc = ext_acc[xi]
        acc[0] += sz
        acc[1] += 1
        tm = mt[r]
        if tm > d.mtime:
            d.mtime = tm
        d.fc += 1
        d.size += sz
        if sz >= FILE_MIN:
            fid = _nid()
            ent = [fid, get_name(r) or f"file {r}", sz, tm, exts[xi]]
            d.files.append(ent)
            s.fidx[fid] = (d, ent)
            if len(big) < BIG_KEEP:
                heapq.heappush(big, (sz, fid))
            elif sz > big[0][0]:
                heapq.heapreplace(big, (sz, fid))
        else:
            ty = "system" if r in sys_recs else ext_type[xi]
            sm = d.small
            if sm is None:
                sm = d.small = [0, 0, {}]
            sm[0] += sz
            sm[1] += 1
            sm[2][ty] = sm[2].get(ty, 0) + sz
        if r & 0x3FFFF == 0:
            if job.cancelled:
                job.stop()
            job.progress(.92 + .06 * r / n, tr("Building the folder tree"), files=files, method="mft", unit="entries")
    sys_x = {}
    # pagefile.sys & co. (and NTFS's own small $ files) out of their extension's total ("sys": Programs), into
    # "system" as the map counts them: a small file by its record (sys_recs, above), a big one by its name (ftype)
    for r in sys_recs:
        nm = get_name(r, "").lower()
        if r >= n or (nm not in SYS_NAMES and size[r] >= FILE_MIN):
            continue
        f = fl[r]
        if f & used_named != used_named or f & skip or get_dir(par[r]) is None:
            continue
        acc = ext_acc[ex[r]]
        acc[0] -= size[r]
        acc[1] -= 1
        y = sys_x.setdefault(nm, [0, 0])
        y[0] += size[r]
        y[1] += 1
    for i, (b, c) in enumerate(ext_acc):
        if c:
            s.exts[exts[i]] = [b, c, ext_type[i]]
    for nm, (b, c) in sys_x.items():
        s.exts[nm] = [b, c, "system"]
    s.big = big
    s.files, s.bytes, s.alloc = files, nbytes, nalloc
    return True


# ---------------- folder listing in batches ----------------
# os.scandir hands over one entry per call and lets go of the interpreter lock for each one (FindNextFileW): with
# millions of files the walker's threads spent most of their time passing that lock around. The same listing is read
# here a buffer at a time (GetFileInformationByHandleEx, FileFullDirectoryInfo: the call FindFirstFileEx makes with
# FindExInfoBasic), one call per few hundred entries, and each entry is a few bytes unpacked from the buffer: the
# same names, sizes, dates, attributes and reparse tags, in the same order.
_DIR_BUF = 64 * 1024
_FULL_DIR_INFO = 14              # FileFullDirectoryInfo
_LIST_DIRECTORY = 0x0001 | 0x00100000      # FILE_LIST_DIRECTORY | SYNCHRONIZE
_BACKUP_SEMANTICS = 0x02000000   # needed to open a folder (as FindFirstFile does; no privilege is enabled)
_NO_MORE_FILES = 18
# FILE_FULL_DIR_INFO: NextEntryOffset, LastWriteTime, EndOfFile, FileAttributes, FileNameLength, EaSize (for a
# reparse point, its tag: what FindFirstFile returns in dwReserved0); the name follows at byte 68
_DIR_ENTRY = struct.Struct("<I20xq8xq8xIII")
_DIR_NAME = 68
_FT_EPOCH = 116444736000000000   # FILETIME of 1970-01-01
_api = []


def _dir_api():
    """(CreateFileW, GetFileInformationByHandleEx, CloseHandle, invalid handle, long paths allowed), set up once."""
    if not _api:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = k32.CreateFileW
        create.restype = wintypes.HANDLE
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                           wintypes.DWORD, wintypes.HANDLE]
        info = k32.GetFileInformationByHandleEx
        info.restype = wintypes.BOOL
        info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        close = k32.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        try:
            f = ctypes.WinDLL("ntdll").RtlAreLongPathsEnabled
            f.restype = ctypes.c_ubyte
            long_ok = bool(f())
        except (AttributeError, OSError):
            long_ok = False
        _api.append((create, info, close, wintypes.HANDLE(-1).value, long_ok))
    return _api[0]


def _ft_secs(ft):
    """A FILETIME as the float os.stat gives for it (CPython: seconds + nanoseconds * 1e-9, C division), so dates
    compare and show exactly as they did with os.scandir."""
    q = -(-ft // 10_000_000) if ft < 0 else ft // 10_000_000
    return (q - 11644473600) + ((ft - q * 10_000_000) * 100) * 1e-9


def _dir_buffer():
    """A listing buffer aligned to 8 bytes (the call refuses one that isn't): (bytearray, ctypes view, offset)."""
    ba = bytearray(_DIR_BUF + 8)
    pad = -ctypes.addressof(ctypes.c_char.from_buffer(ba)) % 8
    return ba, (ctypes.c_char * _DIR_BUF).from_buffer(ba, pad), pad


def _scan_folders(job, s, target, whole_drive, threads, t0):
    """Parallel folder walker: each folder is listed in batches (see _dir_api; the listing already brings size,
    dates and attributes). Each thread keeps its own counters and merges them once at the end: no lock per file."""
    expect = s.disk["used"] if whole_drive else 0
    root = s.root
    work = [(root, target)]
    cond = threading.Condition()
    state = {"cur": target, "pending": 1, "files": 0, "bytes": 0}
    done = threading.Event()
    results = []
    create, info, close, invalid, long_ok = _dir_api()
    lasterr = ctypes.get_last_error
    unpack = _DIR_ENTRY.unpack_from
    epoch = _FT_EPOCH

    def worker():
        exts_l, big_l, fidx_l = {}, [], {}
        errors_t = 0
        ba, buf, pad = _dir_buffer()
        while True:
            with cond:
                while not work and state["pending"] and not done.is_set():
                    cond.wait(0.2)
                if not work or done.is_set():
                    break
                d, p = work.pop()
            files = []
            small_x = {}             # extension -> bytes of the small files (in the order they came)
            n_small = 0
            nf = nb = 0
            newest = epoch           # newest LastWriteTime of the files (FILETIME)
            kids = []
            try:
                # The rules os.scandir(p) followed: it lists "p\*", so without long path support a folder whose
                # "p\*" passes 259 characters can't be read. Windows trims a space or a dot from the end of a
                # path's names; a trailing backslash keeps them on some versions but not all (Server 2025 opened
                # "trail" for "trail \"), so such a folder is opened with the \\?\ prefix, which takes it as is.
                if not long_ok and len(p) + 2 >= 260:
                    raise FileNotFoundError(2, "path too long", p)
                q = p if p.endswith("\\") else p + "\\"
                if q[-2:-1] in (" ", ".") and not q.startswith("\\\\?\\"):
                    q = "\\\\?\\UNC\\" + q[2:] if q.startswith("\\\\") else "\\\\?\\" + q
                h = create(q, _LIST_DIRECTORY, 7, None, 3, _BACKUP_SEMANTICS, None)
                if h == invalid or not h:
                    raise ctypes.WinError(lasterr())
                try:
                    while True:
                        if not info(h, _FULL_DIR_INFO, buf, _DIR_BUF):
                            e = lasterr()
                            if e == _NO_MORE_FILES:
                                break
                            raise ctypes.WinError(e)      # an empty listing on the first call too, as os.scandir
                        o = pad
                        while True:
                            nxt, ft, size, attrs, nl, tag = unpack(ba, o)
                            name = ba[o + _DIR_NAME:o + _DIR_NAME + nl].decode("utf-16-le", "surrogatepass")
                            if attrs & FA_DIR:
                                # junctions and symbolic links are not followed (nothing is counted twice); other
                                # reparse folders (OneDrive) hold real files and are walked
                                if (not attrs & REPARSE or tag not in LINK_TAGS) and name != "." and name != "..":
                                    kids.append(name)
                            elif not attrs & FA_CLOUD:        # OneDrive placeholder: not stored on this disk
                                nf += 1
                                nb += size
                                if ft > newest:
                                    newest = ft
                                dot = name.rfind(".")
                                ext = name[dot + 1:].lower() if dot > 0 else ""
                                xk = ext
                                if (ext == "sys" or ext == "tmp") and name.lower() in SYS_NAMES:
                                    xk = name.lower()     # pagefile.sys & co.: System files in Types too (SYS_NAMES)
                                ex = exts_l.get(xk)
                                if ex is None:
                                    exts_l[xk] = [size, 1]
                                else:
                                    ex[0] += size
                                    ex[1] += 1
                                if size >= FILE_MIN:
                                    fid = _nid()
                                    ent = [fid, name, size, _ft_secs(ft), ext]
                                    files.append(ent)
                                    fidx_l[fid] = (d, ent)
                                    if len(big_l) < BIG_KEEP:
                                        heapq.heappush(big_l, (size, fid))
                                    elif size > big_l[0][0]:
                                        heapq.heapreplace(big_l, (size, fid))
                                else:
                                    n_small += 1
                                    if (ext == "sys" or ext == "tmp") and name.lower() in SYS_NAMES:
                                        ext = "\0"            # pagefile.sys & co.: the "system" type (see ftype)
                                    small_x[ext] = small_x.get(ext, 0) + size
                            if not nxt:
                                break
                            o += nxt
                finally:
                    close(h)
            except OSError:
                d.err = True
                errors_t += 1
            small = None
            if n_small:              # [bytes, count, {type: bytes}], the types in the order their first file came
                cats = {}
                for ext, b in small_x.items():
                    ty = "system" if ext == "\0" else EXT_TYPE.get(ext, "cache" if not ext else "other")
                    cats[ty] = cats.get(ty, 0) + b
                small = [sum(small_x.values()), n_small, cats]
            d.files = files
            d.small = small
            d.mtime = _ft_secs(newest) if newest > epoch else 0
            d.size = nb
            d.fc = nf
            subs = [D(name, d) for name in kids]
            d.kids = subs
            with cond:
                for c in subs:
                    s.index[c.id] = c
                state["files"] += nf
                state["bytes"] += nb
                state["cur"] = p
                state["pending"] += len(subs) - 1
                work.extend((c, os.path.join(p, c.name)) for c in subs)
                if state["pending"] == 0:
                    done.set()
                cond.notify_all()
        results.append((exts_l, big_l, fidx_l, errors_t))

    ws = [threading.Thread(target=worker, daemon=True, name=f"scan-{i}") for i in range(max(2, threads))]
    for w in ws:
        w.start()
    while not done.wait(0.12):
        if job.cancelled:
            done.set()
            with cond:
                cond.notify_all()
            job.stop()
        el = time.monotonic() - t0
        frac = min(0.99, state["bytes"] / expect) if expect else None
        job.progress(frac if frac is not None else min(0.95, 1 - 1 / (1 + el / 20)), state["cur"],
                     files=state["files"], bytes=state["bytes"], rate=round(state["files"] / max(.1, el)),
                     secs=round(el, 1), exact=bool(expect), method="folders", unit="files")
    with cond:
        cond.notify_all()
    for w in ws:
        w.join(timeout=2)
    big = []
    for exts_l, big_l, fidx_l, err in results:     # merge what each thread collected
        for e, (b, c) in exts_l.items():
            x = s.exts.get(e)
            if x is None:
                s.exts[e] = [b, c, ftype(e, e)]   # (a key of SYS_NAMES is one of those files: "system")
            else:
                x[0] += b
                x[1] += c
        big.extend(big_l)
        s.fidx.update(fidx_l)
        s.errors += err
    s.big = heapq.nlargest(BIG_KEEP, big)
    heapq.heapify(s.big)
    s.files, s.bytes = state["files"], state["bytes"]


def _scan_folders_posix(job, s, target, whole_drive, threads, t0):
    """macOS and Linux: the same parallel walker as _scan_folders, each folder listed by the platform layer
    (fs.scandir: os.scandir + lstat). Symbolic links are never followed: a link counts as a small file of its own size
    (what du -b counts for it), never as the folder or file it points to. Other file systems mounted below the
    target (/proc, /home on its own partition, a USB stick under /media) are not walked into, like du -x: their
    space is not on this drive."""
    fs = _platform.get("fs")
    listing = fs.scandir
    skip = fs.mounts_inside(target)
    expect = s.disk["used"] if whole_drive else 0
    root = s.root
    work = [(root, target)]
    cond = threading.Condition()
    state = {"cur": target, "pending": 1, "files": 0, "bytes": 0}
    done = threading.Event()
    results = []

    def worker():
        exts_l, big_l, fidx_l = {}, [], {}
        errors_t = 0
        while True:
            with cond:
                while not work and state["pending"] and not done.is_set():
                    cond.wait(0.2)
                if not work or done.is_set():
                    break
                d, p = work.pop()
            files = []
            small_x = {}
            n_small = 0
            nf = nb = 0
            newest = 0.0
            kids = []
            try:
                for name, is_dir, _link, size, mtime in listing(p):
                    if is_dir:
                        if os.path.join(p, name) not in skip:
                            kids.append(name)
                        continue
                    nf += 1
                    nb += size
                    if mtime > newest:
                        newest = mtime
                    dot = name.rfind(".")
                    ext = name[dot + 1:].lower() if dot > 0 else ""
                    ex = exts_l.get(ext)
                    if ex is None:
                        exts_l[ext] = [size, 1]
                    else:
                        ex[0] += size
                        ex[1] += 1
                    if size >= FILE_MIN:
                        fid = _nid()
                        ent = [fid, name, size, mtime, ext]
                        files.append(ent)
                        fidx_l[fid] = (d, ent)
                        if len(big_l) < BIG_KEEP:
                            heapq.heappush(big_l, (size, fid))
                        elif size > big_l[0][0]:
                            heapq.heapreplace(big_l, (size, fid))
                    else:
                        n_small += 1
                        small_x[ext] = small_x.get(ext, 0) + size
            except OSError:
                d.err = True
                errors_t += 1
            small = None
            if n_small:
                cats = {}
                for ext, b in small_x.items():
                    ty = EXT_TYPE.get(ext, "cache" if not ext else "other")
                    cats[ty] = cats.get(ty, 0) + b
                small = [sum(small_x.values()), n_small, cats]
            d.files = files
            d.small = small
            d.mtime = newest
            d.size = nb
            d.fc = nf
            subs = [D(name, d) for name in kids]
            d.kids = subs
            with cond:
                for c in subs:
                    s.index[c.id] = c
                state["files"] += nf
                state["bytes"] += nb
                state["cur"] = p
                state["pending"] += len(subs) - 1
                work.extend((c, os.path.join(p, c.name)) for c in subs)
                if state["pending"] == 0:
                    done.set()
                cond.notify_all()
        results.append((exts_l, big_l, fidx_l, errors_t))

    ws = [threading.Thread(target=worker, daemon=True, name=f"scan-{i}") for i in range(max(2, threads))]
    for w in ws:
        w.start()
    while not done.wait(0.12):
        if job.cancelled:
            done.set()
            with cond:
                cond.notify_all()
            job.stop()
        el = time.monotonic() - t0
        frac = min(0.99, state["bytes"] / expect) if expect else None
        job.progress(frac if frac is not None else min(0.95, 1 - 1 / (1 + el / 20)), state["cur"],
                     files=state["files"], bytes=state["bytes"], rate=round(state["files"] / max(.1, el)),
                     secs=round(el, 1), exact=bool(expect), method="folders", unit="files")
    with cond:
        cond.notify_all()
    for w in ws:
        w.join(timeout=2)
    big = []
    for exts_l, big_l, fidx_l, err in results:
        for e, (b, c) in exts_l.items():
            x = s.exts.get(e)
            if x is None:
                s.exts[e] = [b, c, ftype(e, e)]
            else:
                x[0] += b
                x[1] += c
        big.extend(big_l)
        s.fidx.update(fidx_l)
        s.errors += err
    s.big = heapq.nlargest(BIG_KEEP, big)
    heapq.heapify(s.big)
    s.files, s.bytes = state["files"], state["bytes"]


def _finish(s):
    """Sizes, counts and types from the bottom up (no recursion: some trees are very deep)."""
    order = []
    stack = [s.root]
    while stack:
        d = stack.pop()
        order.append(d)
        stack.extend(d.kids)
    for d in reversed(order):
        cats = {}
        for f in d.files:
            ty = ftype(f[1], f[4])
            cats[ty] = cats.get(ty, 0) + f[2]
        if d.small:
            for ty, b in d.small[2].items():
                cats[ty] = cats.get(ty, 0) + b
        for c in d.kids:
            d.size += c.size
            d.fc += c.fc
            d.dirs += 1 + c.dirs
            if c.mtime > d.mtime:
                d.mtime = c.mtime
            for ty, b in c.cats.items():
                cats[ty] = cats.get(ty, 0) + b
        d.cats = cats
        d.kids.sort(key=lambda x: x.size, reverse=True)
        d.files.sort(key=lambda x: x[2], reverse=True)


def _get():
    s = _published()
    if s is None:
        raise RuntimeError(tr("There is no scan yet"))
    return s


# ---------------- the published scan rests on the disk while nobody uses it ----------------
# A whole drive's tree is hundreds of MB of folder objects, and it stayed in memory for as long as the app ran (days in
# the tray). SCAN_KEEP after the last time anything read it, it is written to a file in DATA (marshal, in chunks of a
# few MB, each with its length: no peak of a second copy in memory, and marshal.load on a file object reads it a few
# bytes per call, ~10x slower than loads on the chunk) and let go; the next view, info, duplicate search... reads it back, with the same
# folder and file ids, sizes and order, so the map the user left is still answered. While a duplicate search reads the
# tree it is held. A file sent to the Recycle Bin meanwhile is taken out when it comes back.
SCAN_KEEP = 15 * 60
_SPILL_CHUNK = 20_000            # folders per marshal record
_SPILL_V = 1
_SPILL_LEN = struct.Struct("<Q")
_spill = {"file": None, "forget": [], "back": [], "used": 0.0, "busy": 0, "timer": None, "mut": 0, "writing": False}


def _published():
    """The published scan, read back from its file when it was let go. None when there is none."""
    with _lock:
        s = _cur["scan"]
        if s is None and _spill["file"]:
            f, forget, back = _spill["file"], _spill["forget"], _spill.get("back") or []
            _spill["file"], _spill["forget"], _spill["back"] = None, [], []
            try:
                s = _spill_read(f)
            except Exception as e:  # noqa: BLE001  a file gone or damaged: as after a restart, no scan in memory
                print("[storage] the last scan could not be read back:", e, flush=True)
                s = None
            _spill_remove(f)
            if s is not None:
                for p in forget:
                    _forget(s, p)
                for p in back:         # brought back from the Recycle Bin (Undo) while it rested
                    _unforget(s, p)
                _cur["scan"] = s
        if s is not None:
            _touch()
        return s


def _touch():
    """Called under _lock: the scan was just used; the check that lets it go is armed if it is not."""
    _spill["used"] = time.monotonic()
    if _spill["timer"] is None and not _spill["writing"]:  # (a write under way arms it again when it ends)
        _spill_arm(SCAN_KEEP)


def _spill_arm(delay):
    t = threading.Timer(delay, _spill_check)
    t.daemon = True
    t.name = "storage-rest"
    _spill["timer"] = t
    t.start()


def _scan_hold():
    with _lock:
        _spill["busy"] += 1


def _scan_release():
    with _lock:
        _spill["busy"] = max(0, _spill["busy"] - 1)
        _touch()


def _changed():
    """The published tree changed (a file sent to the Recycle Bin): a write under way is not the same any more."""
    _spill["mut"] += 1


def _spill_path():
    return os.path.join(DATA, f"scan-rest-{os.getpid()}.bin")


def _spill_remove(f):
    for p in (f, f + ".tmp"):
        try:
            os.remove(p)
        except OSError:
            pass


def _spill_clean_stale():
    """Files left by a StellarHub that ended without reading its scan back (os._exit, a crash, a power cut)."""
    try:
        names = os.listdir(DATA)
    except OSError:
        return
    mine = os.path.basename(_spill_path())
    for n in names:
        if n.startswith("scan-rest-") and n.endswith((".bin", ".tmp")) and not n.startswith(mine):
            try:
                pid = int(n[len("scan-rest-"):].split(".")[0])
            except ValueError:
                continue
            try:
                import psutil
                if psutil.pid_exists(pid) and time.time() - os.path.getmtime(os.path.join(DATA, n)) < 7 * 86400:
                    continue   # (another copy's, still running: a portable one next to an installed one)
            except Exception:  # noqa: BLE001
                pass
            _spill_remove(os.path.join(DATA, n))


def _spill_check():
    """The timer: lets the published scan go once nobody used it for SCAN_KEEP and no search holds it."""
    with _lock:
        _spill["timer"] = None
        s = _cur["scan"]
        if s is None:
            return False
        idle = time.monotonic() - _spill["used"]
        if _spill["busy"] or idle < SCAN_KEEP:
            _spill_arm(SCAN_KEEP if _spill["busy"] else max(5.0, SCAN_KEEP - idle))
            return False
        mut, used = _spill["mut"], _spill["used"]
        _spill["writing"] = True
    f = _spill_path()
    try:
        os.makedirs(DATA, exist_ok=True)
        _spill_clean_stale()
        _spill_write(s, f)
    except Exception as e:  # noqa: BLE001  a full disk: it simply stays in memory
        print("[storage] the last scan stays in memory:", e, flush=True)
        _spill_remove(f)
        with _lock:
            _spill["writing"] = False
            if _spill["timer"] is None and _cur["scan"] is not None:
                _spill_arm(SCAN_KEEP)
        return False
    with _lock:
        _spill["writing"] = False
        if _cur["scan"] is s and _spill["mut"] == mut and _spill["used"] == used and not _spill["busy"]:
            _cur["scan"] = None
            _spill["file"], _spill["forget"], _spill["back"] = f, [], []
            done = True
        else:  # used, changed or replaced while it was written: it stays
            done = False
            if _spill["timer"] is None and _cur["scan"] is not None:
                _spill_arm(SCAN_KEEP)
    if not done:
        _spill_remove(f)
        return False
    del s
    import gc
    gc.collect()  # the folders point to their parents: only the cycle collector frees them, and an idle app rarely runs it
    return True


def _spill_write(s, f):
    import marshal
    fids = list(s.fidx)
    head = {"v": _SPILL_V, "target": s.target, "files": s.files, "bytes": s.bytes, "errors": s.errors, "when": s.when,
            "secs": s.secs, "disk": s.disk, "method": s.method, "alloc": s.alloc, "fast_off": s.fast_off,
            "big": list(s.big), "exts": s.exts, "fids": fids, "root": s.root.id,
            "forgot": dict(s.forgot)}
    with open(f + ".tmp", "wb") as fh:
        def put(x):
            b = marshal.dumps(x)
            fh.write(_SPILL_LEN.pack(len(b)))
            fh.write(b)
        put(head)
        chunk = []
        stack = [s.root]
        while stack:   # parents before their children, children in their order
            d = stack.pop()
            chunk.append((d.id, d.name, d.parent.id if d.parent is not None else 0, d.files, d.small, d.size, d.fc,
                          d.dirs, d.mtime, d.cats, d.err))
            if len(chunk) >= _SPILL_CHUNK:
                put(chunk)
                chunk = []
            stack.extend(reversed(d.kids))
        put(chunk)
        put(None)
    os.replace(f + ".tmp", f)


def _spill_read(f):
    import gc
    on = gc.isenabled()
    gc.disable()  # a few hundred thousand new objects at once: the collector would walk the growing heap again and again
    try:
        return _spill_load(f)
    finally:
        if on:
            gc.enable()


def _spill_load(f):
    import marshal
    with open(f, "rb") as fh:
        def get():
            n = _SPILL_LEN.unpack(fh.read(_SPILL_LEN.size))[0]
            b = fh.read(n)
            if len(b) != n:
                raise ValueError("cut short")
            return marshal.loads(b)
        head = get()
        if not isinstance(head, dict) or head.get("v") != _SPILL_V:
            raise ValueError("unknown format")
        s = Scan(head["target"])
        for k in ("files", "bytes", "errors", "when", "secs", "disk", "method", "alloc", "fast_off", "exts"):
            setattr(s, k, head[k])
        s.big = head["big"]
        s.forgot = head.get("forgot") or {}
        index = {}
        new = D.__new__
        while True:
            chunk = get()
            if chunk is None:
                break
            for (i, name, pid, files, small, size, fc, dirs, mtime, cats, err) in chunk:
                d = new(D)
                d.id, d.name, d.files, d.small, d.size, d.fc, d.dirs, d.mtime, d.cats, d.err = \
                    i, name, files, small, size, fc, dirs, mtime, cats, err
                d.kids = []
                if pid:
                    d.parent = p = index[pid]
                    p.kids.append(d)
                else:
                    d.parent = None
                index[i] = d
    s.root = index[head["root"]]
    s.index = index
    by = {}
    for d in index.values():
        for ent in d.files:
            by[ent[0]] = (d, ent)
    s.fidx = {fid: by[fid] for fid in head["fids"] if fid in by}
    return s


def _dom(cats):
    return max(cats.items(), key=lambda kv: kv[1])[0] if cats else "other"


def _node(d, depth, min_bytes, max_kids):
    """A folder for the UI, with its children down to `depth` levels; anything too small is grouped."""
    out = {"id": d.id, "name": d.name, "dir": True, "size": d.size, "fc": d.fc, "dirs": d.dirs, "mtime": int(d.mtime * 1000),
           "cats": d.cats, "dom": _dom(d.cats), "err": d.err}
    if depth <= 0:
        out["lazy"] = bool(d.kids or d.files or d.small)
        out["kids"] = []
        return out
    items = []
    for c in d.kids:
        items.append((c.size, "d", c))
    for f in d.files:
        items.append((f[2], "f", f))
    if d.small:
        items.append((d.small[0], "s", d.small))
    items.sort(key=lambda x: x[0], reverse=True)
    kids, rest, rest_n, rest_cats = [], 0, 0, {}
    for size, kind, x in items:
        if size <= 0:
            continue
        if len(kids) >= max_kids or (size < min_bytes and len(kids) >= 3):
            rest += size
            if kind == "d":
                rest_n += x.fc
                for ty, b in x.cats.items():
                    rest_cats[ty] = rest_cats.get(ty, 0) + b
            elif kind == "f":
                rest_n += 1
                ty = ftype(x[1], x[4])
                rest_cats[ty] = rest_cats.get(ty, 0) + x[2]
            else:
                rest_n += x[1]
                for ty, b in x[2].items():
                    rest_cats[ty] = rest_cats.get(ty, 0) + b
            continue
        if kind == "d":
            kids.append(_node(x, depth - 1, min_bytes, max_kids))
        elif kind == "f":
            kids.append({"id": x[0], "name": x[1], "size": x[2], "mtime": int(x[3] * 1000), "ext": x[4], "type": ftype(x[1], x[4])})
        else:
            cats = x[2]
            kids.append({"id": -d.id, "name": tr("{n} small files", n=x[1]) if x[1] != 1 else tr("1 small file"),
                         "size": x[0], "fc": x[1], "ext": "", "type": _dom(cats), "group": True, "mtime": int(d.mtime * 1000)})
    if rest > 0:
        kids.append({"id": -(10_000_000 + d.id), "name": tr("Other smaller items"), "size": rest, "fc": rest_n,
                     "ext": "", "type": _dom(rest_cats), "group": True, "mtime": int(d.mtime * 1000)})
    out["kids"] = kids
    return out


def view(node_id=None, depth=3, max_kids=70):
    """The node with its descendants down to `depth` levels (what the map or the tree draws)."""
    s = _get()
    d = s.index.get(int(node_id)) if node_id else s.root
    if d is None:
        raise KeyError(tr("That folder is no longer in the scan"))
    min_bytes = max(1, int(d.size * 0.0012))
    return _node(d, int(depth), min_bytes, int(max_kids))


def _is_admin():
    if _POSIX:
        return getattr(os, "geteuid", lambda: 1)() == 0
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def info():
    s = _get()
    return {"target": s.target, "files": s.files, "bytes": s.bytes, "dirs": s.root.dirs, "errors": s.errors,
            "when": int(s.when * 1000), "secs": s.secs, "disk": s.disk, "rootId": s.root.id,
            "admin": _is_admin(), "method": s.method,
            "alloc": s.alloc or None,           # space used on disk (MFT read only)
            "hardlinks": "once" if s.method == "mft" else "each"}


def types():
    s = _get()
    by = {}
    for ext, (size, n, ty) in s.exts.items():
        b = by.setdefault(ty, {"type": ty, "size": 0, "count": 0, "exts": []})
        b["size"] += size
        b["count"] += n
        b["exts"].append([ext or tr("(no extension)"), size])
    out = sorted(by.values(), key=lambda b: b["size"], reverse=True)
    for b in out:
        b["exts"] = sorted(b["exts"], key=lambda x: x[1], reverse=True)[:6]
    return out


def largest(n=200):
    s = _get()
    out = []
    for size, fid in sorted(s.big, reverse=True)[:int(n)]:
        d, ent = s.fidx.get(fid, (None, None))
        if d is None:
            continue
        out.append({"id": fid, "name": ent[1], "size": ent[2], "mtime": int(ent[3] * 1000), "ext": ent[4],
                    "type": ftype(ent[1], ent[4]), "dir": _path(d), "dirId": d.id})
    return out


# ---------------- duplicates ----------------
SKIP_DUP = ("\\windows\\", "\\$recycle.bin\\", "\\system volume information\\", "\\windowsapps\\", "\\winsxs\\")
# Programs and games: identical DLLs/assets live in several of these on purpose; deleting "copies" breaks them.
SKIP_PROGRAMS = ("\\program files\\", "\\program files (x86)\\", "\\programdata\\", "\\appdata\\",
                 "\\steamapps\\", "\\steamlibrary\\", "\\steam\\", "\\epic games\\", "\\gog games\\", "\\gog galaxy\\",
                 "\\xboxgames\\", "\\riot games\\", "\\ea games\\", "\\origin games\\", "\\ubisoft game launcher\\",
                 "\\battle.net\\", "\\games\\", "\\node_modules\\", "\\site-packages\\")


# macOS and Linux: the system's own trees, and programs, games and caches inside the home folder
SKIP_DUP_POSIX_ROOTS = ("/usr/", "/bin/", "/sbin/", "/lib", "/opt/", "/etc/", "/var/", "/boot/", "/snap/", "/proc/",
                        "/sys/", "/dev/", "/run/", "/system/", "/library/", "/applications/", "/private/", "/nix/")
SKIP_DUP_POSIX = ("/.local/share/trash/", "/.trash/", "/.trash-", "/.trashes/", "/.cache/", "/.local/lib/",
                  "/.local/share/steam/", "/.steam/", "/.var/app/", "/.wine/", "/.npm/", "/.cargo/", "/.rustup/",
                  "/library/caches/", "/library/application support/", "/library/containers/", "/applications/",
                  "/steamapps/", "/node_modules/", "/site-packages/", "/.git/", "/.venv/", "/venv/", "/games/")


def _dup_skipped(path):
    """True for files in Windows folders and in program or game trees: they never show up as duplicates."""
    if _POSIX:
        low = path.lower() + "/"
        return (low.startswith(SKIP_DUP_POSIX_ROOTS) or any(k in low for k in SKIP_DUP_POSIX)
                or ".app/" in low or ".framework/" in low or ".bundle/" in low)
    low = path.lower() + "\\"
    if any(k in low for k in SKIP_DUP) or any(k in low for k in SKIP_PROGRAMS):
        return True
    for env in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData", "APPDATA", "LOCALAPPDATA"):
        root = os.environ.get(env)
        if root and low.startswith(os.path.normcase(root).lower().rstrip("\\") + "\\"):
            return True
    return False


class _DupHalt(Exception):
    """A file being read for duplicates after the search already has enough groups (or was cancelled)."""


_IOCTL_STORAGE_QUERY_PROPERTY = 0x2D1400
_SEEK_PENALTY_PROPERTY = 7       # StorageDeviceSeekPenaltyProperty


def _seek_penalty(drive):
    """True for a spinning disk (it pays for every seek), False for an SSD, None when Windows can't say (a network
    share, a drive that does not answer). Asked of the volume with no access rights: no administrator mode."""
    if os.name != "nt" or not drive or len(drive) < 2 or drive[1] != ":":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE]
    k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.CreateFileW("\\\\.\\" + drive[:2], 0, 3, None, 3, 0, None)
    if not h or h == wintypes.HANDLE(-1).value:
        return None
    try:
        q = (wintypes.DWORD * 3)(_SEEK_PENALTY_PROPERTY, 0, 0)     # PropertyId, PropertyStandardQuery
        out = (ctypes.c_ubyte * 12)()
        got = wintypes.DWORD()
        if not k32.DeviceIoControl(h, _IOCTL_STORAGE_QUERY_PROPERTY, q, ctypes.sizeof(q), out, ctypes.sizeof(out),
                                   ctypes.byref(got), None) or got.value < 9:
            return None
        return bool(out[8])
    finally:
        k32.CloseHandle(h)


def _dup_workers(paths_):
    """How many files the duplicate search reads at once: one on a spinning disk (several readers make it seek
    back and forth), several on SSDs."""
    drives = {os.path.splitdrive(p)[0].upper() for p in paths_}
    pens = [_seek_penalty(d) for d in drives]
    if any(x is True for x in pens):
        return 1
    return 6 if pens and all(x is False for x in pens) else 3


def duplicates(job, min_mb=1):
    """Groups by size, then by a partial hash (start + end) and finally by a full hash."""
    _hashes_hold()
    _scan_hold()
    try:
        return _duplicates(job, min_mb, _get())
    finally:
        _scan_release()
        _hashes_release()


# The hashes of the last searches, so a search run again (after deleting some copies, or with another minimum size)
# reads only the files that changed. A hash is used again only while the file is provably the same one, unchanged:
# same volume and file id, size, creation and last-write times AND change time. NTFS moves the change time on every
# write, also when a program puts the last-write time back afterwards (tag editors that "keep the file date" do), so
# an edited file is always read again. In memory only, and only while they can help: HASHES_KEEP after the last search
# ended they are let go (about 1 KB each, up to _HASHES_MAX: a hundred MB or more held for days by an app in the tray).
_HASHES = {}
_HASHES_MAX = 200_000
HASHES_KEEP = 15 * 60
_hash_lock = threading.Lock()
_hash_keep = {"busy": 0, "timer": None}


def _hashes_hold():
    """A search starts: the remembered hashes stay while it runs."""
    with _hash_lock:
        _hash_keep["busy"] += 1
        t, _hash_keep["timer"] = _hash_keep["timer"], None
    if t is not None:
        t.cancel()


def _hashes_release():
    """A search ended: once none runs, the hashes are let go HASHES_KEEP later unless another search begins."""
    with _hash_lock:
        _hash_keep["busy"] = max(0, _hash_keep["busy"] - 1)
        if _hash_keep["busy"] or not _HASHES:
            return
        t = threading.Timer(HASHES_KEEP, _forget_hashes)
        t.args = (t,)
        t.daemon = True
        _hash_keep["timer"] = t
    t.start()


def _forget_hashes(timer=None):
    """The timer's end: only the latest timer, and never while a search runs."""
    with _hash_lock:
        if not _hash_keep["busy"] and _hash_keep["timer"] is timer:
            _HASHES.clear()
            _hash_keep["timer"] = None


_ident_api = []


def _identity(path):
    """(volume, file id, size, creation, last-write and change times) of a file, or None if it can't be asked.
    Opened for its attributes only (no data access: nothing is read, antivirus scanners leave such opens alone).
    macOS/Linux: the same eight values from lstat (device, 0, inode, 0, size, birth or change time, mtime, ctime)."""
    if _POSIX:
        try:
            st = os.stat(path)
        except OSError:
            return None
        return (st.st_dev, 0, st.st_ino, 0, st.st_size, getattr(st, "st_birthtime_ns", st.st_ctime_ns),
                st.st_mtime_ns, st.st_ctime_ns)
    if not _ident_api:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = k32.CreateFileW
        create.restype = wintypes.HANDLE
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                           wintypes.DWORD, wintypes.HANDLE]
        by_handle = k32.GetFileInformationByHandle
        by_handle.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        info = k32.GetFileInformationByHandleEx
        info.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        close = k32.CloseHandle
        close.argtypes = [wintypes.HANDLE]
        _ident_api.append((create, by_handle, info, close, wintypes.HANDLE(-1).value))
    create, by_handle, info, close, invalid = _ident_api[0]
    h = create(path, 0x80, 7, None, 3, 0, None)        # FILE_READ_ATTRIBUTES, share all, OPEN_EXISTING
    if h == invalid or not h:
        return None
    try:
        bh = (ctypes.c_uint32 * 13)()                   # BY_HANDLE_FILE_INFORMATION
        basic = (ctypes.c_uint64 * 5)()                 # FILE_BASIC_INFO (creation, access, write, change, attributes)
        if not by_handle(h, bh) or not info(h, 0, basic, ctypes.sizeof(basic)):
            return None
        # volume serial, file index (high, low), size (high, low); creation, last write and change times
        # (the last-access time is left out: reading the file for its hash moves it)
        return bh[7], bh[11], bh[12], bh[8], bh[9], basic[0], basic[2], basic[3]
    finally:
        close(h)


def _remembered(path, slot, compute):
    """compute() (a hash of the file at `path`), or the one kept from an earlier search if the file is still the same
    (see _identity). A hash is kept only if the file did not change while it was read."""
    key = os.path.normcase(path)
    before = _identity(path)
    if before is not None:
        with _hash_lock:
            e = _HASHES.get(key)
            if e is not None and e[0] == before and slot in e[1]:
                return e[1][slot]
    value = compute()
    if before is not None and _identity(path) == before:
        with _hash_lock:
            e = _HASHES.get(key)
            if e is None or e[0] != before:
                if len(_HASHES) >= _HASHES_MAX:
                    _HASHES.clear()
                e = _HASHES[key] = (before, {})
            e[1][slot] = value
    return value


def _duplicates(job, min_mb, s):
    min_b = int(float(min_mb) * 1024 * 1024)
    by_size = {}
    for fid, (d, ent) in s.fidx.items():
        if ent[2] < min_b:
            continue
        by_size.setdefault(ent[2], []).append((d, ent))
    cands = [(sz, lst) for sz, lst in by_size.items() if len(lst) > 1]
    paths = []
    skipped = 0          # candidate files left out because they belong to programs or games
    for sz, lst in cands:
        group = []
        for d, ent in lst:
            p = os.path.join(_path(d), ent[1])
            if _dup_skipped(p):
                skipped += 1
            else:
                group.append((p, ent))
        if len(group) > 1:
            group.sort(key=lambda x: os.path.normcase(x[0]))   # by path: the walk's order changes from scan to scan
            paths.append((sz, group))
    paths.sort(key=lambda x: (x[0] * (len(x[1]) - 1), x[0]), reverse=True)
    total = sum(sz * len(g) for sz, g in paths) or 1
    done_b = 0
    groups = []
    halt = threading.Event()      # enough groups (or cancelled): files still being read stop at their next block

    def part(p, sz):
        def read():
            h = hashlib.blake2b(digest_size=16)
            with open(p, "rb") as fh:
                h.update(fh.read(65536))
                if sz > 131072:
                    fh.seek(-65536, 2)
                    h.update(fh.read(65536))
            return h.hexdigest()
        return _remembered(p, "start+end" if sz > 131072 else "start", read)

    def full(p):
        h = hashlib.blake2b(digest_size=20)
        with open(p, "rb") as fh:
            while True:
                if job.cancelled:
                    job.stop()
                if halt.is_set():
                    raise _DupHalt()
                b = fh.read(4 * 1024 * 1024)
                if not b:
                    break
                h.update(b)
        return h.hexdigest()

    def parts(sz, group):
        """The files of one size by their start + end: [[(path, entry), ...]] in the order they came."""
        sub = {}
        for p, ent in group:
            try:
                sub.setdefault(part(p, sz), []).append((p, ent))
            except OSError:
                pass
        return list(sub.values())

    def whole(p, sz):
        return _remembered(p, "whole", lambda: full(p)) if sz > 131072 else "x"

    # Several files are read at once (file reads and blake2b let go of the interpreter lock): the start + end of the
    # next sizes, and each whole file to compare as soon as its size's starts are known. The answers are taken in the
    # same order as one thread took them, so the groups, the 300-group stop and the progress are what they were.
    workers = _dup_workers([g[0][0] for _, g in paths])
    ahead = workers * 4
    with ThreadPoolExecutor(max_workers=workers) as ex:
        first, second = {}, {}     # size index -> its start+end future; -> [(files, [whole-file futures])]

        def promote(j, wait):
            if j in second or (not wait and not first[j].done()):
                return
            subs = first[j].result()
            sz = paths[j][0]
            second[j] = [(lst, [ex.submit(whole, p, sz) for p, _ in lst]) for lst in subs if len(lst) > 1]
        try:
            for i, (sz, group) in enumerate(paths):
                job.check()
                for j in range(i, min(len(paths), i + ahead)):
                    if j not in first:
                        first[j] = ex.submit(parts, *paths[j])
                for j in range(i, min(len(paths), i + ahead)):
                    promote(j, j == i)
                first.pop(i)
                for lst, futs in second.pop(i):
                    fulls = {}
                    for (p, ent), f in zip(lst, futs):
                        job.progress(done_b / total, p, groups=len(groups))
                        try:
                            fulls.setdefault(f.result(), []).append((p, ent))
                        except OSError:
                            pass
                        done_b += sz
                    for lst2 in fulls.values():
                        if len(lst2) > 1:
                            # oldest copy first, then by path; that copy names the group (the same name every scan)
                            lst2 = sorted(lst2, key=lambda x: (x[1][3], os.path.normcase(x[0])))
                            e0 = lst2[0][1]
                            groups.append({"name": e0[1], "size": sz, "ext": e0[4], "type": ftype(e0[1], e0[4]),
                                           "copies": [{"path": p, "dir": os.path.dirname(p), "mtime": int(e[3] * 1000)} for p, e in lst2]})
                if len(groups) >= 300:
                    break
        finally:
            halt.set()
            for f in list(first.values()) + [f for v in second.values() for _, fs in v for f in fs]:
                f.cancel()
    groups.sort(key=lambda g: (-g["size"] * (len(g["copies"]) - 1), os.path.normcase(g["copies"][0]["path"])))
    return {"groups": groups[:200], "wasted": sum(g["size"] * (len(g["copies"]) - 1) for g in groups),
            "skippedPrograms": skipped}


# ---------------- compare with the previous scan ----------------
def _old_key(target):
    return "".join(ch if ch.isalnum() else "_" for ch in target.lower()).strip("_") or "root"


def _key(target):
    """The snapshot's file name: readable, plus a hash of the whole path ("C:\\a b", "C:\\a-b" and "C:\\a_b" used to
    share one file, so one folder's Last scan and Compare showed another's)."""
    tag = hashlib.sha1(os.path.normcase(os.path.abspath(target)).encode("utf-8", "surrogatepass")).hexdigest()[:10]
    return f"{_old_key(target)[:60]}-{tag}"


def _same_target(a, b):
    try:
        return os.path.normcase(os.path.abspath(a or "")) == os.path.normcase(os.path.abspath(b or ""))
    except (TypeError, ValueError):
        return False


def _read_snap(f):
    """A snapshot file as a dict, or None when it is missing or damaged (a crash while it was written)."""
    try:
        with open(f, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _snap_file(target):
    """Where the snapshot of `target` lives. The first time, one kept by an earlier version (old name, or the old
    ProgramData folder) is brought over if it really is this target's."""
    f = os.path.join(DATA, _key(target) + ".json")
    if os.path.exists(f):
        return f
    for d in (DATA, _LEGACY):
        old = os.path.join(d, _old_key(target) + ".json")
        data = _read_snap(old)
        if data and _same_target(((data.get("last") or {}).get("target")), target):
            try:
                os.makedirs(DATA, exist_ok=True)
                _write_snap(f, data)
            except OSError:
                return old
            break
    return f


def _write_snap(f, data):
    with open(f + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(f + ".tmp", f)


CHANGE_MIN = 64 * 1024 * 1024   # Compare lists the folders that changed by at least this much


def _floor(size):
    """A snapshot keeps the folders of at least this size (50 MB, or 0.05% of what was scanned on a big drive)."""
    return int(max(50 * 1024 * 1024, size * 0.0005))


def _save_snapshot(s):
    """Per-folder summary (the heavy ones) + large files, to compare next time."""
    try:
        os.makedirs(DATA, exist_ok=True)
        f = _snap_file(s.target)
        old = _read_snap(f) or {}  # damaged: start again (it used to stop every later snapshot of this target)
        dirs = {}
        stack = [(s.root, 0)]
        floor = _floor(s.root.size)
        while stack:
            d, depth = stack.pop()
            if d.size < floor or depth > 7:
                continue
            dirs[_path(d)] = [d.size, d.fc]
            stack.extend((c, depth + 1) for c in d.kids)
        # The heavy folders of the previous snapshot keep their place in this one with their size now, even when
        # they dropped under the floor; without them a folder going from just over the floor to just under it showed
        # as "shrank by" its whole size. carry=1 says a heavy folder of the previous snapshot missing here is gone.
        last = old.get("last") if isinstance(old.get("last"), dict) else {}
        if last.get("v") == 2 and _same_target(last.get("target"), s.target):
            lf = last.get("floor") or _floor(last.get("size") or 0)
            for p, v in (last.get("dirs") or {}).items():
                if p not in dirs and v[0] >= lf:      # (the ones it only carried are not carried on and on)
                    d = _find_dir(s, p)
                    if d is not None:
                        dirs[p] = [d.size, d.fc]
        bigs = []
        for size, fid in s.big:
            if size >= 300 * 1024 * 1024:
                d, ent = s.fidx[fid]
                bigs.append([os.path.join(_path(d), ent[1]), size, int(ent[3])])
        snap = {"v": 2, "target": s.target, "when": s.when, "size": s.root.size, "files": s.files, "dirs": dirs, "big": bigs,
                "floor": floor, "carry": 1}
        prev = old.get("last")
        hist = old.get("history") if isinstance(old.get("history"), list) else []
        hist = (hist + [[s.when, s.root.size]])[-24:]
        os.makedirs(os.path.dirname(f), exist_ok=True)
        _write_snap(f, {"last": snap, "prev": prev, "history": hist})
    except Exception as e:  # comparing is an extra: it never breaks the scan
        print("storage snapshot:", e)


def published():
    """The scan the Storage Checker shows, if this process already has one (the page was reloaded, e.g. after a
    language change): its root and info, exactly what the scan job returns, or None. Nothing is read from the disk."""
    s = _published()
    if s is None:
        return None
    return {"root": view(s.root.id, 3), "info": info()}


def last_scan(target="C:\\"):
    """When the last scan of `target` ran and what it found (the snapshot kept for Compare, also written by Autopilot's
    private scans), or None. A small file read: opening the Storage Checker shows it instead of scanning again."""
    try:
        if len(target) == 2 and target[1] == ":":      # "C:" alone would be the current folder of that drive
            target += "\\"
        target = os.path.abspath(target)
        last = (_read_snap(_snap_file(target)) or {}).get("last") or {}
        if not last.get("when") or not _same_target(last.get("target") or target, target):
            return None
        return {"target": last.get("target") or target, "when": int(last["when"] * 1000), "size": last.get("size") or 0,
                "files": last.get("files") or 0}
    except (OSError, ValueError, TypeError, KeyError):
        return None


def compare():
    return _compare(_get())


def _compare(s):
    data = _read_snap(_snap_file(s.target))
    if not data or not isinstance(data.get("last"), dict):
        return {"prev": None}
    cur, prev = data.get("last"), data.get("prev")
    hist = data.get("history", [])
    if not prev or prev.get("v") != 2:   # snapshots in an older format can't be compared
        return {"prev": None, "history": hist}
    a, b = prev["dirs"], cur["dirs"]
    fa, fb = prev.get("floor") or _floor(prev.get("size") or 0), cur.get("floor") or _floor(cur.get("size") or 0)
    changes = []
    root = os.path.normcase(cur["target"].rstrip("\\"))
    for p in set(a) | set(b):
        if os.path.normcase(p.rstrip("\\")) == root:
            continue                     # the root is the total: it's already in the header
        if p in a and (p in b or (cur.get("carry") and a[p][0] >= fa)):   # known both times (a heavy folder
            # missing from a snapshot that carries them is gone)
            sa, sb = a[p], b.get(p, [0, 0])
            dd, df = sb[0] - sa[0], sb[1] - sa[1]
        elif p in b:
            # Not in the previous snapshot: it was somewhere under that scan's floor (or did not exist). Only the
            # growth that is certain counts (it used to be taken as 0: a folder going from just under the floor to
            # just over it "grew by" its whole size).
            dd, df = b[p][0] - fa, None
            if dd <= 0:
                continue
        else:                            # not carried (an older snapshot, or carried once already): under the floor
            dd, df = fb - a[p][0], None
            if dd >= 0:
                continue
        if abs(dd) >= CHANGE_MIN:
            changes.append([p, dd, df])
    changes.sort(key=lambda c: abs(c[1]), reverse=True)
    picked = []
    sep = os.sep   # "\\" on Windows, as always; "/" on macOS and Linux
    for p, dd, df in changes:
        pl = p.lower().rstrip(sep) + sep
        # if a subfolder already explains almost all of the change, the parent folder is redundant
        if any(q.lower().startswith(pl) and abs(qd) >= abs(dd) * .8 for q, qd, _ in picked):
            continue
        picked = [x for x in picked if not (pl.startswith(x[0].lower().rstrip(sep) + sep) and abs(dd) >= abs(x[1]) * .8)] + [[p, dd, df]]
        if len(picked) >= 14:
            break
    picked.sort(key=lambda c: abs(c[1]), reverse=True)
    newbig = [x for x in cur.get("big", []) if x[2] > prev["when"]]
    newbig.sort(key=lambda x: x[1], reverse=True)
    return {"prev": prev["when"] * 1000, "now": cur["when"] * 1000, "delta": cur["size"] - prev["size"],
            "dfiles": cur["files"] - prev["files"], "changes": picked, "newbig": newbig[:12], "history": hist}


# ---------------- file actions ----------------
def _drive_roots():
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
    except Exception:
        return []
    return [f"{chr(65 + i)}:\\" for i in range(26) if mask >> i & 1]


def _protected_extra(path):
    """The shared safety rules of the Program Remover (removal/safety.py) plus what only matters here: other users'
    profiles, program folders on every drive, and the recycle bin / restore data of every drive. The path is judged
    under every name it has (as written and where it really is), so a junction, a short name, another case or a
    trailing dot cannot hide a protected folder."""
    from .removal import paths as rp, safety
    forms = rp.forms(path)
    if not forms:
        return tr("It's inside a folder StellarHub never touches.")
    protected = safety.protected_exact() | rp.self_paths()       # the folder itself or one that contains it
    allowed = safety.forbidden_exceptions()
    forbidden = safety.forbidden_trees()
    k = rp.known_folders()
    prog = {f for x in (k.get("ProgramFiles"), k.get("ProgramFilesX86"), os.environ.get("ProgramW6432"),
                        os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")) if x
            for f in rp.forms_cached(x)}
    for root in _drive_roots():
        for x in (os.path.join(root, "Program Files"), os.path.join(root, "Program Files (x86)")):
            prog.update(rp.forms_cached(x))
    win = rp.forms_cached(k.get("Windows") or "")
    prof = rp.forms_cached(k.get("Profile") or os.path.expanduser("~"))
    users = {os.path.dirname(f) for f in prof}
    for n in forms:
        parts = n.split("\\")
        if len(parts) >= 2 and parts[1] in ("$recycle.bin", "system volume information"):
            return tr("It's inside a folder StellarHub never touches.")
        for pe in protected:
            if rp.within_norm(pe, n):
                return tr("It's one of the main folders of your profile.")
        if not any(rp.within_norm(n, ex) for ex in allowed):
            for ft in forbidden:
                if rp.within_norm(n, ft):
                    return tr("It's inside a folder StellarHub never touches.")
        if any(rp.within_norm(n, x) for x in prog):
            return tr("It's a program folder: uninstall it from Program Remover.")
        if any(rp.within_norm(n, w) for w in win):
            return tr("It's inside a folder StellarHub never touches.")
        if any(rp.within_norm(n, u) for u in users if u) and not any(rp.within_norm(n, pf) for pf in prof):
            return tr("It belongs to another user.")
    return None


def _protected(path):
    """Why `path` must not be deleted, or None. Every comparison is on real paths (see _protected_extra)."""
    if _POSIX:
        return _protected_posix(path)
    try:
        from .removal import paths as rp
        forms = rp.forms(os.path.abspath(path))
        if not forms:
            return tr("It's inside a folder StellarHub never touches.")
        roots = [os.environ.get("SystemRoot", r"C:\Windows"), r"C:\$Recycle.Bin", r"C:\System Volume Information"]
        pd = os.environ.get("ProgramData", r"C:\ProgramData")
        roots += [os.path.join(pd, "Microsoft"), os.path.join(pd, "StellarHub"),
                  str(Path(os.path.abspath(__file__)).parents[2])]
        if getattr(sys, "frozen", False):  # installed: the folder that holds StellarHub.exe
            roots.append(os.path.dirname(sys.executable))
        roots = {f for r in roots for f in rp.forms_cached(r)}
        pfs = {f for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                            os.environ.get("ProgramW6432")) if pf for f in rp.forms_cached(pf)}
        for p in forms:
            if any(rp.within_norm(p, r) for r in roots):
                return tr("It's inside a folder StellarHub never touches.")
            if any(p == pf or os.path.dirname(p) == pf for pf in pfs):
                return tr("It's a program folder: uninstall it from Program Remover.")
            if os.path.basename(p) in SYS_NAMES:
                return tr("It's a Windows file (virtual memory or hibernation).")
            if os.path.splitdrive(p)[1] in ("", "\\"):
                return tr("It's the root of a drive.")
        return _protected_extra(path)
    except Exception as e:      # when the shared rules can't be read, block: a leftover is better than a lost file
        print("[storage] safety rules unavailable:", e)
        return tr("It's inside a folder StellarHub never touches.")


# macOS and Linux: folders StellarHub never sends to the bin, nor anything inside them (the system's own trees)
POSIX_NEVER = ("/bin", "/boot", "/dev", "/etc", "/lib", "/lib32", "/lib64", "/libx32", "/opt", "/proc", "/root", "/run",
               "/sbin", "/snap", "/srv", "/sys", "/usr", "/var", "/nix", "/System", "/Library", "/Applications",
               "/private", "/cores", "/Volumes", "/media", "/mnt", "/home", "/Users")
# ...and, inside the home folder, the folders themselves (what is in them may go) and the trees that are never touched
POSIX_HOME_MAIN = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos", "Movies", "Public", "Templates",
                   "Library", "Applications", ".config", ".local", ".local/share", ".cache", ".ssh", ".gnupg")
POSIX_HOME_NEVER = (".local/share/Trash", ".Trash", ".ssh", ".gnupg", "Library/Keychains", "Library/Mobile Documents")


def _posix_forms(path):
    """The path as written and where it really is (a link above it may point elsewhere), without a trailing slash."""
    a = os.path.abspath(path)
    forms = {a.rstrip("/") or "/"}
    try:
        forms.add(os.path.realpath(a).rstrip("/") or "/")
        forms.add(os.path.join(os.path.realpath(os.path.dirname(a)), os.path.basename(a)).rstrip("/") or "/")
    except (OSError, ValueError):
        pass
    return forms


def _protected_posix(path):
    """Why `path` must not go to the bin on macOS/Linux, or None. Judged under every name it has (as written and
    where it really is), so a link cannot hide a protected folder; when something can't be checked, it is protected."""
    def within(p, root):
        return p == root or p.startswith(root.rstrip("/") + "/")
    try:
        forms = _posix_forms(path)
        home = os.path.realpath(os.path.expanduser("~")).rstrip("/") or "/"
        homes = {os.path.dirname(home)} if os.path.dirname(home) not in ("", "/") else set()
        own = {str(Path(os.path.abspath(__file__)).parents[2]), _app_paths.data_dir(), _app_paths.local_dir()}
        if getattr(sys, "frozen", False):
            own.add(os.path.dirname(sys.executable))
        own = {os.path.realpath(x).rstrip("/") for x in own if x}
        try:
            mounts = {d["root"].rstrip("/") or "/" for d in _platform.get("fs").drives()}
        except Exception:  # noqa: BLE001
            mounts = {"/"}
        for p in forms:
            if p in mounts or p == "/":
                return tr("It's the root of a drive.")
            if p == home or any(p == os.path.join(home, m) for m in POSIX_HOME_MAIN):
                return tr("It's one of the main folders of your profile.")
            if any(within(p, os.path.join(home, n)) for n in POSIX_HOME_NEVER) or any(within(p, o) for o in own):
                return tr("It's inside a folder StellarHub never touches.")
            if "/.Trash-" in p + "/" or "/.Trashes/" in p + "/" or "/.Trash/" in p + "/":
                return tr("It's inside a folder StellarHub never touches.")
            if within(p, home):
                continue
            if any(within(p, h) for h in homes):
                return tr("It belongs to another user.")
            if any(within(p, r) for r in POSIX_NEVER) and not any(within(p, m) and m != "/" for m in mounts):
                return tr("It's inside a folder StellarHub never touches.")
        return None
    except Exception as e:  # noqa: BLE001  rules that can't be read block: a leftover is better than a lost file
        print("[storage] safety rules unavailable:", e)
        return tr("It's inside a folder StellarHub never touches.")


def can_delete(path):
    why = _protected(path)
    return {"ok": why is None, "why": why}


def reveal(path):
    if _POSIX:      # Finder / the file manager, through the platform layer's shell
        sh = _platform.get("shell")
        try:
            if os.path.lexists(path):
                sh.reveal(path)
                return True
            d = os.path.dirname(path)
            if os.path.isdir(d):
                sh.open_path(d)
                return True
        except (OSError, NotImplementedError):
            pass
        return False
    if os.path.exists(path):
        subprocess.Popen(["explorer.exe", "/select,", os.path.normpath(path)], creationflags=NO_WINDOW)
        return True
    d = os.path.dirname(path)
    if os.path.isdir(d):
        os.startfile(d)
        return True
    return False


class _SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR)]


def _size_up_to(path, limit):
    """Size in bytes of a file or folder, stopping as soon as it is above `limit` (links are not followed)."""
    try:
        if os.path.isfile(path) or os.path.islink(path):
            return os.lstat(path).st_size
    except OSError:
        return 0
    total = 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
                    if total > limit:
                        return total
        except OSError:
            continue
    return total


BIN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket"


def _bin_settings(root):
    """(Recycle Bin disabled for this drive?, size limit in bytes or None = Windows default). Reads what the
    "Recycle Bin Properties" dialog saves: per volume first, then the "same settings for all drives" ones."""
    import winreg
    guid = None
    buf = ctypes.create_unicode_buffer(80)
    if ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(root, buf, 80):
        a, b = buf.value.find("{"), buf.value.find("}")
        if 0 <= a < b:
            guid = buf.value[a:b + 1].upper()

    def val(sub, name):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, BIN_KEY + sub) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            return None
    per = "\\Volume\\" + guid if guid else None
    nuke = (val(per, "NukeOnDelete") if per else None)
    if nuke is None:
        nuke = val("", "NukeOnDelete")
    cap = (val(per, "MaxCapacity") if per else None)
    if cap is None:
        cap = val("", "MaxCapacity")
    return bool(nuke), (int(cap) * 1024 * 1024 if cap else None)


def _drive_type(root):
    return ctypes.windll.kernel32.GetDriveTypeW(root)


def _default_bin_cap(total):
    """Windows' default Recycle Bin size (Vista and later): 10% of the first 40 GB of the volume plus 5% of the rest.
    It used to be taken as 10% of the whole volume: on a 1 TB drive anything between ~53 GB and 100 GB was "sent to the
    Recycle Bin" and Windows, finding it too big, deleted it for good without asking."""
    first = 40 * 1024 ** 3
    return int(min(total, first) * .10 + max(0, total - first) * .05)


def can_recycle(path):
    """Would Windows really keep this in the Recycle Bin? (ok, reason). SHFileOperation deletes for good, without a
    word, on removable and network drives, when the bin is set to "don't move files to the Recycle Bin", and for
    items bigger than the bin's limit, so none of that can be left to chance."""
    if _POSIX:
        return _platform.get("fs").can_recycle(os.path.abspath(path))
    path = os.path.abspath(path)
    root = os.path.splitdrive(path)[0] + "\\"
    if path.startswith("\\\\") or len(root) < 3 or _drive_type(root) != 3:   # not a fixed local disk
        return False, "drive"
    try:
        off, cap = _bin_settings(root)
    except Exception:
        off, cap = False, None
    if off:
        return False, "off"
    if cap is None:
        cap = _default_bin_cap(_disk_of(path)["total"])
    if cap <= 0 or _size_up_to(path, cap) > cap:
        return False, "size"
    return True, ""


def _shell_delete(path, undo):
    """SHFileOperation FO_DELETE: to the Recycle Bin (undo=True) or for good. True when it is gone."""
    op = _SHFILEOPSTRUCTW()
    op.wFunc = 3  # FO_DELETE
    op.pFrom = path + "\0"
    flags = 0x0010 | 0x0004 | 0x0400  # NOCONFIRMATION | SILENT | NOERRORUI
    op.fFlags = flags | (0x0040 if undo else 0)  # ALLOWUNDO
    r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return not (r != 0 or op.fAnyOperationsAborted or os.path.exists(path))


def trash(path, permanent=False):
    """Sends to the Windows Recycle Bin (can be restored). Never inside protected areas.

    If it can't really be recycled (removable or network drive, bin turned off, too big for it) nothing is deleted:
    the result has noBin=True so the UI can ask, and only permanent=True (after that question) deletes for good."""
    path = os.path.abspath(path)
    why = _protected(path)
    if why:
        return {"ok": False, "error": why}
    if not os.path.exists(path):
        return {"ok": False, "error": tr("It no longer exists.")}
    size = 0
    try:
        size = os.path.getsize(path) if os.path.isfile(path) else 0
    except OSError:
        pass
    permanent = permanent is True
    if _POSIX:      # macOS/Linux: only ever to the Trash; deleting for good is not offered there
        if permanent:
            return {"ok": False, "error": tr("Deleting for good is not available on this system: nothing was deleted.")}
        ok, _why = can_recycle(path)
        if not ok:
            return {"ok": False, "noBin": True, "noPermanent": True,
                    "error": tr("It can't go to the Trash (this drive has none), so it was not deleted.")}
        if not _platform.get("fs").trash(path):
            return {"ok": False, "error": tr("It couldn't be moved to the Trash (is it open, or does it need admin permissions?).")}
    elif not permanent:
        ok, _why = can_recycle(path)
        if not ok:
            return {"ok": False, "noBin": True,
                    "error": tr("It can't go to the Recycle Bin (the drive has none, or it's too big for it), so it was not deleted.")}
    if not _POSIX and not _shell_delete(path, undo=not permanent):
        return {"ok": False, "error": tr("Windows couldn't move it to the Recycle Bin (is it open, or does it need admin permissions?).")}
    with _lock:
        s = _cur["scan"]
        if s is None and _spill["file"]:
            _spill["forget"].append(path)   # taken out when the scan is read back
        elif s is not None:
            _changed()
    if s is not None:
        _forget(s, path)
    return {"ok": True, "size": size, "permanent": permanent}


def _whole_hash(p):
    """The whole file's hash, the one the duplicate search keeps as "whole" (same algorithm, so it is shared)."""
    h = hashlib.blake2b(digest_size=20)
    with open(p, "rb") as fh:
        while True:
            b = fh.read(4 * 1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


_FINE_TIMES = {"ntfs", "refs", "apfs", "ext4", "btrfs", "xfs", "zfs", "f2fs"}
_fs_kind = {"t": 0.0, "map": {}}


def _times_trusted(path):
    """True when the file system holding `path` is local and stamps every write so that _identity() sees it (see
    _keep_problem). Anything else, or unknown, is not trusted: the files are read again before a copy goes."""
    try:
        if _POSIX:
            fs = _platform.get("fs")
            if fs.drive_type(path) == "network":
                return False
            return (fs.mount_of(path)[1] or "").lower() in _FINE_TIMES
        root = os.path.splitdrive(os.path.abspath(path))[0]
        if not root or root.startswith("\\\\"):
            return False                                  # a network share (a UNC path)
        now = time.monotonic()
        if now - _fs_kind["t"] > 30:                      # drives come and go: asked again after a while
            _fs_kind["map"] = {d["letter"].upper(): (d["fs"] or "").lower() for d in drives()}
            _fs_kind["t"] = now
        return _fs_kind["map"].get(root.upper(), "") in _FINE_TIMES   # local fixed or removable drives only
    except Exception:  # noqa: BLE001
        return False


def _keep_problem(keep, path):
    """None when `keep` (the copy the user keeps) is still there, a different file from `path`, with the same content;
    otherwise ("keep" | "copy", why). Checked again right before each copy goes: the search may be minutes old, the kept
    copy may have been moved, deleted or edited since (or be the very file `path` reaches through another name)."""
    try:
        if os.path.islink(keep) or not os.path.isfile(keep):
            return "keep", tr("The copy you keep is no longer there, so the other copies were not deleted.")
        if os.path.islink(path) or not os.path.isfile(path):
            return "copy", tr("It no longer exists.")
        a, b = _identity(keep), _identity(path)
        if a is None or b is None:
            return "keep", tr("The copy you keep could not be checked, so the other copies were not deleted.")
        if a[:3] == b[:3]:              # same volume and file id: one file under two names (a link), not a copy
            return "keep", tr("That copy is the same file as the one you keep, so it was not deleted.")
        if a[3:5] != b[3:5]:            # sizes differ
            return "copy", tr("It changed since the search: it is no longer the same as the copy you keep.")
        # The hash the search remembered is trusted only where _identity() surely moves with every write. A file
        # system may stamp two writes with the same time (FAT/exFAT: 2 s, HFS+: 1 s, tmpfs: ~1 ms, some network
        # shares: worse): an edit that keeps the size then leaves that tuple untouched, the remembered hash -- of the
        # content before the edit -- would be served as current, and the copy would go while the one the user keeps
        # is no longer the same. There both files are read again, whole (PR #46). NTFS and ReFS move their change time
        # on every write (a program cannot put it back), APFS, ext4, btrfs, xfs and zfs keep nanoseconds: there the
        # remembered hash holds, and a click on a big copy costs no reading of gigabytes (4.2.0).
        if _times_trusted(keep) and _times_trusted(path):
            _hashes_hold()
            try:
                same = _remembered(keep, "whole", lambda: _whole_hash(keep)) ==                     _remembered(path, "whole", lambda: _whole_hash(path))
            finally:
                _hashes_release()
        else:
            same = _whole_hash(keep) == _whole_hash(path)
        if not same:
            return "copy", tr("It changed since the search: it is no longer the same as the copy you keep.")
        # The two hashes are of what was on disk while they were read, and a program may write either file meanwhile
        # (a large file takes a while to read). Both are asked for their identity once more, as late as this check
        # can: a file that moved or changed under it is not deleted. What is left after this is the instant between
        # this stat and the file reaching the Recycle Bin, which only the trash itself can close (the move takes the
        # file that is there by then, not the one hashed here).
        if _identity(path) != b:
            return "copy", tr("It changed since the search: it is no longer the same as the copy you keep.")
        if _identity(keep) != a:
            return "keep", tr("The copy you keep could not be checked, so the other copies were not deleted.")
    except OSError:
        return "keep", tr("The copy you keep could not be checked, so the other copies were not deleted.")
    return None


def trash_copy(path, keep, permanent=False):
    """Duplicates: sends one copy away (as trash()), but only after checking again that `keep`, the copy the user
    keeps, is still there and has the same content. keepGone=True: the kept copy is gone, changed or the same file,
    so nothing of that group may be deleted; changed=True: this copy is no longer a duplicate (it stays)."""
    path, keep = os.path.abspath(path), os.path.abspath(keep)
    if os.path.normcase(path) == os.path.normcase(keep):
        return {"ok": False, "keepGone": True, "error": tr("That copy is the same file as the one you keep, so it was not deleted.")}
    why = _protected(path)
    if why:
        return {"ok": False, "error": why}
    bad = _keep_problem(keep, path)
    if bad:
        return {"ok": False, "keepGone": bad[0] == "keep", "changed": bad[0] == "copy", "error": bad[1]}
    return trash(path, permanent)


_FORGOT_MAX = 2000


def _parts_under(s, path):
    """The names that lead from the scan's root to `path` (normcase), or None when `path` is not under it."""
    sep = os.sep   # "\\" on Windows, as always; "/" on macOS and Linux
    pl, rl = os.path.normcase(path).rstrip(sep), os.path.normcase(_path(s.root)).rstrip(sep)
    if pl == rl:
        return []
    if not pl.startswith(rl + sep):
        return None
    return [x for x in pl[len(rl) + 1:].split(sep) if x]


def _walk_to(s, names):
    d = s.root
    for name in names:
        d = next((k for k in d.kids if os.path.normcase(k.name) == name), None)
        if d is None:
            return None
    return d


def _find_dir(s, path):
    """The folder of the scan at `path`, or None."""
    names = _parts_under(s, path)
    return None if names is None else _walk_to(s, names)


def _find_file(s, path):
    """(folder, entry) of a file of the scan by its path, or (None, None). Walks down from the root by name (the old
    way compared the path of every file of the scan, hundreds of thousands, for each one sent to the Recycle Bin)."""
    names = _parts_under(s, path)
    if not names:
        return None, None
    d = _walk_to(s, names[:-1])
    if d is None:
        return None, None
    for ent in d.files:
        if os.path.normcase(ent[1]) == names[-1] and ent[0] in s.fidx:
            return d, ent
    return None, None


def _forget(s, path):
    """Removes what was sent to the Recycle Bin from the scan, so the views stop showing it. Kept aside (s.forgot) so
    an Undo that brings it back from the Recycle Bin puts it back in the scan too."""
    d, ent = _find_file(s, path)
    if d is None:
        return
    fid = ent[0]
    d.files = [f for f in d.files if f[0] != fid]
    s.fidx.pop(fid, None)
    if any(x[1] == fid for x in s.big):
        s.big = [x for x in s.big if x[1] != fid]
        heapq.heapify(s.big)
    _resize(d, ent, -1)
    forgot = s.forgot
    forgot.pop(os.path.normcase(path), None)
    forgot[os.path.normcase(path)] = (d.id, list(ent))
    while len(forgot) > _FORGOT_MAX:
        forgot.pop(next(iter(forgot)))


def _resize(d, ent, sign):
    ty = ftype(ent[1], ent[4])
    x = d
    while x is not None:
        x.size += sign * ent[2]
        x.fc += sign
        if x.cats is not None:
            if sign < 0:
                if ty in x.cats:
                    x.cats[ty] = max(0, x.cats[ty] - ent[2])
            else:
                x.cats[ty] = x.cats.get(ty, 0) + ent[2]
        x = x.parent


def _unforget(s, path):
    """A file brought back from the Recycle Bin returns to the scan as it was before _forget took it out."""
    got = s.forgot.pop(os.path.normcase(path), None)
    if got is None:
        return False
    did, ent = got
    d = s.index.get(did)
    if d is None or ent[0] in s.fidx:
        return False
    ent = list(ent)
    d.files.append(ent)
    d.files.sort(key=lambda x: x[2], reverse=True)
    s.fidx[ent[0]] = (d, ent)
    if len(s.big) < BIG_KEEP:
        heapq.heappush(s.big, (ent[2], ent[0]))
    elif s.big and (ent[2], ent[0]) > s.big[0]:
        heapq.heapreplace(s.big, (ent[2], ent[0]))
    _resize(d, ent, +1)
    return True


def _bin_root(drive):
    return drive + "\\$Recycle.Bin"


def restore(path):
    """Takes the latest item deleted from that original path out of the Recycle Bin and puts it back."""
    path = os.path.abspath(path)
    if _POSIX:      # the freedesktop Trash / the macOS Trash, through the platform layer
        if os.path.lexists(path):
            return {"ok": False, "error": tr("There's already another file with that name in its place.")}
        if not _platform.get("fs").restore(path):
            return {"ok": False, "error": tr("It's not in the Trash, or it can't be put back from here: look for it in the Trash.")}
        _back_in_scan(path)
        return {"ok": True}
    best = _bin_find(path)
    if not best:
        return {"ok": False, "error": tr("It's not in the Recycle Bin. You can look for it in the Windows Recycle Bin.")}
    if os.path.exists(path):
        return {"ok": False, "error": tr("There's already another file with that name in its place.")}
    if not _bin_put_back(best, path):
        return {"ok": False, "error": tr("Couldn't restore it from here: open it from the Windows Recycle Bin.")}
    _back_in_scan(path)
    return {"ok": True}


def _bin_find(path):
    """(deletion time, $R item, $I record) of the latest item deleted from original path `path` (absolute) that the
    Recycle Bin of its drive holds, or None. (Also platform/windows/fs.restore.)"""
    drive = os.path.splitdrive(path)[0] or "C:"
    rb = _bin_root(drive)
    best = None
    try:
        for sid in os.listdir(rb):
            folder = os.path.join(rb, sid)
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for n in names:
                if not n.startswith("$I"):
                    continue
                try:
                    with open(os.path.join(folder, n), "rb") as fh:
                        raw = fh.read()
                    ver = int.from_bytes(raw[0:8], "little")
                    when = int.from_bytes(raw[16:24], "little")
                    if ver == 2:
                        ln = int.from_bytes(raw[24:28], "little")
                        orig = raw[28:28 + ln * 2].decode("utf-16-le").rstrip("\0")
                    else:
                        orig = raw[24:24 + 520].decode("utf-16-le").split("\0")[0]
                except (OSError, ValueError):   # unreadable, or a truncated/odd $I file: not a match, the rest still count
                    continue
                if os.path.normcase(orig) == os.path.normcase(path) and (best is None or when > best[0]):
                    best = (when, os.path.join(folder, "$R" + n[2:]), os.path.join(folder, n))
    except OSError:
        pass
    return best


def _bin_put_back(best, path):
    """Moves the item _bin_find() found back to `path` and drops its $I record. True when it is back."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.replace(best[1], path)
        try:
            os.remove(best[2])
        except OSError:
            pass
    except OSError:
        return False
    return True


def _back_in_scan(path):
    """Undo brought `path` back: the scan shows it again (sizes, Largest, a new duplicate search), as before trash()."""
    with _lock:
        s = _cur["scan"]
        if s is None and _spill["file"]:
            pending = [p for p in _spill["forget"] if os.path.normcase(p) == os.path.normcase(path)]
            if pending:                     # taken out only on paper: it simply is not taken out
                _spill["forget"].remove(pending[-1])
            else:
                _spill.setdefault("back", []).append(path)
            return
        if s is None:
            return
        _changed()
        _unforget(s, path)
