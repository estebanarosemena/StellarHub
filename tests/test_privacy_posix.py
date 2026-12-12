"""Privacy & Security on macOS / Linux (4.3.0, engine/privacy_posix.py): the parsers of the system's answers, the rows
and findings built from them, the network reading and the permissions. Portable: every command and file is given as
text, so it runs on Windows too; tests/test_privacy_posix_live.py reads the real system on the CI runners."""
import datetime
import json
import os
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from stellarhub.engine import privacy_posix as P

NOW = 1_800_000_000.0
DAY = 86400


class MacParsers(unittest.TestCase):
    def test_sip(self):
        self.assertIs(P.parse_sip("System Integrity Protection status: enabled."), True)
        self.assertIs(P.parse_sip("System Integrity Protection status: disabled."), False)
        self.assertIsNone(P.parse_sip("csrutil: command not found"))

    def test_gatekeeper(self):
        self.assertIs(P.parse_gatekeeper("assessments enabled"), True)
        self.assertIs(P.parse_gatekeeper("assessments disabled"), False)
        self.assertIsNone(P.parse_gatekeeper(""))

    def test_filevault(self):
        self.assertEqual(P.parse_filevault("FileVault is On."), "on")
        self.assertEqual(P.parse_filevault("FileVault is Off."), "off")
        self.assertEqual(P.parse_filevault("FileVault is On.\nEncryption in progress: Percent completed = 12"), "busy")
        self.assertEqual(P.parse_filevault("FileVault is Off.\nDecryption in progress: Percent completed = 40"), "busy")
        self.assertIsNone(P.parse_filevault("Error"))

    def test_firewall(self):
        self.assertEqual(P.parse_app_firewall("Firewall is enabled. (State = 1)"), "on")
        self.assertEqual(P.parse_app_firewall("Firewall is blocking all non-essential incoming connections. (State = 2)"), "block")
        self.assertEqual(P.parse_app_firewall("Firewall is disabled. (State = 0)"), "off")
        self.assertEqual(P.parse_app_firewall("Firewall is enabled."), "on")
        self.assertIsNone(P.parse_app_firewall(""))

    def test_last_update_only_counts_system_updates(self):
        d = lambda days: datetime.datetime.fromtimestamp(NOW - days * DAY, datetime.timezone.utc)
        hist = [{"displayName": "macOS Sequoia 15.5", "processName": "softwareupdated", "date": d(40)},
                {"displayName": "XProtectPlistConfigData", "processName": "softwareupdated", "date": d(3)},
                {"displayName": "Slack", "processName": "appstoreagent", "date": d(1)},
                "junk", {"displayName": "Background Task Management Configuration", "processName": "softwareupdated"}]
        self.assertAlmostEqual(P.mac_last_update(hist), NOW - 3 * DAY, delta=1)
        self.assertIsNone(P.mac_last_update([{"displayName": "Slack", "processName": "appstoreagent", "date": d(1)}]))
        self.assertIsNone(P.mac_last_update(None))


class MacRows(unittest.TestCase):
    def rows(self, **kw):
        a = dict(sip=True, gk=True, fv="on", fw="on", stealth=False, auto_check=True, critical=True, xp_ver="5328",
                 xp_t=NOW - 4 * DAY, last=NOW - 10 * DAY)
        a.update(kw)
        return {r["id"]: r for r in P.mac_rows(now=NOW, **a)}

    def test_all_good_has_no_findings(self):
        r = self.rows()
        self.assertEqual({x["state"] for x in r.values()}, {"ok"})
        f, ok = P.checks_findings(list(r.values()))
        self.assertEqual(f, [])
        self.assertEqual(len(ok), 7)

    def test_each_problem_becomes_a_finding_with_its_page(self):
        r = self.rows(sip=False, gk=False, fv="off", fw="off", critical=False, last=NOW - 200 * DAY, xp_t=NOW - 400 * DAY)
        self.assertEqual(r["sip"]["state"], "bad")
        self.assertEqual(r["gatekeeper"]["state"], "bad")
        self.assertEqual(r["filevault"]["state"], "warn")
        f, ok = P.checks_findings(list(r.values()))
        self.assertEqual({x["id"] for x in f}, {"sip", "gatekeeper", "filevault", "firewall", "updates", "patch", "xprotect"})
        self.assertTrue(all(x["area"] == "protection" and x["tab"] == "protection" for x in f))
        self.assertTrue(next(x for x in f if x["id"] == "filevault")["uri"].startswith("x-apple.systempreferences:"))
        self.assertNotIn("uri", next(x for x in f if x["id"] == "sip"))     # turned on from Recovery only
        self.assertEqual(ok, [])

    def test_unreadable_is_unknown_never_green(self):
        r = self.rows(sip=None, gk=None, fv=None, fw=None, last=None, xp_t=None)
        for k in ("sip", "gatekeeper", "filevault", "firewall", "patch", "xprotect"):
            self.assertEqual(r[k]["state"], "unknown", k)
        f, ok = P.checks_findings(list(r.values()))
        self.assertEqual(f, [])
        self.assertEqual(len(ok), 1)        # automatic updates: not turned off

    def test_firewall_block_and_encrypting(self):
        r = self.rows(fw="block", stealth=True, fv="busy")
        self.assertEqual(r["firewall"]["state"], "ok")
        self.assertIn("Stealth", r["firewall"]["detail"])
        self.assertEqual(r["filevault"]["state"], "ok")


