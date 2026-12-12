"""The weekly report (3.0.0, engine/weekly.py and ui/js/weekly.js): once a week, on the chosen day after 18:00, a few short
lines from the histories StellarHub already keeps, the health line and one tip; one notification that opens a small sheet.

Engine: when it is due (the day, 18:00, the ISO week, summer time, 3 days of catch-up, one report however long the PC was
off, never twice, not while away, in quiet hours, in full screen or gaming with Calm), the 5-day wait, the empty week, the
switch and its migration, how the lines are counted from fake histories (activity log, Scheduled Tasks' log), the tip
order, the notification (hidden: Windows with a click that opens the sheet; on screen: the page's toast) and Scheduled
Tasks' own weekly notification, now silent. Interface (Node, the DOM stand-in of test_ui_dialogs): the toast and its View,
the sheet's lines, health and tip, the Recently row, dismiss, "Don't send weekly reports" with Undo, the Settings row, the
palette action, Russian. Everything runs in a temp folder; nothing notifies for real."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone, tzinfo
from unittest import mock

from stellarhub import config, settings
from stellarhub.engine import autopilot, weekly
from stellarhub.platform import caps
from tests import windows_only

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UTC = timezone.utc
DAY = 86400


def at(y, m, d, h=0, mi=0, tz=UTC):
    """Epoch seconds of a wall-clock time in tz."""
    return datetime(y, m, d, h, mi).replace(tzinfo=tz).timestamp()


class EU(tzinfo):
    """Central European time without tzdata: +1, +2 from the last Sunday of March 01:00 UTC to the last Sunday of
    October 01:00 UTC."""

    @staticmethod
    def _bounds(y):
        def last_sunday(m):
            d = date(y, m, 31)
            return d - timedelta(days=(d.weekday() + 1) % 7)
        return (datetime.combine(last_sunday(3), datetime.min.time()) + timedelta(hours=1),
                datetime.combine(last_sunday(10), datetime.min.time()) + timedelta(hours=1))

    def _dst_utc(self, u):
        a, b = self._bounds(u.year)
        return a <= u < b

    def utcoffset(self, dt):
        if dt is None:
            return timedelta(hours=1)
        naive = dt.replace(tzinfo=None)
        a, b = self._bounds(naive.year)   # local wall time: summer from 02:00 (Mar) until 03:00 (Oct)
        return timedelta(hours=2) if a + timedelta(hours=1) <= naive < b + timedelta(hours=2) else timedelta(hours=1)

    def dst(self, dt):
        return self.utcoffset(dt) - timedelta(hours=1)

    def fromutc(self, dt):
        u = dt.replace(tzinfo=None)
        return (u + timedelta(hours=2 if self._dst_utc(u) else 1)).replace(tzinfo=self)

    def tzname(self, dt):
        return "CET"


class Slot(unittest.TestCase):
    """When a week's report is due: its day at 18:00 local time, its id the ISO week of that day."""

    def test_the_chosen_day_after_six_pm(self):
        sun = weekly.slot(at(2026, 11, 29, 18, 0), 6, UTC)            # Sunday 29 Nov 2026, 18:00
        self.assertEqual((sun["id"], sun["day"]), ("2026-W48", date(2026, 11, 29)))
        self.assertEqual(sun["due"], at(2026, 11, 29, 18))
        before = weekly.slot(at(2026, 11, 29, 17, 59), 6, UTC)        # a minute before: still last week
        self.assertEqual((before["id"], before["day"]), ("2026-W47", date(2026, 11, 22)))
        wed = weekly.slot(at(2026, 11, 29, 12), 2, UTC)               # Wednesday picked: last Wednesday's
        self.assertEqual((wed["day"], wed["id"]), (date(2026, 11, 25), "2026-W48"))
        mon = weekly.slot(at(2026, 11, 30, 19), 0, UTC)               # Monday 30 Nov opens week 49
        self.assertEqual(mon["id"], "2026-W49")

    def test_catch_up_three_days_then_the_week_is_skipped(self):
        sl = weekly.slot(at(2026, 12, 2, 23, 59), 6, UTC)            # Wednesday night: still Sunday's week
        self.assertEqual(sl["id"], "2026-W48")
        self.assertLess(at(2026, 12, 2, 23, 59), sl["until"])
        self.assertEqual(sl["until"], at(2026, 12, 3, 0, 0))         # Thursday 00:00: missed for good

    def test_iso_weeks_across_the_new_year(self):
        self.assertEqual(weekly.slot(at(2027, 1, 3, 20), 6, UTC)["id"], "2026-W53")
        self.assertEqual(weekly.slot(at(2026, 1, 4, 20), 6, UTC)["id"], "2026-W01")
        self.assertEqual(weekly.slot(at(2025, 12, 29, 20), 0, UTC)["id"], "2026-W01")   # a Monday in December

    def test_summer_time_changes_keep_18_00_local(self):
        tz = EU()
        spring = weekly.slot(at(2026, 3, 29, 18, 30, tz), 6, tz)      # clocks went forward that morning
        self.assertEqual(datetime.fromtimestamp(spring["due"], tz).strftime("%H:%M"), "18:00")
        self.assertEqual((spring["due"] - spring["start"]) / 3600, 167)
        autumn = weekly.slot(at(2026, 10, 25, 18, 30, tz), 6, tz)     # and back
        self.assertEqual(datetime.fromtimestamp(autumn["due"], tz).strftime("%H:%M"), "18:00")
        self.assertEqual((autumn["due"] - autumn["start"]) / 3600, 169)
        self.assertEqual(weekly.slot(at(2026, 10, 25, 17, 30, tz), 6, tz)["id"], "2026-W42")   # 17:30 CET: not yet

    def test_another_time_zone_is_its_own_local_evening(self):
        far = timezone(timedelta(hours=13))
        ts = at(2026, 11, 29, 18, 30, far)                            # Sunday 18:30 there is Sunday 05:30 UTC
        self.assertEqual(weekly.slot(ts, 6, far)["id"], "2026-W48")
        self.assertEqual(weekly.slot(ts, 6, UTC)["id"], "2026-W47")


