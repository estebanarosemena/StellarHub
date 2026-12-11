"""The contract of every platform interface: names, arguments, what comes back, what "not available" looks like.

Each class below is only a namespace that documents one interface; the real thing is a plain module per system,
stellarhub/platform/<os>/<interface>.py, with module-level functions of the same names and arguments (a class inside
an interface, like tray.Tray, is a class there too). Nothing here is called by the app: tests read it
(SPEC / signatures()) to check that every system's module has every name with the same arguments.

Rules for every implementation:
- Import nothing heavy at module level (pyobjc, PySide6, pythonnet, winreg...): import inside the function. Importing
  stellarhub.platform.<os>.<interface> must work on any system, so the tests can inspect it.
- Never raise because a tool or file is missing (system_profiler, lsblk, ioreg, /sys/...): return the "not available"
  value documented here (None, [], {}, False). Raise only for real errors the caller handles today (OSError on a
  write, PermissionError...).
- The data is the same shape on the three systems, in the format the app already uses on Windows: the engine and the
  interface must not need to know which system produced it.
- Windows modules only hand the call to the code that exists today (stellarhub/*.py, stellarhub/engine/*.py): same
  results, same cost.
- What a package has not written yet is `todo(...)`: it raises NotImplementedError naming the package that owns it.
- A member marked @posix_only is required of macos/ and linux/ only: on Windows the code it stands for is still
  inside engine/*.py, and the app asks the layer for it only off Windows (or with getattr / hasattr).

Owners in phase 1 (plan.md, section 5): WP-A = paths, instance, shell, window, tray, autostart; WP-B = hwinfo,
sensors, fs, benchio. The four folders: windows/, macos/, linux/, and posix/ (code macOS and Linux share; macos/ and
linux/ modules may simply re-export it)."""
import inspect


def todo(where, owner):
    """A placeholder for a function a work package has not written yet: calling it raises NotImplementedError."""
    def missing(*_a, **_k):
        raise NotImplementedError(f"{where} is not written yet ({owner})")
    missing.__name__ = where.rsplit(".", 1)[-1]
    missing.todo = owner
    return missing


def posix_only(f):
    """Marks a member of the contract that only macOS and Linux define: the app asks for it only there, or through
    getattr / hasattr (the Windows code it stands for is still inside engine/*.py). signatures(name, os="windows")
    leaves it out."""
    f.posix_only = True
    return f


# ---------------------------------------------------------------------------------------------------------- paths
class paths:
    """Where an INSTALLED copy keeps things on this system, folder named StellarHub included. The portable copy, the
    isolated test copies (STELLARHUB_ISOLATED) and STELLARHUB_DATA stay in stellarhub/paths.py, which asks these
    for the defaults. Nothing here creates folders.
      Windows: %APPDATA%\\StellarHub, %LOCALAPPDATA%\\StellarHub, logs in data_dir(), %ProgramData%\\StellarHub.
      macOS:   ~/Library/Application Support/StellarHub, ~/Library/Caches/StellarHub, ~/Library/Logs/StellarHub,
               machine_dir() = data_dir() (no machine-wide folder an ordinary user can write).
      Linux:   $XDG_CONFIG_HOME/StellarHub (settings), $XDG_CACHE_HOME/StellarHub, $XDG_STATE_HOME/StellarHub (logs),
               machine_dir() = $XDG_DATA_HOME/StellarHub (history, backups); each XDG_* with its standard default
               (~/.config, ~/.cache, ~/.local/state, ~/.local/share) when unset or not absolute."""

    def data_dir():
        """str: settings, logs (Windows), history. What paths.data_dir() returns today for an installed copy."""

    def local_dir():
        """str: this machine's cache: the interface's web profile, the PC's facts. What paths.local_dir() returns."""

    def log_dir():
        """str: where stellarhub.log goes (Windows: data_dir(), as today)."""

    def machine_dir():
        """str: what Windows keeps in %ProgramData%\\StellarHub (backups that belong to this PC)."""

    @posix_only
    def lock_dir():
        """str: where posix/instance.py keeps its lock file. macOS: local_dir(); Linux: $XDG_RUNTIME_DIR when it is
        an absolute, existing folder (per user and login, cleared at sign-out), else local_dir()."""


