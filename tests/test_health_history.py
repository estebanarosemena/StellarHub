"""Health over time (3.0.0, engine/health.py): the recorder (minute -> histogram -> p50/p95, across a restart, tray
minutes), the day close (midnight, a clock moved back, a DST day, a start on a new day), the store (400-day cap, atomic
writes, a full disk, corrupted files kept as .bad, Clear), every alert rule below and above its threshold with its
minimum data, the 2-day persistence and the immediate rules, Got it and its worsening steps, the snapshot's parts
(Explorer boot estimate, disk id, NVMe integer wear) and the sheet's summary. Everything in a temporary folder with a
made-up clock and time zone: the real history is never touched."""
import calendar
import collections
import datetime
import json
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from stellarhub import config, i18n, settings
from stellarhub.engine import health
from tests import windows_only

TODAY = "2026-11-29"
CPU = collections.namedtuple("scputimes", "user system idle interrupt dpc")


def D(n, today=TODAY):
    """The date n days before today."""
    return (datetime.date.fromisoformat(today) - datetime.timedelta(days=n)).isoformat()


def ts(day, hh=12, mm=0, off=0):
    """Epoch seconds of a local time in a zone UTC+off."""
    y, m, d = map(int, day.split("-"))
    return calendar.timegm((y, m, d, hh, mm, 0, 0, 0, 0)) - off * 3600


def rec(n, **kw):
    r = {"d": D(n), "v": 1, "act": 60, "tray": 0}
    r.update(kw)
    return r


def disk(w=10, **kw):
    d = {"n": "Test SSD", "bus": "NVMe", "h": "Healthy", "w": w, "sp": 100, "spm": 10, "me": 0, "cr": 0, "adm": False}
    d.update(kw)
    return {"aaaaaaaaaa": d}


class Base(unittest.TestCase):
    """A temporary data folder, a clock and a time zone of our own (UTC+0 unless a test says otherwise)."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.now = ts(TODAY, 12)
        self.off = 0
        for p in (mock.patch.object(health, "_DIR", self.dir), mock.patch.object(settings, "read", return_value={}),
                  mock.patch.object(health, "_now", lambda: self.now),
                  mock.patch.object(health, "_localtime", lambda t: time.gmtime(t + self.off * 3600)),
                  mock.patch.object(config, "ISOLATED", False), mock.patch.object(health, "_fake_days", return_value=None)):
            p.start()
            self.addCleanup(p.stop)
        health._reset()
        self.addCleanup(health._reset)
        self.addCleanup(self._join_snapshots)   # runs before the clock is unpatched (cleanups run last-in first-out)
        self.lang = i18n.language()
        self.addCleanup(i18n.set_language, self.lang)
        i18n.set_language("en")

    @staticmethod
    def _join_snapshots():
        """A daily snapshot a tick started on its thread ends inside its own test: left running, it wrote into the
        next test's day with that test's clock."""
        import threading
        for th in threading.enumerate():
            if th.name == "health-snapshot":
                th.join(30)

    def start(self):
        """What attach() does at start, without its atexit hook."""
        health._started = self.now
        health._load()
        health._refresh_on(force=True)

    def file(self, name):
        with open(os.path.join(self.dir, name), encoding="utf-8") as fh:
            return json.load(fh)

    def history(self, recs):
        """These records as the closed history (nothing recorded today)."""
        health._days = list(recs)
        health._today = None
        health._loaded = True
        health._ver += 1

    def feed_minute(self, minute_ts, n=6, **sample):
        for i in range(n):
            self.now = minute_ts + i * 5
            health.feed(sample)


class Recording(Base):
    def test_minutes_become_a_histogram_with_p50_p95_and_the_peak(self):
        self.start()
        base = ts(TODAY, 9)
        cpus = [10] * 10 + [50] * 8 + [90] * 2               # 20 minutes
        for i, c in enumerate(cpus):
            self.feed_minute(base + i * 60, cpu=c, ram=8, ramTotal=16, cpuTemp=40 + i, gpuTemp=None)
        self.now = base + 20 * 60 + 5
        health.feed({"cpu": 1})                             # closes the 20th minute
        t = health._today
        self.assertEqual(t["act"], 20)
        self.assertEqual(sum(t["h"]["cpu"]), 20)
        self.assertEqual(t["h"]["ram"][50], 20)              # 8 of 16 GB is 50 %
        r = health._record(t)
        self.assertEqual(r["cpu"], [10, 90])                 # p50, p95
        self.assertEqual(r["ram"], [50, 50])
        self.assertEqual(r["cpuT"][2], 59)                   # the peak
        self.assertNotIn("gpuT", r)                          # no GPU sensor: no series

    def test_a_restart_carries_on_with_the_same_histograms(self):
        self.start()
        base = ts(TODAY, 9)
        for i in range(5):
            self.feed_minute(base + i * 60, cpu=20)
        self.now = base + 6 * 60 + 30                        # a minute without samples closes the last one
        health.tick()
        health._flush(force=True)
        self.assertEqual(self.file("today.json")["act"], 5)
        health._reset()                                      # StellarHub quits and starts again
        self.now = base + 3600
        self.start()
        for i in range(3):
            self.feed_minute(base + 3600 + i * 60, cpu=80)
        self.now = base + 3600 + 4 * 60 + 30
        health.tick()
        t = health._today
        self.assertEqual(t["act"], 8)
        self.assertEqual((t["h"]["cpu"][20], t["h"]["cpu"][80]), (5, 3))
        self.assertEqual(health._record(t)["cpu"], [20, 80])

    def test_feed_ignores_what_is_not_a_reading_and_never_raises(self):
        self.start()
        for bad in (None, [], "x", {"cpu": None}, {"cpu": float("nan")}, {"cpu": True}, {"cpuTemp": 0}, {"cpuTemp": 400},
                    {"ram": 4, "ramTotal": 0}):
            self.assertIsNone(health.feed(bad))
        self.now += 120
        health.feed({"cpu": 5})
        t = health._today
        self.assertEqual(sum(t["h"]["cpuT"]), 0)
        self.assertEqual(sum(t["h"]["ram"]), 0)
        self.assertEqual(t["h"]["cpu"][0], 0)

    def test_nothing_records_before_attach_in_an_isolated_copy_or_with_the_switch_off(self):
        health.feed({"cpu": 50})
        self.assertIsNone(health._min)                       # not attached
        health.tick()
        self.assertEqual(os.listdir(self.dir), [])
        with mock.patch.object(config, "ISOLATED", True):
            health.attach()
            health.tick()
            health.feed({"cpu": 50})
        self.assertIsNone(health._min)
        self.assertEqual(os.listdir(self.dir), [])
        health._reset()
        with mock.patch.object(settings, "read", return_value={"healthHistory": False}):
            self.start()
            health.feed({"cpu": 50})
            self.assertIsNone(health._min)
            self.assertIsNone(health.alert())

    def test_tray_minutes_read_cpu_and_memory_only(self):
        self.start()
        health._last_feed = 0
        self.assertFalse(health._tray_reading(self.now, cpu_times=CPU(10, 10, 80, 0, 0), mem=40))   # the baseline
        self.assertTrue(health._tray_reading(self.now + 600, cpu_times=CPU(40, 20, 140, 0, 0), mem=41.4))
        t = health._today
        self.assertEqual(t["tray"], 10)
        self.assertEqual(t["h"]["cpu"][40], 10)              # 40 busy of 100: 40 %, counted as 10 minutes
        self.assertEqual(t["h"]["ram"][41], 10)
        self.assertEqual(sum(t["h"]["cpuT"]) + sum(t["h"]["gpuT"]), 0)   # never the sensors

    def test_tick_reads_the_tray_only_while_no_sample_arrives(self):
        self.start()
        with mock.patch.object(health, "_tray_reading") as tr, mock.patch.object(health, "_snap_due", return_value=False):
            health._last_feed = self.now - 10                # the window is open
            health._last_tray = 0
            health.tick()
            tr.assert_not_called()
            health._last_feed = self.now - 200               # hidden for a while
            health.tick()
            tr.assert_called_once()


class Quit(Base):
    """StellarHub ends with os._exit, which runs no atexit handler: the quit and a Windows sign-out flush the history
    themselves (health.quit_flush), or every quit lost up to 15 minutes of today's active minutes."""

    def test_quit_keeps_the_minutes_not_written_yet(self):
        self.start()
        base = ts(TODAY, 9)
        for i in range(6):                                   # six minutes, the last one still being summed
            self.feed_minute(base + i * 60, cpu=20)
        try:
            before = self.file("today.json").get("act", 0)
        except OSError:
            before = 0
        self.assertLess(before, 6)                           # (today.json is written every FLUSH_EVERY)
        health.quit_flush()
        self.assertEqual(self.file("today.json")["act"], 6)

    @windows_only
    def test_quit_and_session_end_flush_the_history(self):
        from stellarhub import startup
        from stellarhub.api.main_window import MainWindowApi
        from stellarhub.engine import autopilot, profiles

        class W(MainWindowApi):
            def __init__(self):
                self._quitting = False
        w = W()
        w._sampler, w._panel, w._tray, w._visible = mock.Mock(), None, None, False
        w.widget_close = mock.Mock()
        w._window = mock.Mock()
        with mock.patch.object(profiles, "restore"), mock.patch.object(autopilot, "stop"), \
                mock.patch.object(health, "quit_flush") as qf:
            self.assertTrue(w.quit(True))
            qf.assert_called_once_with()
            startup.session_ending(W(), after=60).cancel()
            self.assertEqual(qf.call_count, 2)
        with mock.patch.object(profiles, "restore"), mock.patch.object(autopilot, "stop") as stop, \
                mock.patch.object(health, "_quit_flush", side_effect=OSError("disk full")):
            startup.session_ending(W(), after=60).cancel()     # a failure there never stops the session end
        stop.assert_called_once()


