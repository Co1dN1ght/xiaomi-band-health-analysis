"""Unit tests for the read-only Xiaomi archive extractor.

All fixtures are synthetic. Run from the skill root:
    python3 -B -m unittest discover -s tests -q
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import extract  # noqa: E402
from support import create, day_rows, epoch  # noqa: E402

SH = ZoneInfo("Asia/Shanghai")
UTC = ZoneInfo("UTC")


def archive(path: Path, tz: str = "Asia/Shanghai", height=None):
    import sqlite3
    uri = path.resolve().as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    try:
        return extract.archive(db, ZoneInfo(tz), height)
    finally:
        db.close()


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def db(self, rows=(), records=()):
        return create(self.dir / "sample.db", rows, records=records)

    def test_uses_dedup_not_raw_records(self):
        path = self.db(
            rows=[("fitness", "steps", epoch("2025-01-01T08:00:00", SH), {"steps": 500}, "watch")],
            records=[
                ("fitness", "steps", epoch("2025-01-01T08:00:00", SH), {"steps": 900}, "phone"),
                ("fitness", "steps", epoch("2025-01-01T08:00:00", SH), {"steps": 500}, "watch"),
            ],
        )
        data = archive(path)
        self.assertEqual(data["rows"]["records"]["fitness/steps"], 2)
        self.assertEqual(data["rows"]["dedup"]["fitness/steps"], 1)
        self.assertEqual(data["daily"]["2025-01-01"]["steps"], 500)

    def test_local_day_boundaries_and_utc_offset(self):
        ts_before = epoch("2025-01-01T23:59:00", SH)
        ts_after = epoch("2025-01-02T00:01:00", SH)
        path = self.db(rows=[
            ("fitness", "steps", ts_before, {"steps": 11}, "watch"),
            ("fitness", "steps", ts_after, {"steps": 22}, "watch"),
        ])
        data = archive(path)
        self.assertEqual(data["daily"]["2025-01-01"]["steps"], 11)
        self.assertEqual(data["daily"]["2025-01-02"]["steps"], 22)
        # 2025-01-01 23:59 Shanghai is 2025-01-01 15:59 UTC, same UTC date.
        self.assertEqual(data["coverage"]["fitness/steps"]["first"], "2025-01-01")

    def test_dst_day_is_not_assumed_to_be_86400_seconds(self):
        tz = ZoneInfo("America/New_York")
        try:
            start = epoch("2024-03-10T00:00:00", tz)
            end = epoch("2024-03-11T00:00:00", tz)
        except Exception:
            self.skipTest("tz database unavailable for America/New_York")
        self.assertEqual(end - start, 23 * 3600)
        path = self.db(rows=[
            ("fitness", "steps", start + 3600, {"steps": 5}, "watch"),
            ("fitness", "steps", end - 3600, {"steps": 7}, "watch"),
        ])
        data = archive(path, tz="America/New_York")
        # Both readings are on local March 10, including 23:00 after the
        # spring-forward transition; March 11 has no reading.
        self.assertEqual(data["daily"]["2024-03-10"]["steps"], 12)
        self.assertNotIn("2024-03-11", data["daily"])

    def test_sleep_cross_midnight_stages_and_efficiency(self):
        bed = epoch("2025-01-01T23:30:00", SH)
        wake = epoch("2025-01-02T07:00:00", SH)  # 450 min in bed
        items = [
            {"start_time": bed, "end_time": bed + 90 * 60, "state": 2},          # deep 90
            {"start_time": bed + 90 * 60, "end_time": bed + 90 * 60 + 240 * 60, "state": 3},
            {"start_time": bed + 330 * 60, "end_time": bed + 330 * 60 + 90 * 60, "state": 4},
            {"start_time": bed + 420 * 60, "end_time": wake, "state": 5},       # awake 30
        ]
        path = self.db(rows=[
            ("fitness", "sleep", wake,
             {"bedtime": bed, "device_wake_up_time": wake, "items": items,
              "avg_hr": 58, "avg_hrv": 64, "avg_spo2": 96, "min_spo2": 92,
              "avg_breath": 14}, "watch"),
        ])
        data = archive(path)
        night = data["nights"][0]
        self.assertEqual(night["date"], "2025-01-02")
        self.assertAlmostEqual(night["hours"], 7.0)
        self.assertAlmostEqual(night["awake_min"], 30.0)
        self.assertAlmostEqual(night["efficiency_pct"], 100 * 420 / 450)
        self.assertAlmostEqual(night["deep_pct"], 100 * 90 / 420)
        self.assertAlmostEqual(night["light_pct"], 100 * 240 / 420)
        self.assertAlmostEqual(night["rem_pct"], 100 * 90 / 420)
        self.assertFalse(night["bounds_from_items"])
        self.assertEqual(night["avg_hr"], 58)
        self.assertEqual(night["avg_hrv"], 64)
        self.assertAlmostEqual(data["summary"]["hours"]["mean"], 7.0)

    def test_sleep_exclusions_do_not_become_zero_hours(self):
        base = epoch("2025-01-01T23:00:00", SH)
        # dedup is keyed by (family,key,ts): separate timestamps keep each sample.
        path = self.db(rows=[
            ("fitness", "sleep", base, {"items": [], "is_uncomplete": False}, "w"),
            ("fitness", "sleep", base + 100, {"items": [{"start_time": base,
             "end_time": base + 3600, "state": 3}], "is_uncomplete": True}, "w"),
            ("fitness", "sleep", base + 200, {"items": [{"start_time": base,
             "end_time": base + 1800, "state": 3}]}, "w"),  # 30 min short
            ("fitness", "sleep", base + 300, {"items": [
                {"start_time": base, "end_time": base + 3600, "state": 3},
                {"start_time": base + 1800, "end_time": base + 5400, "state": 2}]}, "w"),  # overlap
            ("fitness", "sleep", base + 400, {"items": [
                {"start_time": base, "end_time": base + 3600, "state": 3},
                {"start_time": base + 3600, "end_time": base + 7200, "state": 9}]}, "w"),  # unknown
            ("fitness", "sleep", base + 500, {"items": [{"start_time": base,
             "end_time": base - 60, "state": 3}]}, "w"),  # inverted
        ])
        data = archive(path)
        self.assertEqual(data["nights"], [])
        self.assertIsNone(data["summary"]["hours"])
        skipped = data["excluded"]
        self.assertEqual(skipped.get("fitness/sleep:empty_or_incomplete"), 2)
        self.assertEqual(skipped.get("fitness/sleep:short_episode"), 1)
        self.assertEqual(skipped.get("fitness/sleep:overlap"), 1)
        self.assertEqual(skipped.get("fitness/sleep:bad_interval_or_state"), 2)

    def test_sleep_gap_marks_efficiency_unavailable_and_falls_back_bounds(self):
        start = epoch("2025-01-01T23:00:00", SH)
        items = [
            {"start_time": start, "end_time": start + 3600, "state": 3},
            {"start_time": start + 7200, "end_time": start + 10800, "state": 2},
        ]
        path = self.db(rows=[
            ("fitness", "sleep", start + 10800, {
                "bedtime": start - 100, "device_wake_up_time": start + 100,  # invalid bounds
                "items": items}, "w"),
        ])
        night = archive(path)["nights"][0]
        self.assertTrue(night["bounds_from_items"])
        self.assertAlmostEqual(night["gap_min"], 60.0)
        self.assertIsNone(night["efficiency_pct"])
        self.assertAlmostEqual(night["hours"], 2.0)

    def test_primary_sleep_and_additional_episode_are_counted(self):
        wake1 = epoch("2025-01-02T07:00:00", SH)
        sleep_day = epoch("2025-01-03T13:00:00", SH)
        day = epoch("2025-01-01T23:00:00", SH)
        rows = [
            ("fitness", "sleep", day, {"device_wake_up_time": day + 36000,
             "bedtime": day, "items": [{"start_time": day, "end_time": day + 3600, "state": 3}]}, "w"),
            ("fitness", "sleep", day + 3600, {"device_wake_up_time": day + 7200,
             "bedtime": day + 3600, "items": [{"start_time": day + 3600,
             "end_time": day + 7200, "state": 2}]}, "w"),
            # second valid night with same wake date as the first nap? use different date
            ("fitness", "sleep", sleep_day, {
                "bedtime": sleep_day - 3600, "device_wake_up_time": sleep_day + 7200,
                "items": [{"start_time": sleep_day - 3600, "end_time": sleep_day + 7200,
                           "state": 3}]}, "w"),
        ]
        data = archive(self.db(rows=rows))
        self.assertEqual(len(data["nights"]), 2)
        self.assertEqual(data["excluded"]["sleep:additional_episodes"], 1)

    def test_spo2_night_window_counts_and_days(self):
        d1 = epoch("2025-01-01T01:00:00", SH)
        path = self.db(rows=[
            ("fitness", "spo2", d1, {"spo2": 88}, "w"),
            ("fitness", "spo2", d1 + 60, {"spo2": 89}, "w"),
            ("fitness", "spo2", d1 + 120, {"spo2": 93}, "w"),
            ("fitness", "spo2", d1 + 5 * 3600 + 30 * 60, {"spo2": 95}, "w"),  # 06:30 included
            ("fitness", "spo2", d1 + 6 * 3600, {"spo2": 85}, "w"),             # 07:00 excluded
            ("fitness", "spo2", epoch("2025-01-02T02:00:00", SH), {"spo2": 97}, "w"),
            ("fitness", "spo2", epoch("2025-01-03T02:00:00", SH), {"spo2": 101}, "w"),  # invalid
        ])
        data = archive(path)
        o2 = data["night_spo2"]
        self.assertEqual(o2["n"], 5)
        self.assertEqual(o2["below_90"], 2)
        self.assertEqual(o2["below_94"], 3)
        self.assertEqual(o2["min"], 88)  # 85 is daytime, excluded
        self.assertEqual(data["night_spo2_days_below_90"], 1)

    def test_stand_hours_union_and_cross_day(self):
        d1 = epoch("2025-01-01T23:30:00", SH)
        d2 = epoch("2025-01-02T00:15:00", SH)
        path = self.db(rows=[
            ("fitness", "valid_stand", d1, {"start_time": d1, "end_time": d1 + 3600}, "w"),
            ("fitness", "valid_stand", d2, {"start_time": d2, "end_time": d2 + 1800}, "w"),
            ("fitness", "valid_stand", d2, {"start_time": d1, "end_time": d2 + 1800,
                                            "state": "dup"}, "w"),
            ("fitness", "valid_stand", d2 + 1, {"start_time": d2, "end_time": d2}, "w"),
            ("fitness", "valid_stand", d2 + 2, {"start_time": d2, "end_time": d2 + 90000}, "w"),
        ])
        data = archive(path)
        self.assertEqual(data["daily"]["2025-01-01"]["stand_hours"], 1)
        self.assertEqual(data["daily"]["2025-01-02"]["stand_hours"], 1)  # both intervals fall in hour 00
        self.assertEqual(data["excluded"]["fitness/valid_stand:window"], 2)

    def test_goal_utc_date_and_stand_conflict(self):
        ts = epoch("2025-01-02T08:00:00", SH)
        value = {
            "goal_items": [
                {"field": 1, "achieved_value": 7000, "target_value": 6000},
                {"field": 2, "achieved_value": 300, "target_value": 600},
                {"field": 4, "achieved_value": 0, "target_value": 30},
            ],
            "stand_goal": {"field": 3, "achieved_value": 0, "target_value": 12},
        }
        path = self.db(rows=[
            ("goal", "goal", ts, value, "w"),
            ("fitness", "valid_stand", ts, {"start_time": ts, "end_time": ts + 3600}, "w"),
        ])
        data = archive(path)
        goal = data["goals"][0]
        self.assertEqual(goal["utc_date"], "2025-01-02")
        self.assertTrue(goal["steps"]["met"])
        self.assertFalse(goal["calories"]["met"])
        self.assertEqual(goal["stand"]["actual"], 0)
        self.assertTrue(data["stand_conflict"])

    def test_weight_median_and_conditional_bmi(self):
        ts = epoch("2025-01-02T09:00:00", SH)
        rows = [
            ("fitness", "weight", ts, {"weight": 70.0}, "scale"),
            ("fitness", "weight", ts + 60, {"weight": 72.0}, "manual"),
            ("fitness", "weight", ts + 120, {"weight": 0}, "bad"),
            ("fitness", "weight", ts + 180, {"weight": "71"}, "bad"),
        ]
        path = self.db(rows=rows)
        no_height = archive(path)
        self.assertEqual(no_height["daily"]["2025-01-02"]["weight"], 71.0)
        self.assertEqual(no_height["daily"]["2025-01-02"]["weight_n"], 2)
        self.assertIsNone(no_height["summary"]["bmi"])
        with_height = archive(path, height=180)
        self.assertAlmostEqual(with_height["daily"]["2025-01-02"]["bmi"], 71 / 3.24)
        self.assertAlmostEqual(with_height["summary"]["bmi"]["mean"], 71 / 3.24)
        self.assertEqual(with_height["excluded"]["fitness/weight:value"], 2)

    def test_missing_tables_empty_archive_and_bad_json_are_explicit(self):
        empty_db = self.dir / "empty.db"
        import sqlite3
        con = sqlite3.connect(empty_db)
        con.execute("CREATE TABLE dedup(family TEXT, key TEXT, ts INTEGER, value TEXT)")
        con.commit()
        con.close()
        with self.assertRaisesRegex(ValueError, "dedup 为空"):
            archive(empty_db)

        no_dedup = self.dir / "nodup.db"
        con = sqlite3.connect(no_dedup)
        con.execute("CREATE TABLE records(family TEXT, key TEXT, ts INTEGER, value TEXT)")
        con.commit()
        con.close()
        with self.assertRaisesRegex(ValueError, "缺少 mihealth-api 的 dedup 表"):
            archive(no_dedup)

        bad = self.db(rows=[
            ("fitness", "steps", 100, "{not json", "w"),
            ("fitness", "steps", 200, {"steps": True}, "w"),
            ("fitness", "steps", 300, {"steps": float("nan")}, "w"),
            ("fitness", "steps", 400, {"steps": "123"}, "w"),
            ("fitness", "steps", 500, {"steps": 25}, "w"),
        ])
        data = archive(bad)
        self.assertEqual(data["daily"]["1970-01-01"]["steps"], 25)
        self.assertEqual(data["excluded"].get("fitness/steps:json"), 1)
        self.assertEqual(data["excluded"].get("fitness/steps:value"), 3)
        # Valid record timestamp 500 is still local 1970-01-01.

    def test_nonfinite_and_huge_numbers_are_rejected(self):
        ts = epoch("2025-01-02T08:00:00", SH)
        path = self.db(rows=[
            ("fitness", "steps", ts, {"steps": 10 ** 400}, "w"),
            ("fitness", "steps", ts + 1, {"steps": float("inf")}, "w"),
            ("fitness", "steps", ts + 2, {"steps": True}, "w"),
            ("fitness", "steps", ts + 3, {"steps": 7}, "w"),
        ])
        data = archive(path)
        self.assertEqual(data["daily"]["2025-01-02"]["steps"], 7)
        self.assertEqual(data["excluded"].get("fitness/steps:value"), 3)

    def test_small_sample_has_no_trend_and_constant_rhythm_stays_safe(self):
        rows = []
        for index, day in enumerate(["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04", "2025-01-05"]):
            rows += day_rows(day, SH, steps=1000 + index * 10)
        data = archive(self.db(rows=rows))
        self.assertNotIn("steps", data["trends"])
        self.assertEqual(data["summary"]["steps"]["n"], 5)
        self.assertNotIn("IS", data["hr_rhythm"])
        self.assertNotIn("cosinor", data["hr_rhythm"])

    def test_partial_day_is_not_in_rhythm_or_daily_aggregate(self):
        rows = []
        for day in ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04",
                    "2025-01-05", "2025-01-06", "2025-01-07"]:
            rows += day_rows(day, SH, steps=2000)
        # partial day: only two hourly heart-rate records
        ts = epoch("2025-01-08T01:00:00", SH)
        rows += [("fitness", "heart_rate", ts, {"bpm": 60}, "w"),
                 ("fitness", "heart_rate", ts + 3600, {"bpm": 61}, "w")]
        data = archive(self.db(rows=rows))
        self.assertEqual(data["hr_rhythm"]["continuous_days"], 7)
        self.assertIn("window", data["hr_rhythm"])
        self.assertEqual(data["hr_rhythm"]["window"], ["2025-01-01", "2025-01-07"])
        self.assertEqual(data["summary"]["steps"]["n"], 7)  # partial eighth day excluded
        self.assertEqual(data["daily"]["2025-01-08"]["hr_hours"], 2)
        self.assertFalse(data["daily"]["2025-01-08"]["coverage_proxy"])

    def test_sport_intensity_headset_spo2_hr_validation(self):
        ts = epoch("2025-01-02T08:00:00", SH)
        path = self.db(rows=[
            ("sport", "outdoor_running", ts, {"duration": 1500, "distance": 3000}, "w"),
            ("sport", "outdoor_running", ts + 1, {"duration": "bad"}, "w"),
            ("fitness", "intensity", ts, {}, "w"),
            ("fitness", "intensity", ts + 1, {}, "w"),
            ("fitness", "headset", ts, {"high": True}, "w"),
            ("fitness", "headset", ts + 1, {"high": False}, "w"),
            ("fitness", "headset", ts + 2, {"high": "yes"}, "w"),
            ("fitness", "heart_rate", ts, {"bpm": 72}, "w"),
            ("fitness", "heart_rate", ts + 1, {"bpm": 0}, "w"),
            ("fitness", "spo2", ts, {"spo2": 97}, "w"),
            ("fitness", "spo2", ts + 1, {"spo2": 101}, "w"),
        ])
        data = archive(path)
        self.assertEqual(data["sports"][0]["duration"], 1500)
        self.assertNotIn("duration", data["sports"][1])
        self.assertEqual(data["daily"]["2025-01-02"]["intensity_events"], 2)
        self.assertEqual(data["daily"]["2025-01-02"]["headset_high"], 1)
        self.assertEqual(data["daily"]["2025-01-02"]["headset_n"], 2)
        self.assertEqual(data["excluded"]["fitness/heart_rate:value"], 1)
        self.assertEqual(data["excluded"]["fitness/spo2:value"], 1)

    def test_cli_is_read_only_and_errors_are_nonzero(self):
        rows = day_rows("2025-01-01", SH)
        path = self.db(rows=rows)
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        mtime = path.stat().st_mtime_ns
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / "extract.py"),
             str(path), "--tz", "Asia/Shanghai"],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["timezone"], "Asia/Shanghai")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)
        self.assertEqual(path.stat().st_mtime_ns, mtime)

        bad = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / "extract.py"),
             str(path), "--tz", "Not/A_Zone"],
            capture_output=True, text=True, env=env, check=False,
        )
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("zone", (bad.stderr or "").lower())


if __name__ == "__main__":
    unittest.main()