# ------------------------------------------------------------------------------------------------------- instance
class instance:
    """One StellarHub per user session. Windows: the named mutex of stellarhub/instance.py (unchanged). POSIX:
    fcntl.flock on a lock file (macOS: ~/Library/Caches/StellarHub/instance.lock; Linux: $XDG_RUNTIME_DIR/
    stellarhub.lock, else local_dir()), held open for the life of the process. The local port the second copy uses to
    wake the first one stays in stellarhub/instance.py (portable already)."""

    def claim(wait=0.0):
        """bool: True if this process now holds the single-instance lock; keeps trying `wait` seconds (float).
        Windows: instance.claim_single_instance(wait)."""

    def exists():
        """bool: another process holds the lock now (this one does not count if it holds it).
        Windows: instance.mutex_exists()."""

    def session_id(pid=None):
        """int: who `pid` (this process when None) belongs to, as the single instance and its local port need it; 0
        when the system does not say. Windows: the login session, instance.session_id(pid). POSIX: the user's real
        uid (os.getuid(), psutil's uids().real for another process; 0 for root and on error): every terminal and
        launcher of one user must find the same running copy, and os.getsid() differs between two terminals."""


# ---------------------------------------------------------------------------------------------------------- shell
class shell:
    """The desktop around the app. Every function returns quickly (never waits for the program it opens)."""

    def is_admin():
        """bool: running elevated (Windows: IsUserAnAdmin, config.is_admin; POSIX: os.geteuid() == 0)."""

    def open_path(path):
        """None: open a file or folder with its default program (os.startfile / `open` / `xdg-open`). OSError when
        it cannot be started."""

    def reveal(path):
        """None: show `path` selected in the file manager (Explorer /select / `open -R` / D-Bus
        org.freedesktop.FileManager1.ShowItems, else xdg-open of the folder). OSError when nothing can be started."""

    def open_url(url):
        """None: open an http(s) URL in the default browser (webbrowser.open everywhere is fine)."""

    def language():
        """str: the system's display language as a two-letter code StellarHub has (i18n.CODES), else "en".
        Windows: i18n.windows_language(). macOS: AppleLanguages. Linux: LANGUAGE / LC_ALL / LC_MESSAGES / LANG."""

    def system_dark():
        """bool | None: True if the system asks apps for dark mode, False for light, None when it cannot be read.
        Windows: `not winmgr.apps_light()` (None stays None). macOS: AppleInterfaceStyle. Linux: the
        org.freedesktop.appearance color-scheme portal, else gsettings color-scheme / gtk-theme ending in -dark."""

    def alert(title, text):
        """None: a modal error box that works before the window exists (log.fatal). Windows: MessageBoxW with the
        error icon, topmost. macOS: osascript display alert. Linux: zenity / kdialog if present. Never raises: with
        nothing to show it on, it prints to stderr."""

    def confirm(title, text):
        """bool: a Yes/No question box (the "quit anyway?" box). True only for Yes; False when it cannot be shown."""


# --------------------------------------------------------------------------------------------------------- window
class window:
    """How pywebview is driven on this system. Windows: everything app.py and stellarhub/api/*.py do today
    (edgechromium, WinForms through window.native, winmgr, chrome.py)."""

    GUI = "edgechromium"  # str: the `gui` for webview.start(): "edgechromium" | "cocoa" | "qt" (or "gtk", decision D1)

    def create_kwargs(base):
        """dict: the keyword arguments for webview.create_window() of the MAIN window: `base` (a dict, never modified)
        with this system's changes. Windows: base as it is (frameless=True, easy_drag=False...). macOS/Linux, phase 1:
        frameless=False (the native title bar), no easy_drag, no off-screen x/y."""

    def start_kwargs():
        """dict: extra keyword arguments for webview.start() besides http_server/http_port/debug: at least
        {"gui": GUI, "private_mode": False, "storage_path": <local_dir()/WebView2 or webview>}."""

    def after_shown(window, api):
        """None: what this system does once the main window is shown (Windows: title bar color, corners, ...; may be
        a no-op). Never raises."""

    def zoom(window, factor):
        """bool: set the page zoom (1.0 = 100 %). Windows: WebView2's ZoomFactor through window.native. Elsewhere:
        False, and the interface zooms with CSS itself."""

    def is_minimized(window):
        """bool | None: the window is minimized now; None when the system cannot say (Wayland)."""

    def keep_on_top(window, on):
        """bool: set or clear "always on top" (the widget); False where the system does not allow it (Wayland)."""