class DayClose(Base):
    def test_midnight_closes_the_day_once(self):
        self.now = ts(D(1), 23, 50)
        self.start()
        self.feed_minute(ts(D(1), 23, 58), cpu=30)
        self.feed_minute(ts(D(1), 23, 59), cpu=30)
        self.feed_minute(ts(TODAY, 0, 1), cpu=70)
        health.tick()
        days = self.file("days.json")
        self.assertEqual([r["d"] for r in days], [D(1)])
        self.assertEqual(days[0]["act"], 2)
        self.assertEqual(health._today["d"], TODAY)
        self.assertEqual(health._today["act"], 0)            # the 00:01 minute is still open
        health.tick()
        self.assertEqual(len(self.file("days.json")), 1)     # not twice

    def test_a_clock_moved_back_never_reopens_a_closed_day(self):
        self.now = ts(D(1), 21, 50)
        self.start()
        self.feed_minute(ts(D(1), 22), cpu=30)
        self.feed_minute(ts(TODAY, 1), cpu=60)
        health.tick()
        self.feed_minute(ts(D(1), 23), cpu=90)               # back to yesterday evening
        self.feed_minute(ts(D(1), 23, 1), cpu=90)
        health.tick()
        days = self.file("days.json")
        self.assertEqual([(r["d"], r["act"]) for r in days], [(D(1), 1)])
        self.assertEqual(health._today["d"], TODAY)
        self.assertEqual(health._today["h"]["cpu"][90], 1)   # counted on the current day instead

    def test_a_clock_that_jumped_ahead_and_came_back_re_dates_the_open_day(self):
        """#42: a clock set 10 days ahead, then put right. The open day had that future date and kept collecting; now
        it takes the real date, and the future day closed while the clock was wrong is dropped."""
        future = (datetime.date.fromisoformat(TODAY) + datetime.timedelta(days=10)).isoformat()
        future2 = (datetime.date.fromisoformat(TODAY) + datetime.timedelta(days=11)).isoformat()
        no_snap = mock.patch.object(health, "_snap_due", return_value=False)   # no snapshot thread outliving the test
        no_snap.start()
        self.addCleanup(no_snap.stop)
        self.now = ts(TODAY, 9)
        self.start()
        self.feed_minute(ts(TODAY, 9), cpu=20)
        self.feed_minute(ts(future, 9), cpu=40)              # the clock jumps ahead
        self.feed_minute(ts(future2, 9), cpu=40)             # ... and a day goes by on it
        health.tick()
        self.assertEqual([r["d"] for r in self.file("days.json")], [TODAY, future])
        self.feed_minute(ts(TODAY, 10), cpu=60)              # put right
        self.feed_minute(ts(TODAY, 10, 1), cpu=60)
        self.assertEqual(health._today["d"], TODAY)
        health.tick()
        self.assertEqual([r["d"] for r in self.file("days.json")], [TODAY])
        self.assertEqual(health._today["h"]["cpu"][60], 1)   # counted on today now

    def test_one_day_ahead_is_left_alone(self):
        """Only more than a day ahead counts as a wrong clock (a day just closed at midnight is not one)."""
        tomorrow = (datetime.date.fromisoformat(TODAY) + datetime.timedelta(days=1)).isoformat()
        health._today = health._new_today(tomorrow)
        health._loaded = True
        self.assertEqual(health._day_for(TODAY)["d"], tomorrow)

    def test_days_after_tomorrow_are_dropped_at_load(self):
        later = (datetime.date.fromisoformat(TODAY) + datetime.timedelta(days=5)).isoformat()
        tomorrow = (datetime.date.fromisoformat(TODAY) + datetime.timedelta(days=1)).isoformat()
        with open(os.path.join(self.dir, "days.json"), "w", encoding="utf-8") as fh:
            json.dump([{"d": D(1), "act": 5}, {"d": tomorrow, "act": 2}, {"d": later, "act": 3}], fh)
        with open(os.path.join(self.dir, "today.json"), "w", encoding="utf-8") as fh:
            json.dump(health._new_today(later), fh)
        no_snap = mock.patch.object(health, "_snap_due", return_value=False)
        no_snap.start()
        self.addCleanup(no_snap.stop)
        self.start()
        self.assertEqual([r["d"] for r in health._days], [D(1), tomorrow])
        self.assertEqual(health._today["d"], TODAY)          # the open day re-dated too
        health.tick()
        self.assertEqual([r["d"] for r in self.file("days.json")], [D(1), tomorrow])

    def test_a_dst_day_closes_once_with_its_23_hours(self):
        """A made-up zone: UTC+1 until 02:00 local on DST day, UTC+2 after (that day has 23 hours)."""
        switch = ts("2026-03-29", 1, 0)                      # 01:00 UTC = 02:00 at UTC+1
        self.now = ts("2026-03-28", 22, 0, off=1)
        with mock.patch.object(health, "_localtime", lambda t: time.gmtime(t + (7200 if t >= switch else 3600))):
            self.start()
            for h in range(0, 24, 3):                         # every 3 local hours from 28 Mar 22:00 to 30 Mar
                self.feed_minute(ts("2026-03-28", 22) - 3600 + h * 3600 * 2, cpu=10 + h)
            health.tick()
        days = [r["d"] for r in self.file("days.json")]
        self.assertEqual(days, sorted(set(days)))            # one record per date, in order
        self.assertIn("2026-03-29", days)

    def test_a_start_on_a_new_day_closes_yesterday(self):
        # 41 minutes after the start the real daily snapshot would begin in its own thread; on a loaded CI runner it
        # outlived the day change and wrote over the closed day (KeyError 'cpuT', 4.0.1 and 4.2.0 tags; pendientes #55)
        no_snap = mock.patch.object(health, "_snap_due", return_value=False)
        no_snap.start()
        self.addCleanup(no_snap.stop)
        self.now = ts(D(1), 20)
        self.start()
        for i in range(40):
            self.feed_minute(ts(D(1), 20) + i * 60, cpu=25, cpuTemp=50)
        self.now = ts(D(1), 20, 41)
        health.tick()
        health._flush(force=True)
        health._reset()
        self.now = ts(TODAY, 9)                              # the next morning
        self.start()
        health.tick()
        days = self.file("days.json")
        self.assertEqual([(r["d"], r["act"], r["cpuT"][0]) for r in days], [(D(1), 40, 50)])
        self.assertEqual(self.file("today.json")["d"], TODAY)


