"""The usage cap: parsing, readings, helper-hours and the check."""
import json
import shutil
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from gatekeeper.overnight import usage
from gatekeeper.overnight.layout import OvernightError, RunPaths

FIX = Path(__file__).parent / "fixtures" / "overnight"
NOW = datetime(2026, 12, 5, 20, 0, 0, tzinfo=timezone.utc)


def put(run: RunPaths, n: int, fixture: str) -> None:
    helper = run.helper(n)
    helper.root.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIX / fixture, helper.stream)


def rec(n, program="claude", start="2026-12-05T18:00:00Z", end=None):
    return {"n": n, "program": program, "started_at": start, "ended_at": end}


def _event(info):
    return [("2026-12-06T05:30:00.000Z", {"type": "rate_limit_event", "rate_limit_info": info})]


class TopLevelStatusStaysOnItsWindow(unittest.TestCase):
    def test_a_five_hour_rejection_is_not_the_weeks(self):
        got = usage._readings_of(_event({
            "status": "rejected", "rateLimitType": "five_hour", "resetsAt": 1796538000,
            "unifiedWindows": {"five_hour": {"utilization": 1.0}, "seven_day": {"utilization": 0.6}}}))
        by = {r["window"]: r for r in got}
        self.assertEqual(len(got), 2)
        self.assertEqual((by["five_hour"]["status"], by["five_hour"]["percent"]), ("rejected", 100.0))
        self.assertEqual(by["five_hour"]["resets_at"], usage._iso(1796538000))
        self.assertEqual((by["seven_day"]["status"], by["seven_day"]["percent"]), ("", 60.0))
        self.assertIsNone(by["seven_day"]["resets_at"])

    def test_the_named_window_is_one_reading_when_both_say_rejected(self):
        got = usage._readings_of(_event({
            "status": "rejected", "rateLimitType": "five_hour",
            "unifiedWindows": {"five_hour": {"utilization": 1.0, "status": "rejected"},
                               "seven_day": {"utilization": 0.6, "status": "allowed"}}}))
        self.assertEqual([(r["window"], r["status"]) for r in got],
                         [("five_hour", "rejected"), ("seven_day", "allowed")])

    def test_a_rejection_with_no_window_for_its_name_is_one_reading(self):
        got = usage._readings_of(_event({"status": "rejected", "rateLimitType": "five_hour",
                                         "unifiedWindows": {"seven_day": {"utilization": 0.6}}}))
        self.assertEqual(sorted((r["window"], r["status"]) for r in got),
                         [("five_hour", "rejected"), ("seven_day", "")])

    def test_check_reads_a_five_hour_rejection_as_the_five_hour_limit(self):
        with TemporaryDirectory() as tmp:
            usage._SEEN.clear()
            run = RunPaths(Path(tmp))
            run.helper(1).root.mkdir(parents=True)
            info = {"status": "rejected", "rateLimitType": "five_hour",
                    "unifiedWindows": {"five_hour": {"utilization": 1.0}, "seven_day": {"utilization": 0.6}}}
            run.helper(1).stream.write_text("2026-12-06T05:30:00.000Z\t" + json.dumps(
                {"type": "rate_limit_event", "rate_limit_info": info}) + "\n")
            got = usage.check(run, {"cap": {"kind": "percent", "value": 80}}, [rec(1)], NOW)
        self.assertEqual(got["claude_limit"], "5-hour")
        self.assertIn("5-hour limit was reached", got["line"])
        self.assertNotIn("week limit", got["line"])
        self.assertFalse(got["over"])


