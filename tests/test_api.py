import unittest
from datetime import date

from cfd import whitebox
from cfd.api import build_day
from cfd.config import CycleRule, CycleRuleSet
from cfd.contract import UserDay

D = date(2026, 12, 8)
RS = CycleRuleSet([
    CycleRule("ALL", 1, 5, 400, date(2026, 1, 1), None),
    CycleRule("ALL", 2, 20, 50000, date(2026, 1, 1), None),
])


def ud(uid, cycle, dur, claimed, withdrawn=0, wcount=0):
    return UserDay(D, uid, "ALL", cycle, dur, claimed, withdrawn, wcount, 1)


class BuildDayTests(unittest.TestCase):
    def payload(self, days):
        return build_day(D, days, whitebox.evaluate_all(days, RS), RS)

    def test_kpis_and_row_fields(self):
        p = self.payload([ud("ok", 1, 5, 400), ud("bad", 2, 6, 50400, 50000, 1), ud("none", 0, 1, 0)])
        self.assertEqual(p["kpis"]["active_earners"], 2)  # claimed > 0
        self.assertEqual(p["kpis"]["abnormal_users"], 1)
        self.assertEqual(p["kpis"]["abnormal_coins"], 50000)
        self.assertEqual(p["kpis"]["abnormal_coins_withdrawn"], 50000)
        row = p["rows"][0]
        self.assertEqual((row["user"], row["max_allowed"], row["excess"], row["required_stay"]),
                         ("bad", 400, 50000, 20))
        self.assertEqual(row["rules"], ["R2", "R5"])  # also cycle 2 reached with only 6 min

    def test_withdrawn_never_exceeds_excess(self):
        p = self.payload([ud("bad", 2, 6, 50400, 50400, 1)])
        self.assertEqual(p["kpis"]["abnormal_coins_withdrawn"], 50000)

    def test_sorted_by_excess_then_withdraw(self):
        # a and c over-claim by the same amount; c withdrew more often, so c comes before a
        p = self.payload([ud("a", 1, 5, 500), ud("b", 1, 5, 900), ud("c", 1, 5, 500, 0, 3)])
        self.assertEqual([r["user"] for r in p["rows"]], ["b", "c", "a"])

    def test_withdraw_only_user_is_listed_with_zero_abnormal_coins(self):
        p = self.payload([ud("w", 1, 5, 400, 400, 4)])
        self.assertEqual([(r["user"], r["excess"], r["rules"]) for r in p["rows"]], [("w", 0, ["R3"])])

    def test_other_days_excluded(self):
        other = UserDay(date(2026, 12, 9), "x", "ALL", 1, 5, 99999, 0, 0, 1)
        p = self.payload([other])
        self.assertEqual(p["kpis"]["abnormal_users"], 0)


class BlackboxTests(unittest.TestCase):
    def test_dummy_blackbox_flags_pattern_with_reason_and_why_reaches_dashboard(self):
        from cfd.blackbox import DummyBlackbox
        import json
        # valid by the rules (cycle 2, 20 min, exact cap 50,400) but claims the cap 0.2 min after the threshold
        sus = UserDay(D, "sus", "ALL", 2, 20.2, 50400, 50400, 1, 12)  # normal scrolling, so only threshold hugging fires
        normal = [UserDay(D, f"n{i}", "ALL", 1, 30.0, 0, 0, 0, 20) for i in range(5)]
        days = normal + [sus]
        wb = whitebox.evaluate_all(days, RS)
        self.assertEqual(wb, [])  # the whitebox cannot see this one
        bb = DummyBlackbox(RS).detect(days)
        self.assertEqual([c.user_id for c in bb], ["sus"])
        self.assertIn("threshold_hugging", json.loads(bb[0].reasons)[0]["feature"])
        row = build_day(D, days, wb + bb, RS)["rows"][0]
        self.assertEqual(row["rules"], ["ML"])
        self.assertEqual(row["why"][0]["kind"], "ml")
        self.assertIn("0.2 min", row["why"][0]["text"])

    def test_whitebox_why_lists_rule_text(self):
        days = [ud("bad", 1, 5, 401)]
        row = build_day(D, days, whitebox.evaluate_all(days, RS), RS)["rows"][0]
        self.assertEqual(row["why"][0]["kind"], "rule")
        self.assertIn("401 > 400", row["why"][0]["text"])


if __name__ == "__main__":
    unittest.main()