class LinuxParsers(unittest.TestCase):
    def test_root_on_luks(self):
        lj = json.dumps({"blockdevices": [{"name": "nvme0n1", "type": "disk", "fstype": None, "mountpoints": [None], "children": [
            {"name": "nvme0n1p1", "type": "part", "fstype": "vfat", "mountpoints": ["/boot/efi"]},
            {"name": "nvme0n1p2", "type": "part", "fstype": "crypto_LUKS", "mountpoints": [None], "children": [
                {"name": "luks-1", "type": "crypt", "fstype": "btrfs", "mountpoints": ["/home", "/"]}]}]}]})
        self.assertIs(P.root_encrypted(lj), True)

    def test_root_plain(self):
        lj = json.dumps({"blockdevices": [{"name": "sda", "type": "disk", "children": [
            {"name": "sda1", "type": "part", "fstype": "ext4", "mountpoint": "/"}]}]})
        self.assertIs(P.root_encrypted(lj), False)

    def test_root_not_found(self):
        self.assertIsNone(P.root_encrypted(json.dumps({"blockdevices": [{"name": "loop0", "type": "loop", "mountpoint": "/snap/x"}]})))
        self.assertIsNone(P.root_encrypted("not json"))

    def test_flatpak_permissions(self):
        txt = ("[Context]\nshared=network;ipc;\nsockets=x11;wayland;pulseaudio;\ndevices=all;\n"
               "filesystems=xdg-download;home;!~/.ssh;\n\n[Session Bus Policy]\norg.freedesktop.Notifications=talk\n")
        ctx = P.parse_flatpak_permissions(txt)
        self.assertEqual(ctx["devices"], ["all"])
        self.assertEqual(P.flatpak_caps_of(ctx), {"webcam", "microphone", "homeFolder", "network"})
        self.assertEqual(P.flatpak_caps_of(P.parse_flatpak_permissions("[Context]\nfilesystems=host:ro;\n")), {"broadFileSystemAccess"})
        self.assertEqual(P.flatpak_caps_of(P.parse_flatpak_permissions("[Context]\nfilesystems=!home;\n")), set())
        self.assertEqual(P.flatpak_caps_of({}), set())


class LinuxRows(unittest.TestCase):
    def rows(self, **kw):
        a = dict(sb=True, enc=True, fw=("on", "firewalld"), lsm=("apparmor", True), last=NOW - 5 * DAY, reboot=False, tpm="2")
        a.update(kw)
        return {r["id"]: r for r in P.linux_rows(now=NOW, **a)}

    def test_all_good(self):
        r = self.rows()
        self.assertEqual({x["state"] for x in r.values()}, {"ok"})
        self.assertEqual(P.checks_findings(list(r.values()))[0], [])

    def test_problems(self):
        r = self.rows(sb=False, enc=False, fw=("off", "ufw"), lsm=("selinux", False), last=NOW - 90 * DAY, reboot=True, tpm=None)
        f, _ = P.checks_findings(list(r.values()))
        self.assertEqual({x["id"] for x in f}, {"secureboot", "encryption", "firewall", "lsm", "patch", "reboot"})
        self.assertIn("ufw", r["firewall"]["detail"])
        self.assertEqual(r["tpm"]["state"], "info")         # no TPM: said, never a finding
        self.assertEqual(r["firewall"]["uri"], "linux:firewall")

    def test_no_firewall_and_no_uefi(self):
        r = self.rows(fw=("none", ""), sb=None, enc=None, last=None)
        self.assertEqual(r["firewall"]["state"], "warn")
        self.assertEqual(r["secureboot"]["state"], "unknown")
        self.assertEqual(r["patch"]["state"], "unknown")