# ----------------------------------------------------------------------------------------------------------- tray
class tray:
    """The notification-area / menu-bar icon. Windows: stellarhub/tray.py's Tray (pystray, the crisp icon, the panel).
    macOS: NSStatusItem (pyobjc). Linux: QSystemTrayIcon on Qt's thread (D1 = Qt). The icon image itself comes from
    stellarhub.tray.make_icon_image (Pillow), shared by all."""

    class Tray:
        def __init__(self, api):
            """`api` is the stellarhub.api.Api instance (open the window, the widget, quit...)."""

        def start(self):
            """bool: True once the icon is up. False when there is no tray (GNOME without the AppIndicator
            extension, a session without a status area): the app then quits when its window closes, as today when
            Tray.start() fails. Never raises."""

        def stop(self):
            """None: remove the icon. Safe to call twice or after a failed start."""

        def notify(self, text, title="StellarHub", on_click=None):
            """None: a notification from the app; `on_click` (callable, may be None) runs when it is clicked, where
            the system tells. Without a way to notify: nothing happens."""

        def rebuild(self):
            """None: rebuild the menu (the language or the profile changed)."""

        def refresh(self):
            """None: update the menu's check marks (the widget opened or closed, a feature switched). Before start()
            or without an icon: nothing."""


# ------------------------------------------------------------------------------------------------------ autostart
class autostart:
    """"Open with Windows" / "Open at login", minimized to the tray. The rules of stellarhub/autostart.py stay there
    (the portable copy never adds itself; sync() only fixes an entry that points to a StellarHub that is gone, never
    rewrites it on its own). Windows: HKCU\\...\\Run (today's code). macOS: ~/Library/LaunchAgents/
    io.github.estebanarosemena.stellarhub.plist (RunAtLoad, ProgramArguments [exe, --tray]). Linux:
    ~/.config/autostart/stellarhub.desktop (Exec="<exe>" --tray, X-GNOME-Autostart-enabled=true)."""

    def command():
        """str: the command line the entry should hold, with --tray, in this system's own form (Windows:
        '"<exe>" --tray' exactly as today; macOS/Linux: the same text, which is also what the entry stores)."""

    def current():
        """str | None: the command the entry holds now (same form as command()), None when there is no entry or it
        cannot be read."""

    def write(on, *, now=...):
        """None: add (on=True) or remove the entry; an entry already as asked is not written again. OSError when the
        system refuses. `now` (keyword only): the entry as the caller has just read it with current()
        (stellarhub/autostart.write), so it is not read twice; left out, write() reads it itself."""

    def program_of(value):
        """str: the program a stored command starts (the quoted first part, or everything before " --")."""

    def remove_if_ours():
        """None: the uninstaller's step (startup.py, --uninstall-cleanup): remove the entry when it starts this copy
        (sys.executable); an entry of another copy stays. Never raises."""


