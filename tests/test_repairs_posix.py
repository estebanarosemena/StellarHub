"""4.3.0 round 6: Super Optimizer > Repair on macOS and Linux, and the one way StellarHub runs something as root there
(platform/posix/elevate.py). Portable: every command is faked, nothing runs."""
import os
import unittest
from unittest import mock

from stellarhub.engine import optimizer_posix as O
from stellarhub.platform.linux import power as LP
from stellarhub.platform.linux import repairs as LR
from stellarhub.platform.macos import repairs as MR
from stellarhub.platform.posix import elevate as E
from stellarhub.platform.posix import packages as P


class Job:
    def __init__(self, parent=None):
        self.parent, self.cancelled, self.lines = parent, False, []

    def progress(self, *a, **k):
        pass

    def log(self, line):
        self.lines.append(line)


def which(name):
    return "/usr/bin/" + name


class Elevate(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"STELLARHUB_TEST_SUDO": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_linux_one_step_is_pkexec_then_the_command(self):
        with mock.patch.object(E, "MAC", False), mock.patch.object(P, "which", which):
            self.assertEqual(E.command([["/usr/bin/dpkg", "--configure", "-a"]]),
                             ["/usr/bin/pkexec", "/usr/bin/dpkg", "--configure", "-a"])

    def test_several_steps_share_one_window(self):
        with mock.patch.object(E, "MAC", False), mock.patch.object(P, "which", which):
            argv = E.command([["/usr/bin/a", "x y"], ["/usr/bin/b", "it's"]])
        self.assertEqual(argv[:3], ["/usr/bin/pkexec", "/bin/sh", "-c"])
        self.assertEqual(argv[3], "/usr/bin/a 'x y' && /usr/bin/b 'it'\"'\"'s'")

    def test_macos_asks_with_its_own_window(self):
        with mock.patch.object(E, "MAC", True):
            argv = E.command([["/usr/bin/dscacheutil", "-flushcache"], ["/usr/bin/killall", "-HUP", "mDNSResponder"]])
        self.assertEqual(argv[0], "/usr/bin/osascript")
        self.assertIn("with administrator privileges", argv[2])
        self.assertIn("/usr/bin/dscacheutil -flushcache && /usr/bin/killall -HUP mDNSResponder", argv[2])

    def test_ci_uses_sudo_without_a_window(self):
        with mock.patch.dict(os.environ, {"STELLARHUB_TEST_SUDO": "1"}), mock.patch.object(P, "which", which):
            for mac in (False, True):
                with mock.patch.object(E, "MAC", mac):
                    self.assertEqual(E.command([["/usr/bin/x", "y"]]), ["/usr/bin/sudo", "-n", "/usr/bin/x", "y"])

    def test_only_fixed_commands(self):
        for bad in ([], [[]], [["dpkg", "--configure"]], [["/usr/bin/x", "a\nb"]], [["/usr/bin/x", "a\x00"]], ["/usr/bin/x"]):
            with self.assertRaises(E.Refused, msg=bad):
                E.command(bad)

    def test_no_pkexec_means_no_way_to_ask(self):
        with mock.patch.object(E, "MAC", False), mock.patch.object(P, "which", lambda n: None):
            self.assertIsNone(E.command([["/usr/bin/x"]]))
            self.assertFalse(E.available())
            self.assertEqual(E.run(Job(), [["/usr/bin/x"]]), ("missing", ""))

    def test_never_unattended(self):
        with mock.patch.object(P, "stream") as st:
            with self.assertRaises(E.Refused):
                E.run(Job(parent=object()), [["/usr/bin/x"]])
            with self.assertRaises(E.Refused):
                E.run(Job(), [["/usr/bin/x"]], unattended=True)
        st.assert_not_called()

    def test_states(self):
        cases = [((0, "fine"), False, "done"), ((126, ""), False, "denied"), ((127, ""), False, "denied"),
                 ((1, "execution error: User canceled. (-128)"), True, "denied"),
                 ((1, "sudo: a password is required"), False, "denied"),
                 ((1, "E: something broke"), False, "fail"), ((126, ""), True, "fail")]
        for ret, mac, want in cases:
            with mock.patch.object(E, "MAC", mac), mock.patch.object(P, "which", which), \
                    mock.patch.object(P, "stream", return_value=ret):
                self.assertEqual(E.run(Job(), [["/usr/bin/x"]])[0], want, (ret, mac))
        j = Job()
        j.cancelled = True
        with mock.patch.object(E, "MAC", False), mock.patch.object(P, "which", which), \
                mock.patch.object(P, "stream", return_value=(None, "")):
            self.assertEqual(E.run(j, [["/usr/bin/x"]])[0], "cancel")


DPKG = """??5??????   /usr/share/doc/base-files/README
??5?????? c /etc/nanorc
missing     /usr/lib/python3/dist-packages/foo.py
??????????  /usr/lib/x86_64-linux-gnu/libunreadable.so
dpkg: warning: /var/lib/foo: Permission denied
"""
RPM = """S.5....T.  c /etc/ssh/sshd_config
.M.......    /var/lib/x
S.5......    /usr/bin/changed
missing   d /usr/share/doc/gone
"""
PACMAN = """warning: bash: /etc/bash.bashrc (Modification time mismatch)
backup file: pacman: /etc/pacman.conf (Modification time mismatch)
warning: sudo: /etc/sudoers.d (Permission denied)
warning: coreutils: /usr/bin/ls (SHA256 checksum mismatch)
warning: foo: /usr/share/foo/x (No such file or directory)
bash: 1 total files, 0 altered files
"""


class LinuxParsers(unittest.TestCase):
    def test_dpkg_verify(self):
        r = LR.parse_verify(DPKG)
        self.assertEqual(r["changed"], ["/usr/share/doc/base-files/README"])
        self.assertEqual(r["config"], ["/etc/nanorc"])
        self.assertEqual(r["missing"], ["/usr/lib/python3/dist-packages/foo.py"])
        self.assertEqual(r["unreadable"], 1)

    def test_rpm_verify(self):
        r = LR.parse_verify(RPM)
        self.assertEqual(r["changed"], ["/usr/bin/changed"])      # only a changed mode is not a changed file
        self.assertEqual(r["config"], ["/etc/ssh/sshd_config"])
        self.assertEqual(r["missing"], ["/usr/share/doc/gone"])

    def test_pacman(self):
        r = LR.parse_pacman(PACMAN)
        self.assertEqual(r["changed"], ["/usr/bin/ls"])
        self.assertEqual(r["config"], ["/etc/pacman.conf"])
        self.assertEqual(r["missing"], ["/usr/share/foo/x"])
        self.assertEqual(r["unreadable"], 1)

    def test_empty(self):
        self.assertEqual(LR.parse_verify(""), {"changed": [], "config": [], "missing": [], "unreadable": 0})

    def test_list_per_family(self):
        with mock.patch.object(P, "which", which), mock.patch.object(LR, "_resolved", return_value=True), \
                mock.patch.object(LR, "_journal", return_value=True):
            with mock.patch.object(LR, "_family", return_value="deb"):
                self.assertEqual([r["id"] for r in LR.available()], ["pkgs", "dpkg", "dns", "logs", "pkgcache"])
                self.assertEqual(LR.available()[0]["cmd"], "dpkg --verify")
                self.assertEqual(LR.available()[-1]["cmd"], "apt-get clean")
            with mock.patch.object(LR, "_family", return_value="rpm"):
                self.assertEqual([(r["id"], r["root"]) for r in LR.available()],
                                 [("pkgs", False), ("dns", True), ("logs", True), ("pkgcache", True)])
                self.assertEqual(LR.available()[0]["cmd"], "rpm -Va --nomtime")
                self.assertEqual(LR.steps("pkgcache"), [["/usr/bin/dnf", "clean", "packages"]])
            with mock.patch.object(LR, "_family", return_value="arch"):
                self.assertEqual(LR.available()[0]["cmd"], "pacman -Qkk")
                self.assertEqual(LR.steps("pkgcache"), [["/usr/bin/pacman", "-Sc", "--noconfirm"]])
        with mock.patch.object(P, "which", lambda n: None), mock.patch.object(LR, "_resolved", return_value=False), \
                mock.patch.object(LR, "_journal", return_value=False), mock.patch.object(LR, "_family", return_value="deb"):
            self.assertEqual(LR.available(), [])

    def test_root_steps_are_absolute(self):
        with mock.patch.object(P, "which", which), mock.patch.object(LR, "_resolved", return_value=True), \
                mock.patch.object(LR, "_journal", return_value=True):
            self.assertEqual(LR.steps("dpkg"), [["/usr/bin/dpkg", "--configure", "-a"]])
            self.assertEqual(LR.steps("dns"), [["/usr/bin/resolvectl", "flush-caches"]])
            self.assertEqual(LR.steps("logs"), [["/usr/bin/journalctl", "--vacuum-time=2weeks"]])
            self.assertIsNone(LR.steps("pkgs"))


class MacParsers(unittest.TestCase):
    def test_disk(self):
        self.assertEqual(MR.disk_verdict("Checking the object map.\nThe volume /dev/rdisk3s1s1 appears to be OK.\n"), "ok")
        self.assertEqual(MR.disk_verdict("error: object map is invalid\nThe volume /dev/rdisk3s1s1 could not be verified completely."), "bad")
        self.assertIsNone(MR.disk_verdict("Started file system verification"))
        self.assertTrue(MR.needs_root("Error: -69841: Couldn't open device"))
        self.assertFalse(MR.needs_root("The volume appears to be OK."))

    def test_dns_is_one_window(self):
        self.assertEqual(MR.steps("dns"), [["/usr/bin/dscacheutil", "-flushcache"], ["/usr/bin/killall", "-HUP", "mDNSResponder"]])


class Engine(unittest.TestCase):
    def linux(self, fam="deb"):
        stack = [mock.patch.object(O._platform, "OS", "linux"), mock.patch.object(P, "which", which),
                 mock.patch.object(LR, "_resolved", return_value=True), mock.patch.object(LR, "_family", return_value=fam),
                 mock.patch.object(LR, "_journal", return_value=True),
                 mock.patch.dict(os.environ, {"STELLARHUB_TEST_SUDO": ""}), mock.patch.object(E, "MAC", False)]
        for s in stack:
            s.start()
            self.addCleanup(s.stop)

    def test_list(self):
        self.linux()
        r = O.repair_list()
        self.assertEqual([x["id"] for x in r["items"]], ["pkgs", "dpkg", "dns", "logs", "pkgcache"])
        self.assertTrue(r["password"])

    def test_logs_and_package_cache(self):
        self.linux()
        with mock.patch.object(P, "stream", return_value=(0, "Vacuuming done, freed 1.2G")) as st:
            r = O.repair(Job(), "logs")
        self.assertEqual(st.call_args[0][0], ["/usr/bin/pkexec", "/usr/bin/journalctl", "--vacuum-time=2weeks"])
        self.assertIn("two weeks", r["msg"])
        with mock.patch.object(P, "stream", return_value=(0, "")) as st, \
                mock.patch.object(LR, "cache_size", side_effect=[250_000_000, 1_000_000]):
            r = O.repair(Job(), "pkgcache")
        self.assertEqual(st.call_args[0][0], ["/usr/bin/pkexec", "/usr/bin/apt-get", "clean"])
        self.assertEqual(r["freed"], 249_000_000)
        self.assertIn("249.0 MB", r["msg"])
        with mock.patch.object(P, "stream", return_value=(126, "")), mock.patch.object(LR, "cache_size", return_value=5):
            self.assertIn("permission", O.repair(Job(), "pkgcache")["error"])

    def test_unknown_and_unattended(self):
        self.linux("rpm")
        with self.assertRaises(ValueError):
            O.repair(Job(), "dpkg")               # not on Fedora
        with self.assertRaises(ValueError):
            O.repair(Job(), "sfc")
        with mock.patch.object(P, "stream") as st:
            with self.assertRaises(PermissionError):
                O.repair(Job(parent=object()), "dns")
            with self.assertRaises(PermissionError):
                O.repair(Job(), "dns", unattended=True)
        st.assert_not_called()

    def test_package_check(self):
        self.linux()
        j = Job()
        with mock.patch.object(P, "stream", return_value=(1, DPKG)) as st:
            r = O.repair(j, "pkgs")
        self.assertEqual(st.call_args[0][0], ["/usr/bin/dpkg", "--verify"])
        self.assertTrue(r["warn"])
        self.assertEqual(r["changed"], ["/usr/share/doc/base-files/README"])
        self.assertIn("2 system files differ", r["msg"])
        self.assertIn("1 settings files", r["msg"])
        self.assertIn("/usr/share/doc/base-files/README", j.lines)
        with mock.patch.object(P, "stream", return_value=(1, "missing     /usr/bin/x")):
            self.assertIn("1 system file differs", O.repair(Job(), "pkgs")["msg"])
        with mock.patch.object(P, "stream", return_value=(0, "")):
            r = O.repair(Job(), "pkgs")
        self.assertFalse(r["warn"])
        self.assertIn("No system file differs", r["msg"])

    def test_root_repairs(self):
        self.linux()
        for ret, key, want in [((0, ""), "msg", "DNS cache emptied."), ((126, ""), "error", "permission"),
                               ((1, "Failed to flush caches: boom"), "error", "boom")]:
            with mock.patch.object(P, "stream", return_value=ret) as st:
                r = O.repair(Job(), "dns")
            self.assertEqual(st.call_args[0][0], ["/usr/bin/pkexec", "/usr/bin/resolvectl", "flush-caches"])
            self.assertIn(want, r[key], ret)
        with mock.patch.object(P, "stream", return_value=(0, "")) as st:
            O.repair(Job(), "dpkg")
        self.assertEqual(st.call_args[0][0], ["/usr/bin/pkexec", "/usr/bin/dpkg", "--configure", "-a"])

    def test_macos_disk_asks_only_when_needed(self):
        stack = [mock.patch.object(O._platform, "OS", "macos"), mock.patch.object(E, "MAC", True),
                 mock.patch.dict(os.environ, {"STELLARHUB_TEST_SUDO": ""})]
        for s in stack:
            s.start()
            self.addCleanup(s.stop)
        with mock.patch.object(P, "stream", return_value=(0, "The volume /dev/rdisk3s1s1 appears to be OK.")) as st:
            r = O.repair(Job(), "disk")
        self.assertEqual(st.call_count, 1)
        self.assertEqual(r["msg"], "The startup disk looks fine.")
        seq = [(1, "Error: -69841: Couldn't open device"), (0, "The volume /dev/rdisk3s1s1 appears to be OK.")]
        with mock.patch.object(P, "stream", side_effect=seq) as st:
            r = O.repair(Job(), "disk")
        self.assertEqual(st.call_args_list[1][0][0][0], "/usr/bin/osascript")
        self.assertNotIn("error", r)
        with mock.patch.object(P, "stream", return_value=(1, "...could not be verified completely.")):
            self.assertTrue(O.repair(Job(), "disk")["warn"])



PPD_LIST = """  performance:
    CpuDriver:	intel_pstate
    PlatformDriver:	platform_profile
    Degraded:   no

* balanced:
    CpuDriver:	intel_pstate
    PlatformDriver:	platform_profile

  power-saver:
    CpuDriver:	intel_pstate
"""


class Power(unittest.TestCase):
    """Linux: power-profiles-daemon's profile; TLP / auto-cpufreq in charge means hands off."""

    def fake(self, other=None, listing=PPD_LIST, set_code=0):
        calls = []

        def run(cmd, timeout=None, env=None):
            calls.append(cmd)
            if cmd[1:] == ["list"]:
                return (0, listing, "") if listing is not None else (1, "", "not running")
            if cmd[1] == "is-active":
                return (0, "active\n", "") if other and cmd[2].startswith(other) else (3, "inactive\n", "")
            if cmd[1] == "set":
                return set_code, "", "" if not set_code else "boom"
            raise AssertionError(cmd)
        return calls, mock.patch.object(P, "run", run)

    def test_parse(self):
        self.assertEqual(LP.parse_profiles(PPD_LIST), (["performance", "balanced", "power-saver"], "balanced"))
        self.assertEqual(LP.parse_profiles("* balanced:\n    Driver: placeholder\n\n  power-saver:\n"),
                         (["balanced", "power-saver"], "balanced"))
        self.assertEqual(LP.parse_profiles(""), ([], None))

    def test_read_and_set(self):
        calls, run = self.fake()
        with mock.patch.object(P, "which", which), run:
            self.assertEqual(LP.read(), {"tool": "ppd", "profiles": ["performance", "balanced", "power-saver"],
                                         "active": "balanced", "other": None})
            self.assertEqual(LP.set_profile("power-saver"), (True, ""))
            self.assertIn(["/usr/bin/powerprofilesctl", "set", "power-saver"], calls)
            self.assertEqual(LP.set_profile("turbo; rm -rf /")[0], False)       # only what the daemon listed
        self.assertFalse([c for c in calls if c[1:2] == ["set"] and c[2] != "power-saver"])

    def test_hands_off_when_tlp_is_in_charge(self):
        calls, run = self.fake(other="tlp")
        with mock.patch.object(P, "which", which), run:
            self.assertEqual(LP.read()["other"], "TLP")
            self.assertEqual(LP.set_profile("performance"), (False, "TLP"))
        self.assertFalse([c for c in calls if "set" in c])

    def test_no_daemon(self):
        _calls, run = self.fake(listing=None)
        with mock.patch.object(P, "which", which), run:
            self.assertEqual(LP.read()["tool"], None)
        with mock.patch.object(P, "which", lambda n: None):
            self.assertEqual(LP.read(), {"tool": None, "profiles": [], "active": None, "other": None})

    def test_engine(self):
        _calls, run = self.fake(set_code=1)
        with mock.patch.object(O._platform, "OS", "linux"), mock.patch.object(P, "which", which), run:
            self.assertEqual(O.power_profile()["active"], "balanced")
            with self.assertRaises(RuntimeError) as cm:
                O.power_profile_set("performance")
            self.assertIn("boom", str(cm.exception))
        with mock.patch.object(O._platform, "OS", "macos"):
            self.assertIsNone(O.power_profile()["tool"])
            with self.assertRaises(RuntimeError):
                O.power_profile_set("balanced")


if __name__ == "__main__":
    unittest.main()