class Network(unittest.TestCase):
    def test_netstat_mac(self):
        txt = """Active Internet connections (including servers)
Proto Recv-Q Send-Q  Local Address          Foreign Address        (state)
tcp4       0      0  *.5000                 *.*                    LISTEN
tcp6       0      0  ::1.631                *.*                    LISTEN
tcp4       0      0  127.0.0.1.3000         *.*                    LISTEN
tcp4       0      0  192.168.1.34.52100     17.57.146.20.443       ESTABLISHED
udp4       0      0  *.5353                 *.*
udp4       0      0  192.168.1.34.123       17.253.4.125.123
"""
        self.assertEqual(P.parse_netstat_listen(txt), [("TCP", "0.0.0.0", 5000), ("TCP", "::1", 631), ("TCP", "127.0.0.1", 3000),
                                                       ("UDP", "0.0.0.0", 5353)])

    def test_scopes(self):
        self.assertEqual(P.ip_scope("0.0.0.0"), "all")
        self.assertEqual(P.ip_scope("::"), "all")
        self.assertEqual(P.ip_scope("127.0.0.53"), "local")
        self.assertEqual(P.ip_scope("::1"), "local")
        self.assertEqual(P.ip_scope("192.168.1.4"), "lan")
        self.assertTrue(P._public("142.250.1.1"))
        self.assertFalse(P._public("10.0.0.1"))
        self.assertFalse(P._public("fe80::1%en0"))

    def test_hosts(self):
        txt = ("127.0.0.1 localhost\n127.0.1.1 my-laptop\n::1 ip6-localhost ip6-loopback\nff02::1 ip6-allnodes\n"
               "0.0.0.0 ads.tracker.example\n0.0.0.0 swscan.apple.com\n203.0.113.9 www.paypal.com\n10.0.0.5 nas.lan\n")
        h = P.hosts_summary(txt)
        self.assertEqual((h["total"], h["blocks"], h["flagged"]), (3, 2, 2))
        self.assertEqual([e["level"] for e in h["entries"]], ["bad", "warn", "info"])
        self.assertFalse(P.hosts_summary(None)["readable"])
        self.assertEqual(P.hosts_summary("")["total"], 0)

    def test_network_reading(self):
        """psutil's sockets → listeners deduplicated per scope, apps with remote connections, and the findings."""
        A = lambda ip, port: mock.Mock(ip=ip, port=port)
        C = lambda typ, l, r, st, pid: mock.Mock(type=typ, laddr=l, raddr=r, status=st, pid=pid)
        conns = [C(1, A("0.0.0.0", 57621), None, "LISTEN", 50), C(1, A("::", 57621), None, "LISTEN", 50),
                 C(1, A("0.0.0.0", 22), None, "LISTEN", 1), C(1, A("127.0.0.1", 631), None, "LISTEN", 9),
                 C(2, A("0.0.0.0", 5353), None, "NONE", 7), C(2, A("0.0.0.0", 60001), None, "NONE", 50),
                 C(1, A("192.168.1.4", 50000), A("142.250.1.1", 443), "ESTABLISHED", 80),
                 C(1, A("192.168.1.4", 50001), A("142.250.1.1", 443), "ESTABLISHED", 80),
                 C(1, A("127.0.0.1", 50002), A("127.0.0.1", 631), "ESTABLISHED", 80)]
        procs = {50: ("spotify", "/usr/bin/spotify"), 1: ("sshd", "/usr/sbin/sshd"), 9: ("cupsd", ""), 7: ("avahi-daemon", ""),
                 80: ("firefox", "/usr/lib/firefox/firefox")}
        fake = mock.Mock()
        fake.net_connections.return_value = conns
        fake.process_iter.return_value = [mock.Mock(info={"pid": k, "name": v[0], "exe": v[1]}) for k, v in procs.items()]
        fake.AccessDenied = PermissionError
        with mock.patch.dict("sys.modules", {"psutil": fake}), mock.patch.object(P, "_read", return_value="0.0.0.0 swscan.apple.com\n"), \
                mock.patch.object(P, "_cache_put"):
            n = P.network()
        ports = [(x["name"], x["port"], x["scope"]) for x in n["listen"]]
        self.assertEqual(ports.count(("spotify", 57621, "all")), 1)
        self.assertIn(("cupsd", 631, "local"), ports)
        self.assertEqual(n["tmpUdp"], 1)
        ssh = next(x for x in n["listen"] if x["port"] == 22)
        self.assertTrue(ssh["system"])
        self.assertEqual(ssh["known"], "SSH")
        self.assertEqual([(a["name"], a["n"], a["public"]) for a in n["apps"]], [("firefox", 2, 2)])
        ids = {f["id"] for f in n["findings"]}
        self.assertEqual(ids, {"port-22", "listen", "hosts-block"})
        self.assertFalse(n["partial"])
        self.assertIsNone(n["wifi"])