class HelperHoursOfADeadRun(unittest.TestCase):
    def test_a_helper_with_no_end_counts_to_the_last_heartbeat_not_to_now(self):
        with TemporaryDirectory() as tmp:
            run = RunPaths(Path(tmp))
            run.helper(1).root.mkdir(parents=True)
            run.heartbeat.parent.mkdir(parents=True, exist_ok=True)
            run.heartbeat.write_text(json.dumps({"at": "2026-12-05T20:00:00Z", "mono": 1, "boot": None}) + "\n")
            now = datetime(2026, 12, 6, 5, 0, 0, tzinfo=timezone.utc)  # the beat stopped 9 hours ago
            records = [rec(1, start="2026-12-05T18:00:00Z")]
            self.assertAlmostEqual(usage.helper_hours(records, now, died=run), 2.0)
            self.assertAlmostEqual(usage.helper_hours(records, now), 11.0)  # a live run still counts to now

    def test_a_later_stream_line_moves_the_end_later(self):
        with TemporaryDirectory() as tmp:
            run = RunPaths(Path(tmp))
            run.helper(1).root.mkdir(parents=True)
            run.heartbeat.write_text(json.dumps({"at": "2026-12-05T20:00:00Z", "mono": 1, "boot": None}) + "\n")
            run.helper(1).stream.write_text("2026-12-05T21:30:00.000Z\t{}\n")
            now = datetime(2026, 12, 6, 5, 0, 0, tzinfo=timezone.utc)
            self.assertAlmostEqual(usage.helper_hours([rec(1)], now, died=run), 3.5)

    def test_a_record_with_an_unreadable_time_counts_nothing_and_never_crashes(self):
        records = [rec(1, start="yesterday"), rec(2, end="soon"), rec(3, start=5), rec(4, end="2026-12-05T19:00:00Z")]
        self.assertAlmostEqual(usage.helper_hours(records, NOW), 1.0)


class ParseCap(unittest.TestCase):
    def test_good(self):
        self.assertEqual(usage.parse_cap("80%"), {"kind": "percent", "value": 80})
        self.assertEqual(usage.parse_cap("6h"), {"kind": "hours", "value": 6})
        self.assertEqual(usage.parse_cap(" 6.5H "), {"kind": "hours", "value": 6.5})
        self.assertEqual(usage.parse_cap("6"), {"kind": "hours", "value": 6})
        self.assertEqual(usage.parse_cap(" 6.5 "), {"kind": "hours", "value": 6.5})
        self.assertEqual(usage.parse_cap("100%")["value"], 100)

    def test_refused(self):
        for bad in ["", "abc", "0", "-1", "0%", "0h", "101%", "-5h", "6 hours", "50%"]:
            with self.assertRaises(OvernightError, msg=bad) as caught:
                usage.parse_cap(bad)
            assert "helper-hours" in str(caught.exception), bad
            if "%" in str(caught.exception):
                assert str(caught.exception).index("helper-hours") < str(caught.exception).index("%"), bad

    def test_below_reported_percent(self):
        with self.assertRaises(OvernightError) as caught:
            usage.parse_cap("50%")
        self.assertIn("only past 75%", str(caught.exception))
        self.assertIn("helper-hours such as 6", str(caught.exception))
        self.assertEqual(usage.parse_cap("75%")["value"], 75)


class Readings(unittest.TestCase):
    def test_week_readings(self):
        got = usage.claude_readings(FIX / "claude-readings.txt")
        self.assertEqual([r["percent"] for r in got], [78.0, 94.0])
        self.assertEqual(got[0]["window"], "seven_day")
        self.assertEqual(got[0]["status"], "allowed_warning")
        self.assertEqual(got[0]["at"], "2026-12-05T18:04:12.250Z")
        self.assertTrue(got[0]["resets_at"].endswith("Z"))

    def test_rejected_event_and_result(self):
        got = usage.claude_readings(FIX / "claude-rejected.txt")
        self.assertEqual([r["window"] for r in got], ["five_hour", "seven_day"])
        self.assertEqual(got[1]["status"], "rejected")
        got = usage.claude_readings(FIX / "claude-limit-result.txt")
        self.assertEqual(got[0]["status"], "rejected")
        self.assertEqual(usage.claude_readings(FIX / "claude-clean.txt"), [])

    def test_missing_stream(self):
        self.assertEqual(usage.claude_readings(FIX / "nope.txt"), [])

    def test_codex_limit(self):
        self.assertTrue(usage.codex_limit_hit(FIX / "codex-limit.txt"))
        self.assertFalse(usage.codex_limit_hit(FIX / "codex-ok.txt"))
        self.assertFalse(usage.codex_limit_hit(FIX / "codex-refused.txt"))