class Store(Base):
    def test_400_days_at_most(self):
        self.start()
        health._days = [rec(n) for n in range(450, 0, -1)]
        health._closing.append({**health._new_today(TODAY), "act": 5})
        health._flush()
        days = self.file("days.json")
        self.assertEqual(len(days), health.CAP_DAYS)
        self.assertEqual(days[-1]["d"], TODAY)               # the oldest went
        self.assertEqual(days[0]["d"], D(399))

    def test_corrupted_files_are_kept_aside_and_recording_starts_again(self):
        for name, junk in (("days.json", "[{not json"), ("today.json", '{"d":"2026-11-29","h":{"cpu":[1,2]}}'),
                           ("state.json", "[1, 2]")):
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as fh:
                fh.write(junk)
        self.start()
        self.assertEqual(health._days, [])
        self.assertEqual(health._state, {})
        self.assertEqual(health._today["act"], 0)
        for name in ("days.json", "today.json", "state.json"):
            self.assertTrue(os.path.isfile(os.path.join(self.dir, name + ".bad")), name)
        self.feed_minute(self.now, cpu=10)
        self.now += 61
        health.feed({"cpu": 10})
        health._flush(force=True)
        self.assertEqual(self.file("today.json")["act"], 1)  # and it records again

    def test_writes_are_atomic_and_a_full_disk_only_skips(self):
        self.start()
        self.assertTrue(health._write_json("state.json", {"a": 1}))
        self.assertEqual(sorted(os.listdir(self.dir)), ["state.json"])   # no .tmp left
        with mock.patch("builtins.open", side_effect=OSError(28, "No space left on device")):
            self.assertFalse(health._write_json("state.json", {"a": 2}))
        with mock.patch.object(os, "replace", side_effect=OSError(5, "denied")):
            self.assertFalse(health._write_json("state.json", {"a": 3}))
        self.assertEqual(self.file("state.json"), {"a": 1})  # the old file stays
        self.assertEqual(sorted(os.listdir(self.dir)), ["state.json"])

    def test_clear_deletes_only_its_files(self):
        self.start()
        health._write_json("days.json", [rec(1)])
        health._write_json("state.json", {})
        open(os.path.join(self.dir, "days.json.bad"), "w").close()
        self.assertTrue(health.clear())
        self.assertFalse(os.path.exists(self.dir))           # the folder went with them
        os.makedirs(self.dir)
        health._write_json("days.json", [rec(1)])
        with open(os.path.join(self.dir, "notes.txt"), "w") as fh:
            fh.write("someone else's")
        self.assertTrue(health.clear())
        self.assertEqual(os.listdir(self.dir), ["notes.txt"])
        self.assertEqual(health.summary()["days"], 0)

    def test_status_counts_days_and_bytes(self):
        self.start()
        health._days = [rec(n) for n in range(9, 0, -1)]
        health._write_json("days.json", health._days)
        st = health.status()
        self.assertTrue(st["enabled"])
        self.assertEqual(st["days"], 9)
        self.assertGreater(st["bytes"], 100)