class Permissions(unittest.TestCase):
    def test_tcc_read_only(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "TCC.db")
            con = sqlite3.connect(db)
            con.execute("CREATE TABLE access (service TEXT, client TEXT, client_type INT, auth_value INT, last_modified INT)")
            con.executemany("INSERT INTO access VALUES (?,?,?,?,?)", [
                ("kTCCServiceCamera", "us.zoom.xos", 0, 2, int(NOW)),
                ("kTCCServiceCamera", "com.microsoft.teams2", 0, 0, int(NOW)),
                ("kTCCServiceSystemPolicyAllFiles", "/usr/local/bin/tool", 1, 2, int(NOW)),
                ("kTCCServiceMicrophone", "com.unknown.App", 0, 5, int(NOW))])
            con.commit()
            con.close()
            before = os.path.getmtime(db)
            rows = P.read_tcc([db, os.path.join(d, "missing.db")])
            self.assertEqual(os.path.getmtime(db), before)
        self.assertEqual(len(rows), 4)
        self.assertIsNone(P.read_tcc([os.path.join(tempfile.gettempdir(), "no-such-tcc.db")]))
        caps = {c["id"]: c for c in P.mac_permissions(rows, {"us.zoom.xos": ("zoom.us", "/Applications/zoom.us.app")})}
        cam = caps["webcam"]["apps"]
        self.assertEqual([(a["name"], a["value"]) for a in cam], [("zoom.us", "Allow"), ("teams2", "Deny")])
        self.assertEqual(caps["broadFileSystemAccess"]["apps"][0]["name"], "tool")
        self.assertEqual(caps["microphone"]["apps"][0]["value"], "Prompt")
        self.assertTrue(caps["webcam"]["page"].endswith("?Privacy_Camera"))
        self.assertFalse(caps["location"]["readable"])      # locationd's own list, not TCC
        self.assertTrue(caps["webcam"]["primary"])

    def test_unreadable_tcc_says_how_to_see_it(self):
        caps = P.mac_permissions(None, {})
        self.assertTrue(all(c["apps"] == [] and not c["readable"] for c in caps))
        with mock.patch.object(P, "MAC", True):
            f, ok = P.perm_findings_posix(caps, False)
        self.assertEqual([x["id"] for x in f], ["tcc-unreadable"])
        self.assertIn("Privacy_AllFiles", f[0]["uri"])

    def test_broad_permissions_are_named(self):
        caps = [{"id": "broadFileSystemAccess", "name": "All your files", "page": "linux:flatseal",
                 "apps": [{"name": "Code", "value": "Allow"}]},
                {"id": "webcam", "name": "Camera", "page": "linux:flatseal", "apps": [{"name": "OBS", "value": "Allow"}]}]
        with mock.patch.object(P, "MAC", False):
            f, ok = P.perm_findings_posix(caps, True)
            self.assertEqual([x["id"] for x in f], ["perm-broadFileSystemAccess"])
            self.assertEqual(f[0]["w"], 0)                  # information: doesn't lower the score
            f, ok = P.perm_findings_posix(caps[1:], True)
            self.assertEqual((f, len(ok)), ([], 1))

    def test_linux_flatpak_listing(self):
        def run(argv, timeout=8):
            if argv[:2] == ["flatpak", "list"]:
                return 0, "org.mozilla.firefox\tFirefox\ncom.visualstudio.code\tVisual Studio Code\nbad line; rm -rf\tx\n"
            if argv[:3] == ["flatpak", "info", "--show-permissions"]:
                return 0, {"org.mozilla.firefox": "[Context]\nshared=network;\nsockets=pulseaudio;\nfilesystems=xdg-download;\n",
                           "com.visualstudio.code": "[Context]\nshared=network;\nfilesystems=host;\n"}[argv[3]]
            return None, ""
        with mock.patch.object(P, "_run", side_effect=run):
            caps, readable, n = P.linux_permissions()
        self.assertTrue(readable)
        self.assertEqual(n, 2)
        by = {c["id"]: [a["name"] for a in c["apps"]] for c in caps}
        self.assertEqual(by["microphone"], ["Firefox"])
        self.assertEqual(by["broadFileSystemAccess"], ["Visual Studio Code"])
        self.assertEqual(by["network"], ["Firefox", "Visual Studio Code"])
        self.assertEqual(by["webcam"], [])

    def test_no_flatpak(self):
        with mock.patch.object(P, "_run", return_value=(None, "")):
            caps, readable, n = P.linux_permissions()
        self.assertFalse(readable)
        self.assertTrue(all(c["apps"] == [] for c in caps))