# The real shape: a line from a real run's stream (five_hour only, no top-level utilization).
REAL_FIVE = ('{"type":"rate_limit_event","rate_limit_info":{"status":"allowed","resetsAt":1796538000,'
             '"rateLimitType":"five_hour","overageStatus":"rejected","overageDisabledReason":"org_level_disabled",'
             '"isUsingOverage":false,"unifiedWindows":{"five_hour":{"utilization":0.88,"resetsAt":1796538000,'
             '"status":"allowed"}}},"session_id":"s1"}')
# The same with a made-up week beside it.
WITH_WEEK = ('{"type":"rate_limit_event","rate_limit_info":{"status":"allowed","resetsAt":1796538000,'
             '"rateLimitType":"five_hour","unifiedWindows":{"five_hour":{"utilization":0.88,"resetsAt":1796538000,'
             '"status":"allowed"},"seven_day":{"utilization":0.91,"resetsAt":1796900000,"status":"allowed_warning"}}},'
             '"session_id":"s1"}')


def stamped(path: Path, *lines: str, at="2026-12-05T18:30:00.000Z") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{at}\t{line}\n" for line in lines), encoding="utf-8")
    return path


class NestedWindows(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = RunPaths(Path(self.tmp.name))

    def test_the_real_five_hour_line_gives_one_reading_with_its_percent(self):
        got = usage.claude_readings(stamped(Path(self.tmp.name) / "s.txt", REAL_FIVE))
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["window"], got[0]["percent"], got[0]["status"]), ("five_hour", 88.0, "allowed"))
        self.assertTrue(got[0]["resets_at"].endswith("Z"))

    def test_every_window_is_its_own_reading(self):
        got = usage.claude_readings(stamped(Path(self.tmp.name) / "s.txt", WITH_WEEK))
        self.assertEqual([(r["window"], r["percent"], r["status"]) for r in got],
                         [("five_hour", 88.0, "allowed"), ("seven_day", 91.0, "allowed_warning")])

    def test_a_top_level_rejected_status_is_still_a_hit_limit(self):
        line = ('{"type":"rate_limit_event","rate_limit_info":{"status":"rejected","resetsAt":1796538000,'
                '"rateLimitType":"five_hour","unifiedWindows":{"seven_day":{"utilization":0.5,"status":"allowed"}}}}')
        got = usage.claude_readings(stamped(Path(self.tmp.name) / "s.txt", line))
        self.assertIn(("five_hour", "rejected"), [(r["window"], r["status"]) for r in got])

    def test_the_percent_cap_compares_the_nested_week_and_five_hour_is_only_recorded(self):
        stamped(self.run.helper(1).stream, REAL_FIVE)
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 80}}, [rec(1)], NOW)
        self.assertFalse(got["over"])   # 88% of the 5-hour window is not the week
        self.assertIn("no reading from Claude yet", got["line"])
        self.assertIn(88.0, [r["value"] for r in map(json.loads, self.run.usage.read_text().splitlines())
                             if r.get("kind") == "five_hour"])
        self.run.helper(2).root.mkdir(parents=True, exist_ok=True)
        stamped(self.run.helper(2).stream, WITH_WEEK)
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 90}}, [rec(1), rec(2)], NOW)
        self.assertTrue(got["over"])
        self.assertEqual(got["line"], "Claude's week is at 91%, at or past the cap of 90%")

    def test_newest_readings_for_the_summary(self):
        stamped(self.run.helper(1).stream, REAL_FIVE, at="2026-12-05T18:30:00.000Z")
        stamped(self.run.helper(2).stream, WITH_WEEK, at="2026-12-05T18:40:00.000Z")
        got = usage.newest_readings(self.run, [rec(1), rec(2), rec(3, program="codex")])
        self.assertEqual((got["week"]["percent"], got["five_hour"]["at"]), (91.0, "2026-12-05T18:40:00.000Z"))
        self.assertEqual(usage.newest_readings(self.run, [rec(1)])["week"], None)


