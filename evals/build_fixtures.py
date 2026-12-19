"""Build small synthetic archives for skill evaluation.

Run from the skill root: python3 -B evals/build_fixtures.py
The generated databases contain no real health data and are gitignored.
"""
from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from support import create, day_rows, epoch  # noqa: E402

SH = ZoneInfo("Asia/Shanghai")
OUT = ROOT / "evals" / "files"


def sleep_fixture():
    rows = []
    wake_dates = [f"2025-05-{day:02d}" for day in range(3, 11)]
    for index, wake_date in enumerate(wake_dates):
        wake = epoch(f"{wake_date}T07:00:00", SH)
        # Bed at 23:00 on the previous local date.
        bed = epoch(f"{wake_date}T07:00:00", SH) - 8 * 3600
        items = [
            {"start_time": bed, "end_time": bed + 90 * 60, "state": 2},          # deep 90 min
            {"start_time": bed + 90 * 60, "end_time": bed + 360 * 60, "state": 3},  # light 270 min
            {"start_time": bed + 360 * 60, "end_time": bed + 420 * 60, "state": 4}, # REM 60 min
            {"start_time": bed + 420 * 60, "end_time": wake, "state": 5},            # awake 60 min
        ]
        rows.append(("fitness", "sleep", wake, {
            "bedtime": bed, "device_wake_up_time": wake, "items": items,
            "avg_hr": 62, "avg_hrv": 55, "avg_spo2": 96, "min_spo2": 92,
            "avg_breath": 14, "is_uncomplete": False,
        }, "watch"))
        # Three measuring points per night; only the final night has two low points.
        for minute, value in ((0, 96), (5, 96), (10, 96)):
            if index == len(wake_dates) - 1:
                value = [84, 88, 96][minute // 5]
            rows.append(("fitness", "spo2",
                         epoch(f"{wake_date}T02:00:00", SH) + minute * 60,
                         {"spo2": value}, "watch"))
    # Two malformed/incomplete sleep records must not become zero-hour nights.
    rows.append(("fitness", "sleep", epoch("2025-05-11T07:00:00", SH),
                 {"items": [], "is_uncomplete": False}, "watch"))
    rows.append(("fitness", "sleep", epoch("2025-05-12T07:00:00", SH),
                 {"items": [{"start_time": epoch("2025-05-11T23:00:00", SH),
                              "end_time": epoch("2025-05-12T07:00:00", SH),
                              "state": 3}], "is_uncomplete": True}, "watch"))
    return create(OUT / "sleep_spo2.db", rows)


def activity_fixture():
    rows = []
    records = []
    full_dates = [f"2025-05-{day:02d}" for day in range(2, 16)]
    values = [3000, 5000, 6000, 7500, 8000, 9000, 10000, 4000,
              4500, 5500, 7000, 8500, 9500, 6500]
    for day, steps in zip(full_dates, values):
        rows += day_rows(day, SH, steps=steps, calories=round(steps * 0.11))
        base = epoch(f"{day}T08:00:00", SH)
        # Phone and watch both uploaded this day; extractor must use dedup only.
        records += [("fitness", "steps", base, {"steps": steps + 500}, "phone"),
                    ("fitness", "calories", base, {"calories": steps * 0.11 + 40}, "phone")]
        rows.append(("fitness", "valid_stand", base,
                     {"start_time": base, "end_time": base + 8 * 3600}, "watch"))
        rows.append(("goal", "goal", base, {
            "goal_items": [
                {"field": 1, "achieved_value": steps, "target_value": 6000},
                {"field": 2, "achieved_value": round(steps * 0.11), "target_value": 600},
                {"field": 4, "achieved_value": 15, "target_value": 30},
            ],
            "stand_goal": {"field": 3, "achieved_value": 0, "target_value": 12},
        }, "watch"))
    # Partial endpoints have only two hourly heart-rate readings. Their steps
    # remain in daily but must not enter complete-day summaries or trends.
    for day in ("2025-05-01", "2025-05-16"):
        base = epoch(f"{day}T01:00:00", SH)
        rows += [("fitness", "heart_rate", base, {"bpm": 60}, "watch"),
                 ("fitness", "heart_rate", base + 3600, {"bpm": 62}, "watch"),
                 ("fitness", "steps", base + 8 * 3600, {"steps": 500}, "watch")]
    return create(OUT / "activity.db", rows, records=records)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for path in (sleep_fixture(), activity_fixture()):
        print(path)


if __name__ == "__main__":
    main()
