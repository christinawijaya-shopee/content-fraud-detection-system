import csv
import tempfile
import unittest
from datetime import date
from pathlib import Path

from cfd import whitebox
from cfd.config import load_cycle_rules
from cfd.contract import DataError
from cfd.loaders import KAKJULI_FILES, load_input

RULES = load_cycle_rules(Path("config/cycle_rules.csv"))


def _write(d: Path, reward, sd):
    with open(d / KAKJULI_FILES[0], "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["grass_date", "user_id", "persona", "is_fraud_label",
                    "finish_circle_cnt_drama_task_1d", "drama_watch_duration_min_1d",
                    "drama_watch_reward_claimed_amt_1d"])
        w.writerows(reward)
    with open(d / KAKJULI_FILES[1], "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["grass_date", "user_id", "wt_min_1d", "vv_1d", "is_15s_sd_viewer_1d"])
        w.writerows(sd)


class KakJuliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        _write(self.d, [
            ("2026-11-15", "1", "Normal, typical", 0, 25, 25, 750),      # watched, normal
            ("2026-11-15", "2", "Fraud, full ghost", 1, 90, 90, 4860),   # no SD row
            ("2026-11-15", "3", "Fraud, token", 1, 80, 80, 4300),        # 0.5 min SD
            ("2026-11-15", "4", "Normal, light", 0, 3, 3, 90),           # under 5 min
        ], [("2026-11-15", "1", 50.0, 55, 1), ("2026-11-15", "3", 0.5, 1, 1),
            ("2026-11-15", "4", 4.0, 4, 1)])
        self.uds = {u.user_id: u for u in load_input(self.d, "kakjuli", RULES)}
        self.cases = {c.user_id: c for c in whitebox.evaluate_all(list(self.uds.values()), RULES)}

    def tearDown(self):
        self.tmp.cleanup()

    def test_scaling_to_our_cycles_and_cap(self):
        self.assertEqual(self.uds["1"].max_cycle, 2)       # 25 min unlocks cycles 1-2 (5, 20 min)
        self.assertEqual(self.uds["2"].max_cycle, 3)       # 90 min >= 65 but < 165
        self.assertEqual(self.uds["4"].max_cycle, 0)       # 3 min < 5
        self.assertEqual(self.uds["4"].coins_claimed, 0)
        for u in self.uds.values():                         # never above our limit
            _, by_cycle, by_duration, _ = whitebox.allowances(u, RULES)
            self.assertLessEqual(u.coins_claimed, min(by_cycle, by_duration))

    def test_missing_sd_row_is_zero(self):
        self.assertEqual(self.uds["2"].sd_watch_min, 0.0)

    def test_viewing_rules(self):
        self.assertNotIn("1", self.cases)                   # normal, watched
        self.assertIn("NO_REAL_VIEWING", self.cases["2"].rules_violated)
        self.assertNotIn("NO_REAL_VIEWING", self.cases["3"].rules_violated)
        self.assertIn("CYCLES_VS_VIEWING", self.cases["3"].rules_violated)
        self.assertNotIn("4", self.cases)                   # 3 claimed min, 4 viewed: fine

    def test_abnormal_coins_are_unwatched_share(self):
        c2, c3 = self.cases["2"], self.cases["3"]
        self.assertEqual(c2.abnormal_coins, c2.coins_claimed)        # nothing watched
        self.assertAlmostEqual(c3.abnormal_coins / c3.coins_claimed, 1 - 0.5 / 80, places=2)

    def test_labels_are_not_loaded(self):
        self.assertFalse(any("fraud" in f.lower() or "persona" in f.lower()
                             for f in type(self.uds["1"]).__slots__))

    def test_sampling_is_deterministic_and_consistent(self):
        a = load_input(self.d, "kakjuli", RULES, sample_pct=50)
        b = load_input(self.d, "kakjuli", RULES, sample_pct=50)
        self.assertEqual([u.user_id for u in a], [u.user_id for u in b])

    def test_needs_ruleset_and_valid_sample(self):
        with self.assertRaises(DataError):
            load_input(self.d, "kakjuli")
        with self.assertRaises(DataError):
            load_input(self.d, "kakjuli", RULES, sample_pct=0)


if __name__ == "__main__":
    unittest.main()