class Hours(unittest.TestCase):
    def test_sum(self):
        records = [rec(1, end="2026-12-05T19:30:00Z"), rec(2, start="2026-12-05T19:00:00Z"),
                   {"n": 3, "program": "claude"}]
        self.assertAlmostEqual(usage.helper_hours(records, NOW), 1.5 + 1.0)
        self.assertEqual(usage.helper_hours([], NOW), 0)


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = RunPaths(Path(self.tmp.name))

    def usage_rows(self):
        return [json.loads(x) for x in self.run.usage.read_text().splitlines()]

    def test_no_reading_yet(self):
        put(self.run, 1, "claude-clean.txt")
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 80}}, [rec(1)], NOW)
        self.assertFalse(got["over"])
        self.assertIsNone(got["reading"])
        self.assertIn("no reading from Claude yet", got["line"])
        self.assertIn("75%", got["line"])

    def test_at_the_cap(self):
        put(self.run, 1, "claude-readings.txt")
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 94}}, [rec(1)], NOW)
        self.assertTrue(got["over"])
        self.assertEqual(got["line"], "Claude's week is at 94%, at or past the cap of 94%")
        self.assertEqual(got["reading"]["percent"], 94.0)

    def test_under_the_cap_uses_newest(self):
        put(self.run, 1, "claude-readings.txt")
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 95}}, [rec(1)], NOW)
        self.assertFalse(got["over"])
        self.assertEqual(got["line"], "Claude's week is at 94%, under the cap of 95%")

    def test_newest_across_helpers_and_other_windows_ignored(self):
        put(self.run, 1, "claude-readings.txt")   # week 94 at 18:09
        put(self.run, 2, "claude-readings.txt")
        # a later helper reading of 80 replaces the newest
        stream = self.run.helper(2).stream
        stream.write_text('2026-12-05T18:50:00.000Z\t' + json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "allowed_warning", "resetsAt": 1796446800, "rateLimitType": "seven_day", "utilization": 0.8}}) + "\n")
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 90}}, [rec(1), rec(2)], NOW)
        self.assertFalse(got["over"])
        self.assertEqual(got["reading"]["percent"], 80.0)

    def test_five_hour_does_not_count(self):
        helper = self.run.helper(1)
        helper.root.mkdir(parents=True)
        helper.stream.write_text('2026-12-05T18:00:00.000Z\t' + json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "allowed_warning", "resetsAt": 1796446800, "rateLimitType": "five_hour", "utilization": 0.99}}) + "\n")
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 80}}, [rec(1)], NOW)
        self.assertFalse(got["over"])
        self.assertIsNone(got["reading"])

    def test_rejected(self):
        put(self.run, 1, "claude-rejected.txt")
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 99}}, [rec(1)], NOW)
        self.assertTrue(got["over"])  # the week reading is 100%, past the cap
        self.assertEqual(got["claude_limit"], "week")
        self.assertIn("Claude's week limit was reached", got["line"])

    def test_rejected_five_hour_reading_under_an_hours_cap(self):
        helper = self.run.helper(1)
        helper.root.mkdir(parents=True)
        helper.stream.write_text('2026-12-05T18:00:00.000Z\t' + json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": "rejected", "resetsAt": 1796446800, "rateLimitType": "five_hour", "utilization": 1.0}}) + "\n")
        got = usage.check(self.run, {"cap": {"kind": "hours", "value": 6}}, [rec(1)], NOW)
        self.assertFalse(got["over"])
        self.assertEqual(got["claude_limit"], "5-hour")
        self.assertIn("Claude's 5-hour limit was reached", got["line"])

    def test_only_new_lines_are_read(self):
        put(self.run, 1, "claude-readings.txt")
        settings = {"cap": {"kind": "percent", "value": 99}}
        usage.check(self.run, settings, [rec(1)], NOW)
        state = usage._SEEN[str(self.run.helper(1).stream)]
        before = state["offset"]
        self.assertEqual(before, self.run.helper(1).stream.stat().st_size)
        with open(self.run.helper(1).stream, "a") as handle:  # a half line is left until it is whole
            handle.write('2026-12-05T19:00:00.000Z\t{"type": "rate_li')
        usage.check(self.run, settings, [rec(1)], NOW)
        self.assertEqual(state["offset"], before)

    def test_hours_cap(self):
        records = [rec(1, end="2026-12-05T20:00:00Z", start="2026-12-05T15:00:00Z"),
                   rec(2, program="codex", start="2026-12-05T19:00:00Z")]
        got = usage.check(self.run, {"cap": {"kind": "hours", "value": 6}}, records, NOW)
        self.assertTrue(got["over"])
        self.assertEqual(got["line"], "6.0 helper-hours of 6, at or past the cap")
        got = usage.check(self.run, {"cap": {"kind": "hours", "value": 8}}, records, NOW)
        self.assertFalse(got["over"])
        self.assertEqual(got["line"], "6.0 helper-hours of 8")

    def test_codex_limit_does_not_stop_claude(self):
        put(self.run, 1, "claude-readings.txt")
        put(self.run, 2, "codex-limit.txt")
        got = usage.check(self.run, {"cap": {"kind": "percent", "value": 99}},
                          [rec(1), rec(2, program="codex")], NOW)
        self.assertTrue(got["codex_limit"])
        self.assertFalse(got["over"])
        self.assertIn("Codex has reached its usage limit", got["line"])
        self.assertTrue(any(r["source"] == "codex" for r in self.usage_rows()))

    def test_no_codex_limit_key_false(self):
        put(self.run, 1, "claude-clean.txt")
        self.assertFalse(usage.check(self.run, {"cap": {"kind": "percent", "value": 80}}, [rec(1)], NOW)["codex_limit"])

    def test_readings_appended_once(self):
        put(self.run, 1, "claude-readings.txt")
        settings = {"cap": {"kind": "percent", "value": 99}}
        usage.check(self.run, settings, [rec(1)], NOW)
        first = self.usage_rows()
        usage.check(self.run, settings, [rec(1)], NOW)
        self.assertEqual(self.usage_rows(), first)
        claude = [r for r in first if r["source"] == "claude"]
        self.assertEqual([r["value"] for r in claude], [78.0, 94.0])
        self.assertEqual(set(claude[0]), {"at", "source", "kind", "value", "n"})
        self.assertEqual(claude[0]["kind"], "seven_day")
        self.assertEqual(claude[0]["n"], 1)
        # a later reading is added, the old ones are not repeated
        with open(self.run.helper(1).stream, "a") as handle:
            handle.write('2026-12-05T19:00:00.000Z\t' + json.dumps({"type": "rate_limit_event", "rate_limit_info": {
                "status": "allowed_warning", "resetsAt": 1796446800, "rateLimitType": "seven_day", "utilization": 0.96}}) + "\n")
        usage.check(self.run, settings, [rec(1)], NOW)
        self.assertEqual(len([r for r in self.usage_rows() if r["source"] == "claude"]), 3)


class DiedEndOfAHelperThatEndedOnItsOwn(unittest.TestCase):
    def test_a_helper_that_ended_before_the_runner_died_ends_at_its_own_exit_note(self):
        with TemporaryDirectory() as tmp:
            run = RunPaths(Path(tmp) / "run")
            paths = run.helper(1)
            paths.root.mkdir(parents=True)
            paths.exit.write_text(json.dumps({"code": 0, "at": "2026-12-09T03:00:00Z"}))
            paths.stream.write_text('2026-12-09T03:00:05.000Z\t{"type": "result"}\n')
            run.heartbeat.write_text(json.dumps({"at": "2026-12-09T03:30:00Z", "mono": 1.0, "boot": 1}) + "\n")
            now = datetime(2026, 12, 9, 8, tzinfo=timezone.utc)
            got = usage.died_end(run, {"n": 1, "started_at": "2026-12-09T02:00:00Z"}, now)
            self.assertEqual(got, datetime(2026, 12, 9, 3, 0, tzinfo=timezone.utc))

    def test_without_an_exit_note_it_is_the_later_of_the_last_heartbeat_and_its_last_output(self):
        with TemporaryDirectory() as tmp:
            run = RunPaths(Path(tmp) / "run")
            paths = run.helper(1)
            paths.root.mkdir(parents=True)
            paths.stream.write_text('2026-12-09T03:00:05.000Z\t{"type": "result"}\n')
            run.heartbeat.write_text(json.dumps({"at": "2026-12-09T03:30:00Z", "mono": 1.0, "boot": 1}) + "\n")
            now = datetime(2026, 12, 9, 8, tzinfo=timezone.utc)
            got = usage.died_end(run, {"n": 1, "started_at": "2026-12-09T02:00:00Z"}, now)
            self.assertEqual(got, datetime(2026, 12, 9, 3, 30, tzinfo=timezone.utc))


class TheLiveHoursCheck(unittest.TestCase):
    def helper(self, run, exit_note=True):
        paths = run.helper(1)
        paths.root.mkdir(parents=True)
        record = {"n": 1, "program": "claude", "pid": 999999, "part": {"id": "p1"},
                  "started_at": "2026-12-05T19:20:00Z"}
        if exit_note:
            paths.exit.write_text(json.dumps({"code": 0, "at": "2026-12-05T19:25:00Z"}))
        return record

    def test_a_helper_that_already_exited_counts_only_up_to_its_exit_note(self):
        with TemporaryDirectory() as tmp:
            run = RunPaths(Path(tmp) / "run")
            record = self.helper(run)  # 40 minutes before NOW, exited 35 minutes before it: 5 real minutes
            out = usage.check(run, {"cap": {"kind": "hours", "value": 0.5}}, [record], NOW, write=False)
            self.assertFalse(out["over"], out["line"])
            self.assertEqual(out["reading"]["value"], 0.08)
            self.assertIn("0.1 helper-hours", out["line"])

    def test_a_helper_without_an_exit_note_still_counts_to_now(self):
        with TemporaryDirectory() as tmp:
            run = RunPaths(Path(tmp) / "run")
            record = self.helper(run, exit_note=False)
            out = usage.check(run, {"cap": {"kind": "hours", "value": 0.5}}, [record], NOW, write=False)
            self.assertTrue(out["over"], out["line"])

    def test_usage_jsonl_is_read_once_per_call_that_writes_and_not_at_all_otherwise(self):
        with TemporaryDirectory() as tmp:
            run = RunPaths(Path(tmp) / "run")
            record = self.helper(run)
            reads = []
            real = usage._read_lines
            usage._read_lines = lambda path: (reads.append(Path(path).name), real(path))[1]
            try:
                usage.check(run, {"cap": {"kind": "hours", "value": 6}}, [record], NOW)
                self.assertEqual(reads.count("usage.jsonl"), 1)
                usage.check(run, {"cap": {"kind": "hours", "value": 6}}, [record], NOW)  # same value: no new row
                self.assertEqual(reads.count("usage.jsonl"), 2)
                usage.check(run, {"cap": {"kind": "hours", "value": 6}}, [record], NOW, write=False)
                self.assertEqual(reads.count("usage.jsonl"), 2)
            finally:
                usage._read_lines = real
            rows = [json.loads(x) for x in run.usage.read_text().splitlines()]
            self.assertEqual([(r["source"], r["value"]) for r in rows], [("hours", 0.08)])


if __name__ == "__main__":
    unittest.main()