# --------------------------------------------------------------------------------------------------------- hwinfo
class hwinfo:
    """The PC's facts for Home, pcfit and the Device Tester. engine/system.py keeps ALL the logic (_build, labels,
    the cache in pcinfo.json, classify); only the raw reading moves here."""

    def query():
        """dict: the raw facts, the SAME keys system._query() returns on Windows today (system._query_wmi() +
        "sysDisk" + "nets"), any value None/[] when unknown:
          maker, model, family, sku: str|None; chassis: [int] (SMBIOS chassis types); pcType, pcTypeEx: int|None;
          os: str ("Microsoft Windows 11 Pro" / "macOS 15.1" / "Ubuntu 24.04.1 LTS"); osVer, build, ubr: str|int|None;
          installDate: str|None; bios, biosDate, board, boardMaker: str|None;
          cpu: {name: str, cores: int, threads: int, maxMhz: int|None, l2: int|None (KB), l3: int|None (KB),
                socket: str|None};
          gpus: [{name, pnp (Windows PnP id or "PCI\\VEN_xxxx&DEV_xxxx" built from the PCI ids, else None),
                  driver, driverDate, ram (bytes|None), w, h, hz}];
          ram: [{cap (bytes), speed (MT/s|None), maker, part, slot, type (SMBIOS memory type int|None)}];
          slots: int|None;
          disks: [{id: str, name: str, media: "SSD"|"HDD"|"Unspecified", bus: "NVMe"|"SATA"|"USB"|..., size: bytes,
                   health: "Healthy"|"Warning"|"Unhealthy"|"Unknown"}];
          audio: [str]; monitors: [{inst, name, maker, code}]; monSizes: [{inst, w (cm), h (cm)}];
          monConn: [{inst, tech}]; sysDisk: the disks[].id the system runs from (or None);
          nets: [{name, speed ("1 Gbps"), media}].
        Slow is fine (it runs in the background, ~1-3 s); it never raises: what cannot be read is None/[]."""

    def displays():
        """[dict]: connected displays, the format of system.displays(): {device: str, x, y, w, h (physical px),
        hz: int|None, primary: bool, lw, lh (logical px), mons: [monitor inst ids]}. [] when unknown."""

    def cpu_name():
        """str | None: the processor's marketing name, fast (pcfit asks it at start): Windows registry
        ProcessorNameString, macOS sysctl machdep.cpu.brand_string, Linux /proc/cpuinfo "model name"."""

    def sys_drive():
        """str: the root of the drive the system runs from: "C:\\" (SystemDrive) on Windows, "/" elsewhere (macOS: "/"
        is the sealed system volume; data lives on /System/Volumes/Data, which psutil.disk_usage("/") reports)."""

    @posix_only
    def disks():
        """[dict]: query()'s "disks" alone, quicker than the whole query (Live Monitor's disks, Health's SMART rows).
        The disk the system runs from ("/") also has "system": True, when it can be told. [] when unknown.
        (Windows: engine/monitor.py and health.py read them themselves.)"""

    @posix_only
    def disk_health(ids=None):
        """{disk id (disks()'s "id"): {health: "Healthy"|"Warning"|"Unhealthy", src: str, and when known wear (% used),
        hours (power-on), temp (C), mediaErr, spare (%)}} of the disks whose SMART verdict can be read WITHOUT root
        (Linux: smartctl when this user may open the device, else UDisks; macOS: {}, disks() carries its status).
        `ids` limits it to those disks. {} when none; never raises. Slow (child processes): Live Monitor's Disks
        tab and Health's daily snapshot only, never at start."""


# -------------------------------------------------------------------------------------------------------- sensors
class sensors:
    """Live readings that psutil does not give, for engine/telemetry.py's Sampler. On Windows the Sampler keeps its
    own readers (PDH, NVML, ADL, LHM, IOCTL, wlanapi) unchanged: windows.sensors.NATIVE is True and read() returns
    {}. On macOS/Linux NATIVE is False and the Sampler merges read() into its sample."""

    NATIVE = True  # bool: the Sampler reads these itself (Windows only)

    def read():
        """dict: any of these telemetry keys, a key left out (or None) when there is no reading; cheap enough for
        every sample (1 Hz):
          cpuFreq (GHz), cpuTemp (C), cpuTempSrc (str: "hwmon" | "acpi" | ...), cpuPower (W), fanCpu (rpm),
          gpu (% of the main GPU), igpu (% of the integrated one), gpuTemp (C), gpuPower (W), gpuClock (GHz, as
          Windows' NVML / ADL readings: MHz / 1000), vram, vramTotal (GB), fanGpu (%),
          gpuState ("active" | "idle" | "asleep" | "integrated" | None), gpuHotspot (C), gpuMemTemp (C),
          gpuVolt (V), gpuMemClock (GHz),
          gpus ([{name, gpu, vram, vramTotal, temp, power, clock (GHz), fan, state}] when more than one dedicated card),
          batteryPower (W, negative while discharging), batteryHealth (%), batteryCycles, batteryDesignWh,
          batteryFullWh, wifiSignal (0-100).
        (Live Monitor's battery report, Windows' powercfg, stays in engine/monitor.py: WP-B decides its POSIX form.)"""

    @posix_only
    def gpu_wanted(on):
        """The Sampler's set_active(gpu=...): False = nobody looks at GPU data (or the window is hidden): let go of
        driver sessions that keep a dedicated card awake (NVML) and leave alone the cards the system may power down,
        as Windows' Sampler does. True = read them again. Returns nothing."""

    @posix_only
    def disk_temps(ids=None):
        """{disk id (hwinfo.disks()'s "id"): {"temp": C, "tempLimit": C | None}} of the drives that report their
        temperature without administrator rights (Linux: NVMe's hwmon, SATA with drivetemp; macOS: none); `ids`
        limits it to those disks. {} when none. (Windows: engine/monitor.py reads SMART itself.)"""