class Rules(Base):
    def fired(self, recs):
        return health.analyze(recs, TODAY)["fired"]

    def test_nothing_is_said_before_7_data_days(self):
        recs = [rec(n, dsk=disk(95)) for n in range(5, -1, -1)]          # 6 data days with a worn disk
        a = health.analyze(recs, TODAY)
        self.assertEqual(a["fired"], {})
        self.assertEqual(a["days"], 6)
        row = a["rows"][0]
        self.assertEqual((row["spark"], row["value"]), (None, "95%"))   # today's value, no sparkline
        recs = [rec(n, dsk=disk(95)) for n in range(6, -1, -1)]
        self.assertIn("D2", self.fired(recs))
        self.assertFalse(health.analyze([rec(n, act=10) for n in range(9, -1, -1)], TODAY)["days"])   # short days don't count

    def test_d1_a_disk_that_reports_a_problem(self):
        base = [rec(n, dsk=disk(10)) for n in range(9, 0, -1)]
        self.assertNotIn("D1", self.fired(base + [rec(0, dsk=disk(10))]))
        for bad in (dict(h="Warning"), dict(cr=4), dict(sp=5), dict(me=3)):
            f = self.fired(base + [rec(0, dsk=disk(10, **bad))])
            self.assertEqual(f["D1"]["level"], "bad", bad)
            self.assertIn("reports a problem", f["D1"]["text"])

    def test_d2_wear_at_90(self):
        self.assertNotIn("D2", self.fired([rec(n, dsk=disk(89)) for n in range(9, -1, -1)]))
        f = self.fired([rec(n, dsk=disk(90)) for n in range(9, -1, -1)])
        self.assertEqual((f["D2"]["chip"], f["D2"]["v"]), ("Disk wear high", 90))

    def test_d3_wearing_fast_needs_30_days_and_two_values(self):
        fast = [rec(n, dsk=disk(10 + (60 - n) // 6)) for n in range(60, -1, -2)]   # +5 points a month
        f = self.fired(fast)
        self.assertEqual(f["D3"]["chip"], "Disk wear rising")
        self.assertIn("wearing faster than usual", f["D3"]["text"])
        short = [rec(n, dsk=disk(10 + (20 - n) // 4)) for n in range(20, -1, -1)]   # fast, but only 20 days
        self.assertNotIn("D3", self.fired(short))
        flat = [rec(n, dsk=disk(30)) for n in range(60, -1, -2)]
        self.assertNotIn("D3", self.fired(flat))
        row = health.analyze(flat, TODAY)["rows"][0]
        self.assertEqual(row["text"], "Test SSD lost less than 1% of its life this month.")

    def test_nvme_integer_wear_steps_are_not_a_trend(self):
        """A drive that reports whole percents goes 17 -> 18 once: least squares over that step is not 3 a month."""
        recs = [rec(n, dsk=disk(17 if n > 20 else 18)) for n in range(40, -1, -1)]
        self.assertNotIn("D3", self.fired(recs))
        row = health.analyze(recs, TODAY)["rows"][0]
        self.assertEqual(row["text"], "Test SSD lost 1% of its life this month. That’s normal.")

    def test_s1_a_drive_filling_up(self):
        fill = [rec(n, vol={"C:": [500.0, 12 + n * 1.2]}) for n in range(20, -1, -1)]   # 12 GB left, -1.2 GB a day
        f = self.fired(fill)
        self.assertEqual(f["S1"]["chip"], "C: filling up")
        self.assertEqual(f["S1"]["v"], 10)
        self.assertEqual(f["S1"]["text"], "At this pace, C: fills up in about 10 days.")
        self.assertEqual(f["S1"]["action"]["go"], "storage")
        roomy = [rec(n, vol={"C:": [500.0, 80 + n * 1.2]}) for n in range(20, -1, -1)]
        self.assertNotIn("S1", self.fired(roomy))
        slow = [rec(n, vol={"C:": [500.0, 12 + n * .3]}) for n in range(20, -1, -1)]
        self.assertNotIn("S1", self.fired(slow))
        row = health.analyze(slow, TODAY)["rows"][0]
        self.assertEqual((row["level"], row["text"]), ("info", "C: has little free space left: 12 GB."))
        few = [rec(n, vol={"C:": [500.0, 12 + n * 1.2]}) for n in range(8, -1, -1)]   # 9 days: not a trend yet
        self.assertNotIn("S1", self.fired(few))
        same = [rec(n, vol={"C:": [500.0, 200.0]}) for n in range(20, -1, -1)]
        self.assertEqual(health.analyze(same, TODAY)["rows"][0]["text"], "C: has 200 GB free, about the same as a month ago.")

    def test_t1_running_warmer(self):
        def recs(recent, hot, n_recent=7):
            out = [rec(n, cpuT=[50, 70, 80]) for n in range(60, 14, -2)]
            out += [rec(n, cpuT=[recent, hot, hot + 5]) for n in range(n_recent - 1, -1, -1)]
            return out
        f = self.fired(recs(60, 88))
        self.assertEqual(f["T1"]["chip"], "Running warmer")
        self.assertEqual(f["T1"]["text"], "The processor runs about 10 °C warmer than last month. Dust in the fans is the usual cause.")
        self.assertNotIn("T1", self.fired(recs(60, 80)))                 # warmer, but never really hot
        self.assertNotIn("T1", self.fired(recs(57, 88)))                 # +7 °C only
        self.assertNotIn("T1", self.fired(recs(60, 88, n_recent=4)))     # too few recent days
        row = [r for r in health.analyze(recs(50, 70), TODAY)["rows"] if r["id"] == "temp:cpu"][0]
        self.assertEqual(row["text"], "Typical processor temperature: 50 °C, steady.")
        with mock.patch.object(health, "_posix", return_value=False):
            none = health.analyze([rec(n) for n in range(9, -1, -1)], TODAY)["rows"]
        self.assertEqual([r["text"] for r in none if r["group"] == "temps"], ["Windows doesn’t report the temperatures on this PC."])
        with mock.patch.object(health, "_posix", return_value=True), mock.patch.object(health, "_os_family", return_value="Linux"):
            none = health.analyze([rec(n) for n in range(9, -1, -1)], TODAY)["rows"]
        self.assertEqual([r["text"] for r in none if r["group"] == "temps"], ["Linux doesn’t report the temperatures on this computer."])

    def test_b1_slower_startup(self):
        def recs(base_s, recent_s, n_base=5):
            out = [rec(n, boot=[{"at": 1000 + n, "s": base_s}]) for n in range(30 + n_base * 2, 29, -2)][:n_base]
            out += [rec(n) for n in range(20, 10, -1)]
            out += [rec(n, boot=[{"at": 5000 + n, "s": recent_s}]) for n in range(9, -1, -2)]
            return sorted(out, key=lambda r: r["d"])
        f = self.fired(recs(20, 35))
        self.assertEqual(f["B1"]["chip"], "Slower startup")
        self.assertEqual(f["B1"]["action"], {"go": "optimizer", "tab": "startup", "label": "See startup apps"})
        self.assertNotIn("B1", self.fired(recs(20, 28)))                 # 1.4 times
        self.assertNotIn("B1", self.fired(recs(10, 18)))                 # 1.8 times but only 8 s
        self.assertNotIn("B1", self.fired(recs(20, 35, n_base=4)))       # not enough old boots
        same = [r for r in health.analyze(recs(20, 21), TODAY)["rows"] if r["id"] == "boot"][0]
        self.assertEqual(same["text"], "Windows takes about 21 s to start, the same as last month.")
        old = [rec(n, boot=[{"at": n, "s": 20}]) if n > 40 else rec(n) for n in range(50, -1, -1)]
        self.assertEqual([r for r in health.analyze(old, TODAY)["rows"] if r["id"] == "boot"][0]["text"], "No restarts this month.")

    def test_bt1_battery(self):
        bat = lambda h, dw=50.0: {"dw": dw, "fw": dw * h / 100, "cy": 100, "h": h}  # noqa: E731
        self.assertEqual(self.fired([rec(n, bat=bat(58)) for n in range(9, -1, -1)])["BT1"]["chip"], "Battery wearing fast")
        drop = [rec(n, bat=bat(92 - (40 - n) // 6)) for n in range(40, -1, -1)]     # 92 -> 86 in 40 days
        self.assertIn("wearing faster than usual: 6%", self.fired(drop)["BT1"]["text"])
        mild = [rec(n, bat=bat(92 - (40 - n) // 12)) for n in range(40, -1, -1)]    # 92 -> 89
        self.assertNotIn("BT1", self.fired(mild))
        swapped = [rec(n, bat=bat(70, 40.0)) for n in range(40, 10, -1)] + [rec(n, bat=bat(99)) for n in range(10, -1, -1)]
        self.assertNotIn("BT1", self.fired(swapped))                     # a new battery: its series starts again
        row = [r for r in health.analyze(swapped, TODAY)["rows"] if r["id"] == "bat"][0]
        self.assertEqual(row["text"], "The battery holds 99% of its original charge. That’s normal wear.")
        self.assertFalse([r for r in health.analyze([rec(n) for n in range(9, -1, -1)], TODAY)["rows"] if r["group"] == "bat"])

    def test_stability_rules(self):
        err = lambda **k: {"span": 24, "sys": 0, "kp41": 0, "bsod": 0, "whea": 0, "disk": 0, "dev": 0, **k}  # noqa: E731
        quiet = [rec(n, err=err()) for n in range(13, -1, -1)]
        self.assertEqual(self.fired(quiet), {})
        self.assertEqual(health.analyze(quiet, TODAY)["rows"][-1]["text"], "No unexpected shutdowns or errors this month.")
        def with_(days, **k):
            return [rec(n, err=err(**k) if n in days else err()) for n in range(13, -1, -1)]
        self.assertEqual(self.fired(with_({1, 3, 5}, kp41=1))["ST1"]["text"], "3 unexpected shutdowns in the last week.")
        two = health.analyze(with_({1, 3}, kp41=1), TODAY)
        self.assertNotIn("ST1", two["fired"])
        self.assertEqual((two["rows"][-1]["level"], two["rows"][-1]["text"]), ("info", "2 unexpected shutdowns in the last week."))
        self.assertNotIn("ST1", self.fired(with_({8, 10, 12}, kp41=1)))   # older than a week
        self.assertEqual(self.fired(with_({2, 9}, bsod=1))["ST2"]["level"], "bad")
        self.assertNotIn("ST2", self.fired(with_({2}, bsod=1)))
        self.assertEqual(self.fired(with_({1, 6, 12}, disk=2))["ST3"]["text"], "The disk reported read errors on 3 days.")
        self.assertNotIn("ST3", self.fired(with_({1, 6}, disk=9)))
        self.assertIn("ST4", self.fired(with_({0, 2, 4}, whea=10)))
        self.assertNotIn("ST4", self.fired(with_({0, 2, 4}, whea=9)))
        some = health.analyze(with_({1, 2}, sys=3), TODAY)
        self.assertEqual(some["rows"][-1]["text"], "6 errors in the system log this month, about the usual.")

    def test_no_stability_row_without_a_system_log(self):
        """4.0.0: macOS / Linux have no System log StellarHub counts (read_errors gives every count None): no Stability
        row there, instead of "No unexpected shutdowns". Windows (a log that could not be read) keeps its row."""
        with mock.patch.object(health, "_posix", return_value=True):
            none = health.read_errors(24)
            self.assertEqual({k: v for k, v in none.items() if k != "span"}, {k: None for k in (*health._ERR_Q, "dev")})
            recs = [rec(n, err=dict(none)) for n in range(13, -1, -1)]
            self.assertEqual([r for r in health.analyze(recs, TODAY)["rows"] if r["group"] == "stab"], [])
            self.assertEqual(self.fired(recs), {})
            counted = recs[:-1] + [rec(0, err={"span": 24, "sys": 0, "kp41": None})]   # a count that did arrive
            self.assertEqual([r["group"] for r in health.analyze(counted, TODAY)["rows"]][-1:], ["stab"])
        with mock.patch.object(health, "_posix", return_value=False):
            rows = health.analyze(recs, TODAY)["rows"]
            self.assertEqual(rows[-1]["text"], "No unexpected shutdowns or errors this month.")

    def test_r1_memory_nearly_full_is_a_note_never_a_chip(self):
        full = [rec(n, ram=[70, 93]) for n in range(9, -1, -1)]
        a = health.analyze(full, TODAY)
        self.assertEqual(len(a["notes"]), 1)
        self.assertTrue(a["notes"][0].startswith("Memory was nearly full"))
        self.assertEqual(a["fired"], {})
        four = [rec(n, ram=[70, 93] if n < 4 else [50, 70]) for n in range(9, -1, -1)]
        self.assertEqual(health.analyze(four, TODAY)["notes"], [])

    def test_rows_order_and_limits(self):
        many = {k * 10: {"n": f"Disk {k}", "bus": "SATA", "h": "Healthy", "w": 5} for k in range(5)}
        r = rec(0, dsk={str(k): v for k, v in many.items()}, vol={"E:": [100.0, 50.0], "C:": [100.0, 50.0], "D:": [100.0, 50.0], "F:": [1.0, 0.5]})
        rows = health.analyze([r], TODAY)["rows"]
        self.assertEqual(len([x for x in rows if x["group"] == "disks"]), 3)
        self.assertEqual([x["title"] for x in rows if x["group"] == "space"], ["C:", "D:", "E:"])
        old = [rec(40, dsk=disk(5)), rec(0, dsk={"bbbbbbbbbb": disk(1)["aaaaaaaaaa"]})]
        self.assertEqual([x["id"] for x in health.analyze(old, TODAY)["rows"] if x["group"] == "disks"], ["disk:bbbbbbbbbb"])  # gone 30 days

    def test_disk_sentences_without_counters(self):
        recs = [rec(n, dsk={"u": {"n": "USB stick", "bus": "USB", "h": "Healthy", "w": None},
                            "s": {"n": "Old SATA", "bus": "SATA", "h": "Healthy", "w": None, "adm": False},
                            "t": {"n": "Other SATA", "bus": "SATA", "h": "Healthy", "w": None, "adm": False}}) for n in range(9, -1, -1)]
        with mock.patch.object(health, "_posix", return_value=False):
            texts = {r["title"]: r["text"] for r in health.analyze(recs, TODAY)["rows"]}
        self.assertEqual(texts["USB stick"], "USB stick has no health counters Windows can read.")
        self.assertEqual(sorted((v for k, v in texts.items() if "SATA" in k), key=str), [None, "Wear is only readable in administrator mode for this disk."])
        with mock.patch.object(health, "_posix", return_value=True), mock.patch.object(health, "_os_family", return_value="macOS"):
            texts = {r["title"]: r["text"] for r in health.analyze(recs, TODAY)["rows"]}
        self.assertEqual(texts["USB stick"], "USB stick has no health counters macOS can read.")
        self.assertCountEqual([v for k, v in texts.items() if "SATA" in k], [None, "Disk wear can only be read with administrator rights on macOS."])
        known = [rec(n, dsk=disk(12, bus="SATA")) for n in range(9, 1, -1)] + [rec(n, dsk=disk(None, bus="SATA")) for n in (1, 0)]
        row = health.analyze(known, TODAY)["rows"][0]
        self.assertEqual(row["value"], "12%")                            # the last known wear is kept


class Alerts(Base):
    def evaluate_on(self, recs_by_day):
        """recs_by_day: [(day offset, records)]; runs the daily evaluation on each day."""
        for n, recs in recs_by_day:
            self.now = ts(D(n), 12)
            self.history(recs)
            health._evaluate(self.now)

    def test_a_chip_needs_two_consecutive_evaluations(self):
        worn = [rec(n, dsk=disk(92)) for n in range(12, 1, -1)]
        self.evaluate_on([(1, worn[:-1])])
        self.assertIsNone(health.alert())                    # holds once
        self.evaluate_on([(0, worn)])
        a = health.alert()
        self.assertEqual((a["id"], a["chip"], a["row"]), ("D2", "Disk wear high", "disk:aaaaaaaaaa"))
        fine = [rec(n, dsk=disk(50)) for n in range(12, 1, -1)]
        self.evaluate_on([(0, fine)])
        self.assertIsNone(health.alert())
        self.assertNotIn("D2", health._state["ev"])           # the streak starts again

    def test_a_gap_breaks_the_streak(self):
        worn = [rec(n, dsk=disk(92)) for n in range(14, 2, -1)]
        fine = [rec(n, dsk=disk(50)) for n in range(14, 2, -1)]
        self.evaluate_on([(3, worn), (2, fine), (1, worn)])
        self.assertIsNone(health.alert())
        self.evaluate_on([(0, worn)])
        self.assertEqual(health.alert()["id"], "D2")

    def test_immediate_rules_and_the_priority(self):
        recs = [rec(n, dsk=disk(92, h="Warning"), vol={"C:": [500.0, 12 + n * 1.2]}) for n in range(20, -1, -1)]
        self.evaluate_on([(0, recs)])
        a = health.alert()
        self.assertEqual((a["id"], a["level"], a["chip"]), ("D1", "bad", "Disk problem"))   # one evaluation is enough
        self.evaluate_on([(-1, recs)])
        self.assertEqual(health.alert()["id"], "D1")         # D1 before D2 and S1: one chip only

    def test_got_it_hides_until_it_worsens_or_for_30_days(self):
        def fill(per_day, n_days=20):
            return [rec(n, vol={"C:": [500.0, 12 + n * per_day]}) for n in range(n_days, -1, -1)]
        self.evaluate_on([(1, fill(1.2)), (0, fill(1.2))])
        self.assertEqual(health.alert()["id"], "S1")
        self.assertFalse(health.ack("D2"))                    # not firing
        self.assertFalse(health.ack("nonsense"))
        self.assertTrue(health.ack("S1"))
        self.assertIsNone(health.alert())
        self.assertEqual(self.file("state.json")["acks"]["S1"]["v"], 10)
        self.evaluate_on([(-1, fill(1.6))])                   # 7.5 days: not half of 10
        self.assertIsNone(health.alert())
        self.evaluate_on([(-2, fill(3))])                     # 4 days: half -> one step worse
        self.assertEqual(health.alert()["id"], "S1")
        self.assertTrue(health.ack("S1"))
        self.assertIsNone(health.alert())
        health._state["acks"]["S1"]["at"] = D(31, D(-2))      # Got it a month ago
        health._ver += 1
        self.assertEqual(health.alert()["id"], "S1")          # 30 days later it may speak again

    def test_worsening_steps(self):
        w = health._worse
        self.assertTrue(w("D2", 90, 95) and not w("D2", 90, 94))
        self.assertTrue(w("T1", 8, 12) and not w("T1", 8, 11))
        self.assertTrue(w("B1", 10, 15) and not w("B1", 10, 14))
        self.assertTrue(w("BT1", 58, 53) and not w("BT1", 58, 54))
        self.assertTrue(w("ST1", 3, 4) and not w("ST1", 3, 3))
        self.assertTrue(w("S1", 10, 5) and not w("S1", 10, 6))
        self.assertFalse(w("D1", None, 3))

    def test_the_switch_off_hides_the_chip(self):
        recs = [rec(n, dsk=disk(92, h="Warning")) for n in range(9, -1, -1)]
        self.evaluate_on([(0, recs)])
        self.assertIsNotNone(health.alert())
        with mock.patch.object(settings, "read", return_value={"healthHistory": False}):
            self.assertIsNone(health.alert())
            self.assertIsNone(health.headline(7))
            self.assertFalse(health.status()["enabled"])

    def test_headline_for_the_weekly_report(self):
        self.history([rec(n) for n in range(5, -1, -1)])
        self.assertIsNone(health.headline(7))                 # not enough data yet
        self.history([rec(n, vol={"C:": [500.0, 300.0]}) for n in range(9, -1, -1)])
        self.assertEqual(health.headline(7), {"level": "ok", "text": "Health: steady."})
        recs = [rec(n, dsk=disk(10, h="Unhealthy")) for n in range(9, -1, -1)]
        self.evaluate_on([(0, recs)])
        h = health.headline(7)
        self.assertEqual(h["level"], "bad")
        self.assertTrue(h["text"].startswith("Health: one thing to look at. Test SSD reports a problem"))


class Snapshot(Base):
    def test_explorer_boot_estimate(self):
        boot = 1_000_000
        self.assertEqual(health.explorer_estimate(boot, boot + 23.42, boot + 20), 23.4)
        self.assertIsNone(health.explorer_estimate(boot, boot + 3600, boot + 20))    # restarted an hour later
        self.assertIsNone(health.explorer_estimate(boot, boot + 300, boot + 20))     # restarted: long after the logon
        self.assertEqual(health.explorer_estimate(boot, boot + 300, boot + 280), 300.0)  # a slow logon is still a start
        self.assertIsNone(health.explorer_estimate(boot, boot - 5))
        self.assertIsNone(health.explorer_estimate(boot, None))

    def test_disk_id_is_stable_across_letters_and_ports(self):
        a = health.disk_id("E823_8FA6_BF53_0001.", "WD PC SN5000S", 1024209543168)
        self.assertEqual(a, health.disk_id(" E823_8FA6_BF53_0001 ", "another name", 1))
        self.assertEqual(len(a), 10)
        self.assertEqual(health.disk_id("", "Model X", 500), health.disk_id(None, "Model X ", 500))
        self.assertNotEqual(health.disk_id("", "Model X", 500), health.disk_id("", "Model X", 501))

    def test_nvme_wear_is_the_drives_own_integer(self):
        log = bytearray(512)
        log[0], log[1:3], log[3], log[4], log[5] = 0, (273 + 41).to_bytes(2, "little"), 100, 10, 18
        log[128:144] = (5120).to_bytes(16, "little")
        rows = [{"DeviceId": "0", "FriendlyName": "WD PC SN5000S", "BusType": 17, "MediaType": 4, "Size": 1024209543168,
                 "HealthStatus": 0, "SerialNumber": "E823."},
                {"DeviceId": "1", "FriendlyName": "Old HDD", "BusType": 11, "MediaType": 3, "Size": 5e11, "HealthStatus": 0,
                 "SerialNumber": "WD-123"}]
        q = lambda no, kind, value, length: bytes(log) if kind == 2 else None  # noqa: E731
        out = health.read_disks(rows, nvme=q, admin=False)
        nv = out[health.disk_id("E823.", "", 0)]
        self.assertEqual((nv["w"], nv["sp"], nv["spm"], nv["t"], nv["poh"], nv["h"]), (18, 100, 10, 41, 5120, "Healthy"))
        self.assertIsInstance(nv["w"], int)
        sata = out[health.disk_id("WD-123", "", 0)]
        self.assertEqual((sata["bus"], sata["w"], sata["adm"]), ("SATA", None, False))
        elev = health.read_disks(rows[1:], admin=True, counters={"1": {"Wear": 0, "PowerOnHours": 0, "Temperature": 0}})
        self.assertIsNone(list(elev.values())[0]["w"])          # a 0 without any hours is no reading
        elev = health.read_disks(rows[1:], admin=True, counters={"1": {"Wear": 7, "PowerOnHours": 900, "Temperature": 33}})
        self.assertEqual(list(elev.values())[0]["w"], 7)

    def test_volumes_are_the_fixed_drives(self):
        P = collections.namedtuple("P", "device mountpoint fstype opts")
        U = collections.namedtuple("U", "total used free percent")
        parts = [P("C:\\", "C:\\", "NTFS", "rw,fixed"), P("E:\\", "E:\\", "FAT32", "rw,removable"), P("D:\\", "D:\\", "NTFS", "rw,fixed")]
        out = health.read_volumes(parts, usage=lambda m: U(500e9, 300e9, 200e9, 60))
        self.assertEqual(out, {"C:": [500.0, 200.0], "D:": [500.0, 200.0]})

    def test_the_snapshot_once_a_day_after_five_minutes(self):
        self.start()
        self.assertFalse(health._snap_due(self.now + 60))      # too soon after the start
        self.assertTrue(health._snap_due(self.now + 301))
        health._min = {"m": 0, "n": 1, "s": {"cpu": [80.0, 1], "ram": [0, 0], "cpuT": [0, 0], "gpuT": [0, 0]}, "mx": {}}
        self.assertFalse(health._snap_due(self.now + 301))     # the CPU is busy
        health._min = None
        with mock.patch.object(health, "_gaming", return_value=True):
            self.assertFalse(health._snap_due(self.now + 301))  # in the Gaming profile
        from stellarhub.engine import profiles
        for name, calm, waits in (("gaming", False, True), ("quiet", True, True), ("quiet", False, False), ("normal", False, False)):
            with mock.patch.object(profiles, "active", return_value=name), mock.patch.object(profiles, "calm", return_value=calm):
                self.assertEqual(health._snap_due(self.now + 301), not waits, (name, calm))
        x = {"dsk": disk(10), "vol": {"C:": [500.0, 200.0]}, "err": {"span": 24, "sys": 1}, "_boot": 777,
             "boot": [{"at": 777, "s": 20.5, "src": "explorer"}]}
        health.take_snapshot(self.now + 301, x)
        self.assertFalse(health._snap_due(self.now + 999))     # once a day
        st = self.file("state.json")
        self.assertEqual((st["lastSnap"], st["boots"], st["seen"]), (TODAY, [777], {"aaaaaaaaaa": TODAY}))
        t = self.file("today.json")
        self.assertTrue(t["snap"])
        self.assertEqual(t["x"]["boot"][0]["s"], 20.5)
        self.assertNotIn("_boot", t["x"])
        with mock.patch.object(health, "read_disks", return_value={}), mock.patch.object(health, "read_volumes", return_value={}), \
                mock.patch.object(health, "read_battery", return_value=None), mock.patch.object(health, "read_errors", return_value={}), \
                mock.patch("psutil.boot_time", return_value=777.4), mock.patch.object(health, "read_boot") as rb:
            self.assertNotIn("boot", health.snapshot(self.now + 400))
            rb.assert_not_called()                               # the same boot: measured once

    def test_a_failing_part_leaves_only_that_part_out(self):
        with mock.patch.object(health, "read_disks", side_effect=RuntimeError("wmi")), \
                mock.patch.object(health, "read_volumes", return_value={"C:": [1.0, 0.5]}), \
                mock.patch.object(health, "read_battery", side_effect=OSError("ioctl")), \
                mock.patch.object(health, "read_errors", return_value={"span": 24}), mock.patch.object(health, "read_boot", return_value=None):
            x = health.snapshot(self.now)
        self.assertEqual((x.get("vol"), "dsk" in x, "bat" in x, x.get("err")), ({"C:": [1.0, 0.5]}, False, False, {"span": 24}))


class Summary(Base):
    def test_the_sheet_rows_sparks_and_ranges(self):
        recs = [rec(n, dsk=disk(4 + (n < 20)), vol={"C:": [500.0, 200.0 - (60 - n) * .1]}, cpuT=[48, 70, 80], err={"sys": 0})
                for n in range(59, -1, -1)]
        self.history(recs)
        s = health.summary("30d")
        self.assertEqual((s["days"], s["since"], s["range"], s["alert"], s["enabled"]), (60, D(59), "30d", None, True))
        self.assertEqual([r["group"] for r in s["rows"]], ["disks", "space", "temps", "stab"])
        sp = s["rows"][0]["spark"]
        self.assertEqual((sp["n"], len(sp["pts"]), sp["pts"][-1][0], sp["unit"], sp["a"], sp["b"]), (30, 30, 29, "%", "4%", "5%"))
        y = health.summary("1y")
        self.assertEqual((y["rows"][0]["spark"]["n"], len(y["rows"][0]["spark"]["pts"])), (365, 60))
        json.dumps(s)                                          # what the page gets

    def test_the_first_days_today_values_only(self):
        self.start()
        health.take_snapshot(self.now, {"dsk": disk(3), "vol": {"C:": [500.0, 300.0]}})
        s = health.summary()
        self.assertEqual(s["days"], 1)
        self.assertTrue(all(r["spark"] is None for r in s["rows"]))
        self.assertEqual([(r["value"], r["text"]) for r in s["rows"]], [("3%", None), ("300 GB", None)])

    def test_sentences_follow_the_language(self):
        recs = [rec(n, vol={"C:": [500.0, 200.5]}) for n in range(9, -1, -1)]
        self.history(recs)
        i18n.set_language("ru")
        row = health.summary()["rows"][0]
        self.assertEqual(row["text"], "На C: свободно 200 GB, почти как месяц назад.")
        i18n.set_language("es")
        self.assertEqual(health._pct(18), "18\u00a0%")
        self.assertEqual(health._num(2.5, 1), "2,5")

    def test_a_fake_pc_shows_a_calm_made_up_history(self):
        with mock.patch.object(health, "_fake_days", side_effect=lambda: __import__("stellarhub.engine.fakepc", fromlist=["x"]).health_days(TODAY)), \
                mock.patch.object(config, "ISOLATED", True), mock.patch.dict(os.environ, {"STELLARHUB_ISOLATED": "1", "STELLARHUB_FAKE_PC": "desktop"}):
            s = health.summary("30d")
            self.assertGreaterEqual(s["days"], 45)
            self.assertIsNone(s["alert"])
            self.assertEqual([r["group"] for r in s["rows"]], ["disks", "space", "temps", "temps", "boot", "stab"])
            self.assertTrue(all(r["text"] and r["spark"] for r in s["rows"]))
            self.assertEqual(os.listdir(self.dir), [])         # nothing written


if __name__ == "__main__":
    unittest.main()
