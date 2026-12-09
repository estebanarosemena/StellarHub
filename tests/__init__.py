import atexit
import importlib
import os
import shutil
import sys
import tempfile
import unittest

# Every temporary folder or file the tests make (tempfile.mkdtemp / mkstemp / TemporaryDirectory...) goes inside one
# folder for this run, removed when the run ends: tests that forget their own cleanup no longer leave folders behind
# in %TEMP% (hundreds had piled up). TEMP itself is unchanged, so the tests that use it (an 8.3 short path on CI) still
# see what they expect; only Python's tempfile default moves into the run folder, which sits inside it.
_RUN = tempfile.mkdtemp(prefix="stellarhub_tests_")
tempfile.tempdir = _RUN
atexit.register(shutil.rmtree, _RUN, True)

# The tests never write to C:\ProgramData\StellarHub: they use their own data folder.
os.environ.setdefault("STELLARHUB_DATA", os.path.join(_RUN, "stellarhub_testdata"))

# Nor to the user's own settings, logs and caches: %APPDATA%\StellarHub (paths.data_dir) and %LOCALAPPDATA%\StellarHub
# (paths.local_dir) are read from these variables, so for the test run they point inside the run folder. A test that
# saves settings without mocking can no longer touch the real settings.json. The real values stay available for the
# few tests that need to know them.
os.environ["STELLARHUB_TEST_REAL_APPDATA"] = os.environ.get("APPDATA", "")
os.environ["STELLARHUB_TEST_REAL_LOCALAPPDATA"] = os.environ.get("LOCALAPPDATA", "")
for _v in ("APPDATA", "LOCALAPPDATA"):
    os.environ[_v] = os.path.join(_RUN, _v.lower())
    os.makedirs(os.environ[_v], exist_ok=True)

# The same on macOS and Linux (4.0.0): there the data folders come from the XDG_* variables (Linux) and the home
# folder (macOS: ~/Library/...), so for the run those point inside the run folder too. The real home stays known.
if sys.platform != "win32":
    os.environ["STELLARHUB_TEST_REAL_HOME"] = os.environ.get("HOME", "")
    for _v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR"):
        os.environ[_v] = os.path.join(_RUN, _v.lower())
        os.makedirs(os.environ[_v], mode=0o700, exist_ok=True)
    if sys.platform == "darwin":
        os.environ["HOME"] = os.path.join(_RUN, "home")
        os.makedirs(os.environ["HOME"], exist_ok=True)

# Engine messages are compared in English: pin the language whatever Windows uses.
os.environ.setdefault("STELLARHUB_LANG", "en")

# Nor the Task Scheduler: StellarHub reads, makes, runs and deletes its tasks through the Task Scheduler's COM interface
# (stellarhub/schtask.py), and a test that only mocks subprocess.run would reach the real one. For the run, that
# interface is "not available", so every task operation takes the schtasks.exe fallback that the tests mock; the tests
# of the COM layer itself hand in a fake service (tests/test_av_behaviour.py), and its one real check only reads.
from stellarhub import schtask as _schtask  # noqa: E402

_schtask._service = lambda: None

# Nor the PC's power (3.4.0, engine/powerctl.py): no test shuts down, restarts or sleeps this PC, nor stops a shutdown
# someone else scheduled on it (the install guard's AbortSystemShutdown): with this variable every one of those calls is
# only written to the log. The tests of powerctl replace the calls themselves and check what would have run.
os.environ["STELLARHUB_NO_POWER"] = "1"

# ---------------------------------------------------------------------------------------------------------------------
# macOS and Linux (4.0.0): which test modules run there. Windows runs every module, exactly as before (load_tests below
# is only defined off Windows). On macOS/Linux, `python -m unittest discover -s tests -t .` runs the portable modules;
# each module listed here shows up as ONE skipped test with its reason, and the count is printed. Set
# STELLARHUB_TESTS_ALL=1 to run them anyway (CI does, in a step that may fail, to see which ones already pass).
# For a single test inside a portable module, use @windows_only (below) instead of listing the whole module.

def windows_only(obj):
    """Decorator for a test or a TestCase that needs Windows itself (its APIs, its tools, its paths)."""
    return unittest.skipUnless(sys.platform == "win32", "Windows only")(obj)