# ------------------------------------------------------------------------------------------------------------- fs
class fs:
    """Files and drives for the Storage Checker. engine/storage.py keeps the scan, the tree, duplicates, compare and
    the safety rules; only the system calls move here."""

    def drives():
        """[dict]: the drives a user would scan, the format of storage.drives() today: {root: str ("C:\\" or the
        mount point), letter: str ("C:" or the volume's name for display), label: str, fs: str ("NTFS", "apfs",
        "ext4"...), total, free, used: bytes, removable: bool, system: bool}. POSIX skips pseudo and system-only
        mounts (proc, sysfs, tmpfs, squashfs/snaps, overlay, /System/Volumes/* except Data, /boot*)."""

    def scandir(path):
        """[(name: str, is_dir: bool, is_link: bool, size: int (bytes; 0 for folders), mtime: float (epoch s))]: one
        folder's entries, symbolic links / junctions never followed (is_link True and is_dir False for them).
        Raises OSError like os.scandir (the walker counts it as an unreadable folder). Windows: the batched
        GetFileInformationByHandleEx listing storage.py uses today; POSIX: os.scandir + lstat."""

    def can_recycle(path):
        """(bool, reason): would trash(path) keep it recoverable? reason "" when yes, else "drive" (removable /
        network / not a local disk), "off" (the bin is turned off), "size" (bigger than the bin keeps)."""

    def trash(path):
        """bool: move `path` to the system's bin (Recycle Bin / ~/.Trash via NSFileManager / freedesktop Trash).
        True when it is gone from its place and recoverable; False when nothing was done. Never deletes for good."""

    def restore(path):
        """bool: put back the latest item trashed from original path `path`; False if there is none."""

    def drive_type(path):
        """str: "fixed" | "removable" | "network" | "other" for the drive that holds `path`."""

    @posix_only
    def mount_of(path, parts=None):
        """(mount point: str, fstype: str, device: str) of the file system that holds `path`: the longest mount point
        above it ("/", "", "" when none is known). `parts`: psutil.disk_partitions(all=True) already read (tests)."""

    @posix_only
    def mounts_inside(root, parts=None):
        """set[str]: the other file systems mounted below `root` (not root itself): a scan of a whole drive does not
        walk into them, like du -x (Windows: drive letters do not nest)."""


# ------------------------------------------------------------------------------------------------------- benchio
class benchio:
    """The disk test of the Benchmark without the OS cache in the way, and CPU pinning. engine/benchmark.py keeps the
    test itself (sizes, patterns, threads, scoring). Windows: FILE_FLAG_NO_BUFFERING (+ WRITE_THROUGH), IOCP and
    SetThreadAffinityMask as today. Linux: O_DIRECT (posix_fadvise(DONTNEED) when the file system refuses it).
    macOS: fcntl F_NOCACHE."""

    ALIGN = 4096  # int: offsets, sizes and buffers of direct I/O are multiples of this

    class Handle:
        """What open_direct() returns: an open test file, with .direct (bool) and .path (str), and the system's own
        handle (Windows: .h, the file HANDLE; POSIX: .fd); only benchio's functions use that one."""

    def open_direct(path, size, write):
        """(handle, direct: bool): open (creating and sizing to `size` bytes when write=True) bypassing the OS
        cache. `direct` False when the system had to fall back to cached I/O (the result is then marked). OSError
        on failure. The handle (a Handle) is what pread/pwrite/close take."""

    def aligned(n):
        """(buffer, memoryview): `n` bytes (a multiple of ALIGN) whose address is aligned to ALIGN; keep `buffer`
        alive while the view is used."""

    def pread(handle, view, offset):
        """int: bytes read into `view` at `offset`. Thread-safe (several threads give the queue depth)."""

    def pwrite(handle, view, offset):
        """int: bytes written from `view` at `offset`. Thread-safe."""

    def close(handle):
        """None."""

    def pin(cpu):
        """bool: pin the calling thread to logical CPU `cpu`; False where not possible (macOS): the test runs
        unpinned."""

    def memcmp(a, b, n):
        """int: 0 when the first n bytes of a and b are equal (libc/msvcrt memcmp). a, b: addresses (int, what the
        Benchmark's memory test passes) or ctypes objects; POSIX also takes buffers (aligned()'s views)."""

    @posix_only
    def drop_cache(handle):
        """bool: for a file open_direct() could only open cached (direct False): its pages written to the disk and
        dropped from the OS cache (fsync + posix_fadvise DONTNEED), so the next reads come from the disk. The
        Benchmark calls it where it exists (getattr); Windows never falls back to cached I/O."""


