"""4.0.1: the first start after updating to 4.0.0 showed an empty Home and "Sample data" in every module.

pywebview serves the page from wsgiref's WSGIServer (threaded), which keeps only 5 connections waiting. The page asks
for ~25 files at once; on a slow start (the antivirus going through the new files) the rest were refused and those
files never loaded. startup.widen_ui_server() deepens that queue before webview.start(), and the modules' own files
(shell.js SH.modulesReady) are asked for again when one fails to load."""
import os
import socket
import unittest
from wsgiref.simple_server import WSGIServer, make_server

from stellarhub import startup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


class Backlog(unittest.TestCase):
    def setUp(self):
        self.before = WSGIServer.request_queue_size
        self.addCleanup(setattr, WSGIServer, "request_queue_size", self.before)

    def test_the_queue_is_deepened(self):
        WSGIServer.request_queue_size = 5
        startup.widen_ui_server()
        self.assertGreaterEqual(WSGIServer.request_queue_size, 64)

    def test_a_deeper_queue_is_kept(self):
        WSGIServer.request_queue_size = 1024
        startup.widen_ui_server()
        self.assertEqual(WSGIServer.request_queue_size, 1024)

    def test_pywebviews_server_inherits_it(self):
        """pywebview's ThreadAdapter is a WSGIServer: a server made like it listens with the deeper queue, and many
        connections made before it accepts any are all taken, not refused."""
        startup.widen_ui_server()
        from socketserver import ThreadingMixIn

        class ThreadAdapter(ThreadingMixIn, WSGIServer):
            pass
        self.assertGreaterEqual(ThreadAdapter.request_queue_size, 64)
        srv = make_server("127.0.0.1", 0, lambda env, sr: (sr("200 OK", []), [b"ok"])[1], server_class=ThreadAdapter)
        self.addCleanup(srv.server_close)
        port = srv.server_address[1]
        socks = []
        try:
            for _ in range(30):   # nobody accepts yet: they all wait in the queue
                s = socket.create_connection(("127.0.0.1", port), timeout=2)
                socks.append(s)
        finally:
            for s in socks:
                s.close()
        self.assertEqual(len(socks), 30)

    def test_the_app_deepens_it_before_the_window(self):
        app = read("stellarhub", "app.py")
        self.assertLess(app.index("startup.widen_ui_server()"), app.index("webview.start("))


class ModuleFilesRetry(unittest.TestCase):
    def test_a_failed_module_file_is_asked_for_again(self):
        shell = read("stellarhub", "ui", "js", "shell.js")
        i = shell.index("SH.modulesReady = ")
        block = shell[i:shell.index("SH.boot = ", i)]
        self.assertIn("onerror = again(", block)
        self.assertIn("if (n >= 3) { one(); return; }", block)   # gives up after 3 more tries, still counted once
        self.assertNotIn("sc.onload = sc.onerror = one", block)

    def test_scheduled_tasks_needs_power_js_itself(self):
        """telemetry.js also sets SH.power (its lighter-effects state); if power.js didn't load, Scheduled Tasks' header
        must not throw; on macOS / Linux (4.3.0) the button isn't there at all (caps power)"""
        ap = read("stellarhub", "ui", "js", "modules", "autopilot.js")
        self.assertIn("if (SH.power && SH.power.button && SH.has('power')) SH.power.button(", ap)


if __name__ == "__main__":
    unittest.main()