# Windows by nature: they test Windows APIs, tools, paths or the Windows installer, and stay Windows-only.
WINDOWS_ONLY = {
    # import a module that cannot load outside Windows (winreg, ctypes.windll/WinDLL/WINFUNCTYPE, _winapi)
    "test_amd_sensors", "test_authenticode", "test_autopilot_apps", "test_autopilot_state", "test_av_behaviour",
    "test_backups", "test_clean_rows_rest", "test_clean_scan_speed", "test_clean_totals_cancel", "test_cleaner_safety",
    "test_console_codepage", "test_engine_idle", "test_hangar", "test_hangar_icon_names", "test_hangar_search_parallel",
    "test_icons_monitor_prepare", "test_lhm", "test_misc", "test_multi_gpu", "test_native_reads",
    "test_open_files_snapshot", "test_optimizer_debloat", "test_perf_engine", "test_privacy", "test_profiles",
    "test_program_size_cache", "test_programs", "test_protection_cache", "test_protection_warm_winget",
    "test_quarantine", "test_real_paths", "test_registry_backup_where", "test_removal_dataloss",
    "test_remover_background", "test_safety", "test_scanner", "test_sensors", "test_small_robustness",
    "test_splash_handoff", "test_start_apps", "test_startup_groups", "test_startup_tasks_services", "test_store_icon_miss", "test_trust_autostart",
    "test_undo_safety", "test_uninstall_watch", "test_updater", "test_warm_updates_priority", "test_wingetfail",
    # load everywhere but test Windows itself: elevation and its scheduled task, pythonnet/.NET, WinForms, the NTFS
    # MFT, 8.3 names, the event log, PowerShell, drivers, the installer and Windows' own update flow
    "test_admin_early", "test_admin_task_scope", "test_always_admin", "test_clr_ffi", "test_dotnet_start",
    "test_driver_kinds", "test_driver_offers", "test_driver_search_script", "test_lazy_page", "test_ntfs_hardening",
    "test_ntfs_mft", "test_ntfs_parse_same", "test_pkg_pairing", "test_ps_slots", "test_schtask", "test_short_names",
    "test_start_files", "test_titlebar_theme", "test_update_installer_removed", "test_wevt",
    # 3.4.0: shutting down and restarting (engine/powerctl.py), the AMD/LHM sensors of issue #45 (engine/adl.py does not
    # import outside Windows, as the first CI run showed), WebView2's page let go in the tray (pagefree, on top of
    # test_lazy_page) and WebView2 kept fitted to the window (winmgr, user32)
    "test_powerctl", "test_issue45_sensors", "test_page_free", "test_view_fit",
    # 4.0.0 integration: Windows' own self-update (the installer, Authenticode, the elevated task; the macOS/Linux
    # updates are phase 3, with tests of their own) and the Windows storage walker itself (GetFileInformationByHandleEx
    # batches; the POSIX walker is tested by test_storage_posix)
    "test_selfupdate", "test_storage_walker",
}

# Not portable YET: they test what phase 1 makes portable (Home's facts, the storage walker, telemetry, the start...),
# or mix portable tests with a few Windows-only ones. Each package takes its modules off this list as it ports them
# (or marks the Windows-only tests with @windows_only): the goal of phase 1 is an empty list.
NOT_YET_PORTABLE = {
    # Empty since the phase 1 integration. WP-A, WP-B and WP-C ported their modules (their Windows-only tests marked
    # @windows_only); the integration made engine/sensors.py, autopilot.py and updater.py import on macOS/Linux, which
    # brought engine_safety, storage_autopilot, storage_compare_floor, storage_snapshots, weekly and weekly_clock_ahead
    # here, ported duplicates_keep / duplicates_parallel / isolated_caches / engine_r9b (tests of Windows-only parts
    # marked) and moved selfupdate and storage_walker to WINDOWS_ONLY.
}


def posix_suite(loader, pattern=None, names=None):
    """The suite `discover` gives on macOS/Linux: every tests/test*.py module (or `names`), those in WINDOWS_ONLY and
    NOT_YET_PORTABLE as one skipped test each, with their reason. Returns (suite, number of modules skipped)."""
    import fnmatch
    pattern = pattern or "test*.py"
    here = os.path.dirname(os.path.abspath(__file__))
    if names is None:
        names = sorted(f[:-3] for f in os.listdir(here) if f.endswith(".py") and fnmatch.fnmatch(f, pattern))
    run_all = os.environ.get("STELLARHUB_TESTS_ALL") == "1"
    suite, skipped = unittest.TestSuite(), 0
    for name in names:
        why = ("Windows only" if name in WINDOWS_ONLY else
               f"Windows only until {NOT_YET_PORTABLE[name]} ports it" if name in NOT_YET_PORTABLE else None)
        if why and not run_all:
            skipped += 1
            suite.addTests(loader.loadTestsFromTestCase(_skipped_module(name, why)))
            continue
        # A module that does not import here is ONE error of its own and every other module still runs (the first CI
        # run stopped at the first one, test_issue45_sensors through engine/adl.py, and ran nothing else)
        try:
            importlib.import_module(f"{__name__}.{name}")
        except Exception as e:  # noqa: BLE001  any import failure is reported as that module's error
            suite.addTests(loader.loadTestsFromTestCase(_failed_module(name, e)))
            continue
        suite.addTests(loader.loadTestsFromName(f"{__name__}.{name}"))
    return suite, skipped


def _skipped_module(name, why):
    case = type("SkippedModule", (unittest.TestCase,), {"test_module": lambda self: None})
    case.__module__ = f"{__name__}.{name}"
    return unittest.skip(why)(case)


def _failed_module(name, exc):
    msg = (f"{__name__}.{name} does not import on {sys.platform}: {type(exc).__name__}: {exc} "
           "(port it, or list it in WINDOWS_ONLY / NOT_YET_PORTABLE in tests/__init__.py)")

    def test_module(self):
        raise ImportError(msg) from exc
    case = type("ModuleDoesNotImport", (unittest.TestCase,), {"test_module": test_module})
    case.__module__ = f"{__name__}.{name}"
    return case


if sys.platform != "win32":
    def load_tests(loader, standard_tests, pattern):
        suite, skipped = posix_suite(loader, pattern)
        print(f"[tests] {sys.platform}: {skipped} test modules skipped (Windows only); "
              "STELLARHUB_TESTS_ALL=1 runs them too", file=sys.stderr)
        standard_tests.addTests(suite)
        return standard_tests