# ------------------------------------------------------------------------------------------------------ packages
class packages:
    """The Program Updater's package managers (phase 2.1). Windows keeps its own engine unchanged (engine/updater.py:
    winget, Windows Update, Defender, pip, npm): windows.packages.NATIVE is True and its functions answer "nothing".
    On macOS/Linux NATIVE is False and engine/updater.py hands its searches and installs to these:
      macOS: Homebrew (formulae, casks) and the Mac App Store through mas for apps; softwareupdate -l for the system,
             listed only (installing is System Settings' job: open_system_updates()).
      Linux: Flatpak (user and system) and snap for apps; PackageKit (pkcon) for the system, or on Arch checkupdates
             and pacman -Syu, all or nothing.
    (Installed programs, search, install and uninstall come with the Program Remover and App Hangar, phases 2.2-2.3.)

    An update row is a dict in the shape of engine/updater.scan_apps' winget rows: {id (unique, "<mgr>:..."),
    kind: "pkg", mgr ("brew" | "mas" | "softwareupdate" | "packagekit" | "flatpak" | "snap" | "pacman"), ref (the
    manager's own id of the item), name, pub, from, to (versions; "" when unknown), source, cat ("apps" | "system" |
    "security"), mb (download size in MB or None), admin (always False: privileges are asked per action), reboot,
    notes [str], optional, unknownVersion, pinned, user, manual (listed only: macOS' own updates), whole (Arch: only
    all of them together), batch (rows of one batch key may be updated together: one password prompt), and scope
    (brew: "formula" | "cask"; flatpak: "user" | "system"), branch (flatpak) where they apply}.

    Looking never changes anything and never asks for a password; a missing tool is found=False in managers() and no
    rows, never an exception. Updating runs only what the page sends after the user chose it (posix/packages.py
    checks every id against its manager's format; no shell)."""

    NATIVE = True  # bool: engine/updater.py does it itself (Windows only)

    def managers():
        """[{id, name, found: bool, scope: "apps" | "system", install: what to install to have it ("" if found)}]:
        what this system could ask, for the page's Sources panel. Quick (looks for programs only)."""

    def outdated(job=None):
        """{"items": [row], "pins": {row id: pinned version}, "errors": {manager id: its last line}, "managers":
        managers()}: the apps' updates (macOS: Homebrew, mas; Linux: Flatpak, snap), every manager at once. Brings
        the managers' lists up to date first (brew update). Slow is fine (seconds to a minute: a job); `job` (may be
        None) is only read for job.cancelled."""

    def system_updates(job=None):
        """{"tool": manager id | None (none found), "items": [row], "error": str | None (the tool failed: never shown
        as "up to date"), "missing": the package to install when the tool is not there | None, "manual": the rows are
        installed elsewhere (macOS), "whole": only all together (Arch), "reboot": a restart is already pending}."""

    def upgrade(job, item, on_line=None):
        """(state: "done" | "fail" | "cancel", message: str | None (translated, for the queue's row), reboot: bool):
        update one row as the page sends it ({mgr, ref, scope, branch} or {mgr, refs: [...]} for a batch; Arch:
        {mgr: "pacman", ref: "*", confirmed: True}). Runs to its end (minutes); stops when job.cancelled; each line of
        output goes to on_line(str). Privileges only where the manager needs them (pkexec, polkit, osascript).
        Windows: NotAvailable (it never gets here)."""

    def open_system_updates():
        """bool: open the system's own updates page (macOS: System Settings > Software Update; Linux: the desktop's
        software centre), False when there is none."""

    # App Hangar (4.3.0, posix/apps.py). References: cask:<token>, formula:<name> (macOS); flatpak:<app id>,
    # native:<binary>:<deb>|<rpm>|<arch>|<suse> (Linux). Windows keeps winget (engine/hangar.py): status None, the rest
    # NotAvailable.
    def hangar_status():
        """{"tool": "brew" | "flatpak", "found": bool, "setup": what the page offers to set up ("brew" | "flatpak" |
        "flathub") or None, "remote": where Flathub is ("user" | "system" | None, Linux), "family": deb | rpm |
        arch | suse | None (Linux)}. Quick: no network."""

    def hangar_installed(job, refs):
        """{"installed": the references of `refs` that are installed, "all": every reference installed (for search
        results), "error": str | None}. Read-only."""

    def hangar_search(job, query, limit=40):
        """{"q", "items": [{id (a reference), name, version, source ("brew" | "flathub"), desc}], "more"}. Read-only."""

    def hangar_install(job, ref, on_line=None):
        """(state "done" | "skip" | "fail" | "cancel", message or None, extra {terminal: the user has to run it in
        Terminal (macOS, it asks for the password)}). Checks `ref` first; never a shell; never sudo."""

    def hangar_setup(job, what, on_line=None):
        """Sets up the source the page offered: "brew" (macOS: copies the official command, opens Terminal),
        "flatpak" (Linux: installs it, polkit asks, and adds Flathub for the user), "flathub" (only the remote).
        (state, message, extra)."""

    def hangar_terminal(ref):
        """macOS: copies the install command of `ref` and opens Terminal: {"ok", "cmd", "copied"}; else None."""


