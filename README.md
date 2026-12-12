<div align="center">

# 🪐 StellarHub

**The control center for your PC, on Windows, macOS and Linux.**
Live hardware stats, drivers, apps, disk space, cleanup and hardware tests, in one carefully crafted app.

[![License: GPL v3](https://img.shields.io/badge/license-GPLv3-FF7A66.svg)](LICENSE)
![Windows 10 | 11](https://img.shields.io/badge/Windows-10%20%7C%2011-9ED6FF.svg)
![macOS 13+ (Apple Silicon)](https://img.shields.io/badge/macOS-13%2B%20Apple%20Silicon-9ED6FF.svg)
![Linux x86_64](https://img.shields.io/badge/Linux-x86__64-9ED6FF.svg)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3572A5.svg)
[![Release](https://img.shields.io/github/v/release/estebanarosemena/StellarHub?color=F4C26B)](https://github.com/estebanarosemena/StellarHub/releases/latest)

![StellarHub home screen](docs/img/home.png)

<table>
<tr>
<td width="50%"><img src="docs/img/start-screen.png" alt="The start screen: the StellarHub planet, its ring lights up while it loads" width="100%"></td>
<td width="50%"><img src="docs/img/home-3d.png" alt="Home in 3D: your PC as a model you can rotate" width="100%"></td>
</tr>
<tr>
<td align="center"><sub>The start screen: the planet's ring lights up while it loads</sub></td>
<td align="center"><sub>Home in 3D: your PC as a model you can rotate (desktops get a tower)</sub></td>
</tr>
</table>

</div>

## 📑 Contents

- [What it is](#-what-it-is)
- [What's new in 3.0](#-whats-new-in-30)
- [Screenshots](#-screenshots)
- [Modules](#-modules)
- [Also included](#-also-included)
- [Getting started](#-getting-started)
- [Keyboard shortcuts](#-keyboard-shortcuts)
- [Controller support](#-controller-support)
- [Safety](#-safety)
- [Privacy](#-privacy)
- [Code signing policy](#-code-signing-policy)
- [How it's built](#-how-its-built)
- [Roadmap](#-roadmap)
- [Contributing](#-contributing)
- [License and credits](#-license-and-credits)

## ✨ What it is

StellarHub brings together the tools that are usually spread across half a dozen programs: a system monitor,
a driver and app updater, an uninstaller that removes leftovers, a disk space analyzer, an optimizer and a
peripheral tester.

Everything works with **real data from your PC**, everything that changes the system is **reversible** whenever
possible, and the interface is designed to be a pleasure to use: smooth animations, a configurable starfield and
no cluttered screens.

It runs on **Windows 10 and 11**, and since 4.0 also on **macOS** (Apple Silicon) and **Linux**. Since 4.3 a Mac or a
Linux PC has every module except Driver Updater, each with what that system allows: App Hangar through Homebrew or
Flathub, Program Updater, Program Remover, Super Optimizer's Cleanup, Startup and Repair, Privacy & Security and
Scheduled Tasks. See [macOS and Linux](#-macos-and-linux).

## 🌗 What's new in 3.0

StellarHub 3.0.0 **"Orion"** adds four things, each inside a place that was already there (no new module, no new
dock icon):

- **Light mode**: StellarHub follows Windows' light or dark setting by itself, or you pick one in
  *Settings > Appearance*. Every screen, chart and the 3D view has a calm daylight look, and each theme has a light
  version of its own: *Star chart* (white cards floating on astronomer's graph paper), *Dawn* (a soft sunrise sky) and
  *Zenith* (cool porcelain, crisp, the most contrast).
- **Health over time**: tap *System health* on Home to see how your disks, free space, temperatures, startup and
  battery are doing over the weeks, in plain words. It only speaks up when something is really getting worse, and it
  stays on your PC.
- **Gaming profile**: one click in the top bar or the tray for best performance, the apps you chose closed,
  notifications quiet and StellarHub calm; one more click puts everything back exactly as it was. There's a Quiet
  profile for battery too.
- **Weekly report**: once a week, a short summary of what was cleaned, updated and fixed, how your PC's health is
  trending, and one useful tip. You can turn it off in *Settings > General*.

## 🖼️ Screenshots

<table>
<tr>
<td width="50%" valign="top"><img src="docs/img/live-monitor.png" alt="Live Monitor" width="100%"><br><b>Live Monitor</b><br><sub>CPU, GPU, memory, disks, network and battery in real time</sub></td>
<td width="50%" valign="top"><img src="docs/img/storage-checker.png" alt="Storage Checker" width="100%"><br><b>Storage Checker</b><br><sub>What every folder takes up, on a map you can explore</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/img/program-remover.png" alt="Program Remover" width="100%"><br><b>Program Remover</b><br><sub>Uninstall and clear the leftovers, with a quarantine to undo</sub></td>
<td width="50%" valign="top"><img src="docs/img/settings.png" alt="Settings" width="100%"><br><b>Settings</b><br><sub>Theme, colors, size, sounds, language and almost everything else</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/img/super-optimizer.png" alt="Super Optimizer" width="100%"><br><b>Super Optimizer</b><br><sub>Cleanup, startup, services and performance, always reversible</sub></td>
<td width="50%" valign="top"><img src="docs/img/privacy.png" alt="Privacy &amp; Security" width="100%"><br><b>Privacy &amp; Security</b><br><sub>What can see you, what is open and how well Windows protects you</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/img/program-updater.png" alt="Program Updater" width="100%"><br><b>Program Updater</b><br><sub>Apps, Windows, Store and components in one queue</sub></td>
<td width="50%" valign="top"><img src="docs/img/driver-updater.png" alt="Driver Updater" width="100%"><br><b>Driver Updater</b><br><sub>Drivers from Windows Update, signed by Microsoft</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/img/app-hangar.png" alt="App Hangar" width="100%"><br><b>App Hangar</b><br><sub>Pick apps from a catalog and install them all at once</sub></td>
<td width="50%" valign="top"><img src="docs/img/benchmark.png" alt="Benchmark Testing" width="100%"><br><b>Benchmark Testing</b><br><sub>Score every component and stress-test your PC</sub></td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/img/device-tester.png" alt="Device Tester" width="100%"><br><b>Device Tester</b><br><sub>Keyboard, screen, speakers, microphone, camera, mouse and controller</sub></td>
<td width="50%" valign="top"><img src="docs/img/scheduled-tasks.png" alt="Scheduled Tasks" width="100%"><br><b>Scheduled Tasks</b><br><sub>Maintenance that runs on its own, on your rules</sub></td>
</tr>
</table>

> Screenshots were taken with sample data.

## 🧩 Modules

> On macOS and Linux every module is there except Driver Updater (drivers come with the system there: macOS' own
> updates, your distribution's kernel and firmware). Each section below says what a module does on a Mac and on Linux;
> what only Windows has (the registry, services, Debloat, Windows' tracking settings…) doesn't show up there.

### ⌂ Home
Your PC at a glance: the real model, its components as a **tile grid** or a **3D model** you can rotate, live
stats (CPU, GPU, temperatures, memory, disk, network, battery), system health and what needs attention. Each
component opens a detail card with live data; the displays card even shows what is on each monitor right now.

### ∿ Live Monitor
CPU per thread (performance and efficient cores apart), real clock speed, NVIDIA GPU (load, temperature, power,
VRAM), memory, disks with **SMART** health, network and Wi-Fi, battery wear, processes with their icons, and system
health (failing devices and critical events explained in plain language).

### ⇅ Driver Updater
Drivers come from **Windows Update**: signed by Microsoft, the same source as Windows Settings. StellarHub has no driver
database of its own. A full driver inventory, search and install with a restore point first, devices with problems or no
longer connected, **driver backups**, stored versions to roll back to, and history.

### ⌫ Program Remover
Standard, silent or forced uninstall; a **leftover scanner** with a confidence score and the reason for each item;
a **quarantine** so everything can be undone; batch uninstall; **watched installs** (removes exactly what an
installer created); and a hunter mode (point at a window to find out which program it belongs to).

On a Mac it removes the apps in Applications (a Homebrew cask with `brew uninstall --cask`, any other app to the
Trash) and looks for leftovers in ~/Library by the app's bundle id; on Linux, Flatpak and Snap apps, AppImages and
your distribution's packages (simulated first: if removing one would take part of the system with it, StellarHub says
so and does nothing). Leftovers go to the quarantine, where they can be put back.

### ↻ Program Updater
App updates through **winget**, Windows Update, Microsoft Store, system components (.NET, Visual C++, WebView2…)
and developer tools (pip, npm); on macOS through **Homebrew** and the Mac App Store (`mas`), with macOS updates
listed, and on Linux through your distribution's packages (PackageKit: apt, dnf, zypper; or pacman), **Flatpak** and
**Snap**, with release notes and a queue that shows real progress. When an update fails it
says why in plain words (it reads the installer's log for the step that failed and the program that held its files),
with Details, "Close X and retry" and "Open the installer"; App Hangar does the same for installs.

### ⇪ App Hangar
Pick apps from a curated catalog of 150+ trusted programs (or search all of winget) and install them in one go,
with real progress. Ready-made **kits** (Essentials, Gamer, Developer, Creator…), your own kits, and a short code to
set up another PC the same way.

On a Mac it installs with **Homebrew** (13 Mac-only apps such as Rectangle, Raycast, IINA and Stats join the
catalog); on Linux with **Flathub** for your account (16 Linux-only apps such as Flatseal, Mission Center, Bottles and
Lutris), and a few tools from your distribution (Git, Python, Node.js…). If Homebrew is missing, StellarHub opens
Terminal with its official install command for you to paste; if Flatpak or Flathub are missing, it sets them up.
Installers that ask for your password (some Mac apps ship a .pkg) open in Terminal instead: StellarHub never
handles your password.

### ▦ Storage Checker
An interactive map of what each folder takes up, WinDirStat style, with zoom and free space in view. As administrator it reads the NTFS master file table directly, so a full drive scan takes seconds. File types,
largest files, **duplicates**, and comparisons with earlier scans to see what grew.

### ↯ Super Optimizer
Cleanup of temp files and caches, **startup** apps, services, Windows **repairs** (SFC, DISM, chkdsk,
network, Windows Update…) with live output, performance settings (power plan, visual effects, game mode,
hardware-accelerated GPU scheduling), and **Debloat**: remove preinstalled apps and turn off ads, suggestions,
Widgets, Copilot and Bing in Start search. Everything backed up first and undoable.
A **registry cleaner** exists too, but it is off by default (Microsoft doesn't usually recommend them, and Windows doesn't
need one to stay fast): turn it on in Settings > General > Registry cleaner. It is never part of "Optimize everything".
Its backups stay listed in Settings > Backups and restore either way.

On a Mac and on Linux it has **Cleanup** (app and browser caches, logs and crash reports, thumbnails, your own
temporary files and, only if you tick it, the Trash, with the same rules: recent files, open programs and your
exclusions are kept, and nothing asks for a password), **Startup** (your launch agents, or your autostart entries and
user services, turned off and on again), **Repair** (Linux: check the installed packages' files, finish interrupted
installs, empty the DNS cache, shrink the system logs, empty the package cache; Mac: check the startup disk, empty the
DNS cache) and, on Linux, **Performance** (the power profile). Repairs that need your password ask for it with the
system's own window, only when you start them.

### ⛨ Privacy & Security
A privacy and security score with plain-language findings: which apps used your camera, microphone or location and
when, antivirus, firewall, Secure Boot, TPM, encryption and patch age, open ports and who can reach them, 20 Windows
tracking settings with undo, and an audit of everything that starts on its own (tasks, services, browser extensions).

On a Mac and on Linux it reads the system's protection (Mac: System Integrity Protection, Gatekeeper, FileVault, the
firewall, security updates, XProtect; Linux: Secure Boot, disk encryption, the firewall, AppArmor or SELinux, pending
updates and restarts), the app permissions (Mac: what you allowed in Privacy & Security; Linux: what each Flatpak app
may use) and the network, and each finding opens the system's own page to fix it.

### ◷ Benchmark Testing
Test every component or run them all for a **StellarHub Score**: processor (per core), graphics (WebGL scenes),
memory bandwidth and latency, CrystalDiskMark-style disk tests, an opt-in network test, and a **stress test** with
live temperatures, clocks and throttling detection. Every run is kept to compare over time.

### ⌨︎ Device Tester
Keyboard (laptop, 100 %, TKL, 75 %, 65 % and several layouts), dead pixels, speakers, microphone, camera and
mouse, with a **CPS test**.

### ◎ Scheduled Tasks
Maintenance tasks that run on their own: you choose when (a time, at startup, on unplugging, when space runs low…),
under which conditions and what to do.

On a Mac and on Linux routines run while StellarHub is open or hidden in the tray, with the same editor, calendar and
log: cleanups, the Trash, old downloads, app updates that never ask for a password (Homebrew, Flatpak), looking for
system updates, commands, opening and closing apps, sleep. What a desktop can't tell (how long it's been idle on some
Wayland desktops, the Wi-Fi name on a Mac…) is shown as not available, with the reason.

## 🎛️ Also included

- **Always-on-top widget**, large (with charts) or small (a slim bar), above everything including the taskbar and on
  every virtual desktop.
- **Tray icon**: a left click opens a panel with live stats, every module and quick actions; a right click shows the
  classic menu. Closing the window keeps StellarHub running in the background.
- **Backups and restore** in Settings: restore points (create, turn on protection, delete) and every backup StellarHub
  made, in one place.
- **Updates itself** from this repository's releases, and installs only files signed by its author (see
  [Updates and security](#-updates-and-security)). Versions with new
  features download in the background and install the next time you open StellarHub; big versions ask you first;
  small fixes wait in *Settings > Updates*. All of it can be turned off there.
- **Command palette** (`Ctrl K`) to jump to any tool or action by typing.
- **Optional administrator mode**, and a permanent one if you want it (installed for all users, it opens without the
  Windows prompt; a per-user install or the portable version asks Windows each time).
- **Settings for almost everything**: light or dark mode, theme, colors, interface size, density, corners, starfield, animation
  intensity and speed, shortcuts to Windows tools and more.
- **Quiet interface sounds**: short, soft sounds for clicks, tabs, dialogs, notifications, scans and updates, never
  more than one per action. Volume and four groups (interface, notifications, tasks, system) in *Settings > Sound*.
- **Follow long work from anywhere**: while a scan, cleanup, update queue or test runs, the module's dock icon wears a
  thin progress ring, Home lists it live, and the taskbar button shows the progress; when it ends elsewhere you get a
  notice with *View* (a Windows notification if StellarHub is in the tray) and a small badge on the icon.
- The **side buttons of your mouse** go back and forward, like in a browser.
- **Lighter effects on battery**: unplugged, StellarHub switches to simpler effects, a calmer starfield and slower
  live data, so it stays smooth and saves power (*Settings > Animation*, on by default). Hidden in the tray it uses
  no GPU at all.
- **Ten languages**: English, Español, Português (Brasil), Italiano, Français, 简体中文, 日本語, Русский, Українська and Tiếng Việt. It follows the system's
  language by default and can be changed in *Settings > General*.

## 🚀 Getting started

### ◇ Install it (Windows)

Download **`StellarHub-Setup-x.y.z.exe`** from the [latest release](https://github.com/estebanarosemena/StellarHub/releases/latest)
and run it. By default it installs **for you only**, in `%LOCALAPPDATA%\Programs\StellarHub`: no administrator
rights and no Windows prompt (the setup also offers *Install for all users*, into `Program Files`, which asks Windows
once). It adds a Start menu shortcut and can be removed from *Settings > Apps* like any other program, and the
installer creates no scheduled task. Silent installs use `/CURRENTUSER` (the default) or `/ALLUSERS`, plus
`/DIR=...`; an existing all-users install is upgraded in place. Requires Windows 10 (1809) or 11, 64-bit; if your PC lacks the
[WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/), the setup downloads it from Microsoft
(and only runs it if it is signed by Microsoft).

After that, StellarHub keeps itself up to date. A per-user install does it with no prompt at all. An all-users
install asks Windows **once**, the first time, and then makes an on-demand *StellarHub\Update* task (no schedule) so
every later update is silent; uninstalling removes it.

| Version | Example | What happens |
|---|---|---|
| Big | **2**.0.0 | A window shows what's new and you choose when to update |
| New features | 1.**2**.0 | Downloads in the background and installs the next time you open StellarHub (*Settings > Updates > Install new features automatically*) |
| Small fixes | 1.2.**3** | Never interrupts you: it waits in *Settings > Updates* |

Every big version also gets a **name**: a figure of Greek or Roman mythology that is also a star, moon or
constellation, short and easy to say. **3.x is _Orion_** (2.x was _Atlas_); feature and fix versions keep the name of
their big version. It shows in a corner of every view (`v3.0.0 · ORION`) and on the start screen, engraved on the planet.

#### Why an antivirus may flag it

StellarHub is new, not code-signed yet and talks to Windows a lot (drivers, services, startup entries, the
registry), which is exactly what heuristic and machine-learning detections watch. A few engines have flagged it as
"generic" or "suspicious" with no specific malware name, Kaspersky's System Watcher has stopped 2.0.0 while it ran
(`PDM:Trojan.Win32.Generic`) and Microsoft Defender has quarantined a 2.1 install
(`Behavior:Win32/Persistence.A!ml`, a machine-learning verdict): verdicts on behaviour, not on the file. What is
done about it:

- the program is built by GitHub Actions from this public repository, with PyInstaller's bootloader **compiled from
  source** (not the prebuilt one shared by thousands of programs), as a folder, without packers, with a full version
  resource and application manifest;
- it installs **per user** by default (no administrator rights, nothing in `Program Files` or scheduled tasks), and
  reads Windows through WMI inside its own process instead of starting hidden PowerShell windows;
- since 2.1.1 the live data reads the Wi-Fi signal and the NVIDIA card through Windows' and NVIDIA's own libraries
  inside the process (it used to start `netsh` every ten seconds and `nvidia-smi`), PowerShell is never started with
  `-ExecutionPolicy Bypass` or `-WindowStyle Hidden`, the junk cleaner never opens Windows' core processes (such as
  `lsass.exe`) or security software to ask what files they use, and an elevated start only looks at its scheduled
  tasks when there can be something to fix (once per version), instead of at every start;
- nothing is added to Windows' startup (the `Run` key) or the Task Scheduler unless you turn on the matching setting,
  and since 3.1 nothing is ever put back there on its own: an entry that is already right is not written again, one
  that something else removed stays removed (the setting turns itself off), StellarHub's own tasks (only in an install
  for all users) are made and read through the Task Scheduler's documented interface inside the process, with a plain
  description and no trigger, instead of starting `schtasks.exe`, and a per-user update leaves no helper behind to
  reopen the app (the installer does it);
- every release is signed by the author and reported to the antivirus vendors as a false positive.

What it still does, all of it visible in the code: it checks GitHub for a new version a few seconds after it opens
and, for a version with new features, downloads the installer in the background (checked against the author's
signature before it is ever run) to install it at the next start; the storage map (reading the disk's file table) and
the cleaner (asking running programs which files they have open, so it never deletes them) work with a few helper
copies of itself (`StellarHub.exe --multiprocessing-fork ...`), only while a scan or a cleanup runs.

If yours stops it, you can check the file yourself ([Verifying a download yourself](#verifying-a-download-yourself))
or scan it on [VirusTotal](https://www.virustotal.com).

### ◇ Or take it with you (portable, Windows)

Download **`StellarHub-Portable-x.y.z.zip`** from the same release and unzip it anywhere, for example a USB drive.
Run `StellarHub.exe` inside the `StellarHub` folder: no installation. It keeps its settings in a `Data` folder next to
it, adds nothing to Windows' startup or scheduled tasks, and updates itself in place like the installed version.
The PC needs the WebView2 Runtime (Windows 11 and up-to-date Windows 10 already have it). What StellarHub backs up
before changing a PC stays on that PC, so those changes can be undone there.

> The installer is not code-signed yet (see the [code signing policy](#-code-signing-policy)), so Windows
> SmartScreen may say it is from an "unknown publisher". Each release lists the SHA-256 of the setup file and a
> signature of the author, so you can check it is the original (see
> [Verifying a download yourself](#verifying-a-download-yourself)).

### ◇ macOS and Linux

StellarHub also runs on **macOS 13 or later on Apple Silicon** and on **64-bit Linux** (x86_64, glibc 2.35 or
later: Ubuntu 22.04, Debian 12, Fedora, Arch and newer; X11 or Wayland). Since 4.3 it has every module except Driver
Updater there; what each one does on a Mac or on Linux is at the end of its section in [Modules](#-modules). What
needs your password asks for it with the system's own window (pkexec on Linux, macOS' administrator prompt), only when
you start it yourself: a scheduled task never does.

| | File | Updates itself |
|---|---|---|
| macOS (Apple Silicon) | `StellarHub-x.y.z-macos-arm64.dmg`: open it and drag StellarHub to Applications | yes (from `StellarHub-x.y.z-macos-arm64.zip`) |
| Linux, any distribution | `StellarHub-x.y.z-x86_64.AppImage`: make it executable (`chmod +x`) and run it | yes, in place (if you can write its folder) |
| Debian, Ubuntu, Mint, Pop!_OS | `stellarhub_x.y.z_amd64.deb`: `sudo apt install ./stellarhub_x.y.z_amd64.deb` | yes, asking for your password |

The AppImage uses the graphics libraries every Linux desktop already has (Mesa/OpenGL, X11's xcb, Wayland); the
`.deb` lists them as dependencies. Every file has its `.sha256` and its signature (`.sig`), like the Windows ones
([Updates and security](#-updates-and-security)).

**Opening it the first time on macOS.** The Mac version is not notarized by Apple yet (it is signed "ad hoc", which
every app needs to run on Apple Silicon, but not with an Apple Developer ID). macOS therefore stops the first opening
of a downloaded copy with "Apple could not verify StellarHub is free of malware". On **macOS 15 Sequoia and later**
right-click > Open no longer gets past it; instead:

1. Open StellarHub once (double-click) and close the warning.
2. Go to **System Settings > Privacy & Security**, scroll down to "StellarHub was blocked..." and click
   **Open Anyway**, then confirm with your password (or Touch ID).

Or, in Terminal, remove the download's quarantine mark: `xattr -dr com.apple.quarantine /Applications/StellarHub.app`.
You only do this once: StellarHub's own updates are downloaded by the app itself, checked against the author's
signature, and are not quarantined, so macOS does not ask again. (macOS may also ask once whether StellarHub may find
devices on your local network: its window talks to its engine through a local port.)

**Chromium's sandbox on Linux.** StellarHub's window is Qt WebEngine (Chromium), whose sandbox needs unprivileged user
namespaces. Ubuntu 23.10 and later allow them only to programs with an AppArmor profile that says so. The `.deb`
installs such a profile for `/opt/stellarhub` only (`/etc/apparmor.d/stellarhub`, the same kind Ubuntu ships for
Chrome and VS Code), so the installed StellarHub keeps the sandbox on. An AppImage can be anywhere, so no profile can
name it: there StellarHub checks at start whether the system allows the sandbox and turns it off only when it does
not (the log says `Chromium sandbox: off` and why). The window only ever shows StellarHub's own local files, never
web pages, so this second wall is not what keeps you safe, but it is kept wherever the system allows it. Setting
`QTWEBENGINE_DISABLE_SANDBOX` yourself always wins.

### ◇ Run it from source

Needs Python 3.12 or later.

```powershell
git clone https://github.com/estebanarosemena/StellarHub.git
cd StellarHub
python -m pip install -r requirements.txt
pythonw run.py
```

For development, `python run.py --debug` opens the developer tools for the interface.

### ◇ Build the installer

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

It creates a clean build environment with pinned versions, runs the tests, builds `StellarHub.exe` with
PyInstaller and packs it with [Inno Setup](https://jrsoftware.org/isinfo.php) 6.7+ into `dist\`. The app is built
as a folder (not a single self-extracting file) and without UPX, so it starts as fast as running from source and
does not look like a packed executable to antivirus software. Release builds also **compile PyInstaller's
bootloader from source**: the prebuilt one is byte-for-byte the same in thousands of programs, some of them malware,
and antivirus machine-learning models match on it. The build installs the pinned PyInstaller from its source package
with `PYINSTALLER_COMPILE_BOOTLOADER=1` and fails if `packaging\check_bootloader.py` finds the result identical to the
official wheel's. Locally it compiles it when Visual Studio's C++ tools are found (`STELLARHUB_COMPILE_BOOTLOADER=1`
forces it, `=0` skips it) and otherwise keeps the prebuilt one and says so. `StellarHub.exe` carries a complete version
resource (`packaging\make_assets.py`) and an application manifest (`packaging\StellarHub.manifest`).

Releases are built from this repository by GitHub Actions ([`.github/workflows/build.yml`](.github/workflows/build.yml)),
with the same script.

macOS and Linux: `bash packaging/build_macos.sh` (on a Mac with Apple Silicon: the `.app`, its `.zip` and the
`.dmg`) and `bash packaging/build_linux.sh` (on Ubuntu 22.04: the AppImage and the `.deb`), each with pinned versions
in its own clean environment, the tests first. GitHub Actions builds them with the same scripts
([`.github/workflows/build-posix.yml`](.github/workflows/build-posix.yml)), checks that each built program starts,
and runs an end-to-end update (an older build updates itself to the new one from a local server, with a test key).

### ◇ Administrator mode

StellarHub works without it, in limited mode. Installing drivers, cleaning system files, repairing Windows or
reading the CPU temperature and disk SMART data require it; the app suggests it quietly when needed.

When something you click needs it, StellarHub asks in a small window; *Open as administrator* reopens it elevated
right where you were (same module, tab, search and scroll) and picks up the action you asked for, with its usual
confirmation. *Always open as administrator* (Settings > Administrator) uses a scheduled task only in an install
for all users, whose program folder only administrators can change. In a per-user install the folder is yours,
so any program you run could replace StellarHub.exe there: Windows asks each time instead, and a task left by an
earlier version is removed the next time StellarHub runs as administrator.

Many PCs (especially desktop motherboards) don't report the CPU temperature to Windows at all. In that case
StellarHub reads it from [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor),
[HWiNFO](https://www.hwinfo.com/) (with *Shared Memory Support* on) or [Core Temp](https://www.alcpu.com/CoreTemp/)
if one of them is running, and says which one it used.

## ⌨️ Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl K` | Search for a tool or action |
| `Ctrl ,` | Settings |
| `Ctrl 1` … `Ctrl 9` | Go to a module |
| `Alt ←` / `Alt →` or mouse side buttons | Back / forward |
| `Esc` | Close whatever is open, or go back to Home |
| Double-click the top bar | Maximize or restore |
| `Tab` / `Shift Tab` | Move between buttons (dialogs keep the focus inside) |

## 🎮 Controller support

Use StellarHub from the couch or on a handheld: it works with Xbox-style controllers and with handhelds such as the
ROG Ally, and shows PlayStation button names for DualShock and DualSense pads. A focus ring follows you around and
a bar at the bottom lists the buttons that work right now. Plug in or pair a controller and press any button; touch
the mouse or keyboard and the normal interface comes back. With no controller connected it costs nothing.

| Button | Action |
|---|---|
| D-pad / left stick | Move around |
| `A` | Select |
| `B` | Back, or close the dialog |
| `LB` / `RB` | Previous / next tab |
| `LT` / `RT` | Previous / next module |
| `Y` | Search (command palette) |
| `Menu` | Settings |
| `View` | Home |
| Right stick | Scroll |

It can be turned off in *Settings > General*. To check a controller (buttons, triggers, sticks, drift, rumble) open
*Device Tester > Controller*.

## 🛡️ Safety

StellarHub touches sensitive parts of the system (above all on Windows), so it does it carefully:

- Everything that changes the system **asks for confirmation** first.
- Before important changes it creates a **restore point**, saves a **backup** (registry, services, startup) or
  moves deleted items to a **quarantine** they can be restored from.
- Some areas are **never touched**: Windows itself, shared folders, personal data, critical services, kernel
  drivers and StellarHub's own folder.
- Whatever the system does not report is shown as "—": the app never makes up numbers.

## 🔒 Privacy

StellarHub has no account, no telemetry and no analytics: it never sends anything about you or your PC anywhere.
The few times it goes online (to check for its own updates, to download app icons, or for a network test you
start) are listed in [PRIVACY.md](PRIVACY.md), with how to turn each one off.

## 🔐 Updates and security

Every file of a release (`StellarHub-Setup-x.y.z.exe`, `StellarHub-Portable-x.y.z.zip`, and from 4.0
`StellarHub-x.y.z-macos-arm64.dmg` / `.zip`, `StellarHub-x.y.z-x86_64.AppImage` and `stellarhub_x.y.z_amd64.deb`)
comes with a detached
signature (`.sig`) made by the author on his own PC with an Ed25519 key that never leaves it. StellarHub 2.0.0 and
later carry the matching public key inside the program and install an update only if:

1. the release has a `.sig` for that file,
2. the signature covers the file's name, its version and the SHA-256 of the exact bytes StellarHub downloaded, and
3. it was made by a key StellarHub trusts.

So a stolen GitHub account is not enough to push a malicious update: whoever has it can upload files, but cannot
sign them. A release without a valid signature is never installed by StellarHub; it only offers to open the release
page. The published `.sha256` files are for people; the signature is what the app relies on. The key list lives in
`stellarhub/engine/selfupdate.py` and can be rotated by a release signed with the old key. The verification code is
plain Python (`stellarhub/ed25519.py`, tested against all the RFC 8032 test vectors), with no extra dependencies.
Each copy takes only its own system's file (a Mac never takes the AppImage, a `.deb` install never takes the Windows
installer), and since the signature covers the file name, a signature made for another system's file is refused.

### Verifying a download yourself

Download the file and its `.sig` from the release, then, with Python 3.12+ and this repository:

```powershell
python tools/release_sign.py verify StellarHub-Setup-2.1.0.exe StellarHub-Setup-2.1.0.exe.sig --version 2.1.0
```

It prints `OK` only if the file is exactly what the author signed for that version. (`--pubkey <hex>` checks against
a key you got elsewhere instead of the one in the code.)

## 🔏 Code signing policy

StellarHub is applying to the [SignPath Foundation](https://signpath.org) for free code signing for open-source
projects. Once accepted, releases will say: *Free code signing provided by [SignPath.io](https://about.signpath.io),
certificate by [SignPath Foundation](https://signpath.org)*.

- **What gets signed:** only the installer and program built by GitHub Actions from this repository
  ([`.github/workflows/build.yml`](.github/workflows/build.yml)), never a file built on a personal computer.
- **Committers and reviewers:** [estebanarosemena](https://github.com/estebanarosemena)
- **Approvers** (every release is approved by hand before it is signed): [estebanarosemena](https://github.com/estebanarosemena)
- **Privacy:** see [PRIVACY.md](PRIVACY.md). This program will not transfer any information to other networked
  systems unless specifically requested by the user or the person installing or operating it.

## 🏗️ How it's built

- **Python** for everything that talks to the system (`stellarhub/engine/`, with each system's own parts in
  `stellarhub/platform/`). On Windows: live telemetry (psutil, performance counters, nvidia-smi), WMI (in-process,
  through .NET), PowerShell only for what you ask for, Windows Update, winget, pnputil… On macOS and Linux: psutil and
  the system's own tools and files.
- **A single interface** in plain HTML, CSS and JavaScript, no frameworks (`stellarhub/ui/`), inside a native
  window powered by [pywebview](https://pywebview.flowrl.com/): WebView2 on Windows, WebKit on macOS and Qt WebEngine on
  Linux.
- How a module is written and how it talks to the engine: [`docs/UI_CONTRACT.md`](docs/UI_CONTRACT.md).

```
run.py                     launcher
stellarhub/
├─ app.py                  entry point: main() wires the pieces below together
├─ config.py               constants, folders and the mode this copy runs in (installed, portable, test)
├─ settings.py             settings.json: read, write, reset, the installer's --setup, file migrations
├─ startup.py              everything before the window: command-line modes, start screen, staged update
├─ instance.py             single-instance lock, handoff to / takeover from another copy
├─ elevation.py            administrator mode: the scheduled task and the elevated relaunch
├─ resume.py               the ticket that brings the elevated copy back to where you were (and what you asked)
├─ autostart.py            "open at sign-in" entry (Run key, LaunchAgent or XDG autostart)
├─ log.py                  the [phase] start timeline, the log file, the last-resort error box
├─ winmgr.py               window mechanics: DPI, tray-panel placement, corners, WebView2 visibility
├─ api/                    what the interface can call (pywebview js_api), one mixin per area
├─ chrome.py               custom window frame (move, resize, maximize)
├─ tray.py                 tray icon
├─ engine/                 engine: one file per module, plus telemetry, system info and long-running jobs
│  └─ removal/             leftover scanner, quarantine, cleanup and Windows startup
├─ platform/               what differs per system: windows/, macos/, linux/ (and posix/ for both)
└─ ui/                     interface: core, shell, modules, Home views and widget
packaging/                 build scripts, PyInstaller recipe, Inno Setup installer, portable .zip, macOS .dmg, AppImage and .deb
tests/                     engine tests (they never touch the system)
docs/                      UI contract and screenshots
designs/                   the early design explorations
```

**Tests:** `python -m unittest discover -s tests -t .`

## 🗺️ Roadmap

- [x] Full interface for all 12 modules
- [x] Real engine: telemetry, drivers, apps, updates, disk, optimizer and monitor
- [x] Scheduled tasks running on their own (while StellarHub is open, also hidden in the tray)
- [x] `.exe` installer
- [x] Ten languages
- [x] Automatic StellarHub updates from this repository
- [x] Portable version (1.0.0)
- [x] Updates signed by the author, verified before installing (2.0.0)
- [x] Controller navigation and a controller tester (2.0.0)
- [x] Desktop-tower 3D view, lighter mode for battery and integrated graphics (2.0.0)
- [x] Long work followed from anywhere: dock rings, Home, taskbar progress and completion notices (2.0.0)
- [x] Handheld gaming PCs and small screens: compact scrolling layout, full controller navigation, handheld 3D view (2.1.0)
- [x] 3D views for tablets, all-in-ones and mini PCs (2.1.0)
- [x] Light mode, Health over time, Gaming and Quiet profiles, Weekly report (3.0.0)
- [x] macOS (Apple Silicon) and Linux: Home, Live Monitor, Storage Checker, Benchmark Testing, Device Tester and Program Updater (4.0.0)
- [x] Vietnamese, the tenth language (4.2.0)
- [x] App Hangar, Program Remover, Super Optimizer (Cleanup, Startup, Repair; the power profile on Linux), Privacy &
  Security and Scheduled Tasks on macOS and Linux (4.3.0)
- [ ] Driver Updater on Linux: the drivers in use and firmware through fwupd (being studied)
- [ ] Code-signed releases (SignPath Foundation)

## 🤝 Contributing

Ideas, bug reports and improvements are welcome: open an issue or a pull request. If you add or change a module,
start with [`docs/UI_CONTRACT.md`](docs/UI_CONTRACT.md), and only test anything that touches the system in
read-only mode.

Translations live in [`stellarhub/ui/i18n/`](stellarhub/ui/i18n/): one JSON file per language and area, with the
rules and glossary in its README. Corrections from native speakers are especially welcome.

## 📜 License and credits

Created by **Esteban Arosemena** and **Claude**.

StellarHub is free software: you can redistribute it and/or modify it under the terms of the
**GNU General Public License v3.0**. See [LICENSE](LICENSE).

Built with [pywebview](https://github.com/r0x0r/pywebview) (BSD-3), [psutil](https://github.com/giampaolo/psutil)
(BSD-3), [pystray](https://github.com/moses-palmer/pystray) (LGPLv3), [Pillow](https://python-pillow.org/)
(MIT-CMU), [three.js](https://threejs.org/) (MIT) and the [Unbounded](https://github.com/googlefonts/unbounded)
and [Onest](https://github.com/simpals/onest) fonts (SIL Open Font License 1.1).

The processor's temperature through PawnIO (only after the user installs it) comes from
[LibreHardwareMonitorLib](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) 0.9.6 (MPL-2.0, unmodified),
which embeds the signed [PawnIO modules](https://github.com/namazso/PawnIO.Modules) by namazso (LGPL-2.1), with
Microsoft's System.Memory, System.Buffers, System.Runtime.CompilerServices.Unsafe and System.Numerics.Vectors (MIT).
[PawnIO](https://pawnio.eu/) itself (free, closed-source) is not part of StellarHub. Versions, sources, hashes and the
license texts are in [`stellarhub/vendor/lhm`](stellarhub/vendor/lhm/NOTICE.txt).

Sounds: **Orbital**, an original set made for StellarHub (CC0), except the soft hover of secondary elements, based on
["UI hover"](https://freesound.org/people/unfa/sounds/565131/) by unfa on Freesound (CC0; low-passed and shortened), and the notification
sound, "UI_Single_Set 2_01.wav" from ["UI Utility Pack Vol 1"](https://opengameart.org/content/jc-sounds-ui-utility-pack-vol-1)
by JC Sounds, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) (modified: trimmed, faded and
loudness-normalized). The list is in [`stellarhub/ui/sounds/CREDITS.json`](stellarhub/ui/sounds/CREDITS.json).
