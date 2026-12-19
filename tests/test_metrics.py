"""Unit tests for statistics on independent reporting units."""
from __future__ import annotations

import sys
import unittest
from math import isclose
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import metrics  # noqa: E402


class TrendTests(unittest.TestCase):
    def test_increasing_series_has_positive_s_and_small_p(self):
        result = metrics.trend(list(range(1, 21)))
        self.assertEqual(result["n"], 20)
        self.assertEqual(result["S"], 190)
        self.assertLess(result["p_approx"], 1e-4)
        self.assertGreater(result["d_late_minus_early"], 1.0)
        self.assertIn("mean_ci95_iid", result)

    def test_decreasing_series_flips_sign(self):
        result = metrics.trend(list(range(20, 0, -1)))
        self.assertEqual(result["S"], -190)
        self.assertLess(result["d_late_minus_early"], -1.0)

    def test_ties_are_handled_without_crashing(self):
        result = metrics.trend([5] * 20)
        self.assertEqual(result["S"], 0)
        self.assertIsNone(result["p_approx"])  # no variance, no fabricated p
        self.assertNotIn("d_late_minus_early", result)

    def test_small_series_has_no_effect_size_or_bootstrap(self):
        result = metrics.trend([1, 2, 3])
        self.assertEqual(result["n"], 3)
        self.assertNotIn("d_late_minus_early", result)
        self.assertNotIn("mean_ci95_iid", result)

    def test_bootstrap_is_seeded(self):
        a = metrics.trend(list(range(1, 15)))
        b = metrics.trend(list(range(1, 15)))
        self.assertEqual(a["mean_ci95_iid"], b["mean_ci95_iid"])


class RhythmTests(unittest.TestCase):
    def test_sinusoid_recovers_amplitude_and_phase(self):
        hours = {}
        for day in range(7):
            date = f"2025-01-{day + 1:02d}"
            for hour in range(24):
                # Hourly bins are centred at h + 0.5 by definition; peak 15:00.
                value = 70 + 12 * __import__("math").sin(2 * __import__("math").pi * ((hour + 0.5) - 9) / 24)
                hours[(date, hour)] = value
        result = metrics.rhythm(hours)
        self.assertEqual(result["continuous_days"], 7)
        self.assertTrue(isclose(result["cosinor"]["mesor"], 70, rel_tol=1e-6))
        self.assertTrue(isclose(result["cosinor"]["amplitude"], 12, rel_tol=1e-6))
        self.assertTrue(isclose(result["cosinor"]["peak_hour"], 15, abs_tol=1e-6))
        self.assertGreater(result["cosinor"]["r2"], 0.99)
        self.assertGreater(result["IS"], 0.9)
        self.assertLess(result["IV"], 0.1)
        # Day [10,17) and night [2,6) are not symmetric around the 24 h cycle.
        self.assertAlmostEqual(result["ratio"], result["day"]["mean"] / result["night"]["mean"])

    def test_missing_hour_breaks_continuous_window(self):
        hours = {}
        for day in range(1, 11):
            date = f"2025-01-{day:02d}"
            for hour in range(24):
                hours[(date, hour)] = 60 + hour
        del hours[("2025-01-05", 12)]
        result = metrics.rhythm(hours)
        self.assertEqual(result["continuous_days"], 5)  # longest run after the gap
        self.assertNotIn("IS", result)

    def test_constant_profile_has_no_cosinor(self):
        hours = {(f"2025-01-{d:02d}", h): 60 for d in range(1, 8) for h in range(24)}
        result = metrics.rhythm(hours)
        self.assertNotIn("cosinor", result)
        self.assertEqual(result["continuous_days"], 7)

    def test_day_night_ratio_uses_equal_hours(self):
        hours = {}
        for day in range(1, 8):
            date = f"2025-01-{day:02d}"
            for hour in range(24):
                hours[(date, hour)] = 90 if 10 <= hour < 17 else 60 if 2 <= hour < 6 else 70
        result = metrics.rhythm(hours)
        self.assertAlmostEqual(result["day"]["mean"], 90)
        self.assertAlmostEqual(result["night"]["mean"], 60)
        self.assertAlmostEqual(result["ratio"], 1.5)


class DescribeAndPairTests(unittest.TestCase):
    def test_empty_and_single_sample(self):
        self.assertIsNone(metrics.describe([]))
        one = metrics.describe([42])
        self.assertEqual(one["n"], 1)
        self.assertEqual(one["mean"], 42)
        self.assertNotIn("sd", one)

    def test_paired_requires_ten_matching_and_nonconstant(self):
        a = {f"d{i}": i for i in range(9)}
        b = {f"d{i}": i * 2 for i in range(9)}
        self.assertEqual(metrics.paired(a, b), {"n": 9, "r": None})
        a["d9"], b["d9"] = 9, 18
        result = metrics.paired(a, b)
        self.assertEqual(result["n"], 10)
        self.assertAlmostEqual(result["r"], 1.0)
        self.assertEqual(metrics.paired({"a": 1, "b": 2}, {"a": 1, "b": 2}), {"n": 2, "r": None})


if __name__ == "__main__":
    unittest.main()
