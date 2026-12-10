"""4.0.0 phase 1 (WP-B): the Benchmark on macOS / Linux.

  - The processor's cores from Linux's sysfs (core_id / physical_package_id, cpu_capacity for hybrid CPUs).
  - platform/posix/benchio: an aligned buffer, an uncached test file (O_DIRECT, or cached + dropped from the page
    cache where the file system refuses it; F_NOCACHE on macOS), what is written reads back, and pinning a thread.
  - On a real macOS / Linux system: the drives and a short disk test run through engine/benchmark.py."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

import psutil

from stellarhub import platform
from stellarhub.engine import benchmark
from stellarhub.platform.posix import benchio

HAS_PIO = hasattr(os, "pwrite") and hasattr(os, "pread")


def _cpu(root, n, core, pkg=0, capacity=None):
    top = os.path.join(root, f"cpu{n}", "topology")
    os.makedirs(top, exist_ok=True)
    for name, v in (("core_id", core), ("physical_package_id", pkg)):
        with open(os.path.join(top, name), "w") as fh:
            fh.write(f"{v}\n")
    if capacity is not None:
        with open(os.path.join(root, f"cpu{n}", "cpu_capacity"), "w") as fh:
            fh.write(f"{capacity}\n")


class Topology(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="sh_cpu_")
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_smt_cores(self):
        for n, core in enumerate((0, 1, 0, 1)):            # 2 cores x 2 threads, siblings numbered apart
            _cpu(self.root, n, core)
        os.makedirs(os.path.join(self.root, "cpufreq"))     # other folders in /sys/devices/system/cpu are ignored
        self.assertEqual(benchmark._topology_sysfs(self.root), [{"eff": 0, "lps": [0, 2]}, {"eff": 0, "lps": [1, 3]}])

    def test_hybrid(self):
        for n, (core, cap) in enumerate(((0, 1024), (0, 1024), (8, 1024), (8, 1024), (16, 600), (17, 600))):
            _cpu(self.root, n, core, capacity=cap)
        topo = benchmark._topology_sysfs(self.root)
        self.assertEqual([t["eff"] for t in topo], [1, 1, 0, 0])   # performance cores rank above efficient ones
        self.assertEqual(topo[2]["lps"], [4])

    def test_no_sysfs(self):
        self.assertEqual(benchmark._topology_sysfs(os.path.join(self.root, "none")), [])


class BenchIO(unittest.TestCase):
    def test_aligned_buffer(self):
        mem, view = benchio.aligned(64 * 1024)
        try:
            self.assertEqual(len(view), 64 * 1024)
            view[:4] = b"abcd"
            self.assertEqual(bytes(view[:4]), b"abcd")
        finally:
            view.release()
            mem.close()

    @unittest.skipUnless(HAS_PIO, "needs os.pread / os.pwrite (macOS / Linux)")
    def test_write_then_read_back(self):
        folder = tempfile.mkdtemp(prefix="sh_bio_")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "t.bin")
        size = 1024 * 1024
        h, direct = benchio.open_direct(path, size, True)
        try:
            self.assertEqual(os.path.getsize(path), size)
            src_mem, src = benchio.aligned(64 * 1024)
            dst_mem, dst = benchio.aligned(64 * 1024)
            src[:] = os.urandom(64 * 1024)
            benchio.pwrite(h, src, 128 * 1024)
            if not direct:
                benchio.drop_cache(h)
            benchio.pread(h, dst, 128 * 1024)
            self.assertEqual(benchio.memcmp(src, dst, 64 * 1024), 0)
            src.release()
            dst.release()
            src_mem.close()
            dst_mem.close()
        finally:
            benchio.close(h)

    def test_pin(self):
        r = benchio.pin(0)
        self.assertIn(r, (True, False))
        if hasattr(os, "sched_setaffinity"):
            self.addCleanup(os.sched_setaffinity, 0, os.sched_getaffinity(0) | set(range(os.cpu_count() or 1)))
            self.assertTrue(r)
            self.assertEqual(os.sched_getaffinity(0), {0})
        elif platform.OS == "macos":
            self.assertFalse(r)                             # macOS has no thread affinity: the test runs unpinned


class _Job:
    cancelled = False

    def progress(self, *a, **k):
        pass

    def stop(self):
        raise RuntimeError("cancelled")

    def check(self):
        pass


@unittest.skipUnless(platform.POSIX, "macOS / Linux only")
class OnThisSystem(unittest.TestCase):
    def test_drives(self):
        ds = benchmark.drives()
        self.assertTrue(ds)
        self.assertTrue(ds[0]["letter"].startswith("/"))

    def test_short_disk_test(self):
        d = benchmark.drives()[0]["letter"]
        folder, _own = benchmark._posix_folder(d)
        if folder is None or psutil.disk_usage(d).free < 64 * 1024 ** 2 + 1024 ** 3:
            self.skipTest(f"no folder StellarHub may write in on {d} (a separate /tmp and /home, or little free space)")
        with mock.patch.object(benchmark, "_save_run", create=True):
            r = benchmark.disk(_Job(), d, size_mb=64, scale=0.1)
        self.assertTrue(r)
        leftovers = [f for f in os.listdir(tempfile.gettempdir()) if f.startswith(benchmark.TMP_PREFIX)]
        self.assertEqual(leftovers, [])                     # the test file is gone (unlinked right after opening)


if __name__ == "__main__":
    unittest.main()