class Plumbing(unittest.TestCase):
    def test_exports_and_jobs(self):
        for name in P.EXPORTS | P.JOBS:
            self.assertTrue(callable(getattr(P, name)), name)
        self.assertEqual(P.perm_live()["active"], [])
        self.assertEqual(P.icons(["/x"]), {})
        self.assertEqual(P.trust_list(), [])

    def test_cache_round_trip_in_language(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(P._app_paths, "data_dir", return_value=d):
            P._cache_put("network", {"listen": []})
            c = P.cached()
            self.assertEqual(c["network"]["data"], {"listen": []})
            self.assertFalse(c["admin"])
            with mock.patch.object(P, "language", return_value="xx"):
                self.assertNotIn("network", P.cached())

    def test_open_uri_is_a_closed_list(self):
        with mock.patch.object(P, "MAC", True), mock.patch.object(P.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0)
            self.assertTrue(P.open_uri("x-apple.systempreferences:com.apple.preference.security?FileVault"))
            self.assertEqual(run.call_args[0][0][0], "/usr/bin/open")
            run.reset_mock()
            self.assertFalse(P.open_uri("file:///etc/passwd"))
            self.assertFalse(P.open_uri("/Applications/Calculator.app"))
            self.assertFalse(P.open_uri(None))
            run.assert_not_called()
        with mock.patch.object(P, "MAC", False):
            from stellarhub.platform.posix import shell as S
            with mock.patch.object(S, "which", side_effect=lambda n: "/usr/bin/" + n if n == "gufw" else None), \
                    mock.patch.object(S, "spawn") as sp:
                self.assertTrue(P.open_uri("linux:firewall"))
                sp.assert_called_once_with(["gufw"])
                self.assertFalse(P.open_uri("linux:rm -rf"))
                self.assertFalse(P.open_uri("x-apple.systempreferences:com.apple.preference.security"))

    def test_protection_job_shape(self):
        job = mock.Mock()
        rows = P.linux_rows(False, True, ("on", "ufw"), ("apparmor", True), NOW - DAY, False, "2", now=NOW)
        with mock.patch.object(P, "MAC", False), mock.patch.object(P, "linux_checks", return_value=rows), \
                mock.patch.object(P, "_cache_put") as put:
            r = P.protection(job)
        self.assertEqual([f["id"] for f in r["findings"]], ["secureboot"])
        self.assertEqual(len(r["passed"]), 6)
        self.assertEqual(r["checks"], rows)
        put.assert_called_once()


if __name__ == "__main__":
    unittest.main()