# ---------------------------------------------------------------------------------------------------- selfupdate
class selfupdate:
    """StellarHub's own updates (phase 3). engine/selfupdate.py keeps everything that is the same everywhere: asking
    GitHub (or STELLARHUB_UPDATE_URL), choosing the release file, downloading it, checking its Ed25519 signature
    (manifest: file name, version, SHA-256; TRUSTED_KEYS), state.json and the note for after the update. This
    interface says which file this copy takes and how it is put in place.
      Windows: NATIVE, and engine/selfupdate.py's own code does the rest exactly as before (Setup / portable .zip).
      macOS:   StellarHub-X-macos-arm64.zip: unpacked with ditto beside the .app (codesign --verify --deep --strict),
               then the NEW copy, once the app has closed, swaps the bundles (--finish-update) and opens itself.
      Linux:   an AppImage ($APPIMAGE) takes StellarHub-X-x86_64.AppImage and replaces its own file (os.replace,
               the running copy keeps the old one open); the .deb takes stellarhub_X_amd64.deb, installed once the
               app has closed with `pkexec apt-get install` (the system asks for the password)."""

    NATIVE = True  # bool: True on Windows only (engine/selfupdate.py does it all); the members below are POSIX's

    def asset_kind(portable):
        """str: the release file this copy updates with, a key of engine/selfupdate.ASSETS: "setup" | "portable"
        (Windows, `portable` says which) | "macos" | "appimage" | "deb". Never another system's."""

    @posix_only
    def mode():
        """str: how this copy updates: "source" (from the source code), "app" (macOS bundle in a folder this user can
        write), "appimage" (an AppImage this user can replace), "deb" (installed by the .deb, pkexec and apt-get
        present) or "page" (anything else: a read-only place, a translocated or unknown copy: only the release page
        is offered)."""

    @posix_only
    def update_dir():
        """str: where the updater downloads and keeps state.json: <local_dir()>/update (the program's own folder is
        read-only or signed)."""

    @posix_only
    def updater_cmd():
        """[str]: the command line that starts the updater (this program with --self-update, detached). An AppImage
        starts its file ($APPIMAGE), not the mounted program: the updater must outlive the app's mount."""

    @posix_only
    def install(path, ver):
        """dict: put the verified download `path` (release version `ver`) where it goes as far as can be done with the
        app still open; what it returns goes into state.json with "ready". AppImage: the file is replaced ({} ); macOS:
        unpacked and checked beside the bundle ({"new": <new .app>}); .deb: nothing yet ({}). Raises (with .why:
        "apply", "signature", "admin") when it cannot."""

    @posix_only
    def reopen_cmd(st, pid):
        """[str]: what the app starts right before it closes for the update (state.json `st` says "ready"; `pid` is the
        app's): the new AppImage with --wait-pid, the new .app with --finish-update <bundle> <pid>, or this program
        with --finish-update <file.deb> <pid>. [] when there is nothing to start."""

    @posix_only
    def apply(dst, st):
        """str: --finish-update, once the app has closed: put the update in place (macOS: `dst` is the old bundle, the
        new one is the running program; .deb: `dst` is the downloaded and re-verified file) and return the program to
        open. Raises (with .why) when it could not; the old version is then still there to open (program(dst))."""

    @posix_only
    def program(dst):
        """str: the program to open after apply() failed: the old version, still in place."""

    @posix_only
    def spawn(argv):
        """bool: start argv detached (own session, no inherited handles, the environment without what PyInstaller's
        bootloader set for this program). False when it could not be started."""

    @posix_only
    def wait_pid(pid, seconds):
        """bool: True once process `pid` is gone (False when it is still there after `seconds`)."""

    @posix_only
    def lock(folder, wait, cancelled):
        """The open lock file of the one updater that runs (fcntl.flock in `folder`, waited for up to `wait` s while
        cancelled() is False); True when no lock file can be made (the update still runs); None when another updater
        kept it or the user cancelled."""


