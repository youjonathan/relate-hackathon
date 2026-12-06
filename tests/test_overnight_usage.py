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


if __name__ == "__main__":
    unittest.main()
