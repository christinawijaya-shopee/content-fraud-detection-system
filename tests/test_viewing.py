import csv
import tempfile
import unittest
from datetime import date
from pathlib import Path

from cfd import whitebox
from cfd.config import load_cycle_rules
from cfd.contract import DataError
from cfd.loaders import VIEWING_FILES, load_input

RULES = load_cycle_rules(Path("config/cycle_rules.csv"))


def _write(d: Path, reward, sd):
    with open(d / VIEWING_FILES[0], "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["grass_date", "user_id", "persona", "is_fraud_label",
                    "finish_circle_cnt_drama_task_1d", "drama_watch_duration_min_1d",
                    "drama_watch_reward_claimed_amt_1d"])
        w.writerows(reward)
    with open(d / VIEWING_FILES[1], "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["grass_date", "user_id", "wt_min_1d", "vv_1d", "is_15s_sd_viewer_1d"])
        w.writerows(sd)


class ViewingTest(unittest.TestCase):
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
        self.uds = {u.user_id: u for u in load_input(self.d, "viewing", RULES)}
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
        self.assertEqual(self.cases["2"].rules_violated, "CLAIM_VS_REAL_VIEWING")
        self.assertIn("no real SD viewing", self.cases["2"].detail)
        self.assertEqual(self.cases["3"].rules_violated, "CLAIM_VS_REAL_VIEWING")
        self.assertIn("cycles with only", self.cases["3"].detail)
        self.assertNotIn("4", self.cases)                   # 3 claimed min, 4 viewed: fine

    def test_abnormal_coins_are_unwatched_share(self):
        c2, c3 = self.cases["2"], self.cases["3"]
        self.assertEqual(c2.abnormal_coins, c2.coins_claimed)        # nothing watched
        self.assertAlmostEqual(c3.abnormal_coins / c3.coins_claimed, 1 - 0.5 / 80, places=2)

    def test_labels_are_not_loaded(self):
        self.assertFalse(any("fraud" in f.lower() or "persona" in f.lower()
                             for f in type(self.uds["1"]).__slots__))

    def test_sampling_is_deterministic_and_consistent(self):
        a = load_input(self.d, "viewing", RULES, sample_pct=50)
        b = load_input(self.d, "viewing", RULES, sample_pct=50)
        self.assertEqual([u.user_id for u in a], [u.user_id for u in b])

    def test_needs_ruleset_and_valid_sample(self):
        with self.assertRaises(DataError):
            load_input(self.d, "viewing")
        with self.assertRaises(DataError):
            load_input(self.d, "viewing", RULES, sample_pct=0)


if __name__ == "__main__":
    unittest.main()


class CombinedTest(unittest.TestCase):
    def test_load_all_merges_parts_without_collisions(self):
        from cfd.loaders import load_all
        root = Path("data")
        if not (root / "claims_v1").is_dir():
            self.skipTest("data/ parts not present")
        uds = load_all(root, RULES, sample_pct=1)
        self.assertEqual([u.grass_date for u in uds], sorted(u.grass_date for u in uds))
        self.assertEqual(len({(u.grass_date, u.user_id) for u in uds}), len(uds))

    def test_load_all_empty_root_is_an_error(self):
        from cfd.loaders import load_all
        with tempfile.TemporaryDirectory() as d, self.assertRaises(DataError):
            load_all(d, RULES)

    def test_load_all_rejects_a_user_day_in_two_parts(self):
        from cfd.loaders import load_all
        with tempfile.TemporaryDirectory() as d:
            for sub in ("claims_v1", "claims_v2"):
                p = Path(d) / sub
                p.mkdir()
                pre = "dummy_sd_" if sub == "claims_v1" else "dummy_sd_v2_"
                (p / f"{pre}reward_user_1d.csv").write_text(
                    "grass_date,user_id,drama_watch_reward_claimed_amt_1d,finish_circle_cnt_drama_task_1d,drama_withdraw_amt_1d\n"
                    "2026-11-08,5,400,1,0\n")
                (p / f"{pre}user_stay_1d.csv").write_text("grass_date,user_id,sd_entrypoint_l2,wt_min_1d\n2026-11-08,5,e,5\n")
                (p / f"{pre}account_record.csv").write_text(
                    "id,user_id,grass_date,opt_type,state,amount,drama_reward_withdraw_amount\n")
            with self.assertRaises(DataError):
                load_all(d, RULES)


class UiCodeTest(unittest.TestCase):
    def test_real_viewing_rule_is_shown_as_r2(self):
        from cfd.api import RULE_LEGEND, _short_rules
        from cfd.contract import AbnormalCase
        self.assertEqual([r[0] for r in RULE_LEGEND], ["R1", "R2", "R3", "R4", "R5"])
        mk = lambda codes: AbnormalCase(date(2026, 11, 15), "1", "whitebox", codes, 0, 0, 0, 0, "")
        self.assertEqual(_short_rules([mk("CLAIM_VS_REAL_VIEWING")]), ["R2"])
        self.assertEqual(_short_rules([mk("CLAIM_EXCEEDS_DURATION;CLAIM_VS_REAL_VIEWING")]), ["R2"])  # once


class CoinScaleTest(unittest.TestCase):
    def test_display_scale_multiplies_coin_columns_only(self):
        from cfd.api import build_day
        ud = [__import__("cfd.contract", fromlist=["UserDay"]).UserDay(
            date(2026, 11, 15), "9", "ALL", 1, 3.0, 500, 200, 1, 0)]
        case = whitebox.evaluate_all(ud, RULES)
        base = build_day(date(2026, 11, 15), ud, case, RULES)
        big = build_day(date(2026, 11, 15), ud, case, RULES, coin_scale=50)
        self.assertEqual(big["kpis"]["abnormal_coins"], base["kpis"]["abnormal_coins"] * 50)
        self.assertEqual(big["rows"][0]["coin"], 500 * 50)
        self.assertEqual(big["rows"][0]["stay"], base["rows"][0]["stay"])      # minutes untouched
        self.assertEqual(big["kpis"]["abnormal_users"], base["kpis"]["abnormal_users"])
        self.assertEqual(big["coin_scale"], 50)

    def test_seatalk_message_uses_scaled_coins_without_a_note(self):
        from cfd.alert import build_message
        ud = [__import__("cfd.contract", fromlist=["UserDay"]).UserDay(
            date(2026, 11, 15), "9", "ALL", 1, 3.0, 500, 0, 1, 0)]
        cases = whitebox.evaluate_all(ud, RULES)
        scaled = build_message(date(2026, 11, 15), cases, coin_scale=50)
        plain = build_message(date(2026, 11, 15), cases)
        self.assertNotIn("demo scale", scaled)  # the message carries no scale note
        self.assertNotEqual(scaled, plain)       # but its coin total is scaled


class SampleFallbackTest(unittest.TestCase):
    SAMPLE = Path("data/viewing_sample")

    @unittest.skipUnless((SAMPLE / VIEWING_FILES[0]).is_file(), "committed sample not present")
    def test_all_falls_back_to_the_committed_sample_and_matches_the_full_export(self):
        import shutil
        from cfd.loaders import load_all, load_viewing
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(self.SAMPLE, Path(d) / "viewing_sample")
            uds = load_all(d, RULES, sample_pct=1)
        self.assertEqual(len(uds), 10109)
        full = Path("data/viewing_full")
        if (full / VIEWING_FILES[0]).is_file():
            self.assertEqual(sorted(u.user_id + str(u.grass_date) for u in uds),
                             sorted(u.user_id + str(u.grass_date) for u in load_viewing(full, RULES, 1)))


class BlackboxCoinsTest(unittest.TestCase):
    def test_ml_only_row_shows_the_estimated_abnormal_coins(self):
        from cfd.api import build_day
        from cfd.contract import AbnormalCase, UserDay
        ud = [UserDay(date(2026, 11, 15), "9", "ALL", 2, 30.0, 40000, 0, 1, 0)]  # within the rules
        ml = AbnormalCase(date(2026, 11, 15), "9", "blackbox", "llm", 40000, None, None, 36000, "x", "[]")
        day = build_day(date(2026, 11, 15), ud, [ml], RULES)
        self.assertEqual(day["rows"][0]["rules"], ["ML"])
        self.assertEqual(day["rows"][0]["excess"], 36000)
        self.assertEqual(day["kpis"]["abnormal_coins"], 36000)