# ------------------------------------------------------------------------------------- cleaner (4.3.0)
class cleaner:
    """Super Optimizer > Cleanup on macOS and Linux: a closed list of folders per system (macos/cleaner.py,
    linux/cleaner.py), the rules and the work in posix/clean.py (Windows' are engine/removal/cleaner.py). Results have
    the shape of Windows' cleaner.scan / cleaner.clean."""

    @posix_only
    def categories():
        """{id: category}: label, group, roots / globs, temp, mine, trash, process, default, desc, skipNames, refused."""

    @posix_only
    def scan(days=7, exclude=(), on_item=None):
        """Measures every category (read-only): [{id, label, group, desc, size, count, default, needs_admin, busy,
        process, rows?, rest?, keptSize?, keptCount?, skipped?, skipReason?}]; on_item(item) as each one is done."""

    @posix_only
    def clean(ids, days=7, exclude=(), cancel=None, on_progress=None):
        """Cleans those categories: {freed, deleted, skipped, cancelled, per: {id: bytes}, partial: [ids]}."""


# ---------------------------------------------------------------------------------- startitems (4.3.0)
class startitems:
    """Super Optimizer > Startup on macOS (launch agents) and Linux (autostart entries, the user's systemd services);
    Windows' is engine/optimizer.py. Every change is reversible and asks for no password."""

    @posix_only
    def list_items(job=None):
        """{"items": [rows of Windows' startup_list shape: id, ids, onIds, name, pub, on, impact, origin, path,
        target, hklm, missing, children, count, isrc, icon, note?, locked?, lockText?], "measured": False}."""

    @posix_only
    def set_enabled(ids, enabled):
        """Turns those items on or off: {"ok": True, "changed": [ids]} or {"ok": False, "error", "changed"}. Every id
        is checked before anything changes."""

    @posix_only
    def settings_page():
        """Opens the system's own page for what starts at sign-in (macOS Login Items; Linux the autostart folder)."""


# -------------------------------------------------------------------------------------------- for the tests
SPEC = {"paths": paths, "instance": instance, "shell": shell, "window": window, "tray": tray,
        "autostart": autostart, "hwinfo": hwinfo, "sensors": sensors, "fs": fs, "benchio": benchio,
        "packages": packages,
        "selfupdate": selfupdate, "cleaner": cleaner, "startitems": startitems}


def signatures(name, os=None):
    """{member: [argument names] or None for a constant or a class}: what interface `name` must define at module
    level. A class (tray.Tray) also lists its methods as "Tray.method". Keyword-only arguments are listed after the
    others. os="windows" leaves out the members marked posix_only."""
    out = {}
    for k, v in vars(SPEC[name]).items():
        if k.startswith("_"):
            continue
        if os == "windows" and getattr(v, "posix_only", False):
            continue
        if inspect.isfunction(v):
            out[k] = list(inspect.signature(v).parameters)
        elif inspect.isclass(v):
            out[k] = None
            for mk, mv in vars(v).items():
                if inspect.isfunction(mv) and (not mk.startswith("_") or mk == "__init__"):
                    out[f"{k}.{mk}"] = list(inspect.signature(mv).parameters)
        else:
            out[k] = None
    return out
