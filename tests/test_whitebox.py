import tempfile
import unittest
from datetime import date
from pathlib import Path

from cfd import whitebox
from cfd.config import ConfigError, CycleRule, CycleRuleSet, load_cycle_rules
from cfd.contract import UserDay
from cfd.report import summarize

D = date(2026, 12, 8)
ROOT = Path(__file__).resolve().parent.parent


def rules(extra=()):
    base = [
        CycleRule("ALL", 1, 5, 400, date(2026, 1, 1), None),
        CycleRule("ALL", 2, 20, 50000, date(2026, 1, 1), None),
        CycleRule("ALL", 3, 65, 75000, date(2026, 1, 1), None),
        CycleRule("ALL", 4, 165, 100000, date(2026, 1, 1), None),
    ]
    return CycleRuleSet(base + list(extra))


def ud(cycle=1, dur=5, claimed=0, withdraw_count=0, segment="ALL"):
    return UserDay(D, "u1", segment, cycle, dur, claimed, 0, withdraw_count, 1)


class WhiteboxTests(unittest.TestCase):
    def test_valid_user_not_flagged(self):
        self.assertIsNone(whitebox.evaluate(ud(2, 20, 50400, 1), rules()))

    def test_boundaries_are_inclusive(self):
        # exactly 5 min and exactly 400 coins is valid; 401 is not
        self.assertIsNone(whitebox.evaluate(ud(1, 5, 400), rules()))
        c = whitebox.evaluate(ud(1, 5, 401), rules())
        self.assertIn("CLAIM_EXCEEDS_CYCLE", c.rules_violated)
        self.assertEqual(c.abnormal_coins, 1)

    def test_cumulative_allowance(self):
        # cycle 3 allows 400 + 50000 + 75000
        self.assertIsNone(whitebox.evaluate(ud(3, 65, 125400), rules()))
        self.assertIsNotNone(whitebox.evaluate(ud(3, 65, 125401), rules()))

    def test_cycle5_with_one_minute_watch(self):
        c = whitebox.evaluate(ud(5, 1, 0), rules())
        self.assertIn("CYCLE_EXCEEDS_DEFINED", c.rules_violated)
        self.assertIn("CYCLE_DURATION_MISMATCH", c.rules_violated)
        self.assertEqual(c.abnormal_coins, 0)

    def test_claim_matches_cycle_but_not_duration(self):
        c = whitebox.evaluate(ud(2, 6, 50400), rules())  # only cycle 1 unlocked by 6 min
        self.assertIn("CLAIM_EXCEEDS_DURATION", c.rules_violated)
        self.assertNotIn("CLAIM_EXCEEDS_CYCLE", c.rules_violated)
        self.assertEqual(c.abnormal_coins, 50000)

    def test_multiple_withdrawals(self):
        c = whitebox.evaluate(ud(1, 5, 400, withdraw_count=2), rules())
        self.assertEqual(c.rules_violated, "WITHDRAW_COUNT_GT_1")
        self.assertEqual(c.abnormal_coins, 0)

    def test_multi_withdraw_rule_can_be_switched_off(self):
        whitebox.CHECK_MULTI_WITHDRAW = False
        try:
            self.assertIsNone(whitebox.evaluate(ud(1, 5, 400, withdraw_count=5), rules()))
        finally:
            whitebox.CHECK_MULTI_WITHDRAW = True

    def test_zero_withdrawals_is_fine(self):
        self.assertIsNone(whitebox.evaluate(ud(1, 5, 400, withdraw_count=0), rules()))

    def test_unknown_segment_falls_back_to_all(self):
        self.assertIsNone(whitebox.evaluate(ud(1, 5, 400, segment="VIP"), rules()))

    def test_segment_specific_rules_override(self):
        vip = [CycleRule("VIP", 1, 5, 100, date(2026, 1, 1), None)]
        c = whitebox.evaluate(ud(1, 5, 400, segment="VIP"), rules(vip))
        self.assertIsNotNone(c)

    def test_rule_change_applies_by_effective_date(self):
        old = [CycleRule("ALL", n, d, m, date(2025, 1, 1), date(2025, 12, 31))
               for n, d, m in [(1, 5, 10)]]
        rs = CycleRuleSet(old + rules().rules)
        self.assertIsNone(whitebox.evaluate(ud(1, 5, 400), rs))  # 2026 rules apply

    def test_missing_rules_raise_instead_of_guessing(self):
        rs = CycleRuleSet([CycleRule("ALL", 1, 5, 400, date(2027, 1, 1), None)])
        with self.assertRaises(ConfigError):
            whitebox.evaluate(ud(), rs)


class ConfigTests(unittest.TestCase):
    def test_shipped_config_loads(self):
        rs = load_cycle_rules(ROOT / "config" / "cycle_rules.csv")
        active = rs.rules_for("ALL", D)
        self.assertEqual([r.max_coin for r in active], [400, 50000, 75000, 100000])
        # cumulative minutes from the whitebox team's table: 5, 5+15, 5+15+45, 5+15+45+100
        self.assertEqual([r.min_duration_min for r in active], [5, 20, 65, 165])

    def test_claims_worked_examples_with_shipped_config(self):
        rs = load_cycle_rules(ROOT / "config" / "cycle_rules.csv")
        cases = [  # (cycle finished, stay min, coins claimed, expect fraud)
            (0, 2, 500, True),     # no cycle reached, allowed 0
            (1, 5, 500, True),     # cycle 1, allowed 400
            (2, 20, 50400, False), # cycle 2, allowed 50,400
            (2, 30, 60000, True),  # still cycle 2 (30 < 65)
            (2, 19.9, 50400, True),  # cycle 2 needs the full 20 minutes
        ]
        for cycle, stay, coins, fraud in cases:
            got = whitebox.evaluate(ud(cycle, stay, coins), rs) is not None
            self.assertEqual(got, fraud, (cycle, stay, coins))

    def test_gap_in_cycles_rejected(self):
        with self.assertRaises(ConfigError):
            CycleRuleSet([CycleRule("ALL", 2, 5, 1, date(2026, 1, 1), None)])

    def test_non_increasing_duration_rejected(self):
        with self.assertRaises(ConfigError):
            CycleRuleSet([
                CycleRule("ALL", 1, 10, 1, date(2026, 1, 1), None),
                CycleRule("ALL", 2, 10, 1, date(2026, 1, 1), None),
            ])

    def test_bad_csv_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "r.csv"
            p.write_text("segment,cycle_no\nALL,1\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_cycle_rules(p)


class ReportTests(unittest.TestCase):
    def test_overlapping_detections_count_once(self):
        a = whitebox.evaluate(ud(2, 6, 50400), rules())
        b = type(a)(a.grass_date, a.user_id, "blackbox", "model_v1", a.coins_claimed,
                    None, None, 100, "x")
        s = summarize([a, b])[0]
        self.assertEqual(s.abnormal_users, 1)
        self.assertEqual(s.abnormal_coins, 50000)  # max, not sum


if __name__ == "__main__":
    unittest.main()