class Base(unittest.TestCase):
    """A temp data folder, a fake settings file, no real PC state, hooks that only record."""

    S = {}

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sh_weekly_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.s = json.loads(json.dumps(self.S))
        self.tasks = {"runs": 0, "gb": 0.0, "upd": 0, "drv": 0, "bad": 0}
        self.headline = None
        self.alert = None
        self.shown = False
        self.calls = []
        pats = [mock.patch.object(weekly, "_data_dir", return_value=self.dir),
                mock.patch.object(weekly, "_handled", None),
                mock.patch.object(config, "ISOLATED", False),
                mock.patch.object(config, "is_admin", return_value=False),
                mock.patch.object(settings, "read", side_effect=lambda: self.s),
                mock.patch.object(autopilot, "week_counts", side_effect=lambda a, b: dict(self.tasks)),
                mock.patch.object(autopilot, "idle_seconds", return_value=5),
                mock.patch.object(autopilot, "fullscreen_state", return_value=0),
                mock.patch.object(autopilot, "_quiet_now", return_value=False),
                mock.patch.dict(weekly._hooks, clear=True)]
        from stellarhub.engine import health, profiles
        pats += [mock.patch.object(health, "headline", side_effect=lambda d=7: self.headline),
                 mock.patch.object(health, "alert", side_effect=lambda: self.alert),
                 mock.patch.object(health, "summary", return_value={"rows": []}),
                 mock.patch.object(profiles, "active", return_value="normal"),
                 mock.patch.object(profiles, "calm", return_value=False)]
        for p in pats:
            p.start()
            self.addCleanup(p.stop)
        weekly.attach(emit=lambda e, d: self.calls.append(("emit", e, d)),
                      notify=lambda text, title="StellarHub", on_click=None: self.calls.append(("notify", text, title, on_click)),
                      is_shown=lambda: self.shown, open_sheet=lambda kind: self.calls.append(("open_sheet", kind)))

    def state(self):
        with open(os.path.join(self.dir, "state.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def started(self, ts):
        """3.0.0 has been running since ts."""
        os.makedirs(self.dir, exist_ok=True)
        with open(os.path.join(self.dir, "state.json"), "w", encoding="utf-8") as fh:
            json.dump({"since": ts}, fh)

    def tick(self, ts):
        weekly._handled = None   # a new run of the app each time: only the state file remembers
        return weekly.tick(ts, UTC)

    def act(self, ts, **x):
        self.s.setdefault("activity", []).insert(0, {"t": "x", "at": int(ts * 1000), "x": x})


SUNDAY = at(2026, 11, 29, 19)      # Sunday 29 Nov 2026, 19:00 UTC: week 48 is due
MONTH_AGO = SUNDAY - 30 * DAY


class Due(Base):
    S = {"autopilotRoutines": [{"id": "r", "on": True, "acts": [{"k": "clean"}]}]}

    def setUp(self):
        super().setUp()
        self.tasks.update(runs=3, gb=1.5)

    def test_due_on_the_day_once(self):
        self.started(MONTH_AGO)
        self.assertIsNone(self.tick(at(2026, 11, 29, 17)))            # before 18:00 (last week's was missed long ago)
        rep = self.tick(SUNDAY)
        self.assertEqual((rep["id"], rep["from"], rep["to"]), ("2026-W48", "2026-11-23", "2026-11-29"))
        self.assertEqual(rep["lines"], [{"k": "freed", "v": 1.5}, {"k": "runs", "v": 3}])
        self.assertIsNone(self.tick(SUNDAY + 60))                    # never twice
        self.assertIsNone(self.tick(SUNDAY + 2 * DAY))
        self.assertEqual(len(self.state()["reports"]), 1)
        self.assertEqual([c[0] for c in self.calls], ["notify", "emit"])          # one notification, one event

    def test_the_chosen_day_comes_from_scheduled_tasks_picker(self):
        self.started(MONTH_AGO)
        self.s["autopilotNotify"] = {"weeklyDay": 2}                  # Wednesday
        rep = self.tick(at(2026, 11, 25, 18, 5))
        self.assertEqual((rep["id"], rep["to"]), ("2026-W48", "2026-11-25"))

    def test_first_report_waits_five_days(self):
        self.assertIsNone(self.tick(SUNDAY - 2 * DAY))               # first start of 3.0.0: Friday 19:00
        self.assertIsNone(self.tick(SUNDAY))                         # Sunday: only 2 days
        self.assertIsNone(self.tick(SUNDAY + 3 * DAY - 60))          # Wednesday 18:59: 5 days less a minute
        self.assertNotIn("reports", self.state())
        rep = self.tick(SUNDAY + 3 * DAY + 60)                       # 5 days, still in the catch-up days
        self.assertEqual(rep["id"], "2026-W48")

    def test_pc_off_for_weeks_brings_one_report(self):
        self.started(MONTH_AGO - 60 * DAY)
        with open(os.path.join(self.dir, "state.json"), "w", encoding="utf-8") as fh:
            json.dump({"since": MONTH_AGO - 60 * DAY, "last": "2026-W44", "lastEnd": at(2026, 11, 1, 18)}, fh)
        rep = self.tick(at(2026, 12, 1, 9))                           # back on Tuesday morning, a month later
        self.assertEqual(rep["id"], "2026-W48")
        for h in range(1, 48):                                        # and nothing more during the next two days
            self.assertIsNone(self.tick(at(2026, 12, 1, 9) + h * 3600))
        self.assertEqual(len(self.state()["reports"]), 1)
        self.assertEqual(self.state()["lastEnd"], at(2026, 11, 29, 18))

    def test_moving_the_day_later_in_the_same_week_still_reports(self):
        # Monday 30 Nov's report and Sunday 6 Dec's are both due in ISO week 49: the Sunday one was taken as already
        # made, and that week (report and data) was skipped
        self.started(MONTH_AGO)
        self.s["autopilotNotify"] = {"weeklyDay": 0}
        mon = self.tick(at(2026, 11, 30, 19))
        self.assertEqual(mon["id"], "2026-W49")
        self.s["autopilotNotify"] = {"weeklyDay": 6}
        self.act(at(2026, 12, 3, 12), k="rm", n=2)
        self.assertIsNone(weekly.tick(at(2026, 12, 5, 19), UTC))         # (Saturday: not due yet; same run)
        sun = weekly.tick(at(2026, 12, 6, 19), UTC)                       # the same run of the app
        self.assertIsNotNone(sun)
        self.assertNotEqual(sun["id"], mon["id"])
        self.assertEqual((sun["from"], sun["to"]), ("2026-11-30", "2026-12-06"))
        self.assertEqual([r["id"] for r in self.state()["reports"]], [sun["id"], mon["id"]])
        self.assertIsNone(self.tick(at(2026, 12, 6, 20)))                 # once
        self.assertEqual(self.tick(at(2026, 12, 13, 19))["id"], "2026-W50")

    def test_missed_beyond_the_catch_up_days_skips_that_week(self):
        self.started(MONTH_AGO)
        self.assertIsNone(self.tick(at(2026, 12, 3, 10)))             # Thursday: too late for week 48
        self.assertNotIn("reports", self.state())
        rep = self.tick(at(2026, 12, 6, 18, 30))
        self.assertEqual(rep["id"], "2026-W49")

    def test_not_while_away_in_quiet_hours_in_full_screen_or_gaming(self):
        self.started(MONTH_AGO)
        from stellarhub.engine import profiles
        for p in (mock.patch.object(autopilot, "idle_seconds", return_value=601),
                  mock.patch.object(autopilot, "_quiet_now", return_value=True),
                  mock.patch.object(autopilot, "fullscreen_state", return_value=3)):
            with p:
                self.assertIsNone(self.tick(SUNDAY))
        with mock.patch.object(profiles, "active", return_value="gaming"), mock.patch.object(profiles, "calm", return_value=True):
            self.assertIsNone(self.tick(SUNDAY))
        with mock.patch.object(profiles, "active", return_value="gaming"), mock.patch.object(profiles, "calm", return_value=False):
            self.assertIsNotNone(self.tick(SUNDAY))                  # gaming without Calm: it may speak
        self.assertEqual(len(self.state()["reports"]), 1)

    def test_any_profile_with_calm_on_waits(self):
        """Calm StellarHub is a switch of both profiles: Quiet with it on waits as Gaming does."""
        self.started(MONTH_AGO)
        from stellarhub.engine import profiles
        with mock.patch.object(profiles, "active", return_value="quiet"), mock.patch.object(profiles, "calm", return_value=True):
            self.assertIsNone(self.tick(SUNDAY))
        with mock.patch.object(profiles, "active", return_value="quiet"), mock.patch.object(profiles, "calm", return_value=False):
            self.assertIsNotNone(self.tick(SUNDAY))

    def test_quiet_hours_are_read_from_scheduled_tasks_settings(self):
        self.started(MONTH_AGO)
        self.s["autopilotNotify"] = {"quiet": True, "qFrom": "18:00", "qTo": "23:59"}
        with mock.patch.object(autopilot, "_quiet_now", wraps=lambda nt: bool(nt.get("quiet"))) as q:
            self.assertIsNone(self.tick(SUNDAY))
        self.assertEqual(q.call_args[0][0]["qFrom"], "18:00")

    def test_switch_off_or_isolated_copy_never_reports(self):
        self.started(MONTH_AGO)
        self.s["weeklyReport"] = False
        self.assertIsNone(self.tick(SUNDAY))
        self.s.pop("weeklyReport")
        self.s["autopilotNotify"] = {"weekly": False}                 # the migration: the old notification was off
        self.assertIsNone(self.tick(SUNDAY))
        self.s["weeklyReport"] = True                                 # a choice made since
        with mock.patch.object(config, "ISOLATED", True):
            self.assertIsNone(self.tick(SUNDAY))
        self.assertIsNotNone(self.tick(SUNDAY))
        self.assertTrue(weekly.enabled())

    def test_a_clock_moved_back_or_a_new_day_never_counts_twice(self):
        self.started(MONTH_AGO)
        self.act(at(2026, 11, 26, 10), k="rm", n=2)                    # Thursday
        first = self.tick(SUNDAY)
        self.assertIn({"k": "rm", "v": 2}, first["lines"])
        self.assertIsNone(self.tick(SUNDAY - 7 * DAY + 3600))        # clock set back a week: blocked
        self.s["autopilotNotify"] = {"weeklyDay": 0}                  # day changed to Monday
        self.tasks.update(runs=0, gb=0)
        self.act(at(2026, 11, 30, 9), k="fixed", n=1)                  # Monday morning
        rep = self.tick(at(2026, 11, 30, 18, 30))
        self.assertEqual(rep["lines"], [{"k": "fixed", "v": 1}])     # Thursday's removals were already told
        self.assertEqual(rep["id"], "2026-W49")

    def test_hidden_a_windows_notification_that_opens_the_sheet(self):
        self.started(MONTH_AGO)
        self.shown = False
        rep = self.tick(SUNDAY)
        n = [c for c in self.calls if c[0] == "notify"]
        self.assertEqual(len(n), 1)
        self.assertEqual(n[0][1:3], ("1.5 GB freed, 3 scheduled task runs.", "Your week with StellarHub"))
        n[0][3]()                                                     # the click
        self.assertIn(("open_sheet", "weekly"), self.calls)
        self.assertIn(("emit", "weekly", {"kind": "ready", "id": rep["id"], "toast": False}), self.calls)

    def test_on_screen_the_page_shows_the_toast(self):
        self.started(MONTH_AGO)
        self.shown = True
        rep = self.tick(SUNDAY)
        self.assertEqual([c[0] for c in self.calls], ["emit"])
        self.assertEqual(self.calls[0][1:], ("weekly", {"kind": "ready", "id": rep["id"], "toast": True}))

    def test_a_broken_state_file_starts_again(self):
        os.makedirs(self.dir, exist_ok=True)
        with open(os.path.join(self.dir, "state.json"), "w", encoding="utf-8") as fh:
            fh.write("{oops")
        self.assertIsNone(self.tick(SUNDAY))                         # the 5 days start now
        self.assertIsInstance(self.state()["since"], float)

    def test_keeps_the_last_eight(self):
        self.started(MONTH_AGO - 400 * DAY)
        for w in range(10):
            self.assertIsNotNone(self.tick(SUNDAY + w * 7 * DAY))
        ids = [r["id"] for r in self.state()["reports"]]
        self.assertEqual(len(ids), 8)
        self.assertEqual(ids[0], weekly.latest()["id"])
        y, w, _ = date(2027, 1, 31).isocalendar()
        self.assertEqual(ids[0], f"{y}-W{w:02d}")


class Empty(Base):
    S = {"autopilotRoutines": [{"id": "r", "acts": [{"k": "clean"}]}]}

    def test_an_empty_week_says_nothing(self):
        self.started(MONTH_AGO)
        self.assertIsNone(self.tick(SUNDAY))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.state()["last"], "2026-W48")         # decided: not built again every 10 s
        self.assertNotIn("reports", self.state())
        self.assertIsNone(weekly.latest())

    def test_standing_advice_alone_is_not_a_report(self):
        self.started(MONTH_AGO)
        self.s["autopilotRoutines"] = []                              # the "no routines" tip would apply
        self.headline = {"level": "ok", "text": "Health: steady."}    # and a steady health line
        self.assertIsNone(self.tick(SUNDAY))

    def test_warn_health_alone_is_a_report(self):
        self.started(MONTH_AGO)
        self.headline = {"level": "warn", "text": "Health: one thing to look at. C: is filling up."}
        rep = self.tick(SUNDAY)
        self.assertEqual((rep["lines"], rep["health"]["level"]), ([], "warn"))
        self.assertTrue(any(c[0] == "notify" and c[1] == "health: one thing to look at." for c in self.calls))

    def test_fresh_pending_updates_alone_are_a_report(self):
        self.started(MONTH_AGO)
        self.s["pending"] = {"apps": {"n": 4, "at": int((SUNDAY - DAY) * 1000)}}
        rep = self.tick(SUNDAY)
        self.assertEqual(rep["tip"], {"k": "updates", "v": 4})
        self.assertEqual([c[1] for c in self.calls if c[0] == "notify"], ["Weekly report ready"])


class Content(Base):
    S = {}

    def test_activity_counts_only_its_week_and_structured_entries(self):
        start, end = at(2026, 11, 22, 18), at(2026, 11, 29, 18)
        a = [{"t": "old line, no x", "at": int((start + 10) * 1000)},
             {"at": int((start - 1) * 1000), "x": {"k": "freed", "b": 9e9}},               # the week before
             {"at": int(end * 1000), "x": {"k": "freed", "b": 9e9}},                       # the next one
             {"at": int((start + 60) * 1000), "x": {"k": "freed", "b": 2 * 1024 ** 3}},
             {"at": int((start + 70) * 1000), "x": {"k": "upd", "n": 1}},
             {"at": int((start + 80) * 1000), "x": {"k": "upd", "n": 1}},
             {"at": int((start + 90) * 1000), "x": {"k": "drv", "n": 2}},
             {"at": int((start + 99) * 1000), "x": {"k": "rm", "n": "3"}},
             {"at": int((start + 99) * 1000), "x": {"k": "fixed", "n": -4}},             # nonsense: ignored
             {"at": "soon", "x": {"k": "rm", "n": 1}},
             {"at": int((start + 99) * 1000), "x": {"k": "report", "id": "2026-W47"}},   # the report's own row
             "a plain string from an old version"]
        self.assertEqual(weekly.activity_counts(a, start, end), {"b": 2 * 1024 ** 3, "upd": 2, "drv": 2, "rm": 3, "fixed": 0})
        self.assertEqual(weekly.activity_counts(None, start, end)["b"], 0)

    def test_lines_in_order_and_drivers_not_counted_as_apps(self):
        act = {"b": 3 * 1024 ** 3, "upd": 2, "drv": 1, "rm": 1, "fixed": 2}
        tasks = {"runs": 4, "gb": 1.25, "upd": 5, "drv": 2}
        self.assertEqual(weekly.lines_for(act, tasks), [
            {"k": "freed", "v": 4.2}, {"k": "upd", "v": {"apps": 5, "drv": 3}}, {"k": "rm", "v": 1},
            {"k": "fixed", "v": 2}, {"k": "runs", "v": 4}])
        none = {"b": 0, "upd": 0, "drv": 0, "rm": 0, "fixed": 0}
        self.assertEqual(weekly.lines_for(none, {"gb": .04}), [])                # 0.04 GB says nothing
        self.assertEqual(weekly.lines_for(none, {"gb": .06}), [{"k": "freed", "v": .1}])
        self.assertEqual(weekly.lines_for(none, {"upd": 1, "drv": 7}), [{"k": "upd", "v": {"apps": 0, "drv": 1}}])

    @mock.patch.object(caps, "OS", "windows")    # the tips open Optimizer and Scheduled Tasks: Windows' modules
    def test_tip_order_and_never_twice_in_a_row(self):
        now = SUNDAY
        s = {"pending": {"apps": {"n": 3, "at": int(now * 1000)}, "junk": {"n": 2.4, "at": int(now * 1000)}}, "autopilotRoutines": []}
        self.alert = {"id": "S1", "level": "warn", "chip": "C: filling up", "text": "At this pace, C: fills up in about 12 days."}
        self.assertEqual(weekly.pick_tip(s, now)["k"], "alert")
        self.assertEqual(weekly.pick_tip(s, now)["v"]["chip"], "C: filling up")
        self.assertEqual(weekly.pick_tip(s, now, "alert"), {"k": "updates", "v": 3})
        self.alert = {"id": "R1", "level": "info", "text": "x"}                   # info is no alert
        self.assertEqual(weekly.pick_tip(s, now, "updates"), {"k": "junk", "v": 2.4})
        s["pending"]["junk"]["n"] = 1.9                                           # under 2 GB
        self.assertEqual(weekly.pick_tip(s, now, "updates"), {"k": "routines"})
        s["pending"]["apps"]["at"] = int((now - 8 * DAY) * 1000)                  # stale
        self.assertEqual(weekly.pick_tip(s, now), {"k": "routines"})
        self.assertIsNone(weekly.pick_tip(s, now, "routines"))
        s["autopilotRoutines"] = [{"id": "r", "acts": [{"k": "clean"}]}]
        self.assertIsNone(weekly.pick_tip(s, now))

    def test_no_tip_opens_a_module_macos_and_linux_do_not_have(self):
        """4.0.0: "Set it up" opened Scheduled Tasks, "Clean up" and "Review startup apps" the Optimizer: none of them
        existed on macOS / Linux (caps.py), so those tips were never picked there. The updates tip stays (Program Updater);
        since 4.3.0 the Optimizer's Cleanup is there too, so "Clean up" comes next, and so is Scheduled Tasks ("Set it
        up" after that)."""
        now = SUNDAY
        from stellarhub.engine import health
        s = {"pending": {"apps": {"n": 3, "at": int(now * 1000)}, "junk": {"n": 9.5, "at": int(now * 1000)}}, "autopilotRoutines": []}
        for os_name in ("linux", "macos"):
            with mock.patch.object(caps, "OS", os_name), \
                    mock.patch.object(health, "summary", return_value={"rows": [{"id": "boot", "level": "warn"}]}):
                self.assertEqual(weekly.pick_tip(s, now), {"k": "updates", "v": 3}, os_name)
                self.assertEqual(weekly.pick_tip(s, now, "updates"), {"k": "junk", "v": 9.5}, os_name)
                has = weekly._has
                with mock.patch.object(weekly, "_has", lambda m, has=has: m != "optimizer" and has(m)):
                    self.assertEqual(weekly.pick_tip(s, now, "updates"), {"k": "routines"}, os_name)
                with mock.patch.object(weekly, "_has", lambda m, has=has: m not in ("optimizer", "autopilot") and has(m)):
                    self.assertIsNone(weekly.pick_tip(s, now, "updates"), os_name)
        with mock.patch.object(caps, "OS", "windows"):
            self.assertEqual(weekly.pick_tip(s, now, "updates"), {"k": "junk", "v": 9.5})

    @windows_only   # System Restore (caps health.restorePoints)
    def test_restore_point_and_slower_startup_tips(self):
        now = SUNDAY
        s = {"autopilotRoutines": [{"id": "r", "acts": [{"k": "clean"}]}]}
        self.assertIsNone(weekly.pick_tip(s, now))                                # normal mode: restore points unknown
        s["activity"] = [{"k": ["Restore point created"], "at": int((now - 40 * DAY) * 1000)}]
        self.assertEqual(weekly.pick_tip(s, now), {"k": "restore"})
        s["activity"][0]["at"] = int((now - 3 * DAY) * 1000)
        self.assertIsNone(weekly.pick_tip(s, now))
        from stellarhub.engine import health, wmi
        with mock.patch.object(config, "is_admin", return_value=True), \
                mock.patch.object(wmi, "query", return_value=[{"SequenceNumber": 1, "CreationTime": "20261001120000.000000+000"}]):
            self.assertEqual(weekly.pick_tip({"autopilotRoutines": s["autopilotRoutines"]}, now), {"k": "restore"})
        with mock.patch.object(config, "is_admin", return_value=True), mock.patch.object(wmi, "query", side_effect=wmi.WmiError("denied")):
            self.assertIsNone(weekly.pick_tip({"autopilotRoutines": s["autopilotRoutines"]}, now))
        with mock.patch.object(health, "summary", return_value={"rows": [{"id": "boot", "level": "info"}]}):
            self.assertEqual(weekly.pick_tip(s, now), {"k": "boot"})
            self.assertIsNone(weekly.pick_tip(s, now, "boot"))

    def test_a_failing_source_never_stops_the_report(self):
        from stellarhub.engine import health
        with mock.patch.object(health, "alert", side_effect=RuntimeError("boom")), \
                mock.patch.object(health, "headline", side_effect=RuntimeError("boom")):
            self.assertEqual(weekly.pick_tip({"pending": {"apps": {"n": 1, "at": int(SUNDAY * 1000)}}}, SUNDAY), {"k": "updates", "v": 1})
            self.assertIsNone(weekly._health_headline())

    def test_health_line_until_health_over_time_has_data(self):
        self.assertIsNone(weekly._health_headline())                              # WP2 not there yet: None
        self.headline = {"level": "ok", "text": "Health: steady."}
        self.assertEqual(weekly._health_headline(), {"level": "ok", "text": "Health: steady."})
        self.headline = {"level": "warn", "text": {"t": "Health: one thing to look at. {text}", "v": {"text": "x"}}}
        self.assertEqual(weekly._health_headline()["text"]["t"], "Health: one thing to look at. {text}")
        self.headline = {"level": "great", "text": "?"}
        self.assertIsNone(weekly._health_headline())
        self.headline = {"level": "bad", "text": 42}
        self.assertEqual(weekly._health_headline(), {"level": "bad", "text": None})

    def test_notification_text(self):
        rep = {"lines": [{"k": "freed", "v": 4.2}, {"k": "upd", "v": {"apps": 6, "drv": 1}}, {"k": "rm", "v": 1}],
               "health": {"level": "ok"}}
        self.assertEqual(weekly.note_text(rep), "4.2 GB freed, 6 apps updated, 1 driver updated, health steady.")   # 3 parts + health
        self.assertEqual(weekly.note_text({"lines": [{"k": "upd", "v": {"apps": 1, "drv": 0}}, {"k": "fixed", "v": 2}, {"k": "runs", "v": 1}]}),
                         "1 app updated, 2 problems fixed, 1 scheduled task run.")
        self.assertEqual(weekly.note_text({"lines": [], "health": {"level": "bad"}}), "health: one thing to look at.")
        with mock.patch.object(weekly, "language", return_value="ja"):
            self.assertEqual(weekly.note_text({"lines": [{"k": "rm", "v": 2}], "health": {"level": "ok"}}), "2 programs removed、health steady。")
        with mock.patch.object(weekly, "language", return_value="es"):
            self.assertTrue(weekly.note_text({"lines": [{"k": "freed", "v": 4.2}]}).startswith("4,2"))

    def test_the_ui_calls(self):
        self.assertIsNone(weekly.latest())
        self.assertFalse(weekly.dismiss("2026-W48"))
        self.assertIsNone(weekly.preview(SUNDAY, UTC))
        self.started(MONTH_AGO)
        self.act(SUNDAY - DAY, k="freed", b=5 * 1024 ** 3)
        rep = self.tick(SUNDAY)
        self.assertEqual(weekly.latest()["id"], rep["id"])
        self.assertFalse(weekly.latest()["seen"])
        self.assertTrue(weekly.dismiss(rep["id"]))
        self.assertTrue(weekly.latest()["seen"])
        self.assertFalse(weekly.dismiss("1999-W01"))
        json.dumps(weekly.latest())
        self.act(SUNDAY + DAY, k="rm", n=1)                                       # Monday: this week so far
        p = weekly.preview(SUNDAY + 2 * DAY, UTC)
        self.assertEqual((p["id"], p["lines"], p["from"], p["to"]), ("preview", [{"k": "rm", "v": 1}], "2026-11-29", "2026-12-01"))
        self.assertEqual(len(self.state()["reports"]), 1)                         # a preview is never stored


class ScheduledTasksCounts(unittest.TestCase):
    """autopilot.week_counts: what the routines did, for the report's last line (the real function, a fake log)."""

    def test_from_its_log(self):
        def entry(day, st="ok", gb=0.0, upd=0, rid="r1", drv=None):
            steps = [["ok", "Cleanup: 1 GB freed", {"t": "{name}: {result}", "v": {"name": {"t": "Cleanup"}, "result": {"t": "{gb} GB freed"}}}]]
            if drv is not None:
                steps.append(["ok", "x", {"t": "{name}: {result}", "v": {"name": {"t": "Install new drivers"},
                                                                       "result": {"t": "{n} of {total} drivers installed", "v": {"n": drv, "total": drv}}}}])
            return {"when": datetime(2026, 11, day, 10, tzinfo=UTC).isoformat(), "rid": rid, "st": st, "gb": gb, "upd": upd, "steps": steps}
        log = [entry(28, gb=1.2, upd=3, drv=1), entry(27, st="bad", gb=.3), entry(26, st="skip", gb=9), entry(25, rid="hidden", gb=5),
               entry(20, gb=7), {"when": "never"}, {"rid": "r1"}, {"when": None}]
        rs = [{"id": "r1"}, {"id": "hidden", "notify": {"weekly": False}}]       # "Include it in the weekly summary" off
        with mock.patch.object(autopilot, "log", return_value=log), mock.patch.object(autopilot, "_settings", return_value={"autopilotRoutines": rs}):
            c = autopilot.week_counts(at(2026, 11, 22, 18), at(2026, 11, 29, 18))
        self.assertEqual(c, {"runs": 2, "gb": 1.5, "upd": 3, "drv": 1, "bad": 1})

    def test_its_own_weekly_notification_is_silent(self):
        """The report replaces it: whatever the settings, Scheduled Tasks no longer sends "Scheduled tasks this week"."""
        log = [{"when": datetime.now().astimezone().isoformat(), "rid": "r1", "st": "ok", "gb": 3.0, "upd": 2, "steps": []}]
        sunday = datetime(2026, 11, 29, 19)
        for nt in ({"weekly": True, "weeklyDay": 6}, {}, {"weekly": False}):
            st = {}
            with mock.patch.object(autopilot, "log", return_value=log), mock.patch.object(autopilot, "_say_notify") as say:
                autopilot._weekly(st, nt, sunday)
            say.assert_not_called()
            self.assertNotIn("weekly", st)


def run_node(code):
    d = tempfile.mkdtemp()
    try:
        src = os.path.join(d, "t.js")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(DOM + SETUP + "(async () => {\n" + code + "\n})().catch(e => { console.log(String(e && e.stack || e)); process.exit(3); });")
        env = dict(os.environ, MINISHEET_JS=os.path.join(ROOT, "stellarhub", "ui", "js", "minisheet.js"),
                   WEEKLY_JS=os.path.join(ROOT, "stellarhub", "ui", "js", "weekly.js"),
                   WEEKLY_RU=os.path.join(ROOT, "stellarhub", "ui", "i18n", "ru", "weekly.json"))
        r = subprocess.run(["node", src], capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)
    finally:
        shutil.rmtree(d, True)
    if r.returncode != 0:
        raise AssertionError(r.stdout + r.stderr)
    return json.loads(r.stdout)


try:
    from tests.test_ui_dialogs import DOM
except Exception:  # noqa: BLE001
    DOM = ""

SETUP = r"""
SH.inApp = true;                                /* inside the app (core.js decides it): the engine answers */
const calls = [], toasts = [], went = [], acts = [], rows = [], listen = {}, clickCap = [];
const _docAdd = document.addEventListener;
document.addEventListener = (t, f, c) => { if (t === 'click') clickCap.push(f); else _docAdd(t, f, c); };
const REPORT = { id: '2026-W48', from: '2026-11-23', to: '2026-11-29', at: 1, seen: false,
  lines: [{ k: 'freed', v: 4.2 }, { k: 'upd', v: { apps: 6, drv: 1 } }, { k: 'rm', v: 1 }, { k: 'fixed', v: 3 }, { k: 'runs', v: 5 }],
  health: { level: 'ok', text: null }, tip: { k: 'junk', v: 2.6 } };
let latest = null;
let dict = null;
const tt = (s, v) => { const k = dict && dict[s] !== undefined ? dict[s] : s; return v ? k.replace(/\{(\w+)\}/g, (m, x) => x in v ? v[x] : m) : k; };
Object.assign(SH, { $, anim, EASE, ic, esc, assemble: noop, effInt: () => 'max', motion: () => 0, modal: { open: null },
  t: tt, tc: (c, s, v) => dict && dict[c + '|' + s] !== undefined ? tt(c + '|' + s, v) : tt(s, v),
  go: (m, o) => went.push([m, o || null]), fmt1: v => (+v).toFixed(1), fmtInt: v => String(v), i18n: { locale: 'en-US' },
  state: { settings: { activity: [] } },
  setSetting: (k, v) => { SH.state.settings[k] = v; calls.push(['set', k, v]); },
  logActivity: (text, o) => { rows.push([text, o]); SH.state.settings.activity = [{ t: text, ...o }, ...SH.state.settings.activity]; },
  toast: (text, o) => toasts.push([text, o || {}]),
  engine: async (mod, fn, ...a) => { calls.push([mod, fn, ...a]); return fn === 'latest' ? latest : fn === 'dismiss' ? true : null; },
  apiReady: Promise.resolve(null),
  on: (e, f) => { (listen[e] ||= []).push(f); }, emit: (e, d) => (listen[e] || []).forEach(f => f(d)),
  settingsRows: { add: (sec, r) => acts.push(['row', sec, r]) },
  settingsKit: { tog: (key, label, sub) => `<div class="set inline" data-row="${key}"><b>${label}</b><span>${sub}</span><button class="toggle" data-key="${key}"></button></div>` },
  actions: { add: list => acts.push(['pal', list]) }, booted: true });
SH.sound.claim = () => sounds.push('claim');
eval(require('fs').readFileSync(process.env.MINISHEET_JS, 'utf8'));
eval(require('fs').readFileSync(process.env.WEEKLY_JS, 'utf8'));
const box = $('.ms'), root = $('.ms-o');
const sheet = () => ({ on: root.classList.contains('on'), title: ($('#msTitle', box) || {}).textContent, sub: ($('.ms-sub', box) || {}).textContent,
  lines: $$('.wk-lines li', box).map(l => l.textContent), quiet: ($('.wk-quiet', box) || {}).textContent || null,
  health: ($('.wk-health', box) || {}).textContent || null, level: ($('.wk-health', box) || { dataset: {} }).dataset.level || null,
  tip: ($('.wk-tip p', box) || {}).textContent || null, tipBtn: ($('[data-wk-tip]', box) || {}).textContent || null,
  acts: $$('[data-ms-act]', box).map(b => b.textContent) });
const ready = async (toast = true) => { latest = JSON.parse(JSON.stringify(REPORT)); SH.emit('weekly', { kind: 'ready', id: latest.id, toast }); await tick(5); };
"""


@unittest.skipUnless(shutil.which("node") and DOM, "needs Node.js")
class Interface(unittest.TestCase):
    def test_toast_view_opens_the_sheet(self):
        out = run_node(r"""
          const before = acts.find(a => a[0] === 'pal')[1][0].when();
          await ready(true);
          const t0 = toasts.slice(), r0 = rows.slice();
          toasts[0][1].action.run(); await tick(5);
          const s = sheet();
          await ready(true);                                   /* the same report again: one row only */
          out({ before, after: acts.find(a => a[0] === 'pal')[1][0].when(), t0: t0.map(x => [x[0], x[1].action.label]), r0, s, rows: rows.length });
        """)
        self.assertFalse(out["before"])                        # no report yet: no palette action
        self.assertTrue(out["after"])
        self.assertEqual(out["t0"], [["Your week with StellarHub", "View"]])
        self.assertEqual(out["r0"][0][0], "Weekly report ready")
        self.assertEqual((out["r0"][0][1]["go"], out["r0"][0][1]["x"]), ("weekly", {"k": "report", "id": "2026-W48"}))
        s = out["s"]
        self.assertTrue(s["on"])
        self.assertEqual(s["title"], "Your week")
        self.assertIn("Nov", s["sub"])
        self.assertEqual(s["lines"], ["Freed 4.2 GB of space.", "Updated 6 apps and 1 driver.", "Removed 1 program.", "Fixed 3 problems.",
                                      "Scheduled tasks ran 5 times."])
        self.assertLessEqual(len(s["lines"]), 5)
        self.assertEqual((s["health"], s["level"]), ("Health: steady.", "ok"))
        self.assertEqual((s["tip"], s["tipBtn"]), ("About 2.6 GB can be cleaned.", "Clean up"))
        self.assertEqual(s["acts"], ["Don’t send weekly reports", "Close"])
        self.assertEqual(out["rows"], 1)

    def test_hidden_no_toast_but_the_row_and_the_notification_click(self):
        out = run_node(r"""
          await ready(false);
          const t0 = toasts.length, r0 = rows.length;
          SH.emit('opensheet', { kind: 'health' }); await tick(5);
          const other = root.classList.contains('on');
          SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          out({ t0, r0, other, s: sheet() });
        """)
        self.assertEqual((out["t0"], out["r0"]), (0, 1))
        self.assertFalse(out["other"])
        self.assertTrue(out["s"]["on"])

    def test_close_dismisses_once_and_the_recently_row_reopens(self):
        out = run_node(r"""
          await ready(false);
          SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          $('.ms-x', box).click(); await tick(5);
          const closed = sheet().on, d1 = calls.filter(c => c[1] === 'dismiss');
          /* Home > Recently: <button class="nx" data-go="weekly"> */
          document.body.innerHTML = '<div id="home"><button class="nx" data-go="weekly"><b>Weekly report ready</b></button></div>';
          let stopped = false;
          const b = $('.nx'); clickCap.forEach(f => f({ type: 'click', target: b, preventDefault: noop, stopPropagation: () => { stopped = true; } }));
          await tick(5);
          const again = sheet().on;
          $('[data-ms-act="1"]', box).click(); await tick(5);
          out({ closed, d1, again, stopped, d2: calls.filter(c => c[1] === 'dismiss').length });
        """)
        self.assertFalse(out["closed"])
        self.assertEqual(out["d1"], [["weekly", "dismiss", "2026-W48"]])
        self.assertTrue(out["again"] and out["stopped"])
        self.assertEqual(out["d2"], 1)                          # seen once is enough

    def test_dont_send_weekly_reports_with_undo(self):
        out = run_node(r"""
          await ready(false); SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          $('[data-ms-act="0"]', box).click(); await tick(5);
          const off = SH.state.settings.weeklyReport, t = toasts[toasts.length - 1];
          t[1].action.run();
          out({ off, text: t[0], label: t[1].action.label, sound: t[1].action.sound, on: SH.state.settings.weeklyReport, open: sheet().on });
        """)
        self.assertIs(out["off"], False)
        self.assertEqual(out["text"], "Weekly reports are off. You can turn them on again in Settings > General.")
        self.assertEqual((out["label"], out["sound"]), ("Undo", "undo"))
        self.assertIs(out["on"], True)
        self.assertFalse(out["open"])

    def test_the_tip_button_opens_its_place(self):
        out = run_node(r"""
          await ready(false); SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          $('[data-wk-tip]', box).click(); await tick(20);
          const a = { went: went.slice(), open: sheet().on, claim: sounds.includes('claim') };
          latest = { ...REPORT, id: '2026-W49', tip: { k: 'restore' } }; went.length = 0;
          SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          $('[data-wk-tip]', box).click(); await tick(20);
          const b = went.slice();
          latest = { ...REPORT, id: '2026-W50', tip: { k: 'alert', v: { id: 'S1', level: 'warn', text: 'At this pace, C: fills up in about 12 days.' } }, health: { level: 'warn', text: 'Health: one thing to look at. C: is filling up.' } };
          went.length = 0; const heard = []; SH.on('opensheet', d => heard.push(d.kind));
          SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          const s = sheet();
          $('[data-wk-tip]', box).click(); await tick(20);
          out({ a, b, s, c: went.slice(), heard });
        """)
        self.assertEqual(out["a"]["went"], [["optimizer", {"tab": "clean"}]])
        self.assertFalse(out["a"]["open"])
        self.assertTrue(out["a"]["claim"])                     # the view makes the sound
        self.assertEqual(out["b"], [["settings", {"section": "backups"}]])
        # the tip carries the alert's own words: the health line keeps to its first sentence (not said twice)
        self.assertEqual((out["s"]["health"], out["s"]["level"]), ("Health: one thing to look at.", "warn"))
        self.assertEqual(out["s"]["tip"], "At this pace, C: fills up in about 12 days.")
        self.assertIn("health", out["heard"])                  # asks Health over time for its sheet
        self.assertEqual(out["c"], [["monitor", {"tab": "health"}]])   # nobody answered: Live Monitor's health

    def test_the_health_line_is_health_headlines_whole_line(self):
        """health.headline(7) gives the whole line in .text; a steady week is re-said in the language of the moment."""
        out = run_node(r"""
          latest = { ...REPORT, health: { level: 'warn', text: 'Health: one thing to look at. C: is filling up.' }, tip: { k: 'junk', v: 2.6 } };
          SH.emit('opensheet', { kind: 'weekly' }); await tick(5); const a = sheet().health;
          SH.minisheet.close(); await tick(5);
          latest = { ...REPORT, id: '2026-W50', health: { level: 'ok', text: 'Salud: estable.' } };
          SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          out({ a, b: sheet().health });
        """)
        self.assertEqual(out["a"], "Health: one thing to look at. C: is filling up.")
        self.assertEqual(out["b"], "Health: steady.")

    def test_a_quiet_week_and_the_settings_row(self):
        out = run_node(r"""
          latest = { ...REPORT, lines: [], health: { level: 'warn', text: null }, tip: null };
          SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          const row = acts.find(a => a[0] === 'row');
          out({ s: sheet(), sec: row[1], html: row[2].html() });
        """)
        self.assertEqual(out["s"]["lines"], [])
        self.assertEqual(out["s"]["quiet"], "A quiet week: nothing needed your attention.")
        self.assertEqual(out["s"]["health"], "Health: one thing to look at.")
        self.assertIsNone(out["s"]["tip"])
        self.assertEqual(out["sec"], "general")
        self.assertIn('data-key="weeklyReport"', out["html"])
        self.assertIn("Weekly report", out["html"])

    def test_russian(self):
        out = run_node(r"""
          dict = JSON.parse(require('fs').readFileSync(process.env.WEEKLY_RU, 'utf8'));
          latest = { ...REPORT, lines: [{ k: 'upd', v: { apps: 6, drv: 1 } }, { k: 'upd', v: { apps: 3, drv: 0 } }, { k: 'runs', v: 1 }] };
          SH.emit('opensheet', { kind: 'weekly' }); await tick(5);
          out(sheet());
        """)
        self.assertEqual(out["title"], "Ваша неделя")
        self.assertEqual(out["lines"], ["Обновлено приложений: 6, драйверов: 1.", "Обновлено приложений: 3.", "Запланированные задачи запускались один раз."])
        self.assertEqual(out["acts"][0], "Не присылать еженедельные отчёты")


class Wiring(unittest.TestCase):
    """The places it plugs into (and nothing more): the logActivity field and cap, the call sites, the Scheduled Tasks row."""

    def read(self, *p):
        with open(os.path.join(ROOT, "stellarhub", "ui", *p), encoding="utf-8") as fh:
            return fh.read()

    def test_log_activity_keeps_x_and_60_entries(self):
        core = self.read("js", "core.js")
        self.assertIn("const list = (state.settings.activity || []).slice(0, 59);", core)
        self.assertIn("if (o.x && typeof o.x === 'object') e.x = { ...o.x };", core)

    def test_call_sites_say_what_they_count(self):
        for f, s in (("optimizer.js", "x: { k: 'freed', b: freed }"), ("optimizer.js", "x: { k: 'fixed', n: 1 }"),
                     ("optimizer.js", "x: { k: 'fixed', n: r.fixed || 0 }"), ("storage.js", "x: { k: 'freed', b: n.size }"),
                     ("storage.js", "x: { k: 'freed', b: freed }"), ("updater.js", "x: { k: 'upd', n: 1 }"),
                     ("drivers.js", "x: { k: 'drv', n: nOk }"), ("remover.js", "x: { k: 'rm', n: 1 }"), ("remover.js", "x: { k: 'rm', n: nDone }")):
            self.assertIn(s, self.read("js", "modules", f), f)
        self.assertEqual(self.read("js", "modules", "storage.js").count("x: { k: 'freed'"), 4)
        self.assertNotIn("x: { k:", self.read("js", "modules", "hangar.js"))       # installs are not maintenance

    def test_scheduled_tasks_row_is_the_report_switch(self):
        ap = self.read("js", "modules", "autopilot.js")
        self.assertNotIn("One notification with the whole week", ap)
        self.assertIn("togH('data-wr', SH.state.settings.weeklyReport !== false, tr('Weekly report'))", ap)
        self.assertIn("SH.setSetting('weeklyReport', on)", ap)
        self.assertIn("segH('weeklyDay'", ap)                                       # the day picker stays

    def test_css_uses_tokens_only(self):
        import re
        css = self.read("css", "weekly.css")
        self.assertIsNone(re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", css))


if __name__ == "__main__":
    unittest.main()
